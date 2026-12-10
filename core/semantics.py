import json
from pathlib import Path
import re

from core.schema import SemanticIR, SemanticIRV2, Proposal
from core.lift import lift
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

def recover(analysis, req, provider):
    operation, model = lift(analysis, req.contract)
    legacy, artifact = recover_legacy(analysis, req, provider) if req.mode != "deterministic" else (None, None)
    if legacy is None:
        legacy = build_ir(operation, req.contract,
                          ["Scalar LLVM evidence is in computation.evidence_lines"] if model else ["Scalar LLVM subset did not resolve this program"],
                          ["Ordered floating recurrence"] if model and model.reduction_axes else [])
    data = legacy.model_dump()
    data["schema_version"] = "2.0"
    data["computation"] = model if operation == legacy.operation else None
    if data["computation"] is None:
        data["unknowns"] = [*data["unknowns"], "No compatible structured expression recovered from scalar LLVM."]
    return SemanticIRV2.model_validate(data), artifact

def recover_legacy(analysis, req, provider):
    if req.mode == "live":
        ir = provider.infer("Recover operation and constraints from normalized LLVM IR. Cite SSA symbols in evidence. Keep supplied contract exactly.",
                            {"abi": ABI, "contract": req.contract.model_dump(), "features": analysis["features"],
                             "llvm_ir": analysis["anonymized_ir"][:32000]}, SemanticIR)
        if ir.constraints != req.contract:
            raise ValueError("Provider changed the declared contract.")
        return ir, None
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
