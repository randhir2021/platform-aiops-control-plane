#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python -m pip install -r requirements-dev.txt
python -m pip install --no-deps -e .
python scripts/bootstrap.py
python -m scripts.idp_prepare
# Make targets find .tools/bin automatically; no root permissions are needed.
