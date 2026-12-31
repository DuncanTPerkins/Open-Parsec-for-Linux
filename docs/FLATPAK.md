# Install Parallax from a Flatpak

Download **io.github.DuncanTPerkins.OpenParsec.flatpak** from the [latest release](https://github.com/DuncanTPerkins/Parallax/releases/latest). Open it in Discover or GNOME Software on an x86-64 Wayland desktop.

The Flatpak includes the control panel and [native installers](DISTRIBUTION.md). Hosting requires a system service. It captures displays directly and can send keyboard and mouse input without a screen picker.

## Set up the host

1. Open Parallax and choose **Open installer**. Approve the package in your software manager. On [Arch or CachyOS](../arch/README.md), choose **Show package** and open the file with Octopi or Pamac.
2. Return to Parallax. Select **Check again** if the installer still appears.
3. Leave **Start hosting at boot** off for manual startup. Turn it on to allow connections before login. Select **Enable direct capture** and approve the system prompt.
4. Choose **Sign in**, then **Start host**. The sign-in helper sends your credentials to Parsec. The service stores the session as an encrypted systemd credential.
5. Select your displays in **Stream → Screens**. Connect from another computer using a Parsec client.

Guest access is off by default. To require approval for each untrusted connection, enable **Access → Permissions → Ask before accepting connections**. Keep the panel open to answer requests.

## Upgrade

Update the existing Flatpak and keep its data. Quit the previous panel from the tray and reopen it. Update the native package separately in your package manager or under **Settings → Hosting → Reinstall host**.

- Existing direct capture installations keep their sign-in and settings.
- If you used the desktop screen picker, [set up direct capture](PORTAL.md) once. Saved sharing permissions do not authorize system-wide capture.
- If you installed an archive in `/opt/open-parsec`, use **Host → Uninstall host** in the [older Flatpak](https://github.com/DuncanTPerkins/Parallax/releases/tag/v0.3.0-1) before installing a distribution package.

## Check or remove the host

Use **Settings → Diagnostics** to check the service, active displays, audio and input device. Check **Settings → Log** for connection or encoder errors. See [troubleshooting](INSTALL.md).

Removing the Flatpak leaves the service installed. To revoke the saved session, select **Access → Permissions → Sign out**. Then choose **Settings → Hosting → Uninstall host** and approve removal. The Flatpak returns to setup.

## Flatpak permissions

The panel uses Wayland, the tray watcher and the Parallax desktop agent. It uses desktop portals for appearance and opening the installer. The [native service](PRIVILEGES.md) handles capture, encoding, audio, remote input and network connections.
