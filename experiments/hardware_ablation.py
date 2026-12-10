"""Controlled deterministic matrix-template comparison with/without synthesis features."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from core.schema import Request
from core.search import generate
from examples.dataset import dataset
from runtime.export import as_json
from runtime.pipeline import pipeline

def without_synthesis_features(semantic, hardware, sizes):
    masked = deepcopy(hardware)
    masked["cpu"]["cache"] = []
    masked["cpu"]["isa"] = []
    return generate(semantic, masked, sizes)

def run():
    cases = dataset()
    experiments = []
    for number in (1, 2):
        case_id = f"matrix_multiplication-{number}"
        case = cases[case_id]
        req = Request(source=case["source"], contract=case["contract"], budget=1)
        order = ("aware", "masked") if number % 2 else ("masked", "aware")
        results = {}
        for mode in order:
            generator = generate if mode == "aware" else without_synthesis_features
            with patch("runtime.pipeline.generate", generator):
                report = pipeline(req)
            candidate = next(c for c in report["candidates"] if c["id"] == "alternative-1")
            results[mode] = {
                "strategy": candidate["strategy"], "status": candidate["status"],
                "source": candidate["source"], "flags": candidate["flags"],
                "validation": candidate.get("validation"), "benchmark": candidate.get("benchmark", {}),
            }
        both = results["aware"]["benchmark"], results["masked"]["benchmark"]
        ratios = {n: both[1][n]["median_ns"] / both[0][n]["median_ns"] for n in both[0] if n in both[1]}
        experiments.append({"case": case_id, "order": order, "results": results,
                            "masked_over_aware_median": ratios})
        print(case_id, ratios, flush=True)
    destination = Path("results/v0.2/hardware_ablation.json")
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(as_json({
        "study": "Hide cache and ISA only from deterministic matrix-template synthesis. Native flags, source, ABI, runner and validation held constant.",
        "selection": "Per-case sequential pair with alternating order. Cloud timing noise remains.",
        "cases": experiments,
    }))

if __name__ == "__main__":
    run()
