# Arch package 0.2.0-9 — 2026-12-28

- The panel follows the system's colours: the Plasma colour scheme with its accent, or the GTK theme on other desktops, light or dark. It changes with them while open. The purple look is still there under Settings → Colours.

# Arch package 0.2.0-8 — 2026-12-28

- The bitrate is no longer limited to 100 Mbit/s: any value from 1 to 2000 works, with suggested values and a warning above 100.
- NVIDIA: a high bitrate is now really used. Each frame was held to a fixed size, about 46 Mbit/s at 60 FPS and 127 at 165, whatever the panel said.
- Black on an HDR desktop is sent as black. It was sent as the screen's own darkest level, which showed as dark grey.
- New switch "Full colour range" in Settings, off by default, for Parsec apps that still show black as grey.
- Opening the panel replaces an older or frozen one that is still running, instead of waking it.

# Arch package 0.2.0-7 — 2026-12-28

- The panel can update Open Parsec from its GitHub releases: Settings → Updates. It checks only when asked, verifies the package's checksum, name and version, installs it with pacman and restarts the services. It always asks for a password.
- The panel says when Wi-Fi power saving is on, which can freeze the stream for a moment, and can turn it off for every Wi-Fi network. This needs NetworkManager.
- `iw` is a new dependency.

# Arch package 0.2.0-6 — 2026-12-28

- NVIDIA: limit the encoder to one reference picture, to address smeared, broken H.265 video seen on the first NVIDIA test. Not confirmed on NVIDIA hardware yet. AMD and Intel are unchanged.

The approach comes from [lowlat](https://github.com/nomi-san/lowlat) (`601568fa`).

# Arch package 0.2.0-5 — 2026-12-28

- Fix washed-out colours when HDR or wide color gamut is on in Plasma. The host now converts the picture and the pointer to SDR, using the desktop's own SDR brightness setting. Highlights brighter than SDR white are brought down to it.
- The automatic main screen is now the primary one chosen in Plasma. Desktops that do not name one still use the screen at the top left.
- Streaming a second screen is off until you turn it on. Saved settings are kept.

# Arch package 0.2.0-4 — 2026-12-28

- Fix connections with working input but no video. The host rejected some of the pixel formats Plasma picks: ten-bit with red and blue swapped, and sixteen-bit, which "Prefer color accuracy" uses. Plasma's choice between two equal ten-bit formats is arbitrary, so this affected some computers and not others.
- Fix a black picture from compressed screen buffers on AMD.
- The log names a pixel format it cannot read, and no longer reports that screen as switched off.

The ten-bit and sixteen-bit integer support and the clearer log messages come from [lowlat](https://github.com/nomi-san/lowlat) (`c94cb8cb`, `129c3055`, `8adda556`, `9abbec85`, `23e0120c`).

# Arch package 0.2.0-3 — 2026-12-28

- First downloadable package, on the Releases page.
- The original project's Ubuntu archives are no longer in this repository. The build downloads the 0.2.0 source itself.
- The official Parsec app is listed as an optional dependency, for connecting to other computers.

# Arch package 0.2.0-2 — 2026-12-22

- The panel and the host now agree on the automatic main screen: the one at the top left of the desktop.
- A second screen that is plugged in later, or swapped with the main one, is offered for streaming again.
- Setup recovers from a failed run, handles a change of user, and no longer stops when `uinput` cannot be loaded after a kernel update.
- Cancelling the password prompt no longer opens a terminal, and there is more time to type the password. The prompt is in English, or French on French systems.
- Custom modes use the connected monitor's own EDID after monitors are swapped.
- The web panel unlocks again and keeps the settings it does not show.

# Arch package 0.2.0-1 — 2026-12-18

- First Arch Linux package, built from source, with KDE Plasma support and screen selection. See the [packaging notes](arch/README.md).

The entries below are from the original project.

# 0.2.0 — 2026-12-17

## Dual displays and AltGr support

- Stream a second display with separate frame rate, bitrate and codec settings. HEVC on the second stream requires client support.
- Switch between profiles and monitor sessions in the English or French GTK interface.
- Apply settings and manage the service through Polkit from the active local installer account. Applying settings interrupts existing sessions.
- Fix AltGr input from Windows clients. Thanks to @Tanju42 for the diagnosis, patch and tests in [#1](https://github.com/cottarts/Open-Parsec-for-Linux/issues/1).

### Installation and limitations

Download **open-parsec-0.2.0-linux-x86_64.tar.gz** and **SHA256SUMS** together. Use the packaged archive instead of GitHub's automatic source snapshots. See the [installation guide](https://github.com/cottarts/Open-Parsec-for-Linux/blob/v0.2.0/README.md#install).

This experimental build targets Ubuntu x86_64 with GNOME. The two display controls assume DP-1 and HDMI-A-1 (HDMI-1 in Mutter). Use the single-screen profile on other layouts. Custom modes require driver support and reset on reboot. Intentional left Ctrl + right Alt can be interpreted as AltGr. The package combines the dual-display changes with the previous release's owner-only defaults. A complete remote session with this rebuilt package has not been independently verified.

For upgrades, keep local access available. Back up your settings, rerun the installer, then open Displays and apply your settings. Existing systemd overrides can take precedence over the installed service. The [previous release](https://github.com/cottarts/Open-Parsec-for-Linux/releases/tag/v0.1.1) remains available.

# 0.1.1 — 2026-10-13

This corrective release fixes empty/green video surfaces on older Intel GPUs and keeps the selected encoder when changing the host name.

- Query VAAPI surface-memory capabilities before importing converted frames. Use the legacy PRIME descriptor on drivers such as i965 that do not support PRIME_2; reject unsupported layouts rather than silently encoding an empty surface.
- Correct the DRM memory-type constants from libva's DRM headers.
- Add VAAPI to the encoder selector and configuration validation, preserve explicit encoder arguments, and default new configurations to automatic selection.
- Add regression tests for renaming a VAAPI host and automatic encoder selection.
- Allow the hardware capture test to select its conversion backend through LOWLAT_CONVERT. Log the first video header after encoder initialization for diagnosis.

## Validation and limits

Validated on Ubuntu 24.04 with Intel HD Graphics 4400 / i965: 30 encoder unit tests, 8 control-panel tests, and independent decoding of 400 real capture frames through each of Vulkan and OpenGL. A real Parsec client on Ubuntu 26.04 connected and the user confirmed working video after the fixes. Service restart was verified; a full machine reboot and a fresh-machine installation have not been validated for this release.

The Linux client needed FFmpeg 7 compatibility libraries. Its installed Parsec build required avcodec_close, which FFmpeg 8 removes. This is a client runtime issue; see CLIENT-COMPATIBILITY.md. The host archive does not install compatibility libraries on client computers.

The archive contains the Ubuntu 24.04 x86_64 host binaries and matching source, with existing license notices. EDID overrides, virtual-screen setup, credentials and user settings are excluded.
