import argparse
from collections import Counter, defaultdict
from pathlib import Path
import statistics

from core.schema import Request, Contract
from core.semantics import heuristic
from examples.dataset import dataset
from experiments.environment import capture
from runtime.export import as_json, csv_text, timing_rows, bundle
from runtime.pipeline import pipeline

def run(destination, mode, case_filter=None):
    capture(destination)
    validation, recovery, raw, rows = [], [], {}, []
    failures = {}
    for case_id, case in dataset().items():
        if case_filter and case_filter not in case_id:
            continue
        request = Request(source=case["source"], contract=case["contract"], mode=mode, negative_control=True)
        try:
            report = pipeline(request)
        except (RuntimeError, ValueError) as error:
            failures[case_id] = str(error)
            print(f"{case_id}: {error}", flush=True)
            continue
        baseline = heuristic(report["analysis"], Contract.model_validate(case["contract"]))
        ground_truth = case["label"]
        recovery.append({"case": case_id, "ground_truth": ground_truth, "mode": mode,
                         "recovered": report["semantic_ir"]["operation"], "deterministic": baseline.operation,
                         "ir_sha256": report["analysis"]["ir_sha256"], "semantic_ir": report["semantic_ir"],
                         "provenance": report["recorded_provenance"], "inference": report["inference"]})
        candidate_results = {c["id"]: {k: v for k, v in c.items() if k != "benchmark"} for c in report["candidates"]}
        validation.append({"case": case_id, "winner": report["winner"], "decision": report["selection_reason"],
                           "total_seconds": report["total_seconds"], "candidates": candidate_results,
                           "refinement": report["refinement"]})
        raw[case_id] = {c["id"]: c["benchmark"] for c in report["candidates"] if c.get("benchmark")}
        rows.extend((case_id, row) for row in timing_rows(report))
        if case_id == "matrix_multiplication-1":
            (destination / "matrix_demo_evidence.zip").write_bytes(bundle(report))
        print(f"{case_id:26} => {report['semantic_ir']['operation']:24} winner {report['winner']}", flush=True)
    summaries = defaultdict(lambda: {"total": 0, "recovered_correct": 0, "deterministic_correct": 0})
    for entry in recovery:
        counts = summaries[entry["ground_truth"]]
        counts["total"] += 1
        counts["recovered_correct"] += entry["recovered"] == entry["ground_truth"]
        counts["deterministic_correct"] += entry["deterministic"] == entry["ground_truth"]
    all_candidates = [c for v in validation for c in v["candidates"].values()]
    generated = [c for c in all_candidates if c["generation"] in {"agent-assisted offline synthesis", "live inference"}]
    negative = [c for c in all_candidates if c["generation"] == "negative control"]
    status = Counter(c["status"] for c in all_candidates)
    accepted_points, observed_points, per_baseline = [], [], []
    for v in validation:
        speeds = raw[v["case"]]
        for candidate_id, candidate in v["candidates"].items():
            if candidate.get("generation") == "conventional compiler" or candidate_id not in speeds:
                continue
            for n, speedup in candidate.get("speedup", {}).items():
                point = {"case": v["case"], "candidate": candidate_id, "n": int(n), "speedup": speedup}
                for base in ("o3", "native"):
                    if base in speeds:
                        point["vs_" + base] = speeds[base][n]["median_ns"] / speeds[candidate_id][n]["median_ns"]
                observed_points.append(point)
                if candidate["status"] == "ACCEPTED":
                    accepted_points.append(point)
            comparisons = [point for point in observed_points if point["case"] == v["case"] and point["candidate"] == candidate_id]
            if comparisons:
                per_baseline.append({"case": v["case"], "candidate": candidate_id, "status": candidate["status"],
                                     "slower_at_some_size": any(point["speedup"] < 1 for point in comparisons),
                                     "points": comparisons})
    summary = {"mode": mode, "kernels": len(recovery), "failures": failures, "by_operation": dict(summaries),
               "recovered_correct": sum(x["recovered_correct"] for x in summaries.values()),
               "deterministic_correct": sum(x["deterministic_correct"] for x in summaries.values()),
               "candidate_states": dict(status), "ai_candidates": len(generated),
               "ai_compiled": sum(bool(c.get("compiled")) for c in generated),
               "ai_executed": sum(bool(c.get("validation")) for c in generated),
               "ai_validated": sum("validation" in c and not c["validation"]["failed_cases"] for c in generated),
               "ai_status": dict(Counter(c["status"] for c in generated)),
               "ai_max_absolute_error": max((c["validation"]["max_absolute_error"] for c in generated if "validation" in c), default=None),
               "ai_max_relative_error": max((c["validation"]["max_relative_error"] for c in generated if "validation" in c), default=None),
               "negative_controls": len(negative), "negative_controls_rejected": sum(c["status"] == "CORRECTNESS_FAILED" for c in negative),
               "alternative_kernels_selected": sum(bool(v["winner"] and v["winner"] not in {"o3", "native"}) for v in validation),
               "baseline_retained": sum(v["winner"] in {"o3", "native"} for v in validation),
               "slower_kernels": len({row["case"] for row in per_baseline if row["slower_at_some_size"]}),
               "largest_observed_point": max(observed_points, key=lambda x: x["speedup"], default=None),
               "largest_accepted_point": max(accepted_points, key=lambda x: x["speedup"], default=None),
               "median_pipeline_seconds": statistics.median(v["total_seconds"] for v in validation) if validation else None}
    for name, value in (("semantic_recovery", recovery), ("candidate_validation", validation), ("raw_timings", raw),
                        ("experiment_summary", summary), ("baseline_comparisons", per_baseline)):
        (destination / (name + ".json")).write_text(as_json(value))
    csv_rows = csv_text([row for _, row in rows]).splitlines()
    (destination / "benchmark_results.csv").write_text("case," + csv_rows[0] + "\n" +
            "".join(f"{case},{line}\n" for (case, _), line in zip(rows, csv_rows[1:], strict=True)))
    print(as_json(summary))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("results/v0.2/legacy_runner"))
    parser.add_argument("--mode", choices=("recorded", "deterministic", "live"), default="recorded")
    parser.add_argument("--case")
    options = parser.parse_args()
    run(options.output, options.mode, options.case)
