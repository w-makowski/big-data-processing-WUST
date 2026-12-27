#!/usr/bin/env bash
# Odczyt wyniku przez Service. Użycie: ./scripts/get_result.sh [runId]   (bez argumentu - najnowszy)
source "$(dirname "$0")/env.sh"
require_ctx
if [ -n "${1:-}" ]; then svc_get "/result?run=$1"; else svc_get "/result"; fi
