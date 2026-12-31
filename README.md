# Parallax

Parallax is a Linux remote desktop host based on [Lowlat](https://github.com/nomi-san/lowlat). Connect with a Parsec® client to view and control your desktop.

[Downloads](https://github.com/DuncanTPerkins/Parallax/releases) · [Guide](GUIDE.md) · [Credits and licenses](GUIDE.md#source-history)

## Comparison with Lowlat

| Feature | Lowlat | Parallax |
| --- | --- | --- |
| Linux interface | Command line and tray | Qt 6 on GNOME and KDE Plasma |
| Installation | Debian package or script | Flatpak with a native host installer, DEB, RPM or Arch package |
| Capture | Direct display capture | Direct display capture through a system service |
| Monitors | One output per stream | Up to two monitors per session |
| Encoding | Hardware H.264 and HEVC | Hardware H.264 and HEVC, plus software H.264 |
| Audio | Desktop audio | Desktop audio or selected applications |

## Screenshots

The dashboard shows a simulated session with two monitors.

![Parallax dashboard with stream performance, encoder and DMA-BUF status for both monitors](docs/screenshots/home.png)

| Display settings | Per-app audio |
| --- | --- |
| ![Resolution, frame rate, bitrate and codec controls](docs/screenshots/screens.png) | ![Audio sharing enabled for Music and Steam](docs/screenshots/audio.png) |

Parallax is independent of Unity Technologies and its affiliates. Parsec is a registered trademark of Unity Technologies or its affiliates.
