from pathlib import Path
from tempfile import TemporaryDirectory
import time

from core.analyzer import analyze, check_signature, language_flags
from core.evaluate import benchmark, holdout_cases, rank, validate
from core.hardware import discover
from core.schema import Proposal, Request
from core.semantics import ABI, recover, templates
from examples.dataset import source_code
from runtime.llm_client import OpenAIProvider, ProviderError
from runtime.toolchain import ExecutionError, Toolchain

ROOT = Path(__file__).resolve().parents[1]
ISA_FLAGS = {"avx2": "-mavx2", "avx512f": "-mavx512f", "fma": "-mfma", "asimd": "-march=armv8-a+simd"}

def pipeline(req: Request, optimize=True):
    started = time.monotonic()
    deadline = started + 180
    hardware = discover()
    provider = OpenAIProvider(req.inference_budget, deadline) if req.mode == "live" else None
    with TemporaryDirectory(prefix="veloce-") as work:
        tool = Toolchain(work, req.timeout, deadline)
        analysis = analyze(tool, req.source, req.contract)
        semantic, recorded = recover(analysis, req, provider)
        report = {
            "abi": ABI, "contract": req.contract.model_dump(), "mode": req.mode, "analysis": analysis,
            "semantic_ir": semantic.model_dump(), "hardware": hardware, "original_source": req.source,
            "recorded_provenance": recorded.get("provenance") if recorded else None,
            "execution": "bubblewrap namespaces, native seccomp allowlist, empty credentials and bounded subprocesses",
            "candidates": [], "refinement": [], "inference": provider.events if provider else [],
        }
        if optimize:
            optimize_pipeline(tool, req, report, semantic, hardware, analysis, provider, recorded)
        report["total_seconds"] = round(time.monotonic() - started, 4)
        return report

