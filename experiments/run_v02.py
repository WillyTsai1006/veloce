"""Reproducible v0.2 paired timing and deterministic holdout experiment."""
import argparse
import ast
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.hardware import discover
from core.lift import polynomial
from core.schema import Accumulator, Arithmetic, Constant, Load, Request, SemanticIRV2
from core.semantics import heuristic
from examples.dataset import dataset
from experiments.holdout_v02 import cases
from runtime.pipeline import pipeline
from runtime.toolchain import ExecutionError, Toolchain

ROOT = Path("results/v0.2")
OPS = {ast.Add: "add", ast.Sub: "subtract", ast.Mult: "multiply", ast.Div: "divide"}

def normalize(op, a, b):
    children = sorted((a,b), key=repr) if op in {"add","multiply"} else [a,b]
    return op, *children

def oracle(node):
    if isinstance(node, ast.Name):
        return "read", node.id
    if isinstance(node, ast.Constant):
        return "constant", float(node.value)
    if isinstance(node, ast.BinOp):
        return normalize(OPS[type(node.op)], oracle(node.left), oracle(node.right))
    raise ValueError("Unexpected ground-truth expression node")

def recovered(expr, operation):
    if isinstance(expr, Accumulator):
        return "read", "s"
    if isinstance(expr, Load):
        offset = polynomial(expr.index).get((), 0)
        name = ({-1:"l",0:"c",1:"r"}[offset] if operation == "stencil" and expr.buffer == "a"
                else expr.buffer if offset == 0 else f"{expr.buffer}{offset:+}")
        return "read", name
    if isinstance(expr, Constant):
        return "constant", float.fromhex(expr.hexadecimal_f32)
    if isinstance(expr, Arithmetic):
        return normalize(expr.kind, recovered(expr.lhs,operation), recovered(expr.rhs,operation))
    raise ValueError("Unexpected computed expression")

def record(report):
    chosen = next((c for c in report["candidates"] if c["id"] == report.get("winner")), {})
    highest = max(({"candidate": c["id"], "n": int(n), "median_speedup": p["median_speedup"],
                    "minimum_speedup": p["minimum_speedup"], "eligible": p["eligible"]}
                   for c in report["candidates"] if c["generation"] != "adaptive dispatch"
                   for n,p in c.get("paired", {}).items()), key=lambda x:x["median_speedup"], default=None)
    dispatch = report.get("dispatch", {})
    return {
        "operation": report["semantic_ir"]["operation"], "typed": bool(report["semantic_ir"]["computation"]),
        "mode": report["mode"], "selection_mode": report["selection_mode"], "winner": report.get("winner"),
        "selection_reason": report.get("selection_reason"), "selected_speedup": chosen.get("speedup", {}),
        "best_raw_paired_observation": highest, "optimized_candidates": [
            {k:c.get(k) for k in ("id","strategy","generation","parameters","status","reason","paired","speedup","validation","ubsan","compilation_seconds")}
            for c in report["candidates"] if c["id"] not in {"o0","o3","native"}],
        "dispatch": {k:v for k,v in dispatch.items() if k not in {"trials","trial_schedule"}},
        "seconds": report["total_seconds"], "benchmark_cpu": report["benchmark_affinity_cpu"],
    }

def raw_record(report):
    dispatch = report.get("dispatch", {})
    return {"sessions": report["benchmark_sessions"], "dispatcher_trials": dispatch.get("trials"),
            "dispatcher_schedule": dispatch.get("trial_schedule")}

