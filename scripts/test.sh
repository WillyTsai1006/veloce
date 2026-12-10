#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
runner=python3
if [[ -x .venv/bin/python ]]; then runner=.venv/bin/python; fi
exec "$runner" -m unittest discover -s tests -v
