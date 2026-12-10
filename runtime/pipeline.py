from pathlib import Path
from tempfile import TemporaryDirectory
import time

from core.diagnostics import break_even, optimization_diagnostics
from core.dispatch import choose_dispatch
from core.paired import interleave, paired_summary
from core.search import generate

from core.analyzer import analyze, check_signature, language_flags
from core.evaluate import SIZES, holdout_cases, rank, validate
from core.hardware import discover
from core.schema import Proposal, Request
from core.semantics import ABI, recover
from examples.dataset import source_code
from runtime.llm_client import OpenAIProvider, ProviderError, configured
from runtime.toolchain import ExecutionError, Toolchain

ROOT = Path(__file__).resolve().parents[1]
ISA_FLAGS = {"avx2": "-mavx2", "avx512f": "-mavx512f", "fma": "-mfma", "asimd": "-march=armv8-a+simd"}

def pipeline(req: Request, optimize=True):
    started = time.monotonic()
    deadline = started + 180
    hardware = discover()
    provider = None
    provider_setup_failed = False
    if req.mode == "live" or (req.mode == "hybrid" and configured()):
        try:
            provider = OpenAIProvider(req.inference_budget, deadline)
        except ProviderError:
            if req.mode == "live":
                raise
            provider_setup_failed = True
    with TemporaryDirectory(prefix="veloce-") as work:
        tool = Toolchain(work, req.timeout, deadline)
        then = time.monotonic()
        analysis = analyze(tool, req.source, req.contract)
        analysis_time = time.monotonic() - then
        then = time.monotonic()
        provenance = {}
        semantic, recorded = recover(analysis, req, provider, provenance)
        if provider_setup_failed and provenance["inference"] == "BLOCKED":
            provenance["reason"] = "Configured provider could not be initialized."
        recovery_time = time.monotonic() - then
        phases = {"analysis": analysis_time, "semantic_recovery": recovery_time, "candidate_generation": None,
                  "compilation": None, "validation": None, "benchmark": None}
        # Only a checked typed hypothesis may lead to live source refinement.
        synthesis_provider = provider if provenance.get("accepted_for_testing") else None
        report = {
            "abi": ABI, "contract": req.contract.model_dump(), "mode": req.mode, "analysis": analysis,
            "semantic_ir": semantic.model_dump(), "hardware": hardware, "original_source": req.source,
            "recorded_provenance": recorded.get("provenance") if recorded else None,
            "semantic_provenance": provenance, "phase_seconds": phases,
            "execution": "bubblewrap namespaces, native seccomp allowlist, empty credentials and bounded subprocesses",
            "candidates": [], "refinement": [], "inference": provider.events if provider else [],
            "selection_mode": req.selection, "benchmark_sessions": [], "benchmark_affinity_cpu": tool.bench_cpu,
        }
        if optimize:
            optimize_pipeline(tool, req, report, semantic, hardware, analysis, synthesis_provider, recorded)
        report["total_seconds"] = round(time.monotonic() - started, 4)
        phases["inference_http"] = (sum(event["seconds"] for event in report["inference"]) if report["inference"] else None)
        report["cost"] = break_even(report)
        report["diagnostics"] = optimization_diagnostics(report)
        return report

def synthesis_provider_active(report):
    return report["semantic_provenance"].get("accepted_for_testing", False)


