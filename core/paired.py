"""Matched independent-process trials. The paired minimum is an order-statistic bound."""
import math
import random
import statistics

from core.evaluate import SIZES
from runtime.toolchain import ExecutionError

ROUND_COUNT = 5
ORDER_SEED = 21851
INPUT_SEED = 71357
MARGIN = 1.07
MAX_RUN_RATIO = 1.12

def summarize(runs):
    samples = sorted(value for run in runs for value in run)
    medians = [statistics.median(run) for run in runs]
    return {"runs_ns": runs, "median_ns": statistics.median(samples),
            "p95_ns": samples[math.ceil(.95*len(samples))-1], "variance_ns2": statistics.pvariance(samples),
            "run_medians_ns": medians, "stable": max(medians)/min(medians) <= MAX_RUN_RATIO}

def paired_summary(row, baselines):
    ratios = [min(times) / value for value, times in zip(
        row["run_medians_ns"], zip(*(b["run_medians_ns"] for b in baselines), strict=True), strict=True)]
    stable = row["stable"] and all(b["stable"] for b in baselines)
    low = min(ratios)
    median_ratio = statistics.median(ratios)
    cross_round_clear = max(row["run_medians_ns"])*MARGIN <= min(min(b["run_medians_ns"]) for b in baselines)
    return {"round_speedups": ratios, "median_speedup": median_ratio, "minimum_speedup": low,
            "median_absolute_deviation": statistics.median(abs(x-median_ratio) for x in ratios),
            "maximum_speedup": max(ratios), "stable": stable,
            "eligible": len(baselines) == 2 and stable and low >= MARGIN and cross_round_clear,
            "cross_round_clear": cross_round_clear}

def interleave(tool, contract, rows, sizes=None, order_seed=ORDER_SEED):
    sizes = sizes or SIZES[contract.layout]
    rng = random.Random(order_seed)
    order = {}
    failures = {}
    samples = {r["id"]: {} for r in rows}
    matrix = int(contract.layout == "matrix")
    for size in sizes:
        key = str(size)
        order[key] = []
        for _ in range(ROUND_COUNT):
            ids = [r["id"] for r in rows if r["id"] not in failures]
            rng.shuffle(ids)
            order[key].append(ids)
            for name in ids:
                try:
                    output = tool.execute(name + ".bin", "bench", size, matrix, INPUT_SEED, 0)
                    values = [float(x) for x in output.splitlines()]
                    if len(values) != 13 or not all(math.isfinite(x) and x > 0 for x in values):
                        raise ValueError("Timing process returned invalid samples.")
                    samples[name].setdefault(key, []).append(values)
                except (ExecutionError, ValueError) as error:
                    failures[name] = (getattr(error, "status", "EXECUTION_FAILED"), str(error))
    complete = {}
    for name, by_size in samples.items():
        if name not in failures and by_size:
            complete[name] = {size: summarize(runs) for size, runs in by_size.items()}
    return complete, failures, {"order_seed": order_seed, "input_seed": INPUT_SEED, "process_rounds": ROUND_COUNT,
                                "execution_order": order,
                                "partial_samples": {name: samples[name] for name in failures}}
