#!/usr/bin/env bash
# Wspólne ustawienia. Każde polecenie kubectl/helm dostaje JAWNY kontekst i namespace,
# więc skrypty nie dotkną żadnego innego klastra ani namespace'u.
# Zmienne można nadpisać, np.:  NS=pdm-fresh ./scripts/deploy.sh
set -euo pipefail

CLUSTER="${CLUSTER:-pdm-mini}"
CTX="${CTX:-k3d-${CLUSTER}}"
NS="${NS:-pdm-sentiment}"
RELEASE="${RELEASE:-sentiment}"
LOCAL_PORT="${LOCAL_PORT:-18080}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHART="$ROOT/chart/sentiment"
RESULTS="$ROOT/results"
mkdir -p "$RESULTS"

k() { kubectl --context "$CTX" -n "$NS" "$@"; }
h() { helm --kube-context "$CTX" -n "$NS" "$@"; }

require_ctx() {
  if ! kubectl config get-contexts -o name | grep -qx "$CTX"; then
    echo "Brak kontekstu '$CTX'. Utwórz klaster: k3d cluster create $CLUSTER --agents 2 --wait --kubeconfig-switch-context=false" >&2
    exit 1
  fi
}

# Renderuje Joby z chartu (bez instalowania wydania). Użycie: render_jobs <profil> <szablon> [--set ...]
render_jobs() {
  local profile="$1" tpl="$2"; shift 2
  helm template "$RELEASE" "$CHART" -n "$NS" -f "$profile" --set renderJobs=true \
    --show-only "templates/$tpl" "$@"
}

# Czeka na Complete albo Failed Joba. Użycie: wait_job job/<nazwa> [timeout_s]
wait_job() {
  local job="$1" timeout="${2:-1800}" start=$SECONDS st
  while true; do
    st=$(k get "$job" -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{" "}{end}')
    case "$st" in
      *Failed*) echo "Job $job zakończony BŁĘDEM ($st)" >&2; return 1 ;;
      *Complete*) return 0 ;;
    esac
    if (( SECONDS - start > timeout )); then echo "Timeout oczekiwania na $job" >&2; return 1; fi
    sleep 2
  done
}

# Znacznik czasu ISO (z K8s) -> sekundy epoki. Działa z date z macOS (BSD) i Linuksa (GNU).
to_epoch() {
  date -u -d "$1" +%s 2>/dev/null || date -u -j -f "%Y-%m-%dT%H:%M:%SZ" "$1" +%s
}

# GET przez Service: tymczasowy port-forward na localhost, curl, zamknięcie port-forward.
svc_get() {
  local path="$1" pf rc=1 attempt pflog
  pflog=$(mktemp)
  for attempt in 1 2 3 4 5; do
    # UWAGA: wywołujemy kubectl BEZPOŚREDNIO (nie przez funkcję k). Dla funkcji `&` tworzy podpowłokę,
    # $! to jej PID, a `kill` nie zabijał kubectl -> "osierocony" port-forward zostawał na porcie
    # i obsługiwał kolejne zapytania starym (usuniętym) podem.
    kubectl --context "$CTX" -n "$NS" port-forward "svc/$RELEASE" "$LOCAL_PORT:80" >"$pflog" 2>&1 &
    pf=$!
    for _ in $(seq 1 20); do   # czekamy (max 10 s), aż tunel naprawdę się otworzy
      grep -q "Forwarding from" "$pflog" && break
      sleep 0.5
    done
    rc=0
    curl -fsS --max-time 10 "http://127.0.0.1:$LOCAL_PORT$path" || rc=$?
    kill "$pf" 2>/dev/null || true
    wait "$pf" 2>/dev/null || true
    [ "$rc" -eq 0 ] && break
    echo "svc_get: próba $attempt nieudana (curl rc=$rc); port-forward: $(tr '\n' ' ' < "$pflog")" >&2
    sleep 2
  done
  rm -f "$pflog"
  return $rc
}
