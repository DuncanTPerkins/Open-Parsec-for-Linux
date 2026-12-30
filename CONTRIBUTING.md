# Contributing

Please report reproducible bugs with distribution and version, desktop/session type (Wayland or X11), GPU and driver, commit or package version, expected behavior and actual behavior. Include only relevant, sanitized diagnostic output. Do not upload credentials, account responses, configuration directories or private screenshots.

Edit the checked-out source directly and run the [build and tests](README.md#build-and-test). Include the desktop, GPU and client used for any live streaming checks. Preserve upstream license notices and the separate logo license.

The historical archive checks use `python3 scripts/verify_archive.py` and `python3 -m unittest discover -s tests`. New application changes belong in the source tree.

See [SECURITY.md](SECURITY.md) for vulnerability reports.