def optimize_pipeline(tool, req, report, semantic, hardware, analysis, provider, recorded):
    candidates = report["candidates"]
    contract = req.contract
    native_flags = ["-march=native"] if hardware["architecture"] in {"x86_64", "aarch64"} else []
    (tool.work / "harness.cpp").write_text((ROOT / "core/harness.cpp").read_text())
    tool.compile(["-std=c++20", "-O2", "-c", "/work/harness.cpp", "-o", "/work/harness.o"])
    references = []
    matrix = int(contract.layout == "matrix")
    cases = holdout_cases(contract)
    sanitation = ["-fsanitize=undefined", "-fsanitize-trap=undefined"]

    def run(candidate_id, proposal, flags, generation, iteration, generation_seconds=None):
        row = {"id": candidate_id, **proposal.model_dump(), "flags": flags, "generation": generation,
               "iteration": iteration, "status": "GENERATED", "generation_seconds": generation_seconds}
        candidates.append(row)
        if set(proposal.isa) - set(hardware["cpu"]["isa"]):
            row.update(status="EXECUTION_BLOCKED", reason="Required ISA unavailable on visible CPUs.")
            return
        executable = candidate_id + ".bin"
        (tool.work / "candidate.src").write_text(proposal.source)
        started = time.monotonic()
        try:
            if candidate_id not in {"o0", "o3", "native"}:
                check_signature(tool, "/work/candidate.src", contract, flags)
            row["compile_diagnostics"] = tool.compile([*language_flags(contract), *flags, "-c", "/work/candidate.src",
                                                       "-o", "/work/candidate.o"])
            tool.compile(["/work/harness.o", "/work/candidate.o", "-o", "/work/" + executable])
        except (ExecutionError, ValueError) as error:
            row.update(status=getattr(error, "status", "COMPILE_FAILED"), reason=str(error), compilation_seconds=round(time.monotonic() - started, 4))
            return
        row.update(compiled=True, compilation_seconds=round(time.monotonic() - started, 4))
        try:
            if candidate_id == "o0":
                references.extend(tool.execute(executable, "check", n, matrix, seed, form) for n, seed, form in cases)
                for expected, (n, _, _) in zip(references, cases, strict=True):
                    length = 4 * max(1, n * n if matrix else n)
                    if len(expected) != length:
                        references.clear()
                        raise ExecutionError("Reference output length was invalid.")
            if len(references) != len(cases):
                raise ExecutionError("Independent original reference failed.", "EXECUTION_BLOCKED")
            row["validation"] = validate(tool, executable, contract, references)
            if row["validation"]["failed_cases"]:
                row.update(status="CORRECTNESS_FAILED", reason="Differential test mismatch")
                return
            row["status"] = "VALIDATION_PASSED"
            if generation == "negative control":
                row.update(status="REJECTED", reason="Negative control unexpectedly passed differential validation.")
                return
            sanitizer_started = time.monotonic()
            try:
                tool.compile([*language_flags(contract), *flags, *sanitation, "-c", "/work/candidate.src",
                              "-o", "/work/ubsan.o"])
                tool.compile(["/work/harness.o", "/work/ubsan.o", "-o", "/work/ubsan.bin"])
                row["ubsan"] = validate(tool, "ubsan.bin", contract, references)
                if row["ubsan"]["failed_cases"]:
                    row.update(status="CORRECTNESS_FAILED", reason="Instrumented build differed from the reference.")
                    return
            except ExecutionError as error:
                row.update(status=error.status, reason="Separate UBSan validation: " + str(error))
                return
            row["ubsan_seconds"] = round(time.monotonic() - sanitizer_started, 4)
            row["benchmark"] = benchmark(tool, executable, contract)
            row["status"] = "BENCHMARK_COMPLETED"
        except (ExecutionError, ValueError) as error:
            row.update(status=getattr(error, "status", "EXECUTION_FAILED"), reason=str(error))

    common = ["-ffp-contract=off", "-fno-fast-math"]
    for candidate_id, strategy, flags in (
        ("o0", "Original, unoptimized reference", ["-O0"]),
        ("o3", "Original, stock optimized", ["-O3"]),
        ("native", "Original, native target", ["-O3", *native_flags]),
    ):
        run(candidate_id, Proposal(source=req.source, strategy=strategy), [*flags, *common], "conventional compiler", 0)

    remaining = req.budget
    proposals = []
    if recorded:
        proposals.extend((Proposal.model_validate(p), "agent-assisted offline synthesis") for p in recorded.get("proposals", []))
    proposals.extend((p, "deterministic template") for p in templates(semantic, hardware))
    if provider and remaining:
        # Reserve budget for new live source even when deterministic templates are eligible.
        template_budget = min(remaining - 1, len(proposals))
    else:
        template_budget = remaining
    for i, (proposal, generation) in enumerate(proposals[:template_budget], 1):
        run(f"alternative-{i}", proposal, ["-O3", *native_flags, *[ISA_FLAGS[x] for x in proposal.isa], *common],
            generation, 0)
        remaining -= 1

    if req.negative_control:
        body = "out[0]=173.25f;"
        run("negative", Proposal(source=source_code(body, contract.language), strategy="Intentionally incorrect negative control"),
            ["-O3", *common], "negative control", 0)
        # A control can never win even when a custom original matches it.
        candidates[-1].pop("benchmark", None)

    if provider and semantic.operation != "unknown":
        observed = set()
        for iteration in range(min(remaining, 1 + req.rounds)):
            feedback = [{"id": c["id"], "strategy": c["strategy"], "status": c["status"], "reason": c.get("reason"),
                         "validation": c.get("validation"), "medians_ns": {n: v["median_ns"] for n, v in c.get("benchmark", {}).items()}}
                        for c in candidates]
            context = {"abi": ABI, "contract": contract.model_dump(), "semantic_ir": semantic.model_dump(),
                       "hardware": hardware, "original": req.source, "llvm_ir": analysis["anonymized_ir"][:16000],
                       "feedback": feedback, "compiler_remarks": analysis["remarks"], "round": iteration}
            before = time.monotonic()
            try:
                proposal = provider.infer("Generate a different complete native C or C++ kernel using the ABI and numerical contract. "
                                          "Only declare required ISA from the allowed schema. Avoid threading, file or network operations. "
                                          "Use prior results to propose a justified improvement.", context, Proposal)
            except ProviderError as error:
                report["refinement"].append({"round": iteration, "outcome": str(error)})
                break
            if proposal.source in observed or proposal.source == req.source:
                report["refinement"].append({"round": iteration, "outcome": "Stopped at repeated candidate source."})
                break
            observed.add(proposal.source)
            candidate_id = f"live-{iteration}"
            run(candidate_id, proposal, ["-O3", *[ISA_FLAGS[x] for x in proposal.isa], *common],
                "live inference", iteration, round(time.monotonic() - before, 4))
            winner, note = rank(candidates)
            report["refinement"].append({"round": iteration, "candidate_id": candidate_id,
                                         "outcome": candidates[-1]["status"], "current_winner": winner, "decision": note})
            if winner == candidate_id:
                break

    report["winner"], report["selection_reason"] = rank(candidates)
