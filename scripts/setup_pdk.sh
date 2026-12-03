#!/bin/bash
# Fetch the ORFS platforms (PDKs) pinned in configs/versions.yaml into pdk/.
# Used for native runs (E1); container runs take PDKs from the pinned images.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
exec uv run eda-repro setup-pdk "$@"
