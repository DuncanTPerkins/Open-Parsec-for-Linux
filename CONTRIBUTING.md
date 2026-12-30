# Contributing

Please report reproducible bugs with distribution and version, desktop/session type (Wayland or X11), GPU and driver, commit or package version, expected behavior and actual behavior. Include only relevant, sanitized diagnostic output. Do not upload credentials, account responses, configuration directories or private screenshots.

Edit the checked-out source directly and run the [build and tests](GUIDE.md#build-and-test). Include the desktop, GPU and client used for any live streaming checks. Preserve upstream license notices and the separate logo license.

Run `python3 scripts/verify_archive.py --version` to check release metadata. Build and verify a fresh archive from the candidate commit using the [release checklist](docs/PUBLISH.md).

See [SECURITY.md](SECURITY.md) for vulnerability reports.
