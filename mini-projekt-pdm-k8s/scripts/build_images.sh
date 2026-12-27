#!/usr/bin/env bash
# Buduje dwie wersje obrazu (1.0.0 i 1.0.1 - różnią się tylko APP_VERSION) i importuje je do klastra k3d.
source "$(dirname "$0")/env.sh"

for v in 1.0.0 1.0.1; do
  docker build --build-arg APP_VERSION="$v" -t "pdm-sentiment:$v" "$ROOT/app"
done
docker image ls pdm-sentiment

# k3d nie widzi lokalnych obrazów Dockera - trzeba je skopiować do węzłów klastra
k3d image import pdm-sentiment:1.0.0 pdm-sentiment:1.0.1 -c "$CLUSTER"
