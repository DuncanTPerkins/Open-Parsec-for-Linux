# Release hardware checks

Record a row for each tested host, package, desktop, GPU driver, client version and network path. Use the commit ID and package checksum to identify the build. Mark each result **pass**, **fail** or **untested**. A container install, a synthetic encode and a remote client's visible stream answer different questions. Keep the three results separate.

## Repeatable checks without a display or account

```sh
python3 -m unittest discover -s tests -p test_hardware_matrix.py
python3 -m unittest discover -s tests/openparsec
cargo test --locked -p lowlat-encode software::tests
cargo test --locked -p lowlat-host software_
PYTHONPATH=apps/control python3 tests/qt/smoke.py
```

The matrix tests use simulated display and telemetry data. The CPU tests actually encode and decode synthetic frames using OpenH264 and check an in-process guest. The offscreen Qt tests simulate service calls, theme changes and user interactions. The [package workflow](../.github/workflows/package.yml) also installs, imports, exercises and removes the packages in clean containers. Those containers have no running desktop, Polkit agent or system service.

## Real desktops

Run the checkout's `scripts/validate_desktop.py` as the desktop user. It checks Wayland, audio sockets, the DRM and input device entries, and the same output inventory as the panel. `--desktop` requires the named mode backend and readable active modes. `--hdr` and `--min-hz` must match the same active output. A nominal 120 Hz mode may report 119.88 Hz. Unknown HDR state fails a requested HDR check.

| Required host | Example arguments | Manual checks | Result |
| --- | --- | --- | --- |
| KDE Plasma, NVIDIA | `--desktop kde --gpu nvidia --encoder nvenc --codec hevc --hdr --min-hz 119` | KScreen, tone mapping, fractional scaling, tray | Untested |
| GNOME, Intel | `--desktop gnome --gpu intel --encoder vaapi --codec h264` | Mutter, no tray extension, service startup | Untested |
| GNOME, AMD | `--desktop gnome --gpu amd --encoder vaapi --codec hevc --outputs 2` | Dual output, mixed refresh rates, hotplug | Untested |
| KDE Plasma, integrated and discrete GPUs | `--desktop kde --gpu amd --encoder vaapi` | Switch outputs across GPUs and check both cards | Untested |
| wlroots compositor with wlr-randr | `--desktop wlroots --outputs 1` | Mode rollback, unavailable compositor API, portal picker | Untested |

Repeat with each native package, the archive and Flatpak where supported. Record missing drivers separately. Use the same command before and after unplugging the second output. Confirm disabled outputs remain listed, and the active count decreases. Check first-run setup, owner selection, system dark/light changes, on-demand stop, restart, reinstall, upgrade and uninstall from a disposable account. Verify no service starts before the user opts in. On desktops without a tray, verify closing the panel leaves a way to open it again.

```sh
python3 scripts/validate_desktop.py --desktop kde --gpu nvidia --encoder nvenc --codec hevc --hdr > desktop.json
```

`--probe` or `--encoder` runs the host's FFmpeg synthetic test on every available engine and render node. It requires FFmpeg with the relevant hardware support. The exit status checks the requested GPU/encoder/codec combination. Unrelated unavailable combinations remain visible. NVDEC is a local decoder probe. Neither device entries nor a working FFmpeg path demonstrate that the daemon can capture, encode and deliver a session.

## Two-machine release check

1. Use a second physical machine with a supported client. Start on a local network. Check owner access, denied and approved guest requests, trusted guest behavior and revocation. Confirm that cancellation, a locked session and an unauthorized local account do not grant capture or input.
2. Connect one client. Play a moving test scene for at least a minute. Run the following command during motion on the host. Set the expected codec and threshold for the test. An idle desktop intentionally suppresses unchanged frames.

   ```sh
   python3 scripts/validate_desktop.py --observe 30 --codec h264 --min-fps 50 > stream.json
   ```

   This observes the host's local status channel without issuing control actions. It requires fresh versioned telemetry for the same connected client, positive sent video traffic, no long sample gaps and the requested median **sent** FPS. It rejects a stale host, a lost connection, a codec mismatch or a partial observation. An omitted live check has no `live` result. The JSON excludes account identifiers, display names, secrets and raw logs. Review reports before sharing.
3. Compare the actual client picture, decode FPS, audio sync and perceived latency to host telemetry. Test NVENC, VA-API and explicit CPU H.264 separately. Confirm a client lacking HEVC receives H.264. Exercise automatic fallback on a disposable host with working capture and unavailable hardware encoders. Observe the selected backend in the host journal.
4. Check HDR-to-SDR tone mapping with known dark, bright and saturated patches. Confirm HDR stays enabled locally. Reject a display change, wait for rollback and then accept a second change. Verify pointer mapping and per-display refresh, clipboard, keyboard, audio app inclusion and exclusion, reconnect and restoration after disconnect.
5. Test attended portal access separately. Cancel the picker first and verify no frames arrive. Approve one screen, verify the selected content and input permissions, then revoke access. Check the title-bar warning. Repeat with two different scale factors and a rotated screen, swap the main and second screens and test all four corners of each from the owner client. Confirm a non-owner only sees the main screen. Resume after unplugging a selected monitor and check that a replacement requires confirmation. Check that the host does not silently switch to direct capture.
6. Repeat on a different network. Interrupt network connectivity, recover, sleep and resume, then disconnect. Check guest cleanup, last connection diagnostics, tray actions, resolution restoration and audio routing. Record measured client behavior and any skips alongside the reports. Never attach raw session credentials or unrestricted journal dumps.
