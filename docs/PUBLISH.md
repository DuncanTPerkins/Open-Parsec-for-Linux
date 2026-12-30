# Release checklist

Build from a clean Linux x86-64 checkout of the candidate commit. Keep user settings, credentials, local devices and test recordings out of Git. Review the staged changes and all license notices.

## Prepare the build

1. Set `VERSION` in `apps/control/host_setup.py`. The wizard uses it to find the matching installers. Match `pkgver` and `pkgrel` in `arch/PKGBUILD`, the public app version in `apps/control/control.py` and the first release entry in the Flatpak AppStream metadata. Check them with `python3 scripts/verify_archive.py --version`.
2. Run **Verify Open Parsec** on the candidate commit. It calls the same **Package native hosts** workflow as a manual build. Check the generated archive, native packages, isolated PipeWire monitor test and combined Flatpak smoke results. A manual package run alone skips the monitor test.
3. Download every artifact from that run. The combined Flatpak must contain the same three native packages and checksums distributed alongside it. Keep the optional web control command and its assets in the Linux archive and native packages. The Qt-only Flatpak omits the web assets.
4. Complete the [two-machine checks](HARDWARE-MATRIX.md#two-machine-release-check). With a real client, test approval and rejection, video and audio, pointer mapping on two outputs, display removal and reconnect after restarting. Record the tested desktop, GPU, codec and actual sent FPS. Mark any hardware gaps explicitly.
5. Review the checksums, tag the tested commit with `v` followed by the build version, and attach the artifacts and their checksums to the release. The workflows do not sign, tag or publish automatically.

## Reproduce the Linux archive

Run these commands from the repository root with Git, Python 3.11 or later and the [native build dependencies](DISTRIBUTION.md#build-and-verify).

```sh
sh scripts/build-openparsec.sh release
sh scripts/package-release.sh
python3 scripts/verify_archive.py
```

The packager reads regular source files from the Git objects at `HEAD` and adds only `bin/open-parsecd` and `bin/open-parsec-probe` from disk. Rebuild both executables from the same clean commit. Verification checks the exact member list, root directory, required notices and the adjacent `.sha256` file in `dist/`. Numbered release builds require Git. A nonnumeric development suffix on an isolated staging directory without Git only exercises the minimum layout and produces no distributable release.

## Historical downloads

These files left the checkout in 0.4.0. Their original Git history is intact. The upstream 0.1.1 release provides its binary directly. The other two links use the archived source tree at commit `dbddfdc` because matching Release assets were unavailable. Each download was checked against its historical SHA-256 digest.

| Linux x86-64 archive | SHA-256 |
| --- | --- |
| [0.1.0](https://raw.githubusercontent.com/DuncanTPerkins/Open-Parsec-for-Linux/dbddfdcc42e6d0b2a214484ef47cb45c89eaddb8/open-parsec-0.1.0-linux-x86_64.tar.gz) | `bac4dd4b8d15d941cc4c48dda09b89a7113b9636769dcbba6b92d07301a8a2a3` |
| [0.1.1](https://github.com/cottarts/Open-Parsec-for-Linux/releases/download/v0.1.1/open-parsec-0.1.1-linux-x86_64.tar.gz) | `db4d9efc50c59dbec23e560fb20e4f272845601971b7a6d60e9e8824c8ab2517` |
| [0.2.0](https://raw.githubusercontent.com/DuncanTPerkins/Open-Parsec-for-Linux/dbddfdcc42e6d0b2a214484ef47cb45c89eaddb8/open-parsec-0.2.0-linux-x86_64.tar.gz) | `ff1bcdcaa74fe682e0c67c70173f47748ba77262b13f11465b244c120c2d707c` |
