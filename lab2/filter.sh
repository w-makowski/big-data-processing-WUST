#!/usr/bin/env bash


# LC_ALL=C - zeby nie dekodować jako UTF-8, tylko jako surowe bajty (wina macos)
LC_ALL=C tr -dc 'A-Z0-9.' < /dev/urandom

