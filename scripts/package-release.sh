#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
version=${1:-0.3.4-1}
case "$version" in ''|*[!0-9A-Za-z.-]*) echo 'Invalid release version' >&2; exit 2;; esac
[ -x bin/open-parsecd ] && [ -x bin/open-parsec-probe ] || { echo 'Build binaries first.' >&2; exit 2; }
mkdir -p dist
archive="open-parsec-$version-linux-x86_64.tar.gz"
# The Linux archive contains regular files and directories only. Do not
# follow or rewrite symlinks from vendored platform sources.
files=$(mktemp dist/.release-files.XXXXXX)
trap 'rm -f "$files"' EXIT
find . \( -name .git -o -name __pycache__ -o -name node_modules \
    -o -path ./dist -o -path ./target -o -path ./local -o -path ./arch/src \
    -o -path ./arch/pkg -o -path ./packaging/openparsec/edid \
    -o -path ./scripts/install-gnome-ipad.sh -o -path ./scripts/rollback-gnome-ipad.sh \
    -o -path './open-parsec-*-linux-x86_64.tar.gz' -o -path ./SHA256SUMS \
    -o -name '*.pkg.tar.*' -o -name '*.env' \) -prune -o \
    \( -type f -o -type d \) -print0 > "$files"
tar --no-recursion --hard-dereference --transform="s,^\.,open-parsec-$version," \
    -czf "dist/$archive" --null -T "$files"
python3 -B - "dist/$archive" <<'CHECK'
import sys
import tarfile
from scripts.verify_archive import validate_members

with tarfile.open(sys.argv[1], 'r:gz') as archive:
    validate_members(archive.getmembers())
CHECK
(cd dist && sha256sum "$archive" > "$archive.sha256")
printf 'Release: dist/%s\n' "$archive"
