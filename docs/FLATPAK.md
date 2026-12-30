# Open Parsec for Wayland

## Install from the desktop

1. On the computer you want to share, download **io.github.DuncanTPerkins.OpenParsec.flatpak** from the [GitHub prerelease](https://github.com/DuncanTPerkins/Open-Parsec-for-Linux/releases/tag/v0.2.0-15). Open it in Discover or GNOME Software and choose **Install**. Open **Open Parsec Panel**. Your other device still uses the regular Parsec client.
2. Review the setup screen. Leave **Start hosting at boot** off for manual hosting that stops when you quit the panel. Turn it on to keep hosting after closing the panel and to start at boot. Select **Install host** and confirm in your desktop’s administrator prompt. Setup installs missing dependencies from your distribution and the matching host from the bundle.
3. Choose **Sign in**. The separate native helper uses Parsec’s unofficial password API and sends credentials directly to Parsec. Approve saving the session on this PC. The panel can reuse a saved sign-in for the same Linux user.
4. Choose **Start host**. Wait for **Host connected**, review the local checks and open the dashboard. Try a connection from a second device to verify remote access.

This release targets x86-64 Wayland desktops running Arch Linux or derivatives such as CachyOS, Ubuntu 24–26 and conventional Fedora Workstation. You need a working GPU driver, systemd, Python 3, Flatpak, a graphical Polkit agent and pkexec. Install missing prerequisites through the distribution’s software manager. The bundle points to Flathub for the GNOME 51 runtime and works on KDE Plasma. Open Parsec itself is distributed here on GitHub.

## Desktop appearance

The panel and the separate native sign-in window use PySide6 and QML on both desktops. **Settings → Appearance → Follow the system** tracks light and dark mode and accent colours while the panel is open. If you chose a fixed colour scheme earlier, select **Follow the system** to resume automatic changes. The panel uses Qt Quick controls on both desktops. For a missing system preference, check that the desktop’s settings portal is running.

The Flatpak includes Qt 6 and uses the GNOME runtime for Python, GIO and shared libraries. Software rendering for the panel keeps its Wayland permissions unchanged. The native host still handles GPU capture and encoding. On Arch and Fedora the native sign-in helper uses distribution Qt packages. On Ubuntu the installer downloads SHA-256-pinned PySide6 Essentials and Shiboken6 wheels from PyPI into a private runtime under `/opt/open-parsec/qt`. This step requires network access.

## System tray

The icon appears automatically on desktops with a [StatusNotifier tray](https://docs.flatpak.org/en/latest/desktop-integration.html#statusnotifier). A gray dot means offline, blue means waiting, amber means connecting and green means connected. Hover for the current connection, video format, bitrate, encode time and network round-trip time. NVENC utilization is shown when the driver reports it. During a session the panel refreshes the figures every two seconds, including while hidden.

Click the icon to show the panel. Right-click for **Open app**, **Restart host**, start or stop, profiles, the Parsec client and **Quit**. Restarting the host disconnects clients. Quitting stops an on-demand host and leaves boot-time hosting running.

Open **Settings → System tray** to enable **Minimize to the system tray**. This also adds **Hide to tray** in the window header for desktops that handle minimize requests themselves. A separate option keeps the panel running when you close the window. Both are off by default in the Flatpak. If there is no tray, these options are disabled. On GNOME, enable a compatible AppIndicator extension. Some shells only show details in the menu.

## Permissions

**Only install a bundle you trust.** The panel requests Wayland, the session companion, access to `org.kde.StatusNotifierWatcher` for the tray icon, and `org.freedesktop.Flatpak`. The last permission enables [host commands](https://docs.flatpak.org/en/latest/flatpak-command-reference.html#flatpak-spawn) as your desktop user, even before the companion exists. Treat this app as having the same access as a native desktop app. The permission remains available after setup. Review the [desktop audit](DESKTOP-AUDIT.md).

The installer runs from the installed Flatpak deployment. It asks for [Polkit approval](https://polkit.pages.freedesktop.org/polkit/pkexec.1.html) for installation, replacement or removal. The payload contains the binaries, files and helpers for this version. It is checked against a SHA-256 digest embedded in the installer. This detects mismatched files. It does not establish publisher identity. The installer adds the same local rule as the source installer. This allows the active local installer account to control the Open Parsec service and apply validated settings without another password.

The host runs outside Flatpak. It needs privileged DRM capture, encoding, virtual input and networking. The session helper provides desktop integration. The D-Bus companion handles the panel’s normal service and desktop requests. The Flatpak receives no login password or session token through the setup interface.

## Verify, update or remove

Open **Host → Check again** to check the installed host, companion version, system and user services, local connection, active displays, Wayland, audio socket and input device. An idle on-demand host can be healthy. **Test video hardware** runs synthetic H.264 and HEVC tests with host FFmpeg if installed. Check **Log** for service errors. These checks cannot establish whether a remote client can reach this PC.

* **Upgrade** by opening the newer Flatpak in your software manager. Quit any old panel, including the native tray icon, before updating. If the native host needs replacing, the panel offers **Update host**. The existing startup mode is preselected.
* **Reinstall host** restores the bundled files, helpers, permissions and services. It preserves your settings and saved session. Replacing a running host disconnects clients.
* **Uninstall host** stops hosting and removes the native installation, user service integration and local permissions. Settings, the saved session, distribution dependencies and the Flatpak remain. To also remove the panel, uninstall it from the software manager afterward. Removing the Flatpak alone leaves the native host installed. Removing host files does not revoke the Parsec session.
* **Pacman installations** stay under pacman’s control. Update or reinstall the package through the package manager. To switch to the bundled host, uninstall the native package from **Host** first. Setup refuses to mix the package and an installation under `/opt`.

For HDR displays, the host automatically tone maps HDR10/PQ to SDR while leaving the desktop in HDR. See **Settings → Video hardware → HDR tone mapping**.

## Build and test

The build downloads the pinned Qt wheels on first use. Set `OPEN_PARSEC_WHEELS` to a directory with the two files listed in `scripts/qt-runtime.py` for an offline Qt build.

From the checkout, with stable Rust, Python 3, Flatpak and the Flathub remote available, build the native binaries before bundling. The optional lifecycle test uses bubblewrap, disposable system directories and stand-ins for systemd and pacman. It never installs onto the running host.

```sh
sh scripts/build-openparsec.sh release
sh tests/flatpak-lifecycle.sh
flatpak install --user flathub org.gnome.Platform//51
sh scripts/build-flatpak.sh
(cd dist && sha256sum -c *.flatpak.sha256)
```

See the [Flatpak bundle documentation](https://docs.flatpak.org/en/latest/single-file-bundles.html).
