#!/bin/bash
# Native ORFS build at the pinned commit (E1 level L3, Linux server only).
# Thin wrapper around `uv run eda-repro build-native`; see src/eda_repro/native.py.
#
# Usage:
#   scripts/build_native.sh fetch                 # clone ORFS + submodules, verify the pins
#   sudo tools/src/orfs/<commit12>/setup.sh       # system dependencies (printed by fetch)
#   scripts/build_native.sh build [--threads N]   # build, write build-info.json
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec uv run eda-repro build-native "$@"
