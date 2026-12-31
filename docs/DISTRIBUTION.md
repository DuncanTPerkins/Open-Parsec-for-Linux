# Native packages

The Parallax package name is still `open-parsec`. Upgrade it in place. Existing service names, settings, and credentials stay in the same locations.

Parallax requires a native system service for direct display capture and remote input. The [Flatpak](FLATPAK.md) includes installers for the distributions below.

## Install the host

1. Open Parallax. Choose **Open installer** or **Show package**. The Flatpak checks the matching package against its bundled SHA-256 digest.
2. Open the package in a local package manager. Verify the name and source, then approve installation.
3. Return to Parallax and choose **Check again** if needed. Select **Start hosting at boot** only if you want connections before login. Select **Enable direct capture**, approve the request, sign in and choose **Start host**.

| Host | Included package | Graphical installation |
| --- | --- | --- |
| Ubuntu 24.04 and newer, Debian 13 and newer | `open-parsec_0.4.0-5_amd64.deb` | Choose an installer supporting local Debian packages. This package includes the project's pinned Qt runtime. |
| Fedora Workstation and KDE 44 and newer | `open-parsec-0.4.0-5.x86_64.rpm` | Open in a software manager supporting local RPMs. Fedora provides the Qt runtime. |
| Arch Linux and compatible systems | `open-parsec-0.4.0-5-x86_64.pkg.tar.zst` | The file manager shows the package. Drag it onto [Octopi](https://github.com/aarnt/octopi/blob/master/src/mainwindow.cpp) or use the package manager's local install action. |

The [OpenURI portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.OpenURI.html) lets the app request a package chooser or reveal a local file. Only the system's installer can perform the installation. Some immutable systems, including Fedora Atomic desktops, do not accept these packages through a conventional installer. Hosting requires a supported system that can install the service.

You can also download the matching native package directly from a trusted release and open it in your software manager. It includes the Qt panel, host daemon, session helper, D-Bus companion and Polkit tools. Return to the Flatpak to configure the system service. If you use the native package alone, run `open-parsec-setup --on-demand` as your desktop user for manual startup or `open-parsec-setup` for boot hosting. A new package installation does not sign in or enable hosting by itself.

## Updates and removal

Use a single native installation method. If an older archive installation exists under `/opt/open-parsec`, remove that copy with its original uninstaller before installing the package. The previous Flatpak's Host page can remove its own legacy installation before upgrading. The new sandbox cannot remove legacy files directly.

Update the native host through the package manager or open the newer package supplied by a release Flatpak. Updating the Flatpak alone leaves the installed native service unchanged. Restart the service when it is safe to disconnect clients, then reopen the panel.

Sign out before retiring a computer. In the Flatpak, choose **Settings → Hosting → Uninstall host** and approve the administrator prompt to remove the distribution package. The installed companion invokes a fixed package-manager operation for `open-parsec`. The package manager owns the files under `/usr/lib/open-parsec`. The uninstaller preserves the settings and saved session. Removing just the Flatpak leaves the native package installed.

## Runtime and optional features

The host needs a Wayland session, a working systemd installation and Polkit authentication. Direct capture needs DRM/KMS and a Vulkan or EGL/OpenGL conversion path. Install the appropriate Vulkan, VA-API or NVIDIA drivers for the GPU. On Plasma, include the distribution package providing `kscreen-doctor`. wlroots mode changes need a compositor implementing output management and `wlr-randr`.

The packages recommend PipeWire, WirePlumber and the PulseAudio compatibility layer for desktop audio. See the [package workflow](../.github/workflows/package.yml) for the tested dependencies.

The software encoder uses OpenH264 built from source, with a dedicated worker and up to two pending pictures. Choose **Software** or `--encoder software` for 8-bit H.264 4:2:0. Even dimensions are required, from 16 pixels per side up to 3840 × 2160 in either orientation. The encoder caps requests at 60 FPS and 100 Mbit/s. High-resolution readback and encoding can add latency and consume considerable CPU time. Start with 1280 × 720 at 30 FPS. Hardware automatically selected by the host can fall back to software if H.264 encoder setup fails. An explicitly selected hardware encoder keeps its own error.

## Build and verify

Build in a clean x86-64 Ubuntu 24.04 environment for the intended glibc baseline. Install Git, Rust and Cargo, a C/C++ compiler, NASM for optimized OpenH264, Python 3.11 or later, GNU tar, dpkg, rpm, cpio and the normal system build tools. Run these commands from the repository root as an ordinary user.

```sh
sh scripts/build-openparsec.sh release
scripts/build-native-package.sh deb
scripts/build-native-package.sh rpm
tests/native-packages.sh dist/*.deb dist/*.rpm
(cd dist && sha256sum -c *.sha256)
```

The builders package the release binaries already in `bin/`. Rebuild them after source changes. Set `OPEN_PARSEC_DIST` to change the output directory or `OPEN_PARSEC_WHEELS` to point at a prepopulated wheel cache. Missing wheels are fetched during the DEB build, then checked against the hashes in `scripts/qt-runtime.py`. No maintainer script downloads or executes an installer.

The [release workflow](PUBLISH.md) checks package files and tests installation on Ubuntu, Debian and Fedora. It builds a Flatpak with the three matching packages and compares their contents with the original artifacts.

For a local release build, place all three matching native packages and their `.sha256` files in `dist/` or point `OPEN_PARSEC_PACKAGES` at their directory. With the GNOME Platform 51 runtime installed, run `sh scripts/build-flatpak.sh`.
