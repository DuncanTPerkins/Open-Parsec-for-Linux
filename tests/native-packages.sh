#!/usr/bin/env bash
# Inspect real package metadata and payloads without installing either one.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: $0 FILE.deb FILE.rpm" >&2; exit 2; }
deb=$(realpath "$1")
rpm=$(realpath "$2")
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
version=$(python3 -B scripts/verify_archive.py --version)
[[ ${deb##*/} == "open-parsec_${version}_amd64.deb" ]]
[[ ${rpm##*/} == "open-parsec-$version.x86_64.rpm" ]]

dpkg-deb --raw-extract "$deb" "$tmp/dpkg"
[[ $(dpkg-deb -f "$deb" Package) == open-parsec ]]
[[ $(dpkg-deb -f "$deb" Version) == "$version" ]]
[[ $(dpkg-deb -f "$deb" Architecture) == amd64 ]]
dpkg-deb -c "$deb" | awk '$2 != "root/root" { bad=1 } END { exit bad }'
for script in preinst prerm postinst postrm; do
    test -x "$tmp/dpkg/DEBIAN/$script"
    sh -n "$tmp/dpkg/DEBIAN/$script"
done
test -f "$tmp/dpkg/usr/lib/open-parsec/qt/PySide6/QtQuick.abi3.so"
test -s "$tmp/dpkg/usr/share/doc/open-parsec/copyright"

mkdir "$tmp"/{rpm,rpmdb}
query_rpm() { rpm --dbpath "$tmp/rpmdb" -qp "$@" "$rpm"; }
[[ $(query_rpm --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}') == "open-parsec-$version.x86_64" ]]
query_rpm --qf '[%{FILEUSERNAME}:%{FILEGROUPNAME}\n]' |
    awk '$0 != "root:root" { bad=1 } END { exit bad }'
query_rpm --requires | grep '^python3-pyside6 '
rpm2cpio "$rpm" | (cd "$tmp/rpm" && cpio -idmu --quiet --no-absolute-filenames)
test ! -e "$tmp/rpm/usr/lib/open-parsec/qt"

for manager in dpkg rpm; do
    usr=$tmp/$manager/usr
    lib=$usr/lib/open-parsec
    test ! -e "$tmp/$manager/etc"
    [[ $(cat "$lib/VERSION") == "$version" && $(cat "$lib/PACKAGE_MANAGER") == "$manager" ]]
    for executable in "$usr"/bin/open-parsec{,-login,-setup} "$lib"/bin/open-parsec{d,-probe} "$lib"/openparsec-{apply,system,configure}; do
        test -x "$executable"
    done
    for source in apps/control/{*.py,assets/openparsec.svg,qml/*.qml,qml/icons/*.svg}; do
        case "${source##*/}" in
            portal_restore.py) ;;
            standard.py|portal*.py) test ! -e "$lib/$source"; continue ;;
        esac
        cmp "$source" "$lib/$source"
    done
    icons=$usr/share/icons/hicolor
    cmp apps/control/assets/openparsec.svg "$icons/scalable/apps/org.openparsec.Desktop.svg"
    cmp apps/control/assets/openparsec-symbolic.svg "$icons/symbolic/apps/org.openparsec.Desktop-symbolic.svg"
    cmp apps/control/assets/openparsec.png "$icons/256x256/apps/org.openparsec.Desktop.png"
    grep -Fq 'ExecStart=/usr/lib/open-parsec/bin/open-parsecd ' "$usr/lib/systemd/system/open-parsecd.service"
    grep -Fq 'ExecStart=/usr/lib/open-parsec/bin/open-parsecd session' "$usr/lib/systemd/user/open-parsec-session.service"
    grep -Fq '/usr/lib/open-parsec/apps/control/companion.py' "$usr"/share/dbus-1/services/*.service
    grep -Fq '/usr/lib/open-parsec/openparsec-apply' "$usr"/share/polkit-1/actions/*.policy
    test -f "$usr/share/applications/org.openparsec.Desktop.desktop"
    test -s "$usr/share/licenses/open-parsec/LICENSE"
    test -s "$usr/share/licenses/open-parsec/OpenH264-LICENSE.txt"
    test -s "$usr/share/licenses/open-parsec/openh264-rs-LICENSE.txt"
    echo "Verified $manager $version payload and ownership."
done
