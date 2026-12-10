import csv
import hashlib
import io
import json
from zipfile import ZipFile, ZIP_DEFLATED

from core.evaluate import holdout_cases
from core.schema import Contract

def timing_rows(report):
    for candidate in report["candidates"]:
        for n, timing in candidate.get("benchmark", {}).items():
            yield {
                "candidate": candidate["id"], "generation": candidate["generation"], "status": candidate["status"],
                "n": n, "median_ns": timing["median_ns"], "p95_ns": timing["p95_ns"],
                "variance_ns2": timing["variance_ns2"], "stable": timing["stable"],
                "speedup_vs_fastest_o3": candidate.get("speedup", {}).get(n, ""),
                "compile_seconds": candidate["compilation_seconds"], "flags": " ".join(candidate["flags"]),
            }

def csv_text(rows):
    out = io.StringIO()
    fields = ["candidate", "generation", "status", "n", "median_ns", "p95_ns", "variance_ns2", "stable",
              "speedup_vs_fastest_o3", "compile_seconds", "flags"]
    writer = csv.DictWriter(out, fields)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()

def as_json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"

def bundle(report):
    output = io.BytesIO()
    contract = report["contract"]
    extension = "c" if contract["language"] == "c" else "cpp"
    selected = next((c for c in report["candidates"] if c["id"] == report.get("winner")), None)
    manifest = {
        "abi": report["abi"], "contract": contract, "mode": report["mode"],
        "ir_sha256": report["analysis"]["ir_sha256"], "selection": report.get("winner"),
        "original_sha256": hashlib.sha256(report["original_source"].encode()).hexdigest(),
        "compiler": report["hardware"]["compiler"], "compiler_flags": selected["flags"] if selected else [],
        "required_isa": selected["isa"] if selected else [], "execution": report["execution"],
        "validation_cases": holdout_cases(Contract.model_validate(contract)), "benchmark_seed": 71357,
        "total_seconds": report["total_seconds"], "provider_requests": report["inference"],
        "semantic_provenance": report.get("semantic_provenance"),
        "phase_seconds": report.get("phase_seconds"), "cost": report.get("cost"),
        "diagnostics": report.get("diagnostics"),
        "selection_reason": report.get("selection_reason"),
        "selection_mode": report.get("selection_mode", "global"),
        "dispatch": {k: info for k, info in report.get("dispatch", {}).items() if k in {"routes", "fallback", "reason"}},
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("original." + extension, report["original_source"])
        if selected:
            archive.writestr("accepted." + extension, selected["source"])
            compile_command = f"clang{'++' if extension == 'cpp' else ''} -std={'c++20' if extension == 'cpp' else 'c17'} "
            manifest["compile_command"] = compile_command + " ".join(selected["flags"]) + f" -c accepted.{extension}"
        for candidate in report["candidates"]:
            archive.writestr(f"candidates/{candidate['id']}.{extension}", candidate["source"])
        archive.writestr("original.ll", report["analysis"]["llvm_ir"])
        archive.writestr("original.s", report["analysis"]["assembly"])
        archive.writestr("semantic_ir.json", as_json(report["semantic_ir"]))
        archive.writestr("hardware.json", as_json(report["hardware"]))
        archive.writestr("evidence.json", as_json(report))
        archive.writestr("reproducibility.json", as_json(manifest))
        archive.writestr("benchmark.csv", csv_text(timing_rows(report)))
        archive.writestr("report.md", "\n".join([
            "# Veloce evidence report", "", f"Inference provenance: {report['mode']}",
            f"Selection: {report.get('winner') or 'none'}", report.get("selection_reason", "Analysis only."), "",
            "Finite holdout differential tests and per-size native timings are in evidence.json.",
            "Timing samples are nanoseconds per call, including harness call overhead."
        ]))
    return output.getvalue()
