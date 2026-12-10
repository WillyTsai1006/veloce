from contextlib import nullcontext
import statistics

from core.evaluate import SIZES
from core.paired import interleave, paired_summary
from core.schema import Proposal
from examples.dataset import source_code

COMPILERS = {"o0", "o3", "native"}

def dispatch_source(baseline, routes, language):
    parts = [f"#define kernel veloce_fallback\n{baseline}\n#undef kernel"]
    branches = []
    names = {}
    for n, candidate in sorted(routes.items()):
        name = names.get(candidate["id"])
        if name is None:
            name = f"veloce_specialization_{len(names)}"
            names[candidate["id"]] = name
            parts.append(f"#define kernel {name}\n{candidate['source']}\n#undef kernel")
        branches.append(f"case {int(n)}: {name}(a,b,out,n); return;")
    body = "switch(n) {\n" + "\n".join(branches) + "\ndefault: veloce_fallback(a,b,out,n); return;\n}"
    parts.append(source_code(body, language))
    return "\n\n".join(parts)

def choose_dispatch(tool, request, candidates, report, run, time_benchmark=nullcontext):
    sizes = SIZES[request.contract.layout]
    baselines = [c for c in candidates if c["id"] in {"o3", "native"} and c.get("benchmark")]
    prior = report.get("winner")
    if not baselines:
        report["dispatch"] = {"routes": {}, "reason": "No validated optimized baseline."}
        return
    fallback = min(baselines, key=lambda c: statistics.geometric_mean(c["benchmark"][str(n)]["median_ns"] for n in sizes))
    report["winner"] = fallback["id"]
    if prior and prior not in COMPILERS:
        next(c for c in candidates if c["id"] == prior)["status"] = "GLOBAL_ELIGIBLE"
    fallback["status"] = "ACCEPTED"
    routes = {}
    for n in sizes:
        eligible = [c for c in candidates if c["id"] not in COMPILERS
                    and (not c.get("isa") or "-march=native" in fallback["flags"])
                    and c.get("paired", {}).get(str(n), {}).get("eligible")]
        if eligible:
            routes[n] = max(eligible, key=lambda c: c["paired"][str(n)]["minimum_speedup"])
    policy = {"routes": {}, "proposed_routes": {str(n): c["id"] for n,c in routes.items()},
              "fallback": fallback["id"], "holdout_sizes": [n+1 for n in sizes]}
    report["dispatch"] = policy
    if not routes:
        policy["reason"] = "No exact measured size cleared both optimized compiler baselines with compatible target flags."
        report["selection_reason"] = policy["reason"] + " Using the verified compiler fallback for all sizes."
        return
    required = sorted({isa for c in routes.values() for isa in c["isa"]})
    source = dispatch_source(fallback["source"], routes, request.contract.language)
    if len(source) > 48000:
        policy["reason"] = "Combined source exceeds dispatch source limit."
        report["selection_reason"] = policy["reason"]
        return
    proposal = Proposal(source=source, strategy="Exact-size adaptive dispatcher", isa=required,
                        parameters={"exact_sizes": ",".join(map(str, routes)), "fallback": fallback["id"]},
                        assumptions=["Only listed sizes are routed", "Baseline for all other sizes"])
    run("dispatch", proposal, fallback["flags"].copy(), "adaptive dispatch", 0)
    dispatched = candidates[-1]
    if dispatched["status"] != "VALIDATION_PASSED":
        policy["reason"] = "Combined dispatcher failed compile, differential, or UBSan validation."
        report["selection_reason"] = policy["reason"]
        return
    trial_rows = {c["id"]: c for c in [*baselines, *routes.values(), dispatched]}
    paired_sizes = sorted({*sizes, *policy["holdout_sizes"]})
    with time_benchmark():
        trials, failures, schedule = interleave(tool, request.contract, list(trial_rows.values()), paired_sizes, order_seed=76111)
    policy.update(trial_schedule=schedule, trials=trials, trial_failures=failures)
    if failures:
        dispatched.update(status="INCONCLUSIVE", reason="Dispatcher trial process failed.")
    else:
        fit = trials["dispatch"]
        measures = {}
        for size in paired_sizes:
            key = str(size)
            comparator = routes.get(size, fallback)
            comparison = paired_summary(fit[key], [trials[b["id"]][key] for b in baselines])
            control = trials[comparator["id"]][key]["run_medians_ns"]
            observed = fit[key]["run_medians_ns"]
            measures[key] = {**comparison, "overhead_vs": comparator["id"],
                             "paired_delta_ns": statistics.median(x-y for x,y in zip(observed,control,strict=True)),
                             "fallback_max_ratio": max(x/y for x,y in zip(observed,control,strict=True))}
        policy["measurements"] = measures
        dispatched["benchmark"] = {str(size): fit[str(size)] for size in sizes}
        dispatched["speedup"] = {str(n): measures[str(n)]["median_speedup"] for n in sizes}
        dispatched["paired"] = {str(n): measures[str(n)] for n in sizes}
        if (all(measures[str(n)]["eligible"] for n in routes) and
                all(measures[str(n)]["fallback_max_ratio"] <= 1.12 and trials["dispatch"][str(n)]["stable"]
                    and trials[fallback["id"]][str(n)]["stable"]
                    for n in paired_sizes if n not in routes)):
            dispatched["status"] = "ACCEPTED"
            report["winner"] = "dispatch"
            fallback["status"] = "FALLBACK"
            policy["routes"] = policy["proposed_routes"]
            policy["reason"] = "Independent full-dispatch retest passed routed sizes and fallback overhead gates."
            report["selection_reason"] = policy["reason"]
            return
        dispatched.update(status="INCONCLUSIVE", reason="Full dispatcher failed a routed speedup or fallback overhead gate.")
    policy["reason"] = dispatched["reason"] + " Retained the verified compiler fallback."
    report["selection_reason"] = policy["reason"]
