#!/usr/bin/env bash
# Zadanie 6a: awaria wykonawcy. Uruchamia process-<runId> (parallelism=3) na profilu pomiarowym,
# usuwa jeden aktywny pod, zbiera dowody i porównuje wynik z przebiegiem bez awarii.
# Użycie: ./scripts/failure_demo.sh <runId_przebiegu_bez_awarii>   (np. jeden z bench.sh)
source "$(dirname "$0")/env.sh"
require_ctx
ref="${1:?podaj runId przebiegu bez awarii do porównania (np. z results/bench-*.csv)}"
profile="$ROOT/profiles/values-bench.yaml"
run="fail-$(date +%s)"
dir="$RESULTS/failure-$run"
mkdir -p "$dir"
sets=(--set "runId=$run" --set pipeline.parallelism=3)

proc=$(render_jobs "$profile" job-process.yaml "${sets[@]}" | k apply -f - -o name)
echo "start $proc"
k get pods -l "job-name=process-$run" -o wide -w > "$dir/pods-watch.txt" 2>&1 &
watch_pid=$!

# czekamy na pierwszy działający pod i dajemy mu chwilę popracować
victim=""
until [ -n "$victim" ]; do
  sleep 1
  victim=$(k get pods -l "job-name=process-$run" --field-selector=status.phase=Running \
           -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
done
sleep "${KILL_AFTER:-3}"
idx=$(k get pod "$victim" -o jsonpath='{.metadata.annotations.batch\.kubernetes\.io/job-completion-index}')
echo "ofiara: $victim (indeks $idx), faza: $(k get pod "$victim" -o jsonpath='{.status.phase}')"

k logs "$victim" > "$dir/victim-$victim-before-delete.log"
k get pods -l "job-name=process-$run" -o wide > "$dir/pods-before-delete.txt"
k get "$proc" -o wide > "$dir/job-before-delete.txt"
k delete pod "$victim" --wait=false
echo "$(date +%T) usunięto $victim"

wait_job "$proc"
kill "$watch_pid" 2>/dev/null || true

k get pods -l "job-name=process-$run" -o wide > "$dir/pods-after.txt"
k get "$proc" -o wide > "$dir/job-after.txt"
k describe "$proc" > "$dir/describe-job.txt"
k get events --sort-by=.lastTimestamp > "$dir/events.txt"
# logi podów, które przejęły ten sam indeks (pod usunięty już nie istnieje)
for pod in $(k get pods -l "job-name=process-$run,batch.kubernetes.io/job-completion-index=$idx" -o name); do
  k logs "$pod" > "$dir/index-$idx-$(basename "$pod").log" 2>&1 || true
done

merge=$(render_jobs "$profile" job-merge.yaml "${sets[@]}" | k apply -f - -o name)
wait_job "$merge" 600
k logs "$merge" > "$dir/merge.log"

sha_fail=$(sed -n 's/^RESULT_SHA256=//p' "$dir/merge.log")
sha_ref=$(k logs "job/merge-$ref" | sed -n 's/^RESULT_SHA256=//p')
{
  echo "przebieg z awarią: $run  SHA=$sha_fail"
  echo "przebieg wzorcowy: $ref  SHA=$sha_ref"
  if [ -n "$sha_ref" ] && [ "$sha_fail" = "$sha_ref" ]; then echo "WYNIK ZGODNY - brak podwójnego zliczania"; \
  else echo "WYNIK RÓŻNY lub brak wzorca!"; fi
  echo; grep -E "Pods Statuses|Completed Indexes|Events" -A3 "$dir/describe-job.txt" || true
} | tee "$dir/summary.txt"
echo "Dowody w: $dir"
