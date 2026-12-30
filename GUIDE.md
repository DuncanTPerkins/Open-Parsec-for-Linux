# Open Parsec for Linux guide

## Install

For Ubuntu, Debian and Fedora, see the [native package guide](docs/DISTRIBUTION.md). Arch users can install the [pacman package](arch/README.md). Choose one host installation method.

For a native source installation without Flatpak, follow these steps.

Use an x86_64 Linux desktop with systemd, a recent stable Rust toolchain and a C++ compiler. Direct mode requires a compatible GPU and Vulkan or OpenGL for conversion. Run these commands as the desktop user in a graphical session.

```sh
git clone https://github.com/DuncanTPerkins/Open-Parsec-for-Linux.git
cd Open-Parsec-for-Linux
./install.sh --check
```

On Ubuntu 24–26, Fedora, Arch or an Arch derivative such as CachyOS, choose one startup mode.

| Command | Hosting behavior |
| --- | --- |
| `./install.sh` | Start the service at boot and the tray at desktop login. Quitting the panel leaves the service running. |
| `./install.sh --on-demand` | Start hosting with **Start hosting** on Home. **Stop hosting** and **Quit** stop hosting. Closing the window keeps the tray available. |

The source installer uses sudo for packages and system files, installs under `/opt/open-parsec`, and lets the active local installer account control the service through Polkit. First-time sign-in opens a separate native window. It sends the password and optional 2FA code to Parsec and asks for administrator approval to store a session. This unofficial helper still handles the password. Arch users can also build a [pacman package](arch/README.md). See [installation, upgrades and troubleshooting](docs/INSTALL.md).

## Use the panel

The Flatpak and native installation use the same Qt panel.

- **Home** shows whether the host is ready. Approve or deny requests, disconnect a client or stop sharing here. Open the menu to restart hosting.
- **Stream** groups screens, profiles and audio. Set FPS, bitrate and codec for each screen. Load a profile to preview the settings, then select **Apply**. Applying changes restarts a running host. Direct capture can also save configurable display modes.
- **Access** contains sign-in, screen sharing, clipboard, guest approval and trusted accounts. **Sessions** lists connected clients and available input controls. Guest access starts disabled.
- **Settings** controls appearance, language, tray behavior and startup. The panel follows the system theme by default. Language changes take effect on the next launch. Select **Hosting** to manage the installation or **Diagnostics** to check the host and recent connection events. **Log** shows the full host log.

With an active client, **Home → Details** shows measurements for each available stage. **DMA-BUF active** means the encoder accepted a GPU buffer. **DMA-BUF available** means the portal offered one. See [stream measurements](docs/TELEMETRY.md).

**Stream → Screens** shows the current display mode in Hz where available. Native FPS follows the display. The measured frame rate appears on Home. On Plasma, an interactive portal share can switch a uniquely matched monitor to a supported client resolution. The host attempts to restore its previous mode after disconnect. See [portal requirements](docs/PORTAL.md).

For application audio, enable desktop audio in **Access**. Select **Stream → Audio → Stream only selected applications**, apply the change, then select apps while they play. The mix uses PulseAudio or PipeWire Pulse.

Hover over the tray icon for connection and stream information. Right-click for host controls, profiles and **Quit**. Quitting stops on-demand hosting.

**Leave HDR enabled on your monitor.** On detected HDR10/PQ displays the host automatically tone maps the stream to SDR. Highlights roll off gradually, leaving more detail in bright scenes. SDR displays pass through unchanged. To prioritize bright desktop whites, turn off **Stream → Screens → Video hardware → HDR tone mapping**. This switches the stream back to clipping highlights at SDR white. Actual capture and encoding depend on the graphics driver. See [client decoder compatibility](docs/CLIENT-COMPATIBILITY.md).

## Build and test

```sh
sh scripts/build-openparsec.sh release
cargo test --locked --release --workspace --lib --bins
python3 -m unittest discover -s tests/openparsec
python3 -m unittest discover -s tests
PYTHONPATH=apps/control python3 tests/qt/smoke.py
python3 tests/qt/login.py
```

Desktop integration uses PyGObject for D-Bus and settings. The two Qt tests require PySide6 with Qt Quick Controls and Qt SVG. They run offscreen with a simulated host and account. The separate GNOME clipboard service still uses GTK 3. For shader edits, run `bash scripts/build-shaders.sh` with glslang and SPIR-V tools and commit the generated shaders. The native panel starts with `python3 apps/control/desktop_app.py`. The optional local web panel starts with `./open-parsec web --port 47990` and uses the PIN displayed in the terminal.

## Source history

| Source | Integrated work |
| --- | --- |
| [cottarts 0.2.0](https://github.com/cottarts/Open-Parsec-for-Linux/commit/f6d1ab2783205b5a1372e0d8d72d70405910c8f8) | Dual streams, profiles, GTK and GNOME integration |
| [Imdabossou](https://github.com/Imdabossou/OpenParsec/commit/85a486156ff20510a37832a1e3fa8e1c954e23e7) | Plasma display and clipboard support, theme, HDR conversion, additional pixel formats, Arch packaging, update and Wi-Fi controls |
| [JGaed](https://github.com/JGaed/Open-Parsec-for-Linux/commit/d4ef708648b2dbce837697cdaee9fa6d4dd12c61) | Per-app audio, guest capacity, input permissions, Fedora and on-demand hosting |
| [KuraiKitsune](https://github.com/KuraiKitsune/Open-Parsec-for-Linux/commit/cb98875169fcc6edb199b3c66dd9297539635c92) | NVENC reference and buffer changes, rate control, diagnostic probes and Arch installer |

The Tanju42 and btquan branch tips were already in the cottarts history at integration time. See [Lowlat architecture](README.lowlat.md), [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).

## Licenses

Host and Linux application code use the [MIT](LICENSE), with [upstream attribution and pinned commit](UPSTREAM.md). The [previous icon](docs/LOGO-NOTICE.md) has a separate [GPL-3.0 license](docs/LICENSE.GPL-3.0).

The software encoder bundles [OpenH264](packaging/native/OpenH264-LICENSE.txt) and its [Rust bindings](packaging/native/openh264-rs-LICENSE.txt).

This project is independent of Parsec/Unity, Lowlat and the iPadOS client maintainers. Compatibility with Parsec services is not guaranteed.
