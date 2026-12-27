#!/usr/bin/env bash

eval "$1" &
echo "Uruchomiono w tle: '$1' (PID: $!)"

