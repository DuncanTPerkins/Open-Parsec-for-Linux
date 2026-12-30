# Open Parsec for Linux

Host a Linux desktop for Parsec clients using direct DRM capture or the desktop sharing portal. The Qt 6 control panel uses PySide6 and QML on KDE Plasma and GNOME. Hosting uses a Parsec account. The panel manages incoming connections.

Install Open Parsec on the x86-64 Linux computer you want to control. Use a Parsec client on the other device.

This fork builds from the source in this checkout. The versioned tarballs at the repository root are historical upstream releases. Use the checkout for the combined features.

## Changes from cottarts 0.2.0

| Feature | [Original project 0.2.0](https://github.com/cottarts/Open-Parsec-for-Linux/tree/f6d1ab2783205b5a1372e0d8d72d70405910c8f8) | This fork 0.3.2 |
| --- | --- | --- |
| Installation | Ubuntu archive and terminal installer | Flatpak with a setup wizard. Optional native packages for Ubuntu, Debian, Fedora and Arch Linux. |
| Sign-in | Terminal prompts | Separate sign-in window with support for two-factor authentication. |
| Control panel | GTK with GNOME integration | Qt 6 on GNOME and KDE Plasma. The default theme matches the desktop. |
| Monitor selection | Fixed outputs for dual streaming (`DP-1` and `HDMI-A-1`) | Select up to two detected monitors. Pointer coordinates use the position and scale of each monitor. |
| Screen capture | Direct DRM capture | Direct DRM capture or PipeWire capture through the desktop portal on Wayland. |
| Video | Hardware H.264 and HEVC encoding | Hardware H.264 and HEVC or software H.264. Direct capture supports HDR-to-SDR tone mapping. |
| Audio | Desktop audio | Stream all desktop audio or select individual applications. |
| Remote access | View and disconnect clients | Approve connections, trust accounts and set input permissions for each client. |

## Install the 0.3.2 Flatpak

Open the [Flatpak prerelease](https://github.com/DuncanTPerkins/Open-Parsec-for-Linux/releases/tag/v0.3.2-1) in Discover or GNOME Software. Choose a hosting mode at first launch. Both setup paths are graphical.

- **Standard** runs inside the Flatpak. Sign in, start hosting and choose one or two monitors in the wizard. Audio, keyboard and pointer, text clipboard, remembered sharing and login startup are optional.
- **Enhanced** opens the bundled distribution package in your desktop installer. On CachyOS or Arch, drag the highlighted package into Octopi or use a compatible graphical package manager. Return to the Flatpak to configure the service, sign in and start hosting. Direct capture supports hosting from boot, two monitors and display controls.

The Flatpak no longer has general host-command permission. If the previous Flatpak installed an archive host under `/opt`, use its uninstaller before installing the Enhanced package. Read the [setup and upgrade guide](docs/FLATPAK.md).

The **!** in the title bar lists missing permissions and setup steps. Select it to open **Host setup** or **Screens**. In either portal mode, the desktop must grant separate monitor streams. Only the owner can receive the second stream.

## Video and connections

- **Screens** uses each selected monitor’s actual PipeWire dimensions in portal mode. Set native refresh or choose 15–240 FPS, bitrate and H.264 or HEVC. NVIDIA NVENC and VA-API can accelerate portal encoding. Software H.264 supports up to 4K60. Actual performance depends on the desktop, driver, encoder, network and client. See [encoding](docs/ENCODING.md) and [sharing permissions](docs/PORTAL.md).
- **Settings → Connection approval** can require approval even for the owner. Keep the panel running. Unanswered requests expire after 20 seconds. Trusting a connected account in **Sessions** allows all its devices to skip the prompt, subject to guest policy. Apply changes to activate them. Owner access stays automatic by default and guest access stays off.
- **Sessions** shows the last 64 connection events. **Dashboard** distinguishes service availability from Parsec connectivity and reports frame delivery, capture, encoding, network and audio metrics. See [diagnostics and policy](docs/TELEMETRY.md).
- **Settings → Sign out** revokes the host session and stops hosting. The native installer migrates saved sessions to a machine-bound encrypted systemd credential. See [service privileges](docs/PRIVILEGES.md) and [upgrade instructions](docs/INSTALL.md).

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
| `./install.sh --on-demand` | Start hosting with **Start** in the panel. **Stop** and **Quit** stop hosting. Closing the window keeps the tray available. |

The source installer uses sudo for packages and system files, installs under `/opt/open-parsec`, and lets the active local installer account control the service through Polkit. First-time sign-in opens a separate native window. It sends the password and optional 2FA code to Parsec and asks for administrator approval to store a session. This unofficial helper still handles the password. Arch users can also build a [pacman package](arch/README.md). See [installation, upgrades and troubleshooting](docs/INSTALL.md).

## Use the panel

The Flatpak and native installation use the same desktop panel. **Settings → Appearance → Follow the system** is the default. It tracks light and dark mode, desktop accents and high contrast through the desktop settings portal. Plasma can also supply custom palette colours. Light, Dark and Open Parsec purple are available as overrides. Existing profiles and language choices are preserved.

- **Settings → System tray** lets you minimize to the tray and choose separately whether closing the window keeps the panel running. Hover over the icon for live stream and encoder information. Click to open the panel or right-click to restart the host, switch profiles or quit. With on-demand hosting, **Quit** stops the host.
- **Screens** lists all connected displays, including disabled ports. Select up to two active outputs and set resolution, refresh rate, stream FPS, bitrate and codec. The panel refreshes on hotplug. Use **Reload screens** to refresh manually. Plasma uses KScreen, GNOME uses Mutter and compatible Wayland compositors can use wlr-randr.
- **Audio** supports whole-output capture through native PipeWire with pw-cat and WirePlumber. Selected applications use a private PulseAudio or PipeWire Pulse mix. Start playback, enable selection, choose the apps and press **Apply**. Refresh the list when playback streams change. The physical output still plays the selected apps locally.
- **Sessions** offers keyboard, mouse and gamepad controls per client. The default allows one connection from the owner account. Enabling guests allows eligible accounts to request access. Set the limit from 1 to 16.
- **Profiles** saves stream settings and optionally display modes. Applying host settings restarts an active session and disconnects clients.
- **Settings** includes account sign-in, theme, color range, clipboard and video hardware. Select Automatic, NVIDIA NVENC, VA-API or Software H.264. The OpenH264 fallback supports up to 60 FPS and 100 Mbit/s. Use **Test video hardware** or `open-parsec test-hardware` with FFmpeg installed. NVDEC is a local decoder diagnostic. The native panel also offers Wi-Fi control and a pacman updater.

**Leave HDR enabled on your monitor.** On detected HDR10/PQ displays the host automatically tone maps the stream to SDR. Highlights roll off gradually, leaving more detail in bright scenes. SDR displays pass through unchanged. To prioritize bright desktop whites, turn off **Settings → Video hardware → HDR tone mapping**. This switches the stream back to clipping highlights at SDR white. Actual capture and encoding depend on the graphics driver. See [client decoder compatibility](docs/CLIENT-COMPATIBILITY.md).

## Build and test

```sh
sh scripts/build-openparsec.sh release
cargo test --locked --release --workspace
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

The Tanju42 and btquan branch tips were already in the upstream history at integration time. See [Lowlat architecture](README.lowlat.md), [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).

## Licenses

Host and Linux application code use the [MIT](LICENSE), with [upstream attribution and pinned commit](UPSTREAM.md). The unchanged iPadOS OpenParsec logo has a separate [GPL-3.0 notice](docs/LOGO-NOTICE.md) and [license](docs/LICENSE.GPL-3.0).

The software encoder bundles [OpenH264](packaging/native/OpenH264-LICENSE.txt) and its [Rust bindings](packaging/native/openh264-rs-LICENSE.txt).

This project is independent of Parsec/Unity, Lowlat and the iPadOS client maintainers. Compatibility with Parsec services is not guaranteed.
