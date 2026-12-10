import json
from pathlib import Path
import re

from core.evidence import check_hypothesis
from core.schema import SemanticIR, SemanticIRV2, Proposal, TypedHypothesis
from core.lift import lift_with_reason
from runtime.llm_client import ProviderError
from examples.dataset import source_code

ROOT = Path(__file__).resolve().parents[1]
ABI = "void kernel(const float* a, const float* b, float* out, int n). Input and output buffers are disjoint."

def build_ir(operation, contract, evidence, dependency, memory="undetermined"):
    dimensions = ["n", "n"] if contract.layout == "matrix" else ["n"]
    output = ["1"] if operation in {"reduction", "dot_product"} else dimensions
    strategies = {"matrix_multiplication": ["loop_interchange", "blocking"],
                  "elementwise": ["simd", "unroll"], "dot_product": ["unroll"],
                  "reduction": ["unroll"], "stencil": ["unroll"], "prefix_sum": ["unroll"]}
    return SemanticIR.model_validate({
        "operation": operation,
        "hypotheses": [{"operation": operation, "confidence": .6, "evidence": evidence}],
        "inputs": [{"name": name, "dtype": "float32", "shape": dimensions} for name in ("a", "b")],
        "output": {"name": "out", "dtype": "float32", "shape": output},
        "memory_pattern": memory, "dependencies": dependency, "constraints": contract.model_dump(),
        "side_effects": "Contract permits writes to out only; observed behavior is tested.",
        "optimization_opportunities": strategies.get(operation, []),
        "unknowns": ["General equivalence and all side effects have not been established."],
    })

def heuristic(analysis, contract):
    ir = analysis["anonymized_ir"]
    features = analysis["features"]["instruction_histogram"]
    signature = next((line for line in ir.splitlines() if line.startswith("define ")), "")
    pointers = re.findall(r"ptr\b[^,)]* (%s\d+)", signature)
    if len(pointers) != 3:
        return build_ir("unknown", contract, ["ABI pointers unavailable in normalized IR"], [])
    store_pointers = re.findall(r"^store (?:float|<[^>]+>)[^,]+, ptr (%s\d+)", ir, re.M)
    counted = features.get("fadd", 0) and features.get("phi", 0)
    if store_pointers and set(store_pointers) == {pointers[2]} and counted:
        operation = "dot_product" if features.get("fmul") else "reduction"
        return build_ir(operation, contract, ["Float additions, phi nodes, and direct scalar output store"], ["loop-carried accumulator"], "indexed loads")
    if contract.layout == "matrix" and counted and features.get("fmul") and features.get("br", 0) >= 5:
        return build_ir("matrix_multiplication", contract, ["Matrix-shaped ABI, multiply/add and nested branch structure"], ["potential inner reduction"], "indexed loads and stores")
    if counted and features.get("fmul") and features.get("getelementptr", 0) >= 3:
        # Evidence includes an fmul with two SSA operands and no gather-like remainder/select.
        if re.search(r"fmul float %s\d+, %s\d+", ir) and not any(x in ir for x in ("srem ", "urem ", "select ")):
            return build_ir("elementwise", contract, ["Indexed stores, multiply of two SSA operands and float additions"], [], "potential contiguous")
    return build_ir("unknown", contract, ["Heuristics did not find a sufficiently specific pattern"], [])

