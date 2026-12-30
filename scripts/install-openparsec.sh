#!/bin/sh
# Install the reviewed application, never drivers. Does not start hosting.
set -eu
cd "$(dirname "$0")/.."
[ "$(id -u)" = 0 ] || { echo 'Run with sudo from the graphical desktop session.' >&2; exit 2; }
owner=${SUDO_UID:-}
case "$owner" in ''|*[!0-9]*|0) echo 'SUDO_UID must identify the desktop user.' >&2; exit 2;; esac
[ -x bin/open-parsecd ] || { echo 'Build with scripts/build-openparsec.sh first.' >&2; exit 2; }
if systemctl is-active --quiet lowlatd.service; then
    echo 'Stop the Lowlat service before installing to avoid competing hosts.' >&2; exit 2
fi
username=$(id -nu "$owner")
case "$username" in ''|*[!a-zA-Z0-9_.-]*) echo "Unsupported local username" >&2; exit 2;; esac
if [ -x /usr/lib/open-parsec/openparsec-apply ]; then
    echo 'Use your system package manager to update the existing package.' >&2
    exit 2
fi
if [ -e /etc/openparsec/settings.env ]; then
    grep -qx "OPEN_PARSEC_OWNER_UID=$owner" /etc/openparsec/settings.env || {
        echo 'The existing host belongs to another local account.' >&2
        exit 2
    }
elif [ -s /etc/openparsec/session.cred ] || grep -qs '^KESSEL_SESSION=.' /etc/openparsec/session.env; then
    echo 'Cannot confirm the owner of the saved session.' >&2
    exit 2
fi
# Ubuntu releases without a complete set of Qt Quick bindings use private, pinned wheels.
if grep -Eq '^ID="?ubuntu"?$' /etc/os-release; then
    stage=$(mktemp -d /opt/open-parsec-qt.XXXXXXXX)
    trap 'rm -rf "$stage"' EXIT
    python3 -I scripts/qt-runtime.py "$stage/qt"
    install -Dm644 -t "$stage/qt" apps/control/assets/LICENSE.GPL-3.0 packaging/flatpak/LGPL-3.0.txt packaging/flatpak/Qt-NOTICE.md
    install -d /opt/open-parsec
    if [ -d /opt/open-parsec/qt ]; then mv /opt/open-parsec/qt "$stage/previous"; fi
    mv "$stage/qt" /opt/open-parsec/qt
    rm -rf "$stage"
    trap - EXIT
fi
install -d /usr/share/applications /etc/systemd/system /etc/systemd/user /usr/local/bin /usr/local/libexec /usr/share/polkit-1/actions /etc/polkit-1/rules.d
install -m 755 packaging/openparsec/openparsec-apply /usr/local/libexec/openparsec-apply
install -m 755 packaging/openparsec/openparsec-system /usr/local/libexec/openparsec-system
install -m 644 packaging/openparsec/org.openparsec.apply.policy /usr/share/polkit-1/actions/
rule=$(mktemp)
trap 'rm -f "$rule"' EXIT
sed "s/@OWNER@/$username/g" packaging/openparsec/49-openparsec.rules > "$rule"
install -m 644 "$rule" /etc/polkit-1/rules.d/49-openparsec.rules
install -d /opt/open-parsec/bin /opt/open-parsec/apps/control /etc/openparsec
for binary in open-parsecd open-parsec-probe; do
    install -m 755 "bin/$binary" "/opt/open-parsec/bin/$binary.new"
    mv "/opt/open-parsec/bin/$binary.new" "/opt/open-parsec/bin/$binary"
done
install -m 755 open-parsec /opt/open-parsec/
install -m 644 LICENSE UPSTREAM.md packaging/native/*-LICENSE.txt /opt/open-parsec/
install -m 644 apps/control/*.py apps/control/index.html apps/control/app.js apps/control/style.css /opt/open-parsec/apps/control/
install -Dm644 -t /opt/open-parsec/apps/control/qml apps/control/qml/*.qml
install -Dm644 -t /opt/open-parsec/apps/control/qml/icons apps/control/qml/icons/*.svg
install -d /opt/open-parsec/apps/control/assets
install -m 644 apps/control/assets/* /opt/open-parsec/apps/control/assets/
install -d /usr/share/icons/hicolor/256x256/apps
install -m 644 apps/control/assets/openparsec.png /usr/share/icons/hicolor/256x256/apps/org.openparsec.Desktop.png
install -Dm644 -t /usr/share/dbus-1/services packaging/openparsec/io.github.DuncanTPerkins.OpenParsecHost.service
install -m 644 packaging/openparsec/org.openparsec.Desktop.desktop /usr/share/applications/
rm -f /usr/share/applications/open-parsec.desktop
update-desktop-database /usr/share/applications || true
if command -v gtk-update-icon-cache >/dev/null; then gtk-update-icon-cache -f /usr/share/icons/hicolor || true; fi
ln -sf /opt/open-parsec/open-parsec /usr/local/bin/open-parsec
install -m 755 scripts/open-parsec-login.py /usr/local/bin/open-parsec-login
install -m 644 packaging/openparsec/open-parsecd.service /etc/systemd/system/
install -m 644 packaging/openparsec/open-parsec-session.service packaging/openparsec/openparsec-clipboard.service /etc/systemd/user/
if [ ! -e /etc/openparsec/settings.env ]; then
    python3 -I - "$owner" <<'PY'
import importlib.util,sys,os
from pathlib import Path
spec=importlib.util.spec_from_file_location('c','/opt/open-parsec/apps/control/control.py')
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
c.atomic(Path('/etc/openparsec/settings.env'),c.environment(c.DEFAULT|{'owner_uid':int(sys.argv[1]),'output':''}))
PY
fi
if [ ! -e /etc/openparsec/session.env ]; then
    install -m 600 /dev/null /etc/openparsec/session.env
    printf 'KESSEL_SESSION=\n' > /etc/openparsec/session.env
fi
if [ -x /usr/bin/systemd-creds ]; then
    /usr/bin/python3 -I /usr/local/bin/open-parsec-login --migrate
fi
systemctl daemon-reload
sed -n "s/^VERSION = '\\(.*\\)'$/\\1/p" apps/control/host_setup.py > /opt/open-parsec/VERSION
test -s /opt/open-parsec/VERSION
printf 'Installed. Hosting has not started. Sign in: open-parsec-login --gui\nThen, in the user terminal: systemctl --user daemon-reload && systemctl --user enable --now open-parsec-session.service\n'
