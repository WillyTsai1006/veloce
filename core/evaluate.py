import math
import statistics
import struct

from runtime.toolchain import ExecutionError

HOLDOUT = [(n, 9109 + i * 31, form) for i, (n, form) in enumerate(
    [(0, 0), (1, 0), (2, 2), (3, 3), (7, 0), (8, 1), (15, 0), (16, 0),
     (17, 2), (31, 1), (33, 3), (63, 0), (97, 0)])]
SIZES = {"vector": [63, 1024, 16381], "matrix": [15, 48, 95]}

def compare(reference, candidate, contract):
    if len(reference) != len(candidate) or len(reference) % 4:
        raise ExecutionError("Unexpected validation output length.")
    failed = 0
    max_abs = max_rel = 0.0
    nonfinite_mismatches = 0
    for i in range(0, len(reference), 4):
        left_bits, right_bits = reference[i:i+4], candidate[i:i+4]
        x, y = struct.unpack("=f", left_bits)[0], struct.unpack("=f", right_bits)[0]
        finite = math.isfinite(x) and math.isfinite(y)
        if finite:
            absolute = abs(x - y)
            relative = absolute / max(abs(x), 1e-38)
            max_abs, max_rel = max(max_abs, absolute), max(max_rel, relative)
        else:
            absolute = math.inf
        if contract.mode == "strict":
            same = left_bits == right_bits
        elif finite:
            same = absolute <= contract.atol + contract.rtol * abs(x)
        else:
            same = x == y or (math.isnan(x) and math.isnan(y))
        if not same:
            failed += 1
            nonfinite_mismatches += int(not finite)
    return failed, max_abs, max_rel, nonfinite_mismatches

def holdout_cases(contract):
    extra = [n for n in SIZES[contract.layout] if n not in {case[0] for case in HOLDOUT}]
    extra.append(256 if contract.layout == "matrix" else 16384)
    extra_cases = [(n, 9109 + (len(HOLDOUT) + i) * 31, 0) for i, n in enumerate(extra)]
    adjacencies = [value for size in SIZES[contract.layout] for value in (size-1, size+1)]
    added = [(n, 17783 + i*53, 4 if i % 3 else 5) for i, n in enumerate([0, 1, 2, 4, 5, 9, *adjacencies])]
    return HOLDOUT + extra_cases + added

def validate(tool, executable, contract, references):
    cases, errors = [], []
    for (n, seed, form), expected in zip(holdout_cases(contract), references, strict=True):
        observed = tool.execute(executable, "check", n, int(contract.layout == "matrix"), seed, form)
        failed, absolute, relative, nonfinite = compare(expected, observed, contract)
        if failed:
            errors.append({"n": n, "seed": seed, "failed_elements": failed, "nonfinite_mismatches": nonfinite})
        cases.append((absolute, relative))
    return {"tested": len(cases), "failed_cases": len(errors), "failures": errors,
            "max_absolute_error": max(a for a, _ in cases), "max_relative_error": max(r for _, r in cases),
            "contract": contract.model_dump()}

def benchmark(tool, executable, contract):
    result = {}
    matrix = int(contract.layout == "matrix")
    for n in SIZES[contract.layout]:
        runs = [[float(x) for x in tool.execute(executable, "bench", n, matrix, 71357, 0).splitlines()]
                for _ in range(2)]
        if any(len(run) != 13 or not all(math.isfinite(x) and x > 0 for x in run) for run in runs):
            raise ExecutionError("Invalid timing output.")
        run_medians = [statistics.median(run) for run in runs]
        if max(run_medians) / min(run_medians) > 1.12:
            runs.append([float(x) for x in tool.execute(executable, "bench", n, matrix, 71357, 0).splitlines()])
        if any(len(run) != 13 or not all(math.isfinite(x) and x > 0 for x in run) for run in runs):
            raise ExecutionError("Invalid timing output.")
        samples = sorted(x for run in runs for x in run)
        median = statistics.median(samples)
        run_medians = [statistics.median(run) for run in runs]
        result[str(n)] = {"runs_ns": runs, "median_ns": median, "p95_ns": samples[math.ceil(.95 * len(samples)) - 1],
                          "variance_ns2": statistics.pvariance(samples), "run_medians_ns": run_medians,
                          "stable": max(run_medians) / min(run_medians) <= 1.12}
    return result

def rank(candidates, paired=False):
    baselines = [c for c in candidates if c["id"] in ("o3", "native") and c.get("benchmark")]
    if not baselines:
        original = next((c for c in candidates if c["id"] == "o0" and c.get("benchmark")), None)
        if original:
            original["status"] = "ACCEPTED"
            return original["id"], "Retained the validated unoptimized original because neither optimized baseline passed."
        return None, "No compiler baseline completed validation and benchmarking."
    sizes = list(baselines[0]["benchmark"])
    def score(c):
        return statistics.geometric_mean(c["benchmark"][n]["median_ns"] for n in sizes)
    baseline = min(baselines, key=score)
    fastest = {n: min(c["benchmark"][n]["median_ns"] for c in baselines) for n in sizes}
    eligible = []
    for c in candidates:
        if not c.get("benchmark"):
            continue
        times = c["benchmark"]
        c["speedup"] = {n: fastest[n] / times[n]["median_ns"] for n in sizes}
        c["status"] = c["benchmark_status"] = "BENCHMARK_COMPLETED"
        if c["generation"] == "conventional compiler":
            continue
        stable = all(c2["benchmark"][n]["stable"] for c2 in [c, *baselines] for n in sizes)
        # Demand a 7% margin even against the fastest independent baseline run.
        wins = all(max(times[n]["run_medians_ns"]) * 1.07 <=
                   min(min(b["benchmark"][n]["run_medians_ns"]) for b in baselines) for n in sizes)
        c["status"] = "REJECTED" if stable else "INCONCLUSIVE"
        eligible_sizes = c.get("paired", {})
        if paired:
            wins = all(eligible_sizes.get(n, {}).get("eligible", False) for n in sizes)
        if len(baselines) == 2 and stable and wins:
            eligible.append(c)
        elif not stable:
            c["reason"] = "At least one measured size exceeded the process-median variability gate."
        elif not wins:
            c["reason"] = "At least one measured size failed the 7% conservative improvement gate."
    winner = min(eligible, key=score) if eligible else baseline
    winner["status"] = "ACCEPTED"
    winner.pop("reason", None)
    note = ("Candidate cleared the independent-run margin at every measured size." if eligible else
            "Retained the fastest aggregate validated compiler baseline. No alternative cleared the margin at every size.")
    return winner["id"], note
