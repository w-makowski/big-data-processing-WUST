#!/usr/bin/env bash
# Zadanie 5: 3 przebiegi z parallelism=1 i 3 z parallelism=3 na tym samym zbiorze (profil pomiarowy).
# Czas = od metadata.creationTimestamp do status.completionTime Joba process-<runId> (rozdzielczość 1 s).
# Wynik: results/bench-<data>.csv + podsumowanie (mediany, rekordy/s, przyspieszenie, zgodność SHA).
source "$(dirname "$0")/env.sh"
require_ctx
profile="$ROOT/profiles/values-bench.yaml"
stamp=$(date +%Y%m%d-%H%M%S)
out="$RESULTS/bench-$stamp.csv"
logdir="$RESULTS/bench-$stamp-logs"
mkdir -p "$logdir"

k get nodes -o custom-columns=NODE:.metadata.name,CPU:.status.capacity.cpu,MEM:.status.capacity.memory \
  > "$logdir/nodes.txt"
echo "run_id,parallelism,job_seconds,work_span_seconds,records,records_per_s,max_concurrency,result_sha256" > "$out"

for p in 1 3; do
  for r in 1 2 3; do
    run="b$(date +%s)-p$p-r$r"
    echo "=== $run (parallelism=$p) ==="
    "$ROOT/scripts/run_pipeline.sh" "$profile" "$run" "$p" > "$logdir/$run.log" 2>&1
    created=$(k get job "process-$run" -o jsonpath='{.metadata.creationTimestamp}')
    completed=$(k get job "process-$run" -o jsonpath='{.status.completionTime}')
    secs=$(( $(to_epoch "$completed") - $(to_epoch "$created") ))
    logs=$(k logs "job/merge-$run")
    sha=$(echo "$logs" | sed -n 's/^RESULT_SHA256=//p')
    rec=$(echo "$logs" | sed -n 's/^RECORDS_READ=//p')
    conc=$(echo "$logs" | sed -n 's/^MAX_CONCURRENCY=//p')
    span=$(echo "$logs" | sed -n 's/^WORK_SPAN_SECONDS=//p')
    rps=$(awk -v n="$rec" -v s="$secs" 'BEGIN{printf "%.1f", n/s}')
    echo "$run,$p,$secs,$span,$rec,$rps,$conc,$sha" | tee -a "$out"
    k get pods -l "job-name=process-$run" -o wide > "$logdir/$run-pods.txt"
  done
done

median() { sort -n | awk '{a[NR]=$1} END{if (NR%2) print a[(NR+1)/2]; else print (a[NR/2]+a[NR/2+1])/2}'; }
m1=$(awk -F, 'NR>1 && $2==1 {print $3}' "$out" | median)
m3=$(awk -F, 'NR>1 && $2==3 {print $3}' "$out" | median)
rec=$(awk -F, 'NR==2 {print $5}' "$out")
nsha=$(awk -F, 'NR>1 {print $8}' "$out" | sort -u | wc -l | tr -d ' ')

{
  echo
  echo "Zbiór: $rec rekordów, 6 partycji. Węzły: $(tr '\n' ';' < "$logdir/nodes.txt")"
  echo "Mediana p=1: ${m1}s  ($(awk -v n="$rec" -v s="$m1" 'BEGIN{printf "%.1f", n/s}') rek/s)"
  echo "Mediana p=3: ${m3}s  ($(awk -v n="$rec" -v s="$m3" 'BEGIN{printf "%.1f", n/s}') rek/s)"
  echo "Przyspieszenie (mediana p=1 / mediana p=3): $(awk -v a="$m1" -v b="$m3" 'BEGIN{printf "%.2f", a/b}')"
  if [ "$nsha" = "1" ]; then echo "Zgodność wyników: OK - wszystkie przebiegi mają identyczny RESULT_SHA256"; \
  else echo "Zgodność wyników: BŁĄD - różne SHA ($nsha)"; fi
} | tee "$RESULTS/bench-$stamp-summary.txt"
echo "CSV: $out"
