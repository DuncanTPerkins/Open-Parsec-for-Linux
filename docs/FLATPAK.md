# Install Parallax from a Flatpak

Download **io.github.DuncanTPerkins.OpenParsec.flatpak** from the [latest release](https://github.com/DuncanTPerkins/Parallax/releases/latest). Open it in Discover or GNOME Software on an x86-64 Wayland desktop.

The Flatpak includes the control panel and [native installers](DISTRIBUTION.md). Hosting requires a system service. It captures displays directly and can send keyboard and mouse input without a screen picker.

## Set up the host

1. Open Parallax. Choose **Install host** and approve the system prompt. Your package manager installs the host and its dependencies.
2. Leave **Start hosting at boot** off for manual startup. Turn it on to allow connections before login. Choose **Enable direct capture** and approve access for your account.
3. Choose **Sign in**, then **Start host**.
4. Select your displays in **Stream → Screens**. Connect from another computer using a Parsec client.

Guest access is off by default. To require approval for each untrusted connection, enable **Access → Permissions → Ask before accepting connections**. Keep the panel open to answer requests.

## Upgrade

Stop hosting, quit Parallax from the tray and update the Flatpak. Keep its data. Reopen Parallax and choose **Settings → Hosting → Reinstall host** to update the native service.

- Existing direct capture installations keep their sign-in and settings.
- If you used the desktop screen picker, [set up direct capture](PORTAL.md) once. Saved sharing permissions do not authorize system-wide capture.
- If you installed an archive in `/opt/open-parsec`, use **Host → Uninstall host** in the [older Flatpak](https://github.com/DuncanTPerkins/Parallax/releases/tag/v0.3.0-1) before installing a distribution package.

## Check or remove the host

Use **Settings → Diagnostics** to check the service, active displays, audio and input device. Check **Settings → Log** for connection or encoder errors. See [troubleshooting](INSTALL.md).

Removing the Flatpak leaves the service installed. To revoke the saved session, select **Access → Permissions → Sign out**. Then choose **Settings → Hosting → Uninstall host** and approve removal. The Flatpak returns to setup.

## Flatpak permissions

The Flatpak can run commands as your desktop user through `org.freedesktop.Flatpak`. Setup uses this permission to verify the included package, launch the system package manager with Polkit and reload the desktop agent. Only install a Flatpak you trust. The [native service](PRIVILEGES.md) handles capture, encoding, audio, remote input and network connections.
