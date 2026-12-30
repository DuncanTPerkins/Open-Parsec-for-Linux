#!/bin/sh
# Interactive installer for an extracted Linux x86_64 release or source checkout.
set -eu
cd "$(dirname "$0")"
on_demand=0
check=0
freeworld=0
for arg in "$@"; do
    case "$arg" in
        --on-demand) on_demand=1 ;;
        --check) check=1 ;;
        --freeworld) freeworld=1 ;;
        *) echo 'Usage: ./install.sh [--check] [--on-demand] [--freeworld]' >&2; exit 2 ;;
    esac
done
[ "$(id -u)" != 0 ] || { echo 'Run this as your normal desktop user, not with sudo.' >&2; exit 2; }
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo 'This installer supports Linux x86_64 only.' >&2; exit 2; }
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in
    ubuntu:24.*|ubuntu:25.*|ubuntu:26.*) distro=ubuntu; pkg=apt-get ;;
    fedora:*) distro=fedora; pkg=dnf ;;
    *)
        case " $ID ${ID_LIKE:-} " in
            *" arch "*) distro=arch; pkg=pacman ;;
            *) echo 'Supported distributions: Ubuntu 24–26, Fedora and Arch Linux derivatives.' >&2; exit 2 ;;
        esac ;;
esac
for cmd in sudo "$pkg" systemctl python3; do command -v "$cmd" >/dev/null || { echo "Missing required command: $cmd" >&2; exit 2; }; done
[ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ] || { echo 'Run from a terminal in your graphical desktop session.' >&2; exit 2; }
if [ "$check" = 1 ]; then
    echo "Platform: $PRETTY_NAME / $(uname -m)"
    command -v cargo >/dev/null || echo 'Install stable Rust and Cargo before building.'
    if [ "$distro" = arch ]; then
        pacman -T python-gobject gtk3 pyside6 qt6-declarative qt6-svg libpulse polkit libkscreen || true
    fi
    echo 'Preflight passed. No changes made.'; exit 0
fi
command -v cargo >/dev/null || { echo 'Install stable Rust and Cargo first.' >&2; exit 2; }
printf '\nOpen Parsec setup\nDependencies, application launcher and hosting will be installed.\nDrivers, display modes and desktop automatic login are not changed.\n\n'
sudo -v
if [ "$distro" = ubuntu ]; then
    sudo apt-get update
    sudo apt-get install -y pkexec polkitd pulseaudio-utils iw python3-gi gir1.2-gtk-3.0 libgl1 libdbus-1-3 libfontconfig1 libgssapi-krb5-2 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 desktop-file-utils libvulkan1 libegl1 libgbm1 libpulse0 libopus0 libssl3t64 ca-certificates xdg-desktop-portal libei1 pipewire-bin gstreamer1.0-pipewire gstreamer1.0-plugins-base gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 python3-gst-1.0 xterm
elif [ "$distro" = arch ]; then
    sudo pacman -S --needed base-devel pkgconf python python-gobject gtk3 pyside6 qt6-declarative qt6-svg \
        desktop-file-utils vulkan-icd-loader libglvnd mesa libpulse opus openssl ca-certificates \
        libva polkit libkscreen iw xdg-desktop-portal libei gst-plugin-pipewire gst-plugins-base gst-python
else
    sudo dnf install -y polkit pulseaudio-utils iw python3-gobject gtk3 python3-pyside6 qt6-qtdeclarative qt6-qtsvg desktop-file-utils vulkan-loader mesa-libEGL mesa-libgbm pulseaudio-libs opus openssl-libs ca-certificates xdg-desktop-portal libei pipewire-utils pipewire-gstreamer gstreamer1-plugins-base python3-gstreamer1
fi
if [ "$distro" = fedora ] && [ "$freeworld" = 1 ]; then
    # Optional: Fedora's stock Mesa does not always expose H.264/HEVC hardware
    # encoding on AMD/Intel GPUs (for example RDNA4, which offers AV1 encode
    # only); RPM Fusion's freeworld build adds those codecs. It provides only
    # the VA-API media driver, not the OpenGL/Vulkan drivers used by games.
    # See docs/INSTALL.md for the tradeoff and how to revert.
    echo 'Installing the optional freeworld VA-API driver for hardware H.264/HEVC encoding...'
    sudo dnf install -y mesa-va-drivers-freeworld.x86_64 || \
        echo 'warning: could not install mesa-va-drivers-freeworld; enable the RPM Fusion freeworld repository, or skip this optional step.' >&2
fi
case "$distro" in
    ubuntu) sudo apt-get install -y build-essential pkg-config ;;
    fedora) sudo dnf install -y @development-tools pkgconf-pkg-config ;;
esac
sh scripts/build-openparsec.sh release
sudo sh scripts/install-openparsec.sh
systemctl --user daemon-reload
sign_in_if_needed() {
    if sudo grep -qx "OPEN_PARSEC_OWNER_UID=$(id -u)" /etc/openparsec/settings.env &&
       { sudo test -s /etc/openparsec/session.cred || sudo grep -q '^KESSEL_SESSION=.' /etc/openparsec/session.env; }; then
        echo 'Using the saved host session. Use Settings to sign in again if needed.'
    else
        /usr/local/bin/open-parsec-login --gui --no-start
    fi
}
if [ "$on_demand" = 1 ]; then
    sudo systemctl disable --now open-parsecd.service
    systemctl --user disable --now open-parsec-session.service
    python3 scripts/setup-desktop.py --on-demand
    sign_in_if_needed
    echo 'Open the panel and choose Start to host.'
else
    systemctl --user enable open-parsec-session.service
    systemctl --user restart open-parsec-session.service
    python3 scripts/setup-desktop.py
    sign_in_if_needed
    sudo systemctl enable open-parsecd.service
    sudo systemctl restart open-parsecd.service
    python3 /opt/open-parsec/apps/control/desktop_app.py --background >/dev/null 2>&1 &
    echo 'Hosting enabled at boot. The panel starts at desktop login.'
fi
if [ "$distro" = fedora ] && [ "$freeworld" = 0 ]; then
    printf 'Optional: for hardware H.264/HEVC encoding on AMD/Intel GPUs, rerun with --freeworld\nor see docs/INSTALL.md. NVIDIA does not need this.\n'
fi
