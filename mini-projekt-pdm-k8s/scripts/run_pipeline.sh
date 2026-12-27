#!/usr/bin/env bash
# Jeden przebieg pipeline'u: process-<runId> (Indexed Job) -> czekanie -> merge-<runId> -> czekanie -> wynik.
# Użycie: ./scripts/run_pipeline.sh <profil> <runId> [parallelism]
#   runId: małe litery, cyfry i '-', np. s1, b1-p3-r1 (musi być NOWY dla każdego przebiegu)
source "$(dirname "$0")/env.sh"
require_ctx
profile="${1:?podaj profil}"
run="${2:?podaj runId}"
sets=(--set "runId=$run")
if [ -n "${3:-}" ]; then sets+=(--set "pipeline.parallelism=$3"); fi

if k get job "process-$run" >/dev/null 2>&1; then
  echo "Job process-$run już istnieje - użyj nowego runId" >&2
  exit 1
fi

proc=$(render_jobs "$profile" job-process.yaml "${sets[@]}" | k apply -f - -o name)
echo "$(date +%T) start $proc"
wait_job "$proc"
echo "$(date +%T) ukończono $proc"
k get pods -l "job-name=process-$run" -o wide

merge=$(render_jobs "$profile" job-merge.yaml "${sets[@]}" | k apply -f - -o name)
echo "$(date +%T) start $merge"
wait_job "$merge" 600
k logs "$merge"
