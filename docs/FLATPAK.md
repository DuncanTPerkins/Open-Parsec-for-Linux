# Open Parsec Panel for Wayland

The [GitHub prerelease](https://github.com/DuncanTPerkins/Open-Parsec-for-Linux/releases/tag/v0.2.0-12) includes a Flatpak for the GTK panel and a matching native Linux host. Both run on the computer being shared. Keep the regular Parsec client on the connecting computer.

## Install the host first

The 0.2.0 upstream package predates the session companion. Upgrade the host even if the old panel already works. Close any running panel and disconnect clients before upgrading.

* **Existing source installation, Ubuntu, Fedora or Arch** — use the [source installer](../README.md#install) from this fork. Use the same startup mode when updating. You can also extract the release tarball and run its installer. The installer builds the native components from source with Cargo.
* **Fresh Arch or CachyOS installation** — download the matching pacman package and checksum. From the download directory, run the following commands as your desktop user.

```sh
sha256sum -c open-parsec-0.2.0-12-x86_64.pkg.tar.zst.sha256
sudo pacman -U ./open-parsec-0.2.0-12-x86_64.pkg.tar.zst
open-parsec-setup --on-demand
```

Keep one native installation method per PC. See the [Arch notes](../arch/README.md) before switching from an existing installation under `/opt`. Choose on-demand hosting when using the Flatpak as the main panel. Closing the Flatpak stops an on-demand host. With boot hosting the service continues after the panel closes and native setup also starts the tray at login.

## Install the panel

Download the Flatpak and its checksum from the same release. Use a Wayland desktop with Flatpak and the GNOME 51 runtime available. This works on KDE Plasma as well.

```sh
sha256sum -c io.github.DuncanTPerkins.OpenParsec.flatpak.sha256
flatpak install --user ./io.github.DuncanTPerkins.OpenParsec.flatpak
flatpak run io.github.DuncanTPerkins.OpenParsec
```

The bundle identifies Flathub as the runtime source. This is a GitHub distribution. To upgrade, install the newer bundle with `flatpak install --user --reinstall ./io.github.DuncanTPerkins.OpenParsec.flatpak` and update the native host as well.

Choose **Settings → Sign in** to launch the separate native helper. The desktop panel never receives passwords, 2FA codes or account sessions. The helper uses the existing unofficial password API. Only proceed if you trust the native installation. See the [desktop audit](DESKTOP-AUDIT.md) for details.

## HDR streaming

Update the native host and the panel together. The 0.2.0-12 host automatically tone maps detected PQ HDR displays to SDR, including with settings from older versions. Leave HDR enabled in the desktop settings. The optional **HDR tone mapping** switch in **Settings → Video hardware** affects only outgoing video. Disabling it restores the previous highlight clipping behavior. Applying changes restarts a running host.

## What runs where

| Component | Responsibilities |
| --- | --- |
| Flatpak | Dashboard, display selection and mode confirmation, streaming profiles, app audio selection, session controls, logs and hardware tests |
| Desktop companion | Desktop display APIs, audio routing, service operations, scoped diagnostics and verified local tray connection |
| Native system service | DRM capture, video encoding, guest connections and virtual input |

The Flatpak requests Wayland and access to `io.github.DuncanTPerkins.OpenParsecHost` on the session bus. The native service and companion are trusted. The panel can change the host through that interface. It has no direct network, input device, home directory, microphone or full session bus permission. The native UI retains custom EDID overrides, Wi-Fi changes, pacman updates and the tray. Profiles and appearance preferences live separately in each panel. Applied host settings are shared.

If the panel reports **Native host required**, check the native installation, then close and reopen the panel. The session bus activates the companion when needed. These checks do not start a stream.

```sh
flatpak info --user --show-permissions io.github.DuncanTPerkins.OpenParsec
test -f /usr/share/dbus-1/services/io.github.DuncanTPerkins.OpenParsecHost.service
systemctl status open-parsecd.service
```

To uninstall the panel, run `flatpak uninstall --user io.github.DuncanTPerkins.OpenParsec`. [Remove the native host](INSTALL.md#remove-the-application) separately if you want to stop hosting permanently.

## Build the bundle

From the checkout, with Flathub configured, run the following commands. The package uses the runtime's Python and GTK 3 bindings.

```sh
flatpak install --user flathub org.gnome.Platform//51
sh scripts/build-flatpak.sh
(cd dist && sha256sum -c *.flatpak.sha256)
```

The builder stages an explicit list of modules. It excludes the native companion, login script, system service and privileged helpers. CI validates the desktop and AppStream files, builds the bundle and inspects its permissions. See the [Flatpak bundle documentation](https://docs.flatpak.org/en/latest/single-file-bundles.html).
