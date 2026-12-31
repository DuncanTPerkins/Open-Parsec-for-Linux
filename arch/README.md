# Arch and CachyOS package

Open the [release Flatpak](../docs/FLATPAK.md) and choose **Install host**. Approve the system prompt for pacman. Then select **Enable direct capture** and approve access for your account.

The package owns files under `/usr/lib/open-parsec`. Remove an existing `/opt/open-parsec` installation with its [original uninstaller](../docs/INSTALL.md#remove-the-application) before switching. After updating the Flatpak, stop hosting and choose **Settings → Hosting → Reinstall host** to update the service.

To remove the system service, sign out first if retiring this host. In the Flatpak choose **Settings → Hosting → Uninstall host**. If you installed the native package alone, run `open-parsec-setup --undo` before removing `open-parsec` in your package manager. The helper removes per-user integration and its optional password-free control rule. Native settings and saved credentials are preserved.

## Build from source

With base-devel installed, run these commands as an ordinary user from the repository root. The PKGBUILD copies the local checkout, rebuilds the shaders and runs the panel tests.

```sh
cd arch
makepkg -si
```

Return to the Flatpak to configure hosting, or run `open-parsec-setup --on-demand` as the desktop user for manual startup without the Flatpak. Use `open-parsec-setup` for boot hosting. The command-line helper asks before enabling password-free service controls.
