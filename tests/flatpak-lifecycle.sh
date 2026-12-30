#!/bin/sh
# Rootless, disposable filesystem. No host service manager, package database or bus.
set -eu
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
python3 scripts/bundle-host.py "$stage"
bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --clearenv \
    --ro-bind /usr /runtime --symlink /runtime/lib /usr/lib \
    --symlink usr/lib lib --symlink usr/lib64 lib64 --symlink /runtime/lib64 /usr/lib64 \
    --symlink usr/bin bin --dir /usr/bin --dir /usr/share --dir /usr/local/bin --dir /opt \
    --dir /etc --dir /var/tmp --dir /tmp --dev /dev --proc /proc --dir /run \
    --ro-bind "$stage" /bundle --setenv PATH /usr/bin:/runtime/bin --setenv PKEXEC_UID 1000 \
    /runtime/bin/sh -eu <<'SANDBOX'
for tool in dirname sh python3 id mkdir install sed mktemp rm ln mv chmod cat grep systemd-creds; do
    /runtime/bin/ln -s "/runtime/bin/$tool" "/usr/bin/$tool"
done
echo 'test:x:1000:1000:test:/home/test:/bin/sh' > /etc/passwd
mkdir -p /var/lib/systemd
echo 38ad79138b8c43458e3b73867eda3af4 > /etc/machine-id
echo 'ID=arch' > /etc/os-release
cat >/usr/bin/systemctl <<'STUB'
#!/bin/sh
echo "$*" >> /actions
if [ "$1" = is-active ]; then echo inactive; exit 3; fi
STUB
cat >/usr/bin/pacman <<'STUB'
#!/bin/sh
case "$1" in -T) exit 0;; -Qq) exit 1;; *) exit 42;; esac
STUB
chmod +x /usr/bin/systemctl /usr/bin/pacman
setup() {
    /bundle/open-parsec-setup --system "$1" "$2" </bundle/host.zip
}
setup install on-demand
test -x /opt/open-parsec/bin/open-parsecd
test -x /usr/local/bin/open-parsec-login
test -s /opt/open-parsec/apps/control/qml/Main.qml
test -s /opt/open-parsec/apps/control/qml/Login.qml
test -s /opt/open-parsec/apps/control/qml/icons/home.svg
test -s /opt/open-parsec/apps/control/qt_theme.py
test -s /opt/open-parsec/apps/control/tray.py
test -s /etc/systemd/system/open-parsecd.service
test -s /etc/systemd/user/open-parsec-session.service
test -s /usr/share/dbus-1/services/io.github.DuncanTPerkins.OpenParsecHost.service
grep -q 'OPEN_PARSEC_OWNER_UID=1000' /etc/openparsec/settings.env
grep -q '"test"' /etc/polkit-1/rules.d/49-openparsec.rules
grep -qx 'disable open-parsecd.service' /actions
echo 'KESSEL_SESSION=test-fixture' >/etc/openparsec/session.env
echo '# preserved' >> /etc/openparsec/settings.env
rm /opt/open-parsec/bin/open-parsecd
setup reinstall boot | grep -q '"signed_in": true'
test -x /opt/open-parsec/bin/open-parsecd
grep -qx 'enable open-parsecd.service' /actions
grep -q '# preserved' /etc/openparsec/settings.env
drop=/etc/systemd/system/open-parsecd.service.d/20-openparsec-credential.conf
grep -q '^LoadCredentialEncrypted=session.env:' "$drop"
grep -qx 'KESSEL_SESSION=' /etc/openparsec/session.env
test -s /etc/openparsec/session.cred
setup uninstall boot
test ! -e "$drop"
test ! -e /opt/open-parsec
test ! -e /usr/local/bin/open-parsec-login
test ! -e /etc/systemd/system/open-parsecd.service
test ! -e /etc/systemd/user/open-parsec-session.service
test ! -e /etc/polkit-1/rules.d/49-openparsec.rules
test ! -e /usr/share/dbus-1/services/io.github.DuncanTPerkins.OpenParsecHost.service
systemd-creds --name=session.env decrypt /etc/openparsec/session.cred - | grep -qx 'KESSEL_SESSION=test-fixture'
grep -q '# preserved' /etc/openparsec/settings.env
echo 'Host installation, repair and removal passed in the disposable filesystem.'
SANDBOX
