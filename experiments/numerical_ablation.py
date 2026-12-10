"""Validate one identical release candidate against strict and relaxed policies."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.analyzer import analyze, language_flags
from core.evaluate import SIZES, holdout_cases, validate
from core.hardware import discover
from core.schema import Request
from core.search import generate
from core.semantics import recover
from experiments.holdout_v02 import cases
from runtime.toolchain import Toolchain

def main():
    results = {}
    root = Path(__file__).resolve().parents[1]
    for source, strict, operation, expression in cases():
        if expression not in {"s+a*a", "s+a*b"}:
            continue
        relaxed = strict.model_copy(update={"mode":"relaxed", "atol":.0001, "rtol":.0001})
        with TemporaryDirectory(prefix="veloce-numerical-") as work:
            tool = Toolchain(work)
            analysis = analyze(tool, source, strict)
            semantic, _ = recover(analysis, Request(source=source, contract=relaxed), None)
            candidate = next(p for p in generate(semantic, discover(), SIZES[strict.layout])
                             if p.parameters.get("family") == "multi-accumulator")
            (tool.work/"harness.cpp").write_bytes((root/"core/harness.cpp").read_bytes())
            tool.compile(["-std=c++20","-O2","-c","/work/harness.cpp","-o","/work/harness.o"])
            for name, implementation, flags in (
                ("reference",source,["-O0"]),
                ("candidate",candidate.source,["-O3","-march=native"]),
            ):
                (tool.work/"code.src").write_text(implementation)
                tool.compile([*language_flags(strict),*flags,"-ffp-contract=off","-fno-fast-math","-c","/work/code.src","-o","/work/kernel.o"])
                tool.compile(["/work/harness.o","/work/kernel.o","-o",f"/work/{name}.bin"])
            reference = [tool.execute("reference.bin","check",n,0,seed,form)
                         for n,seed,form in holdout_cases(strict)]
            results[operation] = {"expression":expression,"candidate_parameters":candidate.parameters,
                                  "strict":validate(tool,"candidate.bin",strict,reference),
                                  "relaxed":validate(tool,"candidate.bin",relaxed,reference)}
    Path("results/v0.2/numerical_ablation.json").write_text(json.dumps(results,indent=2,allow_nan=False)+"\n")
    for operation,data in results.items():
        print(operation, "strict failed", data["strict"]["failed_cases"], "relaxed failed", data["relaxed"]["failed_cases"])

if __name__ == "__main__":
    main()
