#!/bin/sh
# Arch entry point for the source checkout.
set -eu
cd "$(dirname "$0")"
. /etc/os-release
case " $ID ${ID_LIKE:-} " in
    *" arch "*) ;;
    *) echo 'Use install.sh on Ubuntu or Fedora.' >&2; exit 2 ;;
esac
if [ "${1:-}" = --uninstall ]; then
    systemctl --user disable --now open-parsec-session.service openparsec-clipboard.service || true
    sudo sh scripts/uninstall-openparsec.sh
    rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/org.openparsec.Desktop.desktop"
    systemctl --user daemon-reload
    exit
fi
exec ./install.sh "$@"
