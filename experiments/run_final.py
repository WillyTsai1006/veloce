"""Re-score the v0.2 dataset and run a small, versioned native regression."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.analyzer import analyze
from core.hardware import discover
from core.lift import lift_with_reason
from core.schema import Accumulator, Contract, Request
from core.semantics import heuristic
from examples.dataset import dataset, source_code
from experiments.holdout_v02 import cases
from experiments.run_v02 import oracle, raw_record, record, recovered
from runtime.pipeline import pipeline
from runtime.toolchain import Toolchain

OUTPUT = Path("results/v1.0")
REGRESSIONS = [
    ("exclusive-weighted", source_code("float s=0;for(int i=0;i<n;++i){out[i]=s;s=s+a[i]*2.f;}"),
     Contract(), "prefix_sum", "s"),
    ("scaled-difference", source_code("for(int i=0;i<n;++i)out[i]=(a[i]-b[i])*4.f;"),
     Contract(), "elementwise", "(a-b)*4"),
    ("data-dependent-gather", source_code("for(int i=0;i<n;++i)out[i]=a[b[i]>0?i:0];"),
     Contract(), "unknown", None),
]


def save(name, data):
    (OUTPUT / name).write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def check(source, contract, label, expression):
    with TemporaryDirectory() as work:
        analysis = analyze(Toolchain(work), source, contract)
    digest = sha256(analysis["structural_ir"].encode()).hexdigest()
    operation, model, reason = lift_with_reason(analysis, contract)
    correct = None
    if expression is not None:
        actual = recovered(Accumulator() if model.store_before_update else model.expression, operation) if model else None
        correct = operation == label and actual == oracle(ast.parse(expression, mode="eval").body)
    row = dict(ir_sha256=digest, expected_operation=label, expected_expression=expression,
               heuristic=heuristic(analysis, contract).operation,
               operation=operation, class_correct=operation == label, expression_correct=correct, reason=reason)
    if (operation == "unknown" and label != "unknown") or correct is False or contract.layout == "matrix":
        row["trace"] = {key: analysis["structure"][key] for key in ("edges", "loop_carried", "pointer_operations")}
        row["scalar_ir"] = analysis["structural_ir"]
    if model:
        row["typed"] = model.model_dump()
    return row


def main(semantic_only=False):
    OUTPUT.mkdir(exist_ok=True, parents=True)
    previous = json.loads(Path("results/v0.2/comparison.json").read_text())["holdout"]
    # v0.2 aggregates duplicate scalar IR packets by hash; count once to preserve that protocol.
    holdout = list({row["ir_sha256"]: row for case in cases() for row in [check(*case)]}.values())
    # Compiler versions may produce different structural fingerprints. Join the archived distinct cases
    # in dataset order, checking label and expression before comparing either classification.
    truth = json.loads(Path("results/v0.2/holdout_ground_truth.json").read_text())
    for row, (digest, expected) in zip(holdout, truth.items(), strict=True):
        assert (row["expected_operation"], row["expected_expression"]) == (expected["operation"], expected["expected_expression"])
        row["v02_ir_sha256"] = digest
        row["v02_operation"] = previous[digest]["operation"]
        row["v02_expression_correct"] = previous[digest]["expression_correct"]
    regressions = {name: check(source, contract, operation, expression) for name, source, contract, operation, expression in REGRESSIONS}
    result = {"hardware": discover(), "live": "BLOCKED: no authorized inference settings",
              "protocol": "Same v0.2 synthetic holdout and oracle, scored after code changes. New cases are author-designed regressions.",
              "holdout": holdout, "regressions": regressions, "native": {}}
    if semantic_only and (OUTPUT / "comparison.json").exists():
        result["native"] = json.loads((OUTPUT / "comparison.json").read_text())["native"]
    save("comparison.json", result)
    if semantic_only:
        return
    raw = {}
    matrix = dataset()["matrix_multiplication-3"]
    requests = {"matrix-3-recorded-global": Request(source=matrix["source"], contract=matrix["contract"],
                                                    mode="recorded", budget=3, negative_control=True)}
    source, contract, _, _ = next(case for case in cases() if case[3] == "s+a*b")
    for mode in ("strict", "relaxed"):
        policy = contract if mode == "strict" else contract.model_copy(update={"mode":mode, "atol":.0001, "rtol":.0001})
        requests["dot-"+mode] = Request(source=source, contract=policy, mode="hybrid", budget=3, negative_control=True)
    for name, request in requests.items():
        report = pipeline(request)
        result["native"][name] = {**record(report), **{k:report[k] for k in (
            "contract", "semantic_provenance", "phase_seconds", "cost", "diagnostics")}}
        raw[name] = raw_record(report)
        save("comparison.json", result)
        save("raw_timings.json", raw)
        print(name, report.get("winner"), report["total_seconds"], flush=True)


def validate_restored():
    """Check generated code for the two generic lift changes, in a separate native batch."""
    matrix = next(case for case in cases() if case[2] == "matrix_multiplication")
    a_scan = next(case for case in cases() if case[2:] == ("prefix_sum", "s"))
    measurements = {}
    for name, (source, contract, _, _) in (("transpose", matrix), ("exclusive-prefix", a_scan)):
        report = pipeline(Request(source=source, contract=contract, mode="deterministic", budget=1,
                                  negative_control=True))
        measurements[name] = {"report": record(report), "hardware": report["hardware"], "raw": raw_record(report)}
        candidate = next(c for c in report["candidates"] if c["id"] == "alternative-1")
        assert candidate["validation"]["failed_cases"] == candidate["ubsan"]["failed_cases"] == 0
        print(name, candidate["status"], report["winner"], flush=True)
    save("restored_candidate_validation.json", measurements)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--semantic-only", action="store_true", help="Rescore semantic results without replacing native measurements.")
    parser.add_argument("--validate-restored", action="store_true", help="Separately compile and benchmark the restored layouts.")
    options = parser.parse_args()
    if options.validate_restored:
        validate_restored()
    else:
        main(options.semantic_only)
