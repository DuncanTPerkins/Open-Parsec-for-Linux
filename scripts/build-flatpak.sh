#!/bin/sh
# Bundle a matching prebuilt host for the first-launch installer.
set -eu
cd "$(dirname "$0")/.."
id=io.github.DuncanTPerkins.OpenParsec
runtime=org.gnome.Platform
branch=51
[ -x bin/open-parsecd ] && [ -x bin/open-parsec-probe ] || {
    echo 'Run sh scripts/build-openparsec.sh release first.' >&2
    exit 1
}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
build=$stage/build
app=$build/files
mkdir -p dist
flatpak build-init "$build" "$id" "$runtime" "$runtime" "$branch"
install -d "$app/bin" "$app/lib/openparsec/assets"
for module in audio bridge control desktop_app displays displays_kde displays_wlr host_channel host_setup host_page i18n system theme qt_theme telemetry tray; do
    install -m644 "apps/control/$module.py" "$app/lib/openparsec/"
done
install -Dm644 -t "$app/lib/openparsec/qml" apps/control/qml/*.qml
install -Dm644 -t "$app/lib/openparsec/qml/icons" apps/control/qml/icons/*.svg
python3 scripts/qt-runtime.py "$app/lib/qt" "${OPEN_PARSEC_WHEELS:-$HOME/.cache/open-parsec/wheels}"
install -Dm644 -t "$app/share/licenses/$id" packaging/flatpak/LGPL-3.0.txt packaging/flatpak/Qt-NOTICE.md
install -m644 apps/control/assets/openparsec.png "$app/lib/openparsec/assets/"
install -Dm644 -t "$app/share/licenses/$id" LICENSE UPSTREAM.md packaging/native/*-LICENSE.txt apps/control/assets/NOTICE.md apps/control/assets/LICENSE.GPL-3.0
cat > "$app/bin/open-parsec-panel" <<'LAUNCH'
#!/bin/sh
export PYTHONPATH=/app/lib/qt QT_QUICK_BACKEND=software
unset QT_PLUGIN_PATH QML2_IMPORT_PATH QML_IMPORT_PATH
exec /usr/bin/python3 -B /app/lib/openparsec/desktop_app.py
LAUNCH
chmod 755 "$app/bin/open-parsec-panel"
install -Dm644 -t "$app/share/applications" "packaging/flatpak/$id.desktop"
install -Dm644 -t "$app/share/metainfo" "packaging/flatpak/$id.metainfo.xml"
install -Dm644 apps/control/assets/openparsec.png "$app/share/icons/hicolor/384x384/apps/$id.png"
python3 scripts/bundle-host.py "$app/libexec"
flatpak build-finish --command=open-parsec-panel --socket=wayland --talk-name=org.kde.StatusNotifierWatcher \
    --talk-name=org.freedesktop.Flatpak --talk-name="${id}Host" "$build"
flatpak build-export "$stage/repo" "$build" stable
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
    "$stage/repo" "dist/$id.flatpak" "$id" stable
(cd dist && sha256sum "$id.flatpak" > "$id.flatpak.sha256")
