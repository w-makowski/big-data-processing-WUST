#!/usr/bin/env bash

pattern="$1"

pids=$(pgrep -f "$pattern" | grep -vw "$$")

if [ -z "$pids" ]; then
    echo "Nie znaleziono procesu pasującego do: '$pattern'"
    exit 0
fi

echo "Kończę procesy (PID): $pids"
kill $pids

