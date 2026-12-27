#!/usr/bin/env bash
# Wymaga działającego klastra: make up
set -euo pipefail
cd "$(dirname "$0")"

# główny adres i oficjalne lustro Project Gutenberg (używane, gdy główny serwis jest niedostępny)
URLS=(
  "https://www.gutenberg.org/cache/epub/100/pg100.txt"
  "https://gutenberg.pglaf.org/1/0/100/100-0.txt"
)
FILE="data/books/pg100.txt"

mkdir -p data/books
if [ -s "$FILE" ]; then
  echo "Dane już pobrane: $FILE"
else
  for URL in "${URLS[@]}"; do
    echo "Pobieram: $URL"
    # najpierw plik tymczasowy, żeby nieudane pobranie nie zostawiło niepełnego pliku
    if curl -fL --retry 2 -o "$FILE.tmp" "$URL"; then
      mv "$FILE.tmp" "$FILE"
      break
    fi
    rm -f "$FILE.tmp"
    echo "Nie udało się, próbuję następny adres..."
  done
  [ -s "$FILE" ] || { echo "Nie udało się pobrać danych z żadnego adresu." >&2; exit 1; }
fi
echo "Rozmiar: $(du -h "$FILE" | cut -f1), linii: $(wc -l < "$FILE")"

docker compose exec jobmanager /opt/flink/bin/flink run -m jobmanager:8081 -py /app/wordcount.py

echo
echo "Top 10 słów:"
find data/wordcount -type f -name 'part-*' -exec cat {} + | sort -t, -k2,2nr | sed -n '1,10p'  # sed zamiast head: head zamykał potok i dawał SIGPIPE (kod 141)
echo
find data/wordcount -type f -name 'part-*' -exec cat {} + \
  | awk -F, '{ s += $2 } END { print "Wszystkich słów: " s ", różnych słów: " NR }'