def optimize_pipeline(tool, req, report, semantic, hardware, analysis, provider, recorded):
    candidates = report["candidates"]
    contract = req.contract
    native_flags = ["-march=native"] if hardware["architecture"] in {"x86_64", "aarch64"} else []
    (tool.work / "harness.cpp").write_text((ROOT / "core/harness.cpp").read_text())
    phases = report["phase_seconds"]
    from contextlib import contextmanager

    @contextmanager
    def timing(name):
        then = time.monotonic()
        try:
            yield
        finally:
            phases[name] = (phases[name] or 0) + time.monotonic() - then

    def compile_timed(args):
        with timing("compilation"):
            return tool.compile(args)

    compile_timed(["-std=c++20", "-O2", "-c", "/work/harness.cpp", "-o", "/work/harness.o"])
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
                with timing("compilation"):
                    check_signature(tool, "/work/candidate.src", contract, flags)
            row["compile_diagnostics"] = compile_timed([*language_flags(contract), *flags, "-c", "/work/candidate.src",
                                                       "-o", "/work/candidate.o"])
            compile_timed(["/work/harness.o", "/work/candidate.o", "-o", "/work/" + executable])
        except (ExecutionError, ValueError) as error:
            row.update(status=getattr(error, "status", "COMPILE_FAILED"), reason=str(error), compilation_seconds=round(time.monotonic() - started, 4))
            return
        row.update(compiled=True, compilation_seconds=round(time.monotonic() - started, 4))
        try:
            if candidate_id == "o0":
                with timing("validation"):
                    references.extend(tool.execute(executable, "check", n, matrix, seed, form) for n, seed, form in cases)
                for expected, (n, _, _) in zip(references, cases, strict=True):
                    length = 4 * max(1, n * n if matrix else n)
                    if len(expected) != length:
                        references.clear()
                        raise ExecutionError("Reference output length was invalid.")
            if len(references) != len(cases):
                raise ExecutionError("Independent original reference failed.", "EXECUTION_BLOCKED")
            with timing("validation"):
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
                compile_timed([*language_flags(contract), *flags, *sanitation, "-c", "/work/candidate.src",
                              "-o", "/work/ubsan.o"])
                compile_timed(["/work/harness.o", "/work/ubsan.o", "-o", "/work/ubsan.bin"])
                with timing("validation"):
                    row["ubsan"] = validate(tool, "ubsan.bin", contract, references)
                if row["ubsan"]["failed_cases"]:
                    row.update(status="CORRECTNESS_FAILED", reason="Instrumented build differed from the reference.")
                    return
            except ExecutionError as error:
                row.update(status=error.status, reason="Separate UBSan validation: " + str(error))
                return
            row["ubsan_seconds"] = round(time.monotonic() - sanitizer_started, 4)
            row["status"] = "VALIDATION_PASSED"
        except (ExecutionError, ValueError) as error:
            row.update(status=getattr(error, "status", "EXECUTION_FAILED"), reason=str(error))

    def measure():
        measured_rows = [c for c in candidates if c["status"] in
                         {"VALIDATION_PASSED", "BENCHMARK_COMPLETED", "ACCEPTED", "INCONCLUSIVE", "REJECTED"}
                         and "ubsan" in c and not c["ubsan"]["failed_cases"]]
        with timing("benchmark"):
            complete, failures, schedule = interleave(tool, contract, measured_rows,
                                                      order_seed=21851 + len(report["benchmark_sessions"]))
        report["benchmark_sessions"].append({**schedule, "timings": complete, "failures": failures})
        baselines = [complete[k] for k in ("o3", "native") if k in complete]
        for row in measured_rows:
            key = row["id"]
            row.pop("benchmark", None)
            row.pop("paired", None)
            if key in failures:
                status, reason = failures[key]
                row.update(status=status, reason=reason)
            elif key in complete:
                row.update(status="BENCHMARK_COMPLETED", benchmark=complete[key])
                if baselines and key not in {"o0", "o3", "native"}:
                    row["paired"] = {size: paired_summary(timing, [b[size] for b in baselines])
                                     for size,timing in complete[key].items()}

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
    typed_origin = "typed AI hypothesis + deterministic emitter" if synthesis_provider_active(report) else "deterministic autotuning"
    with timing("candidate_generation"):
        proposals.extend((p, typed_origin) for p in generate(semantic, hardware, SIZES[contract.layout]))
    report["search"] = {"budget": req.budget, "space": [{"strategy": p.strategy, "parameters": p.parameters,
                                                        "provenance": generation} for p,generation in proposals],
                        "decisions": []}
    reserve = min(max(0, remaining-1), 1 + req.rounds) if provider else 0
    observed = {req.source}
    deterministic_failures = 0
    for i, (proposal, generation) in enumerate(proposals, 1):
        if proposal.source in observed:
            report["search"]["decisions"].append({"strategy": proposal.strategy, "reason": "Duplicate source."})
            continue
        if remaining <= reserve or time.monotonic() >= tool.deadline:
            report["search"]["decisions"].append({"strategy": proposal.strategy, "reason": "Search budget reached."})
            break
        observed.add(proposal.source)
        run(f"alternative-{i}", proposal, ["-O3", *native_flags, *[ISA_FLAGS[x] for x in proposal.isa], *common],
            generation, 0)
        remaining -= 1
        if generation == typed_origin:
            deterministic_failures = 1 + deterministic_failures if candidates[-1]["status"] != "VALIDATION_PASSED" else 0
            if deterministic_failures >= 2:
                report["search"]["decisions"].append(
                    {"strategy": proposal.strategy, "reason": "Stopped after two consecutive autotuning failures."})
                break
    if not proposals:
        report["search"]["decisions"].append({"reason": "No recoverable typed expression or compatible recorded candidate."})

    if req.negative_control:
        body = "out[0]=173.25f;"
        run("negative", Proposal(source=source_code(body, contract.language), strategy="Intentionally incorrect negative control"),
            ["-O3", *common], "negative control", 0)
        # A control can never win even when a custom original matches it.
        candidates[-1].pop("benchmark", None)

    measure()
    if provider and semantic.operation != "unknown":
        for iteration in range(min(remaining, 1 + req.rounds)):
            feedback = [{"id": c["id"], "strategy": c["strategy"], "status": c["status"], "reason": c.get("reason"),
                         "validation": c.get("validation"), "medians_ns": {n: v["median_ns"] for n, v in c.get("benchmark", {}).items()}}
                        for c in candidates]
            context = {"abi": ABI, "contract": contract.model_dump(), "semantic_ir": semantic.model_dump(),
                       "hardware": hardware, "original": req.source, "llvm_ir": analysis["anonymized_ir"][:16000],
                       "feedback": feedback, "compiler_remarks": analysis["remarks"], "round": iteration}
            before = time.monotonic()
            try:
                with timing("candidate_generation"):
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
            if candidates[-1]["status"] == "VALIDATION_PASSED":
                measure()
            winner, note = rank(candidates, paired=True)
            report["refinement"].append({"round": iteration, "candidate_id": candidate_id,
                                         "outcome": candidates[-1]["status"], "current_winner": winner, "decision": note})
            if winner == candidate_id:
                break

    report["winner"], report["selection_reason"] = rank(candidates, paired=True)
    if req.selection == "adaptive":
        choose_dispatch(tool, req, candidates, report, run, time_benchmark=lambda: timing("benchmark"))
