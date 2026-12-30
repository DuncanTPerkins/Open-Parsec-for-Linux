# Arch package

Build this checkout on Arch or CachyOS with base-devel installed. The PKGBUILD copies the local source into the makepkg build tree, regenerates the shaders and runs the panel tests. Run the following commands from the repository root.

```sh
cd arch
makepkg -si
open-parsec-setup
```

Use `open-parsec-setup --on-demand` for manual hosting. Setup asks whether to enable password-free service controls for the active desktop user. Run `open-parsec-setup --undo` before `sudo pacman -R open-parsec` to remove the per-user integration.

The package owns files under `/usr/lib/open-parsec`. Remove an existing `/opt/open-parsec` installation using its [uninstaller](../docs/INSTALL.md#remove-the-application) before switching. To upgrade, rebuild from the updated checkout, then restart the active service and session helper. The panel updater uses packages named `open-parsec-VERSION-RELEASE-x86_64.pkg.tar.zst` with a matching `vVERSION-RELEASE` tag and asset digest from this fork.
