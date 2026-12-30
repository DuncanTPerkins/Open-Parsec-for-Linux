#!/usr/bin/env bash
# Build a binary package from the locked release build without touching the host.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
case "${1:-}" in
    deb) manager=dpkg ;;
    rpm) manager=rpm ;;
    *) echo "Usage: $0 deb|rpm" >&2; exit 2 ;;
esac
test "$(uname -m)" = x86_64 || { echo 'x86-64 build required.' >&2; exit 2; }
version=$(sed -n 's/^pkgver=//p' arch/PKGBUILD)
release=$(sed -n 's/^pkgrel=//p' arch/PKGBUILD)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$release" =~ ^[0-9]+$ ]]
grep -Fxq "VERSION = '$version-$release'" apps/control/host_setup.py || {
    echo 'The package and host versions disagree.' >&2; exit 1
}
for binary in bin/open-parsecd bin/open-parsec-probe; do
    [[ -x $binary ]] || { echo 'Run sh scripts/build-openparsec.sh release first.' >&2; exit 1; }
done
out=${OPEN_PARSEC_DIST:-dist}
mkdir -p "$out"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
root=$stage/payload
usr=$root/usr
lib=$usr/lib/open-parsec
desktop=$lib/apps/control
policy=packaging/openparsec
native=packaging/native

install -Dm755 -t "$lib/bin" bin/open-parsecd bin/open-parsec-probe
install -Dm755 -t "$lib" open-parsec "$policy"/openparsec-{apply,system,configure}
install -Dm644 -t "$lib" scripts/setup-desktop.py "$policy/49-openparsec.rules"
printf '%s-%s\n' "$version" "$release" > "$lib/VERSION"
printf '%s\n' "$manager" > "$lib/PACKAGE_MANAGER"
install -Dm644 -t "$desktop" apps/control/{*.py,app.js,index.html,style.css}
install -Dm644 -t "$desktop/assets" apps/control/assets/{*.png,LICENSE.GPL-3.0,NOTICE.md}
install -Dm644 -t "$desktop/qml" apps/control/qml/*.qml
install -Dm644 -t "$desktop/qml/icons" apps/control/qml/icons/*.svg
install -Dm755 scripts/open-parsec-login.py "$usr/bin/open-parsec-login"
install -Dm755 -t "$usr/bin" arch/open-parsec-setup
ln -s ../lib/open-parsec/open-parsec "$usr/bin/open-parsec"
install -Dm644 -t "$usr/share/licenses/open-parsec" "$native"/*-LICENSE.txt LICENSE UPSTREAM.md apps/control/assets/{LICENSE.GPL-3.0,NOTICE.md}
install -Dm644 -t "$usr/share/doc/open-parsec" docs/{DISTRIBUTION,HARDWARE-MATRIX}.md
install -Dm644 apps/control/assets/openparsec.png "$usr/share/icons/hicolor/384x384/apps/org.openparsec.Desktop.png"
echo uinput | install -Dm644 /dev/stdin "$usr/lib/modules-load.d/open-parsec.conf"
for target in lib/systemd/system/open-parsecd.service lib/systemd/user/{open-parsec-session,openparsec-clipboard}.service \
    share/applications/org.openparsec.Desktop.desktop share/dbus-1/services/io.github.DuncanTPerkins.OpenParsecHost.service \
    share/polkit-1/actions/org.openparsec.apply.policy; do
    sed -e 's|/usr/local/libexec/openparsec-|/usr/lib/open-parsec/openparsec-|g' \
        -e 's|/opt/open-parsec|/usr/lib/open-parsec|g' "$policy/${target##*/}" |
        install -Dm644 /dev/stdin "$usr/$target"
done

if [[ "$manager" == dpkg ]]; then
    # Ubuntu 24.04 does not provide all the required PySide6 modules.
    # Pin and verify the wheels during the build, never in a maintainer script.
    python3 scripts/qt-runtime.py "$lib/qt" "${OPEN_PARSEC_WHEELS:-$HOME/.cache/open-parsec/wheels}"
    install -Dm644 -t "$usr/share/licenses/open-parsec" packaging/flatpak/{LGPL-3.0.txt,Qt-NOTICE.md}
    cat LICENSE "$native"/*-LICENSE.txt apps/control/assets/{NOTICE.md,LICENSE.GPL-3.0} packaging/flatpak/{Qt-NOTICE.md,LGPL-3.0.txt} \
        > "$usr/share/doc/open-parsec/copyright"
    install -Dm755 -t "$root/DEBIAN" "$native"/{preinst,prerm}
    for hook in postinst postrm; do install -m755 "$native/reload" "$root/DEBIAN/$hook"; done
    sed "s/@VERSION@/$version-$release/" "$native/control" > "$root/DEBIAN/control"
    du -ks "$usr" | awk '{print "Installed-Size: " $1}' >> "$root/DEBIAN/control"
    artifact="open-parsec_${version}-${release}_amd64.deb"
    dpkg-deb --root-owner-group -Zxz -z3 --build "$root" "$stage/$artifact"
else
    top=$stage/rpmbuild
    install -Dm644 -t "$top/SOURCES" "$native"/{preinst,prerm,reload}
    tar -cf "$top/SOURCES/payload.tar" -C "$root" usr
    rpmbuild -bb --define "_dbpath $top/rpmdb" --define "_rpmformat 4" --define "_topdir $top" --define "host_version $version" \
        --define "host_release $release" "$native/open-parsec.spec"
    artifact="open-parsec-$version-$release.x86_64.rpm"
    mv "$top/RPMS/x86_64/$artifact" "$stage/"
fi
install -m644 "$stage/$artifact" "$out/$artifact"
(cd "$out" && sha256sum "$artifact" > "$artifact.sha256")
