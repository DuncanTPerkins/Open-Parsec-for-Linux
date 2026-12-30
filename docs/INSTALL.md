# Installation and troubleshooting

Start with the [checkout and startup options](../README.md#install). Run the installer in the graphical session of the user who will host. The installer needs sudo, systemd, Python 3 and stable Rust. On KDE, install the package that provides `kscreen-doctor` for display mode changes. GNOME uses Mutter.

See the [Flatpak guide](FLATPAK.md) for the graphical installer, system checks and host removal.

## Sign in

On first use the native helper opens a masked sign-in window. This independent helper submits an email, password and optional two-factor code directly to the Parsec API. A system authorization dialog approves writing the returned session. No personal host OAuth integration is available. See the [desktop audit](DESKTOP-AUDIT.md) before entering credentials.

The native installer migrates the previous session when the machine can encrypt and verify it. Packages use the same migration during `open-parsec-setup`. A newly saved session lives in `/etc/openparsec/session.cred`. A root-only systemd drop-in loads it into the service. Preserve the host key if you require backup recovery, or sign in again on replacement hardware. **Settings → Sign out** requires a working Parsec connection for revocation. Removing the package preserves the credential.

## Upgrade an existing installation

For an existing installation under `/opt/open-parsec`, exit the tray application and run the source installer from the updated checkout. Use the same startup option you want after the upgrade. The installer preserves the host settings and reuses an existing session for the same owner. Reopen the desktop launcher, review **Screens** and **Settings**, and apply your choices. A user-local launcher may take precedence over the installed one until desktop setup runs.

For an existing pacman installation, rebuild and upgrade the [Arch package](../arch/README.md). Use one installation method at a time.

## Fedora hardware encoding

Use `vainfo` to check whether the driver exposes H.264 or HEVC encoding. If the host reports no encoder for the selected codec on an AMD or Intel GPU, Fedora users with RPM Fusion configured can opt in to `./install.sh --freeworld`. This requests `mesa-va-drivers-freeworld.x86_64` and can be combined with `--on-demand`. Matching Mesa versions may delay driver updates. To revert, remove that package and run `sudo dnf distro-sync`.

## Audio and video

The desktop panel and graphical sign-in use Qt 6, PySide6, Qt Quick Controls and Qt SVG. Arch and Fedora use distribution packages. Ubuntu setup downloads and verifies the two Qt wheels pinned in `scripts/qt-runtime.py` and installs them privately under `/opt/open-parsec/qt`. PyGObject handles D-Bus and desktop settings. GTK 3 remains a dependency of the GNOME clipboard service.

Per-app audio needs `pactl` and a PulseAudio-compatible session server. Select a physical output before enabling it. The panel creates `openparsec_mix` and loops it back to the physical output. Turn selection off and apply to restore whole-output capture. The on-demand panel also removes its mix when hosting stops.

For HDR10/PQ desktops, the host reads the connector metadata, replays supported display color operations and maps highlights into the SDR stream. It uses the Wayland reference white where available, otherwise 203 nits. The curve works on linear RGB after conversion to BT.709. It leaves values up to 60% of reference white alone and compresses brighter values with a shared gain to preserve hue. Both encoders use the same GPU conversion. Ten-bit HEVC is optional.

During a stream, look for `HDR (tone mapped)` in the service journal. If the host cannot read the connector color metadata, check the driver and capture output. This feature requires the native host from 0.2.0-12 or newer. It does not change display settings or send HDR metadata to the client.

For an accepted connection with no video, check for capture or conversion errors and verify that the selected display is awake. A synthetic encoder test exercises the GPU encoder separately from screen capture. KuraiKitsune’s quality and rate probes live under `crates/encode/examples` and `crates/host/examples`. The optional `LOWLAT_STREAM_DUMP` diagnostic writes encoded screen contents and an index to the configured host path. It is off by default.

## Diagnose without changing configuration

```sh
systemctl status open-parsecd.service --no-pager
systemctl --user status open-parsec-session.service --no-pager
open-parsec doctor
open-parsec test-hardware
```

Read recent service messages with the journal.

```sh
journalctl -u open-parsecd.service -n 100 --no-pager
journalctl --user -u open-parsec-session.service -n 100 --no-pager
```

Before sharing logs, remove tokens, account details, hostnames, IP addresses and personal paths. Never upload either session file or an unfiltered configuration directory.

The hardware test needs FFmpeg. It uses synthetic frames and checks each render node separately. A failed VA-API encode on an NVIDIA node is expected when the driver only supports decoding. Use Automatic or NVENC on that GPU.

If sign-in expired, choose **Settings → Sign in** or run `sudo open-parsec-login --install` from a terminal. This changes saved authentication; only do it when authentication is the problem. Use `--install --no-start` to sign in while leaving an on-demand service stopped.

## Remove the application

For the Flatpak installation, choose **Host → Uninstall host** before removing the Flatpak through your software manager. This preserves the session and settings.

For the source installer, run these commands from your checkout.

```sh
systemctl --user disable --now open-parsec-session.service openparsec-clipboard.service
sudo sh scripts/uninstall-openparsec.sh
rm -f ~/.config/autostart/org.openparsec.Desktop.desktop
```

Settings and credentials remain in `/etc/openparsec` and `~/.config/openparsec`. To revoke the stored session, run `sudo open-parsec-login --logout` before removal.
