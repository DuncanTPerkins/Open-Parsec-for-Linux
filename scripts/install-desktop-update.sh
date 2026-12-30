#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
install -m 644 apps/control/*.py apps/control/index.html apps/control/app.js apps/control/style.css /opt/open-parsec/apps/control/
install -d /opt/open-parsec/apps/control/assets
install -m 644 apps/control/assets/* /opt/open-parsec/apps/control/assets/
install -Dm644 -t /opt/open-parsec/apps/control/qml apps/control/qml/*.qml
install -Dm644 -t /opt/open-parsec/apps/control/qml/icons apps/control/qml/icons/*.svg
sh scripts/install-icons.sh /usr/share/icons/hicolor org.openparsec.Desktop
install -m 755 scripts/open-parsec-login.py /usr/local/bin/open-parsec-login
install -Dm644 -t /usr/share/dbus-1/services packaging/openparsec/io.github.DuncanTPerkins.OpenParsecHost.service
install -m 644 packaging/openparsec/org.openparsec.Desktop.desktop /usr/share/applications/
rm -f /usr/share/applications/open-parsec.desktop
update-desktop-database /usr/share/applications || true
install -m 755 bin/open-parsecd /opt/open-parsec/bin/open-parsecd.new
mv /opt/open-parsec/bin/open-parsecd.new /opt/open-parsec/bin/open-parsecd
install -m 755 packaging/openparsec/openparsec-apply /usr/local/libexec/openparsec-apply
systemctl try-restart open-parsecd.service
