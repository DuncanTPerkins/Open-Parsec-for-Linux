# Contributing

This repository is the Arch Linux package. Problems that also happen on Ubuntu belong in [the original project](https://github.com/cottarts/Open-Parsec-for-Linux/issues). Application changes for Arch go in `arch/arch.patch`; see the [packaging notes](arch/README.md).

Please report reproducible bugs with your kernel and package version (`pacman -Q linux open-parsec`), desktop/session type (Wayland or X11), GPU and driver, expected behavior and actual behavior. Include only relevant, sanitized diagnostic output. Do not upload credentials, account responses, configuration directories or private screenshots.

To check a change, run `makepkg -Cf` in `arch/`. It builds the host and runs the application's tests. Update the checksums with `updpkgsums`, and say which desktop, GPU and Parsec client you tested with. Preserve upstream license notices and the logo's separate license.

See [SECURITY.md](SECURITY.md) for vulnerability reports.
