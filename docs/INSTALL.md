# Installation and troubleshooting

Install the [release Flatpak](FLATPAK.md) with Discover or GNOME Software. Open Parallax, install the native service and select **Enable direct capture**. Sign in and start hosting.

For a source installation, follow the [checkout and startup options](../GUIDE.md#install) in the graphical session of the user who will host. This installer needs sudo, systemd, Python 3 and stable Rust. On KDE, install the package providing `kscreen-doctor` for display mode changes. GNOME uses Mutter.

## Sign in

The independent Qt helper sends your email, password and optional two-factor code directly to the Parsec API. It uses masked input. This project does not provide a personal host OAuth integration. See the [desktop audit](DESKTOP-AUDIT.md) before entering credentials.

The system service requires administrator approval to save the session. The native helper migrates a previous plaintext session after verifying encryption. A newly saved session lives in `/etc/openparsec/session.cred`. A systemd drop-in loads it into the service. Preserve the host key if you require backup recovery, or sign in again on replacement hardware.

Before retiring the computer, sign out in **Access → Permissions**. Revocation requires a working Parsec connection. Removing the native package preserves the saved session.

## Upgrade an existing installation

For an existing installation under `/opt/open-parsec`, exit the tray application and run the source installer from the updated checkout. Use the same startup option you want after the upgrade. The installer preserves the host settings and reuses an existing session for the same owner. Reopen the desktop launcher, review **Screens** and **Settings**, and apply your choices. A user-local launcher may take precedence over the installed one until desktop setup runs.

For a Flatpak update, open the new bundle in your software manager. Update the native service separately through its package manager or **Settings → Hosting → Reinstall host**. If you installed the native host with an older Flatpak under `/opt/open-parsec`, use that version’s Host page to remove it before switching to a distribution package. The Flatpak sandbox cannot run the old archive uninstaller.

For an existing pacman installation, see the [Arch package](../arch/README.md). Keep only one native installation at a time.

## Fedora hardware encoding

Use `vainfo` to check whether the driver exposes H.264 or HEVC encoding. If the host reports no encoder for the selected codec on an AMD or Intel GPU, Fedora users with RPM Fusion configured can opt in to `./install.sh --freeworld`. This requests `mesa-va-drivers-freeworld.x86_64` and can be combined with `--on-demand`. Matching Mesa versions may delay driver updates. To revert, remove that package and run `sudo dnf distro-sync`.

## Audio and video

The desktop panel and graphical sign-in use Qt 6, PySide6, Qt Quick Controls and Qt SVG. Arch and Fedora use distribution packages. The Flatpak and DEB bundle Qt from wheels verified against the hashes in `scripts/qt-runtime.py`. The Ubuntu source installer uses a private runtime under `/opt/open-parsec/qt`. PyGObject handles D-Bus and desktop settings. GTK 3 remains a dependency of the GNOME clipboard service.

Per-app audio needs `pactl` and a PulseAudio-compatible session server. Select a physical output before enabling it. The panel creates `openparsec_mix` and loops it back to the physical output. Turn selection off and apply to restore whole-output capture. The on-demand panel also removes its mix when hosting stops.

For direct capture of HDR10/PQ desktops, the host reads the connector metadata, replays supported display color operations and maps highlights into the SDR stream. It uses the Wayland reference white where available, otherwise 203 nits. The curve works on linear RGB after conversion to BT.709. It leaves values up to 60% of reference white alone and compresses brighter values with a shared gain to preserve hue. The direct encoders share the same GPU conversion. Ten-bit HEVC is optional.

During a stream, look for `HDR (tone mapped)` in the service journal. If the host cannot read the connector color metadata, check the driver and capture output. This feature requires the native host from 0.2.0-12 or newer. It does not change display settings or send HDR metadata to the client.

For an accepted connection with no video, check for capture or conversion errors and verify that the selected display is awake. A synthetic encoder test exercises the GPU encoder separately from screen capture. KuraiKitsune’s quality and rate probes live under `crates/encode/examples` and `crates/host/examples`. The optional `LOWLAT_STREAM_DUMP` diagnostic writes encoded screen contents and an index to the configured host path. It is off by default.

## Diagnose without changing configuration

Check **Settings → Diagnostics** and **Settings → Log**. Verify the system service, desktop agent, active displays and remote input. A service configured for manual startup stays inactive until you start hosting.

The following optional commands apply to native installations.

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

If sign-in expired, choose **Access → Permissions → Sign in**. The native terminal alternative is `sudo open-parsec-login --install --no-start` to save a new session without starting an on-demand service.

## Remove the application

Sign out and choose **Settings → Hosting → Uninstall host**. Approve removal, then remove the Flatpak through your software manager. If you already removed the Flatpak, remove the `open-parsec` package through your software manager.

For the source installer, run these commands from your checkout.

```sh
systemctl --user disable --now open-parsec-session.service openparsec-clipboard.service
sudo sh scripts/uninstall-openparsec.sh
rm -f ~/.config/autostart/org.openparsec.Desktop.desktop
```

Settings and credentials remain in `/etc/openparsec` and `~/.config/openparsec`. To revoke the stored session, run `sudo open-parsec-login --logout` before removal.
