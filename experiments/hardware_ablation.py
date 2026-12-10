"""Matched microtile-width ablation. ISA visibility affects only synthesis."""
from copy import deepcopy
from pathlib import Path
import statistics
from unittest.mock import patch

from core.schema import Request
from core.search import generate
from examples.dataset import dataset
from runtime.export import as_json
from runtime.pipeline import pipeline

def variants(semantic, hardware, sizes):
    masked = deepcopy(hardware)
    masked["cpu"]["isa"] = []
    aware = next(generate(semantic, hardware, sizes), None)
    control = next(generate(semantic, masked, sizes), None)
    if aware and control and aware.source != control.source:
        for name, candidate in (("observed_isa", aware), ("masked_isa", control)):
            yield candidate.model_copy(update={"parameters": {**candidate.parameters, "profile": name}})

def run():
    originals = dataset()
    evidence = []
    for number in (1,2):
        case_id = f"matrix_multiplication-{number}"
        sample = originals[case_id]
        req = Request(source=sample["source"], contract=sample["contract"], budget=2)
        with patch("runtime.pipeline.generate", variants):
            report = pipeline(req)
        pair = {c["parameters"]["profile"]: c for c in report["candidates"] if "profile" in c["parameters"]}
        summaries = {}
        if all(c.get("benchmark") for c in pair.values()) and len(pair) == 2:
            observed, masked = (pair[k]["benchmark"] for k in ("observed_isa","masked_isa"))
            for n in observed:
                ratios = [b/a for a,b in zip(observed[n]["run_medians_ns"],masked[n]["run_medians_ns"],strict=True)]
                summaries[n] = {"median": statistics.median(ratios), "minimum": min(ratios), "maximum": max(ratios),
                                "stable": observed[n]["stable"] and masked[n]["stable"]}
        evidence.append({"case": case_id, "candidates": {name:{
            "parameters": c["parameters"], "flags": c["flags"], "status": c["status"], "validation": c.get("validation")}
            for name,c in pair.items()}, "masked_over_observed": summaries,
                         "benchmark_sessions": report["benchmark_sessions"]})
        print(case_id, summaries, flush=True)
    destination = Path("results/v0.2/hardware_ablation.json")
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(as_json({
        "study": "Mask ISA only for typed matrix synthesis. Compare width in the same interleaved session; source, ABI, compiler flags, validation and affinity held constant.",
        "cases": evidence,
    }))

if __name__ == "__main__":
    run()