def save(name, data):
    (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n")

def probe_asan():
    with TemporaryDirectory(prefix="veloce-asan-") as work:
        tool = Toolchain(work)
        (Path(work)/"check.cpp").write_text("int main(){return 0;}\n")
        try:
            tool.compile(["-fsanitize=address", "/work/check.cpp", "-o", "/work/check.bin"])
            tool.execute("check.bin")
        except ExecutionError as error:
            return {"status": "UNVERIFIED", "stage": error.status, "diagnostics": str(error)}
    return {"status": "VERIFIED", "scope": "Trivial ASan executable only. Not enabled for kernel validation."}

def main(environment):
    ROOT.mkdir(exist_ok=True, parents=True)
    hardware = discover()
    save("environment.json", hardware)
    comparison = {"environment": environment, "started_utc": datetime.now(timezone.utc).isoformat(),
                  "compiler": hardware["compiler"], "cpu_model": hardware["cpu"]["model"],
                  "protocol": {"rounds": 5, "margin_ratio": 1.07, "max_process_run_ratio": 1.12,
                              "input_seed": 71357, "paired_order_seed": 21851,
                              "independence_caveat": "Minimum observed paired ratio is a conservative order statistic. Shared host noise can correlate rounds."},
                  "live": {"status": "BLOCKED", "reason": "No configured authorized provider used."},
                  "asan_probe": probe_asan(), "original_suite": {}, "matrix_focus": {}, "holdout": {}, "relaxed": {}}
    raw, packets, truth = {}, {}, {}
    originals = dataset()

    def execution(key, request):
        report = pipeline(request)
        raw[key] = raw_record(report)
        print(key, report["semantic_ir"]["operation"], report["winner"], report["total_seconds"], flush=True)
        return report

    def checkpoint():
        save("comparison.json", comparison)
        save("raw_timings.json", raw)
        save("holdout_ground_truth.json", truth)
        # Hash-sorting keeps the packet order independent of the oracle definition and label.
        save("holdout_anonymized_ir.json", {k:packets[k] for k in sorted(packets)})

    for name in ("matrix_multiplication-1", "matrix_multiplication-3"):
        example = originals[name]
        for mode, selection in (("recorded","adaptive"),("deterministic","global")):
            key = f"{name}/{mode}/{selection}"
            report = execution(key, Request(source=example["source"], contract=example["contract"],
                                            mode=mode, selection=selection, negative_control=True))
            comparison["matrix_focus"][key] = record(report)
        checkpoint()

    for name, example in originals.items():
        key = f"original/{name}"
        report = execution(key, Request(source=example["source"], contract=example["contract"], mode="recorded",
                                        negative_control=True))
        comparison["original_suite"][name] = record(report)
        checkpoint()

    for source, contract, operation, expression in cases():
        report = pipeline(Request(source=source, contract=contract, budget=3, negative_control=True))
        analysis = report["analysis"]
        digest = sha256(analysis["structural_ir"].encode()).hexdigest()
        packets[digest] = {"optimized_ir": analysis["anonymized_ir"], "scalar_ir": analysis["structural_ir"],
                           "contract": contract.model_dump()}
        truth[digest] = {"operation": operation, "expected_expression": expression}
        semantic = SemanticIRV2.model_validate(report["semantic_ir"])
        matching_expression = (recovered(semantic.computation.expression, semantic.operation) ==
                               oracle(ast.parse(expression, mode="eval").body)
                               if semantic.computation and expression is not None and operation == semantic.operation else False)
        raw[f"holdout/{digest}"] = raw_record(report)
        legacy = heuristic(analysis, contract).operation
        comparison["holdout"][digest] = {**record(report), "expected_operation": operation,
                                         "legacy_operation": legacy, "legacy_class_correct": legacy == operation,
                                         "class_correct": semantic.operation == operation,
                                         "expression_correct": matching_expression if expression is not None else None}
        print("holdout", digest[:10], operation, semantic.operation, report["winner"], flush=True)
        checkpoint()
        if expression in {"s+a*a", "s+a*b"}:
            relaxed = contract.model_copy(update={"mode":"relaxed","atol":.0001,"rtol":.0001})
            label = f"relaxed/{digest}"
            comparison["relaxed"][digest] = record(execution(label, Request(source=source, contract=relaxed, budget=3,
                                                                             negative_control=True)))
            checkpoint()

    obs = list(comparison["holdout"].values())
    typed = [c for c in obs if c["expected_operation"] != "unknown"]
    expressions = [c for c in obs if c["expression_correct"] is not None]
    comparison["holdout_summary"] = {
        "total": len(obs), "classification_correct": sum(x["class_correct"] for x in obs),
        "legacy_classification_correct": sum(x["legacy_class_correct"] for x in obs),
        "legacy_unknown_false_positives": sum(x["expected_operation"]=="unknown" and x["legacy_operation"]!="unknown" for x in obs),
        "typed_count": sum(x["typed"] for x in obs), "known_abstentions": sum(x["operation"]=="unknown" for x in typed),
        "unknown_false_positives": sum(x["expected_operation"]=="unknown" and x["operation"]!="unknown" for x in obs),
        "out_of_scope_count": len(obs)-len(typed),
        "expression_correct": sum(x["expression_correct"] for x in expressions), "expression_cases": len(expressions),
        "independent_review": "NOT IMPLEMENTED. Packet and outcome manifest saved separately for future adjudication.",
    }
    checkpoint()

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--output", type=Path, default=ROOT)
    cli.add_argument("--environment", default="selected Linux runtime")
    options = cli.parse_args()
    ROOT = options.output
    main(options.environment)
