# OpenParsec

The official Parsec app on Linux can only connect to other computers. OpenParsec adds the missing part, **hosting**: connect to your Arch PC from Parsec on another device. It has a GTK control panel and supports KDE Plasma.

This is the Arch variant of [Open Parsec for Linux](https://github.com/cottarts/Open-Parsec-for-Linux), which is based on [Lowlat](https://github.com/nomi-san/lowlat). **On Ubuntu, use the original.** It is not the [iPad client](https://github.com/hugeBlack/OpenParsec) of the same name, whose logo it uses.

> **Status:** early. Hosting has been confirmed over a real connection on an AMD card with Plasma 6. On NVIDIA it connects, but H.265 video was smeared in the first test; a fix is in and not confirmed yet.

## Features

- **Hardware encoding:** H.264 or HEVC through VA-API or NVENC, captured with DRM and Vulkan.
- **One or two screens:** pick which screens to stream, each with its own FPS, bitrate and codec.
- **Plasma and GNOME:** switch display modes from the panel and share clipboard text.
- **Control panel:** live status, connected clients, profiles and a tray icon, in English or French.
- **Updates from the panel:** check for a new release and install it with one button.
- **Wi-Fi check:** the panel warns when Wi-Fi power saving is on and can turn it off.
- **Built from source:** a normal pacman package; the binaries bundled in the release archive are not used.

PipeWire capture and AV1 are not supported. You need a Parsec account.

## Install

You need an x86_64 PC with a working Vulkan driver and hardware encoder.

**Package:** download the newest `.pkg.tar.zst` from [Releases](https://github.com/Imdabossou/OpenParsec/releases), then in the folder you saved it to:

```sh
sudo pacman -U ./open-parsec-*-x86_64.pkg.tar.zst
open-parsec-setup
```

**Or build it yourself:**

```sh
sudo pacman -S --needed base-devel git
git clone https://github.com/Imdabossou/OpenParsec
cd OpenParsec/arch
makepkg -si
open-parsec-setup
```

Run `open-parsec-setup` from a terminal in your desktop session, as your normal user. The host service runs as root, because capturing the screen this way requires it.

See [installation and troubleshooting](docs/INSTALL.md) for removal, logs and desktop support, and the [packaging notes](arch/README.md) for what the Arch patch changes.

## Licence

Host and application code: [MIT](LICENSE), with [upstream attribution](UPSTREAM.md). The OpenParsec logo has a separate [GPL-3.0 notice](docs/LOGO-NOTICE.md) and [licence](docs/LICENSE.GPL-3.0). This project is independent of Parsec/Unity, Lowlat and the original Open Parsec for Linux maintainers. Parsec may change its services at any time.