def recover(analysis, req, provider, provenance=None):
    meta = provenance if provenance is not None else {}
    operation, model, reason = lift_with_reason(analysis, req.contract)
    artifact = None
    meta.update(source="deterministic", inference="not requested", evidence_check="deterministic trace", lift_abstention=reason)
    legacy = None
    if req.mode == "recorded":
        legacy, artifact = recover_legacy(analysis, req, None)
        meta.update(source="recorded artifact", evidence_check="Recorded classification; typed fields use independent deterministic trace")
        if operation != legacy.operation:
            model = None
    elif req.mode == "hybrid" and model:
        meta["inference"] = "Skipped: deterministic computation resolved."
    elif req.mode in {"hybrid", "live"}:
        if provider is None:
            meta.update(inference="BLOCKED", reason="No authorized endpoint and model configured.")
        else:
            meta.update(inference="requested", reason=reason or "Explicit Live request for typed evidence.")
            try:
                hypothesis = provider.infer(
                    "Propose a typed computation only when scalar LLVM supports it. Preserve the exact contract. "
                    "Use zero-based i32/i64 forward inductions with positive unit steps; cite actual integer PHI, "
                    "latch comparison, relevant FP operations and each load/store by one-based scalar IR line number. "
                    "Use only ABI inputs a and b and output out. For matrix, order axis objects row, column, reduction. "
                    "Return null computation and explicit unresolved concerns when unsupported. "
                    "Use finite exact f32 hexadecimal constants. Do not provide code or free-form expressions.",
                    {"abi": ABI, "contract": req.contract.model_dump(), "features": analysis["features"],
                     "llvm_ir": analysis["anonymized_ir"][:16000],
                     "scalar_llvm": "\n".join(f"{i}: {s}" for i,s in
                                              enumerate(analysis["structural_ir"].splitlines(),1))[:26000],
                     "cfg_edges": analysis["structure"]["edges"][:180],
                     "loop_carried": analysis["structure"]["loop_carried"][:80]}, TypedHypothesis)
                # Record only fixed vocabulary and sanitized structural details in provenance.
                meta["proposed_operation"] = hypothesis.operation
                meta["unresolved_count"] = len(hypothesis.unresolved) + (len(hypothesis.computation.unresolved) if hypothesis.computation else 0)
                check_hypothesis(hypothesis, analysis, req.contract)
                if hypothesis.computation is None:
                    meta.update(inference="unresolved hypothesis", evidence_check="No typed computation proposed")
                else:
                    if model and (operation != hypothesis.operation or
                                  model.model_dump(exclude={"evidence_lines","legality","unresolved"}) !=
                                  hypothesis.computation.model_dump(exclude={"evidence_lines","legality","unresolved"})):
                        raise ValueError("Hypothesis differs from an independently resolved typed computation.")
                    operation, model = hypothesis.operation, hypothesis.computation
                    meta.update(source="AI-proposed typed hypothesis", inference="structured response",
                                evidence_check="Structural checks passed; equivalence remains unproved",
                                accepted_for_testing=True)
            except ProviderError:
                meta.update(inference="failed", evidence_check="Provider response unavailable")
            except ValueError as error:
                meta.update(inference="hypothesis rejected", evidence_check="Structural checks failed", check_detail=str(error)[:240])
            except (OverflowError, IndexError):
                meta.update(inference="hypothesis rejected", evidence_check="Structural bounds exceeded")

    if legacy is None:
        legacy = build_ir(operation, req.contract,
                          ["Scalar LLVM evidence is in computation.evidence_lines"] if model else
                          ["Scalar LLVM subset did not resolve this program"],
                          ["Ordered floating recurrence"] if model and model.reduction_axes else [])
    data = legacy.model_dump()
    data["schema_version"] = "2.0"
    data["computation"] = model
    if model is None:
        data["unknowns"] = [*data["unknowns"], reason or "No compatible structured expression recovered from scalar LLVM."]
    return SemanticIRV2.model_validate(data), artifact


def recover_legacy(analysis, req, provider):
    if req.mode == "recorded":
        artifact_path = ROOT / "experiments" / "recorded.json"
        artifacts = json.loads(artifact_path.read_text()) if artifact_path.exists() else {}
        artifact = artifacts.get(analysis["ir_sha256"])
        if not artifact:
            raise ValueError("No recorded analysis matches the normalized IR hash. Use a recorded example or deterministic mode.")
        ir = SemanticIR.model_validate(artifact["semantic_ir"])
        if ir.constraints != req.contract:
            raise ValueError("Recorded artifact uses a different contract.")
        return ir, artifact
    return heuristic(analysis, req.contract), None

def templates(semantic, hardware):
    contract = semantic.constraints
    if semantic.operation == "matrix_multiplication" and contract.layout == "matrix" and "loop_interchange" in semantic.optimization_opportunities:
        simd = any(flag in hardware["cpu"]["isa"] for flag in ("avx2", "asimd", "avx512f"))
        l1 = next((c["size"] for c in hardware["cpu"]["cache"] if c["type"] == "Data" and c["level"] == "1"), "")
        # A row tile spans several cache lines without exhausting the private L1.
        tile = 128 if simd and l1.endswith("K") and l1[:-1].isdigit() and int(l1[:-1]) >= 32 else 32
        body = f"""for(int i=0;i<n;++i) {{
        for(int j=0;j<n;++j) out[i*n+j]=0.f;
        for(int jj=0;jj<n;jj+={tile}) {{
            const int end=jj+{tile}<n?jj+{tile}:n;
            for(int k=0;k<n;++k) {{
                const float x=a[i*n+k];
                for(int j=jj;j<end;++j) out[i*n+j]+=x*b[k*n+j];
            }}
        }}
    }}"""
        yield Proposal(source=source_code(body, contract.language), strategy=f"Row accumulation with {tile}-column tiles", assumptions=["Canonical row-major matrix product"])
    if semantic.operation == "elementwise" and contract.layout == "vector" and "simd" in semantic.optimization_opportunities and "avx2" in hardware["cpu"]["isa"]:
        body = """int i=0;
    for(;i+7<n;i+=8){
        __m256 x=_mm256_loadu_ps(a+i), y=_mm256_loadu_ps(b+i);
        _mm256_storeu_ps(out+i,_mm256_add_ps(_mm256_mul_ps(x,y),y));
    }
    for(;i<n;++i) out[i]=a[i]*b[i]+b[i];"""
        yield Proposal(source="#include <immintrin.h>\n" + source_code(body, contract.language),
                       strategy="AVX2 contiguous lanes with scalar remainder", isa=["avx2"],
                       assumptions=["Speculative canonical elementwise expression a*b+b; differential testing required"])
