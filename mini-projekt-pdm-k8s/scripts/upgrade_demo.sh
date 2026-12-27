#!/usr/bin/env bash
# Zadanie 6b: helm upgrade obrazu usługi HTTP (1.0.0 -> 1.0.1), rollout, rollback, weryfikacja.
# Pokazuje też, że liczba Jobów się nie zmienia (aktualizacja nie uruchamia pipeline'u).
source "$(dirname "$0")/env.sh"
require_ctx
out="$RESULTS/upgrade-$(date +%Y%m%d-%H%M%S).txt"

{
  echo "### PRZED"; h history "$RELEASE"; svc_get /; echo
  echo "Joby przed: $(k get jobs --no-headers 2>/dev/null | wc -l | tr -d ' ')"

  echo "### UPGRADE -> 1.0.1"
  h upgrade "$RELEASE" "$CHART" --reuse-values --set api.image.tag=1.0.1 --wait --timeout 3m
  k rollout status "deployment/$RELEASE" --timeout=120s
  k get rs,pods -l app.kubernetes.io/component=api -o wide
  h history "$RELEASE"
  svc_get /; echo; svc_get /result > /dev/null && echo "/result -> 200 OK (wynik nadal dostępny)"
  echo "Joby po upgrade:$(k get jobs --no-headers 2>/dev/null | wc -l | tr -d ' ')"

  echo "### ROLLBACK do poprzedniej rewizji"
  h rollback "$RELEASE" --wait --timeout 3m
  k rollout status "deployment/$RELEASE" --timeout=120s
  k get rs,pods -l app.kubernetes.io/component=api -o wide
  h history "$RELEASE"
  svc_get /; echo; svc_get /result > /dev/null && echo "/result -> 200 OK (wynik nadal dostępny)"
  echo "Joby po rollback:$(k get jobs --no-headers 2>/dev/null | wc -l | tr -d ' ')"
} 2>&1 | tee "$out"
echo "Zapisano: $out"
