#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec python3 -B scripts/verify_archive.py --build "$@"
