#!/bin/sh
set -e

cat /app/banner.txt
echo "Witaj, ${GREETING_NAME}! $1"
