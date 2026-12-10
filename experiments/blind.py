"""Prepare unlabeled lowered inputs. The experiment runner joins labels separately."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.analyzer import analyze
from core.schema import Contract
from examples.dataset import dataset
from runtime.toolchain import Toolchain

def main(destination):
    packet = {}
    with TemporaryDirectory(prefix="veloce-blind-") as directory:
        tool = Toolchain(directory)
        for case in dataset().values():
            contract = Contract.model_validate(case["contract"])
            result = analyze(tool, case["source"], contract)
            packet[result["ir_sha256"]] = {"ir": result["anonymized_ir"], "features": result["features"],
                                           "contract": contract.model_dump()}
    Path(destination).write_text(json.dumps(dict(sorted(packet.items())), indent=2) + "\n")

if __name__ == "__main__":
    import sys
    main(sys.argv[1])
