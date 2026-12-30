# Arch and CachyOS package

For graphical setup, open the [release Flatpak](../docs/FLATPAK.md), choose **Set up Enhanced** and select **Show package**. The file manager opens the directory containing `open-parsec-0.4.0-3-x86_64.pkg.tar.zst`. Drag the package into [Octopi](https://github.com/aarnt/octopi/blob/master/src/mainwindow.cpp) or use a package manager’s local installation action. Avoid extracting the archive. Approve installation, return to the Flatpak and choose **Check again**, then **Configure host**. Select **Start hosting at boot** only if desired.

The package owns files under `/usr/lib/open-parsec`. Remove an existing `/opt/open-parsec` installation with its [original uninstaller](../docs/INSTALL.md#remove-the-application) before switching. Update the package separately from the Flatpak. Restart hosting and reopen the panel when it is safe to disconnect clients.

To remove Enhanced, sign out first if retiring this host. In the Flatpak choose **Host → Uninstall host**. If you installed the native package alone, run `open-parsec-setup --undo` before removing `open-parsec` in your package manager. The helper removes per-user integration and its optional password-free control rule. Native settings and saved credentials are preserved.

## Build from source

With base-devel installed, run these commands as an ordinary user from the repository root. The PKGBUILD copies the local checkout, rebuilds the shaders and runs the panel tests.

```sh
cd arch
makepkg -si
```

Return to the Flatpak to configure hosting, or run `open-parsec-setup --on-demand` as the desktop user for manual startup without the Flatpak. Use `open-parsec-setup` for boot hosting. The command-line helper asks before enabling password-free service controls.
