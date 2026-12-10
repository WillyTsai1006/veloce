"""Traceable decision explanations and workload-specific online cost estimates."""
import math
import statistics

BASELINES = ("o3", "native")


def optimization_diagnostics(report):
    entries = []
    def add(code, level, detail, evidence):
        entries.append(dict(code=code, level=level, detail=detail, evidence=evidence))
    recovery = report["semantic_provenance"]
    if report["semantic_ir"]["computation"] is None:
        add("SEMANTIC_INFORMATION_INSUFFICIENT", "CONFIRMED",
            recovery.get("lift_abstention") or "No typed computation available.", "Scalar LLVM trace and recovery status")
    if recovery.get("lift_abstention"):
        add("UNSUPPORTED_LIFT_PATTERN", "CONFIRMED", recovery["lift_abstention"], "Scalar LLVM lift abstention")
    remarks = report["analysis"]["remarks"]
    if "remark: vectorized loop" in remarks:
        add("ORIGINAL_VECTOR_VECTORIZATION", "CONFIRMED", "Clang reported a vectorized original loop.", "Compiler optimization remarks")
        add("LIMITED_VECTORIZATION_HEADROOM", "SUPPORTED_HYPOTHESIS",
            "Existing vectorization may leave less room for another vector transform.", "Compiler remark and current candidate timings")
    computation = report["semantic_ir"]["computation"]
    if report["contract"]["mode"] == "strict" and computation and computation["reduction_axes"]:
        add("FLOATING_ORDER_RESTRICTION", "CONFIRMED", "The strict contract keeps the evidenced accumulation order.",
            "Strict contract, reduction axes and ordered lowering")
    statuses = {"CORRECTNESS_FAILED": "DIFFERENTIAL_FAILURE", "INCONCLUSIVE": "INCONCLUSIVE",
                "REJECTED": "REJECTED", "EXECUTION_BLOCKED": "EXECUTION_BLOCKED",
                "COMPILE_FAILED": "COMPILE_FAILED", "TIMEOUT": "TIMEOUT"}
    for row in report["candidates"]:
        if row["status"] in statuses:
            code = statuses[row["status"]]
            if row["status"] == "INCONCLUSIVE" and any(not p["stable"] for p in row.get("paired", {}).values()):
                code = "MEASUREMENT_INSTABILITY"
            if row["status"] == "REJECTED" and row.get("paired"):
                code = "INSUFFICIENT_RELIABLE_IMPROVEMENT"
            if row.get("reason") == "Required ISA unavailable on visible CPUs.":
                code = "ISA_MISMATCH"
            add(code, "CONFIRMED", f"{row['id']}: {row.get('reason') or row['status']}.",
                "Native candidate decision and recorded validation or timing")
    for row in report.get("search", {}).get("decisions", []):
        add("SEARCH_DECISION", "CONFIRMED", row["reason"], "Bounded search trace")
    if report.get("dispatch"):
        add("WORKLOAD_SIZE_LIMIT", "CONFIRMED",
            report["dispatch"].get("reason", "Dispatch is restricted to retested sizes."), "Adaptive retest and route table")
    if report.get("winner") in ("o0", *BASELINES):
        add("COMPILER_FALLBACK", "CONFIRMED", report["selection_reason"], "Final validated selection")
    add("MICROARCHITECTURAL_CAUSE", "UNKNOWN", "Cache, bandwidth and register pressure were not isolated by hardware counters.",
        "Performance counters not collected")
    return entries


def break_even(report):
    winner = next((c for c in report["candidates"] if c["id"] == report.get("winner")), None)
    if not winner or winner["id"] in ("o0", *BASELINES) or winner["status"] != "ACCEPTED":
        return {"sizes": {}, "reason": "No accepted and reliably faster deployment path."}
    if winner["id"] == "dispatch":
        dispatch = report.get("dispatch", {})
        sizes = dispatch.get("routes", {})
        trials = dispatch.get("trials", {})
    else:
        sizes = winner.get("paired", {})
        trials = report["benchmark_sessions"][-1]["timings"] if report["benchmark_sessions"] else {}
    approved = {}
    for size in sizes:
        if not winner.get("paired", {}).get(size, {}).get("eligible"):
            continue
        if any(size not in trials.get(key, {}) for key in (*BASELINES, winner["id"])):
            continue
        rounds = [trials[key][size]["run_medians_ns"] for key in (*BASELINES, winner["id"])]
        savings = [min(o3, native) - selected for o3,native,selected in zip(*rounds, strict=True)]
        conservative = min(savings)
        if conservative > 0:
            approved[size] = {"median_saved_ns_per_call": statistics.median(savings),
                              "minimum_observed_saved_ns_per_call": conservative,
                              "estimated_calls": math.ceil(report["total_seconds"] * 1e9 / statistics.median(savings)),
                              "calls_at_minimum_observed_savings": math.ceil(report["total_seconds"] * 1e9 / conservative)}
    return {"sizes": approved, "reason": "Per measured deployment size; online wall time only." if approved else
            "No deployed measurement cleared the break-even gates.",
            "excluded": ["Offline artifact authoring (unknown)", "Setup and deployment costs (unknown)"]}
