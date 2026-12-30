# Native packages

Open Parsec provides binary packages for x86-64 Ubuntu, Debian and Fedora desktops. The packages install the same Qt 6 panel, host daemon, session helper, D-Bus companion and Polkit tools. Installation does not sign in, configure a user, enable hosting or restart a running host.

## Install and activate

Use one installation method on a host. Remove an earlier installation under `/opt/open-parsec` from the Flatpak Host page or with its archive uninstaller before installing a native package. This preserves settings and the saved session.

Download the matching file and checksum from GitHub Releases, then verify it in the download directory with `sha256sum -c FILENAME.sha256`. Checksums detect file corruption. Only install packages from a trusted source.

* On Ubuntu 24.04 and newer or Debian 13, run `sudo apt install ./open-parsec_0.3.0-1_amd64.deb`. The package includes a private Qt runtime. Its PySide6 and Shiboken6 wheels are checked against pinned SHA-256 hashes at build time.
* On Fedora Workstation 44 and newer, run `sudo dnf install ./open-parsec-0.3.0-1.x86_64.rpm`. The package uses the distribution’s Qt and PySide6.
* On Arch, follow the [pacman instructions](https://github.com/DuncanTPerkins/Open-Parsec-for-Linux/blob/main/arch/README.md).

From a terminal in your Wayland desktop session, run `open-parsec-setup --on-demand` as your own user for manual hosting. Run `open-parsec-setup` for hosting at boot instead. Approve the system setup prompt and sign in using the graphical helper. Only enable password-free service control if you want it for this account. Open **Open Parsec** from the application menu.

## Updates and removal

Upgrade using the same package manager and a newer version of the package file. Quit and reopen the panel. To activate new server code, restart the service and user helper when it is safe to disconnect clients. Package files under `/usr/lib/open-parsec` belong to the system package manager.

Before removal, run `open-parsec-setup --undo` from the original desktop account to disable its services, autostart and optional Polkit rule. Then use `sudo apt remove open-parsec` or `sudo dnf remove open-parsec`. Settings and the saved host session are preserved. Sign out separately before removing the software if you plan to retire this host.

## Runtime and optional features

The host needs a Wayland session, a working systemd installation and Polkit authentication. Direct capture needs DRM/KMS and a Vulkan or EGL/OpenGL conversion path. Install the appropriate Vulkan, VA-API or NVIDIA drivers for the GPU. On Plasma, include the distribution package providing `kscreen-doctor`. wlroots mode changes need a compositor implementing output management and `wlr-randr`.

The packages recommend PipeWire, WirePlumber, its PulseAudio compatibility layer, XDG Desktop Portal, the PipeWire GStreamer plugin and Python GStreamer bindings, plus libei for attended input. Install the matching portal backend for the desktop. A minimal install which omits recommended packages can lack attended sharing and native audio utilities such as `pw-cat`. The [package workflow](../.github/workflows/package.yml) lists the exact packages used to test each distribution, including Fedora's [PySide6](https://packages.fedoraproject.org/pkgs/python-pyside6/python3-pyside6/), [PipeWire utilities](https://packages.fedoraproject.org/pkgs/pipewire/pipewire-utils/) and [GStreamer integration](https://packages.fedoraproject.org/pkgs/pipewire/pipewire-gstreamer/). FFmpeg is optional for synthetic hardware checks.

The software encoder uses OpenH264 built from source, with a dedicated worker and up to two pending pictures. Choose **Software** or `--encoder software` for 8-bit H.264 4:2:0. Even dimensions are required, from 16 pixels per side up to 3840 × 2160 in either orientation. The encoder caps requests at 60 FPS and 100 Mbit/s. High-resolution readback and encoding can add latency and consume considerable CPU time. Start with 1280 × 720 at 30 FPS. Hardware automatically selected by the host can fall back to software if H.264 encoder setup fails. An explicitly selected hardware encoder keeps its own error. Software encoding still needs a capture source. The attended portal path uses 1280 × 720 at 30 FPS and requires a screen-sharing grant.

## Build and verify

Build in a clean x86-64 Ubuntu 24.04 environment for the intended glibc baseline. Install Rust and Cargo, a C/C++ compiler, NASM for optimized OpenH264, Python 3, GNU tar, dpkg, rpm, cpio and the normal system build tools. Run these commands from the repository root as an ordinary user.

```sh
sh scripts/build-openparsec.sh release
scripts/build-native-package.sh deb
scripts/build-native-package.sh rpm
tests/native-packages.sh dist/*.deb dist/*.rpm
(cd dist && sha256sum -c *.sha256)
```

The builders package the release binaries already in `bin/`. Rebuild them after source changes. Set `OPEN_PARSEC_DIST` to change the output directory or `OPEN_PARSEC_WHEELS` to point at a prepopulated wheel cache. Missing wheels are fetched during the DEB build, then checked against the hashes in `scripts/qt-runtime.py`. No maintainer script downloads or executes an installer.

The manually dispatched packaging workflow produces separate Arch, archive, DEB and RPM artifacts. It checks root ownership and service paths before testing installations on Ubuntu 24.04, Debian 13 and Fedora 44. Package creation does not sign the artifacts or publish a release. Complete the [hardware and two-machine matrix](HARDWARE-MATRIX.md) separately.
