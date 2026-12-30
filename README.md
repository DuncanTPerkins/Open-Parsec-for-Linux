# Open Parsec for Linux

Host a Linux desktop for Parsec clients using DRM/Vulkan capture, NVENC or VA-API encoding, and a GTK control panel for KDE Plasma and GNOME. Hosting uses a Parsec account. The panel manages incoming connections.

This fork builds from the source in this checkout. The versioned tarballs at the repository root are historical upstream releases. Use the checkout for the combined features.

## Install

Use an x86_64 Linux desktop with systemd, a Vulkan driver, a hardware H.264 or HEVC encoder and a recent stable Rust toolchain. Run these commands as the desktop user in a graphical session.

```sh
git clone https://github.com/DuncanTPerkins/Open-Parsec-for-Linux.git
cd Open-Parsec-for-Linux
./install.sh --check
```

On Ubuntu 24–26, Fedora, Arch or an Arch derivative such as CachyOS, choose one startup mode.

| Command | Hosting behavior |
| --- | --- |
| `./install.sh` | Start the service at boot and the tray at desktop login. Quitting the panel leaves the service running. |
| `./install.sh --on-demand` | Start hosting with **Start** in the panel. **Stop** and **Quit** stop hosting. Closing the window keeps the tray available. |

The source installer uses sudo for packages and system files, installs under `/opt/open-parsec`, and lets the active local installer account control the service through Polkit. Sign in from the terminal. Arch users can also build a [pacman package](arch/README.md). See [installation, upgrades and troubleshooting](docs/INSTALL.md).

## Use the panel

- **Screens** detects active displays, lets you select primary and secondary outputs and controls resolution, refresh rate, stream FPS, bitrate and codec. Use **Reload screens** after changing cables. Plasma uses KScreen and GNOME uses Mutter.
- **Audio** can stream selected applications through a private PulseAudio or PipeWire mix. Start playback, enable selection, choose the apps and press **Apply**. Refresh the list when playback streams change. The physical output still plays the selected apps locally.
- **Sessions** offers keyboard, mouse and gamepad controls per client. The default allows one connection from the owner account. Enabling guests allows eligible accounts to connect automatically. Set the limit from 1 to 16.
- **Profiles** saves stream settings and optionally display modes. Applying host settings restarts an active session and disconnects clients.
- **Settings** includes theme, colour range, Wi-Fi power saving and clipboard options. The package updater looks for compatible Arch packages published by this fork.

The host converts supported HDR desktop formats to SDR for streaming. Actual capture and encoding depend on the graphics driver. See [client decoder compatibility](docs/CLIENT-COMPATIBILITY.md).

## Build and test

```sh
sh scripts/build-openparsec.sh release
cargo test --locked --release --workspace
python3 -m unittest discover -s tests/openparsec
python3 -m unittest discover -s tests
```

The desktop tests use system Python with PyGObject and GTK 3. For shader edits, run `bash scripts/build-shaders.sh` with glslang and SPIR-V tools and commit the generated shaders. The native panel starts with `python3 apps/control/desktop_app.py`. The optional local web panel starts with `./open-parsec web --port 47990` and uses the PIN displayed in the terminal.

## Source history

| Source | Integrated work |
| --- | --- |
| [cottarts 0.2.0](https://github.com/cottarts/Open-Parsec-for-Linux/commit/f6d1ab2783205b5a1372e0d8d72d70405910c8f8) | Dual streams, profiles, GTK and GNOME integration |
| [Imdabossou](https://github.com/Imdabossou/OpenParsec/commit/85a486156ff20510a37832a1e3fa8e1c954e23e7) | Plasma display and clipboard support, theme, HDR conversion, additional pixel formats, Arch packaging, update and Wi-Fi controls |
| [JGaed](https://github.com/JGaed/Open-Parsec-for-Linux/commit/d4ef708648b2dbce837697cdaee9fa6d4dd12c61) | Per-app audio, guest capacity, input permissions, Fedora and on-demand hosting |
| [KuraiKitsune](https://github.com/KuraiKitsune/Open-Parsec-for-Linux/commit/cb98875169fcc6edb199b3c66dd9297539635c92) | NVENC reference and buffer changes, rate control, diagnostic probes and Arch installer |

The Tanju42 and btquan branch tips were already in the upstream history at integration time. See [Lowlat architecture](README.lowlat.md), [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).

## Licenses

Host and Linux application code use the [MIT](LICENSE), with [upstream attribution and pinned commit](UPSTREAM.md). The unchanged iPadOS OpenParsec logo has a separate [GPL-3.0 notice](docs/LOGO-NOTICE.md) and [license](docs/LICENSE.GPL-3.0).

This project is independent of Parsec/Unity, Lowlat and the iPadOS client maintainers. Compatibility with Parsec services is not guaranteed.
