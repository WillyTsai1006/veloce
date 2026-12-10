#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
runner=python3
if [[ -x .venv/bin/python ]]; then runner=.venv/bin/python; fi
exec "$runner" -m uvicorn api.app:app --no-proxy-headers --host "${VELOCE_HOST:-127.0.0.1}" --port "${VELOCE_PORT:-3000}"
