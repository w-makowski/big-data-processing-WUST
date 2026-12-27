#!/usr/bin/env bash

src="${1%/}"
dst="${2%/}"
shift 2

for spec in "$@"; do
    filename="${spec%%:*}"
    if [[ "$spec" == *:* ]]; then
        newname="${spec#*:}"
    else
        newname="$filename"
    fi

    echo "Kopiuję: $src/$filename -> $dst/$newname"
    scp -3 "$src/$filename" "$dst/$newname"
done

# ./copy.sh labuser@test-src:/home/labuser/data labuser@test-dst:/home/labuser/data some_file.txt

