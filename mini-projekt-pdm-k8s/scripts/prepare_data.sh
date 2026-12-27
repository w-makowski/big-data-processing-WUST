#!/usr/bin/env bash
# Etap 0: Job prepare-<dataset> tworzy partycje na PVC. Jeśli zbiór już jest, Job kończy się od razu.
# Użycie: ./scripts/prepare_data.sh profiles/values-sample.yaml
source "$(dirname "$0")/env.sh"
require_ctx
profile="${1:?podaj plik profilu, np. profiles/values-sample.yaml}"

# Helm renderuje WSZYSTKIE szablony i dopiero potem filtruje --show-only, więc job-process/job-merge
# (które wymagają runId przez `required`) też są liczone. Atrapa runId wystarcza; job-prepare jej nie używa.
job=$(render_jobs "$profile" job-prepare.yaml --set runId=prepare | k apply -f - -o name)
echo "Utworzono/istnieje: $job - czekam na ukończenie..."
wait_job "$job" 1800
k logs "$job"
