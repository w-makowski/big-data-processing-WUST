#!/usr/bin/env bash
# Instaluje/aktualizuje stałe wydanie Helm (ConfigMap, PVC, Deployment, Service). Dodatkowe argumenty idą do helm.
# Przykład: ./scripts/deploy.sh --set api.image.tag=1.0.1
source "$(dirname "$0")/env.sh"
require_ctx

h upgrade --install "$RELEASE" "$CHART" --create-namespace --wait --timeout 3m "$@"
k get deploy,svc,pvc,cm,pods -o wide
