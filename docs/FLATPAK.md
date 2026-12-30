# Install Parallax from a Flatpak

Download **io.github.DuncanTPerkins.OpenParsec.flatpak** from the [latest release](https://github.com/DuncanTPerkins/Parallax/releases/latest). Open it with Discover or GNOME Software on an x86-64 Wayland desktop. Let the software manager install the runtime and graphics extensions.

**Upgrading from Open Parsec**

Choose **Update** in the same installation as before. Keep your app data. Parallax uses the same Flatpak ID, saved sign-in, settings, and screen permissions. Quit the old app from the tray and reopen it after the update. Older releases still appear as **Open Parsec**.

| | Standard | Enhanced |
| --- | --- | --- |
| Setup | Sign in and use the desktop sharing dialog | Approve the native package and service configuration, then sign in |
| Availability | During a graphical login, while the app runs | On demand or from boot with direct capture |
| Screens | Up to two monitors granted by the desktop | Up to two monitors, with display mode controls in direct capture |
| Input | Optional keyboard and pointer via RemoteDesktop and EIS | Direct mode uses the native input helper |
| Saved sign-in | Desktop secret storage where available | Encrypted systemd credential |

## Standard

1. Choose **Set up Standard**, then **Sign in**. The separate sign-in window sends the account details to Parsec. This unofficial app handles your password during authentication. It does not save it.
2. Review keyboard and mouse, desktop audio, clipboard and saved access. Select **Start and share**. If the host is running, select **Request access**. Approve the desktop dialog. If the desktop grants several monitors, confirm the main and optional second monitor and choose **Start sharing**.
3. Connect from another device. The owner is admitted automatically by default. Guest access starts disabled. Use **Access → Permissions → Connection approval** to require a decision for each untrusted connection.
4. For later sessions, select **Remember sharing permissions** before sharing. To start automatically, enable **Settings → Hosting → Start hosting at login** and approve the desktop request. The desktop can decline either permission. If secure session storage is unavailable, you can still sign in for the current run.

The [sharing guide](PORTAL.md) explains revocation, reconnects and temporary grants. **Stop sharing** ends capture. **Forget access** also clears the saved permission. **Quit** stops the Standard worker. Minimizing or hiding the app keeps it running.

## Enhanced

1. Choose **Set up Enhanced**. The Flatpak includes packages for supported [Debian, Ubuntu and Fedora releases](DISTRIBUTION.md) and [Arch derivatives](../arch/README.md). It verifies the matching package against the bundled checksum before opening it. Use a trusted release source.
2. Choose **Open installer** and a graphical package installer. On Arch or CachyOS choose **Show package** and drag the highlighted package onto Octopi or use a graphical package manager’s local package action. An archive viewer cannot install it. A compatible graphical package installer must be available. The distribution may need network access to resolve dependencies.
3. Return to the Flatpak. It waits for the desktop agent. **Check again** retries detection. Select **Start hosting at boot** if desired and choose **Configure host**. Approve the system prompt to assign hosting to your account.
4. Choose **Sign in**. For portal capture, enable **Use the desktop sharing dialog** and choose **Apply and start**. Review the same permissions as Standard. For direct capture, leave the toggle off and choose **Start host**. Review the checks under **Host**.

The native service, package and desktop agent remain installed when you remove the Flatpak. Use **Settings → Hosting → Uninstall host** first if you want to remove them. This stops hosting and retains settings and saved sign-in. Use **Settings → Sign out** first to revoke the session. Reinstallation opens the matching package in the desktop installer.

## Existing installations and switching

Stop hosting before changing modes under **Settings → Hosting**. If the old mode starts automatically, approve the prompt to disable it. Cancelling keeps the previous mode. Standard and Enhanced keep separate sign-ins and streaming settings. An older native agent can still offer basic controls. New sharing options require a matching worker and agent.

If you used the previous Flatpak to install an archive into **/opt/open-parsec**, first use its **Host → Uninstall host** before upgrading to the new package-based Enhanced installation. If you already upgraded, the [previous Flatpak](https://github.com/DuncanTPerkins/Parallax/releases/tag/v0.3.0-1) contains that uninstaller. The new sandbox has no universal host-command permission. Do not layer an archive and a distribution package on the same computer.

## Troubleshooting

- If Standard cannot read its settings, restore a backup or reset the host settings. Review the access policy before starting. The original file is kept separately.
- If sign-out reports an incomplete cleanup, follow the instructions for the desktop keyring or revoke the session in your Parsec account.

- **Access warning**. Select the warning in the title bar to check the host and request missing permissions. For Enhanced, update both the Flatpak and the native package.

- **No screen picker**. Check that the desktop has a running PipeWire session and the matching portal backend for GNOME or KDE Plasma. Permission support varies by desktop.
- **No video**. Select **Software H.264** in **Stream → Screens**, apply, and choose the screen again. See [video limits](ENCODING.md). Graphics drivers and hardware determine the achievable frame rate.
- **Cannot connect**. Check for an active share in Standard, then inspect **Home** and **Settings → Diagnostics**. A local worker connection does not guarantee a successful Parsec connection.
- **Installer is missing**. A development build made with `--standalone-only` has no native packages. Use the full release bundle.

## Permissions and builds

Flatpak grants the app Wayland, networking, the desktop audio socket, graphics devices, the tray watcher and the Parallax session agent. Audio capture uses the PulseAudio-compatible socket and is gated in the app. Screen selection, remote input, text clipboard, startup and installer handoff use desktop portals. System actions require the separately installed, narrowly scoped native helper. The app has no general command execution permission on the host and no unrestricted home or system-bus access.

For release builds, stage all three native packages and their SHA-256 files together in `dist/` before running `sh scripts/build-flatpak.sh`. The **Package native hosts** workflow does this after its native installation checks. The **Verify** workflow checks the same bundle, compares the embedded installers with the native packages and tests the worker and Qt panel offline.
