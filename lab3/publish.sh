#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Użycie: $0 </path/to/Dockerfile>" >&2
    exit 1
fi

DOCKERFILE_PATH="$1"

if [[ ! -f "$DOCKERFILE_PATH" ]]; then
    echo "Plik Dockerfile nie istnieje: $DOCKERFILE_PATH" >&2
    exit 1
fi

if [[ -z "${DOCKERHUB_USERNAME:-}" ]]; then
    echo "Ustaw zmienną środowiskową DOCKERHUB_USERNAME (Twój login na Docker Hub)." >&2
    exit 1
fi

IMAGE_NAME="${IMAGE_NAME:-lab3-banner}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
FULL_IMAGE="${DOCKERHUB_USERNAME}/${IMAGE_NAME}:${IMAGE_TAG}"

CONTEXT_DIR="$(dirname "$DOCKERFILE_PATH")"

docker login
docker build -f "$DOCKERFILE_PATH" -t "$FULL_IMAGE" "$CONTEXT_DIR"
docker push "$FULL_IMAGE"

echo "Gotowe: https://hub.docker.com/r/${DOCKERHUB_USERNAME}/${IMAGE_NAME}"
