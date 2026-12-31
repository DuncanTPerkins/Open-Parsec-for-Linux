#!/bin/sh
# Keep the old capture implementation out of the installed service.
set -eu
for module in apps/control/*.py; do
    case "${module##*/}" in
        portal_restore.py) ;; # Clear a previous permission on sign-out.
        standard.py|portal*.py) continue ;;
    esac
    install -Dm644 -t "$1" "$module"
done
