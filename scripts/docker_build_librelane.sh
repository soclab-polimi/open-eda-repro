#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_NAME="eda-reproducibility-liberlane"
VOLUME_NAME="eda_reproducibility_liberlane_data"
DOCKERFILE="${ROOT_DIR}/docker/Dockerfile.librelane"

command -v docker >/dev/null 2>&1 || {
  echo "Error: Docker is not installed or not in PATH."
  exit 1
}

if [ ! -f "${DOCKERFILE}" ]; then
  echo "Error: Dockerfile not found at ${DOCKERFILE}"
  exit 1
fi

echo "Creating persistent Docker volume: ${VOLUME_NAME}"
docker volume create "${VOLUME_NAME}"

echo "Building Docker image: ${IMAGE_NAME}"
docker build -t "${IMAGE_NAME}" -f "${DOCKERFILE}" "${ROOT_DIR}"

echo "Docker image built successfully."
echo "Volume '${VOLUME_NAME}' is now available for persistent data."
echo "Run the container with: scripts/docker_run_librelane.sh"
