#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_NAME="eda-reproducibility-liberlane"
VOLUME_NAME="eda_reproducibility_liberlane_data"

command -v docker >/dev/null 2>&1 || {
  echo "Error: Docker is not installed or not in PATH."
  exit 1
}

if ! docker image inspect "${IMAGE_NAME}" >/dev/null 2>&1; then
  echo "Error: Docker image '${IMAGE_NAME}' not found."
  echo "Build it first with: scripts/docker_build_librelane.sh"
  exit 1
fi

if ! docker volume inspect "${VOLUME_NAME}" >/dev/null 2>&1; then
  echo "Error: Docker volume '${VOLUME_NAME}' not found."
  echo "Create it first with: scripts/docker_build_librelane.sh"
  exit 1
fi

COMMAND=("/bin/bash")
if [ "$#" -gt 0 ]; then
  COMMAND=("$@")
fi

echo "Starting LibreLane Docker container..."

docker run --rm -it \
  -v "${ROOT_DIR}:/workspace:cached" \
  -v "${VOLUME_NAME}:/data" \
  -w /workspace \
  -e DATA_DIR=/data \
  -e WORKSPACE=/workspace \
  "${IMAGE_NAME}" "${COMMAND[@]}"
