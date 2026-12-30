#!/bin/sh
# Build the attended host and optional graphical native installer handoff.
set -eu
cd "$(dirname "$0")/.."
case ${1:-} in
    '') enhanced=yes ;;
    --standalone-only) enhanced=no ;;
    *) echo "Usage: $0 [--standalone-only]" >&2; exit 2 ;;
esac
id=io.github.DuncanTPerkins.OpenParsec
runtime=org.gnome.Platform
branch=51
out=${OPEN_PARSEC_DIST:-dist}
[ "$(uname -m)" = x86_64 ] && [ -x bin/open-parsecd ] && [ -x bin/open-parsec-probe ] || {
    echo 'Run sh scripts/build-openparsec.sh release on x86-64 first.' >&2
    exit 1
}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
build=$stage/build
app=$build/files
control=$app/lib/openparsec
mkdir -p "$out"
flatpak build-init "$build" "$id" "$runtime" "$runtime" "$branch"
if [ "$enhanced" = yes ]; then
    python3 -B scripts/stage-native-packages.py "${OPEN_PARSEC_PACKAGES:-$out}" "$app/share/$id/packages"
fi
install -Dm755 -t "$app/bin" bin/open-parsecd bin/open-parsec-probe
install -Dm644 -t "$control" apps/control/*.py apps/control/app.js apps/control/index.html apps/control/style.css
install -Dm644 scripts/open-parsec-login.py "$control/login.py"
install -Dm644 -t "$control/qml" apps/control/qml/*.qml
install -Dm644 -t "$control/qml/icons" apps/control/qml/icons/*.svg
python3 -B scripts/qt-runtime.py "$app/lib/qt" "${OPEN_PARSEC_WHEELS:-$HOME/.cache/open-parsec/wheels}"
install -Dm644 -t "$app/share/licenses/$id" packaging/flatpak/LGPL-3.0.txt packaging/flatpak/Qt-NOTICE.md
install -Dm644 -t "$control/assets" apps/control/assets/*.png
install -Dm644 -t "$app/share/licenses/$id" LICENSE UPSTREAM.md packaging/native/*-LICENSE.txt apps/control/assets/NOTICE.md apps/control/assets/LICENSE.GPL-3.0
cat > "$app/bin/open-parsec-panel" <<'LAUNCH'
#!/bin/sh
export PYTHONPATH=/app/lib/qt QT_QUICK_BACKEND=software
unset QT_PLUGIN_PATH QML2_IMPORT_PATH QML_IMPORT_PATH
exec /usr/bin/python3 -B /app/lib/openparsec/desktop_app.py "$@"
LAUNCH
chmod 755 "$app/bin/open-parsec-panel"
install -Dm644 -t "$app/share/applications" "packaging/flatpak/$id.desktop"
install -Dm644 -t "$app/share/metainfo" "packaging/flatpak/$id.metainfo.xml"
install -Dm644 apps/control/assets/openparsec.png "$app/share/icons/hicolor/384x384/apps/$id.png"

# Test against the deployed Platform and extensions instead of the build machine.
flatpak build --runtime --readonly --unshare=network --nodevice=all \
    --env=PYTHONPATH=/app/lib/qt:/app/lib/openparsec --env=XDG_CACHE_HOME=/tmp/cache \
    "$build" python3 -B - < packaging/flatpak/check-runtime.py
flatpak build-finish --command=open-parsec-panel --socket=wayland --share=network \
    --socket=pulseaudio --device=dri --talk-name=org.kde.StatusNotifierWatcher \
    --talk-name="${id}Host" "$build"
flatpak build-export "$stage/repo" "$build" stable
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
    "$stage/repo" "$out/$id.flatpak" "$id" stable
(cd "$out" && sha256sum "$id.flatpak" > "$id.flatpak.sha256")
