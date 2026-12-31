# Linux desktop integration audit

Reviewed for the 0.3.2-1 prerelease. This review covers source, automated checks and isolated integration tests. Hardware, network and desktop behavior still need validation on the target system.

## Findings and changes

| Area | Result | Remaining issue |
| --- | --- | --- |
| Account sign-in | Parallax uses a separate Qt helper with masked password and 2FA fields. The helper targets a fixed HTTPS endpoint and refuses redirects. | The helper still handles the password in memory. We could not verify an official third-party personal host OAuth flow. |
| Session handling | The host uses encrypted systemd credentials. | An administrator with the host key can recover the saved session. |
| Service privileges | The launcher drops privileges before networking. The device broker retains CAP_SYS_ADMIN for DRM capture. [Privilege model](PRIVILEGES.md) | Direct capture and input apply system-wide. |
| Flatpak | The panel uses Wayland, the tray watcher and the named desktop agent. | The native service requires administrator approval. |
| System service setup | The release bundle includes native packages from the same build. The sandbox verifies the matching package and asks the desktop to open it or show its location. The installed companion requests administrator approval for configuration or removal. | The desktop needs a local package installer. A successful portal response only confirms handoff. A checksum included with the same bundle cannot authenticate a modified bundle. |
| Displays | Direct capture combines DRM and compositor data. It supports up to two outputs. | Secondary connectors with identical names on different GPUs can be ambiguous. |
| HDR and codecs | Existing HDR desktop conversion maps supported formats to SDR. Software encoding adds a bounded H.264 fallback. VA-API tries the display GPU first and looks for another capable node when necessary. | No end-to-end HDR transport. Cross-GPU DMA-BUF import depends on drivers. Successful synthetic encoding does not establish live capture compatibility. |
| Audio | The native PipeWire path requests an explicit output sink by serial. PulseAudio or PipeWire Pulse supplies per-application capture. | Named mixes require pactl. Application names can collide. Native whole-output capture needs pw-cat and wpctl and binds to the current sink at connection time. |
| Updates | Bundles have checksums. The native Arch updater checks GitHub asset digests and package identity and requires administrator authorization. | A checksum from the same release cannot independently establish publisher identity. Signed release provenance and an update repository are future work. |
| Remote admission | Owner access remains automatic and guests are disabled by default. Optional 20-second local approval covers owners and guests, with an explicit account trust list. | Trust follows the authenticated account across devices. A process controlling the desktop account can make local decisions. An approved account may still be compromised. |

## Sign-in boundary

The sign-in window shares the Qt 6 theme and QML controls with the panel. The system service uses a helper under the desktop account. The optional terminal workflow is `sudo open-parsec-login --install`. There is no embedded web view, browser cookie import or token printed to standard output. The existing API requests the upstream session scopes. Their minimum supported set is unverified. Parsec documents [Teams provisioning](https://support.parsec.app/hc/en-us/articles/32381606212500-Provision-Team-Computers) for managed computers. If Parsec offers personal host OAuth with suitable scopes and client registration, implement external-browser authorization with PKCE following [RFC 8252](https://www.rfc-editor.org/rfc/rfc8252.html). Do not repurpose a browser session as host authorization.

For the system service, a [systemd encrypted credential](https://www.freedesktop.org/software/systemd/man/latest/systemd-creds.html) protects a saved session when it is separated from its host key. Migration verifies decryption before clearing the legacy token. Sign out from **Access → Permissions** before retiring a machine. Administrator access to the machine and its key can still recover the session.

## Desktop and video boundaries

Parsec documents [H.264 and H.265](https://support.parsec.app/hc/en-us/articles/32381463419924-Feature-Matrix). We found no documented AV1 negotiation path. [10-bit HEVC](https://support.parsec.app/hc/en-us/articles/32381443626516-All-Advanced-Configuration-Options) depends on client and encoder capabilities. [Parsec's HDR guidance](https://support.parsec.app/hc/en-us/articles/32361400919828-Error-Codes-15002-You-re-Trying-To-Connect-At-An-Unsupported-Resolution) explicitly rules out HDR playback. Keep SDR conversion enabled for HDR desktops. [NVIDIA NVDEC](https://docs.nvidia.com/video-technologies/video-codec-sdk/pdf/NVDEC_VideoDecoder_API_ProgGuide.pdf) decodes compressed video. This host sends video, so NVDEC is used only for a synthetic local decode test.

The Flatpak opens the installer through the desktop file portal. Display capture and remote input use the [service and device broker](PRIVILEGES.md). A saved screen grant cannot activate direct capture.

## Validation and open tests

* The 0.3.1 checks exercise package handoff over a private D-Bus using a simulated desktop. They cover cancellation, tampered packages, platform selection and file descriptors. The GNOME Platform 51 runtime contains the required GStreamer plugins, libei and Secret bindings. The simulated sign-in window delivered a fixture token over a socket without launching a privileged helper.
* The 0.3.0 tests included a virtual machine boot with fixture credentials, both capture modes, real worker identity transitions, broker failure, disposable systemd credential migration, synthetic PipeWire audio, simulated portal consent, GStreamer frame conversion and software H.264 round trips. See the [hardware matrix](HARDWARE-MATRIX.md) for repeatable checks.
* The capture suite passed its assertions but crashed on shutdown twice in five runs with MangoHud enabled. Eight runs without that layer exited cleanly. This correlation does not establish the cause. The unit clears MANGOHUD. Local hardware testing used an overlay-free process environment.
* The Python tests cover authentication using mocks, D-Bus input validation, socket peer checks, layout rollback, audio, profiles and display selection. The previous 0.3.0 panel read live daemon status, display metadata, audio application information and hardware diagnostics through a temporary session companion in an isolated test location.
* Earlier hardware tests exercised FFmpeg NVENC, NVDEC and AMD VA-API. The 0.3 broker and portal paths still need real client playback on each target desktop.
* Release gates still open include real account authentication and revocation, a fresh privileged install, a separate Parsec client displaying live frames from an HDR desktop, live GNOME and non-KDE compositor tests, multi-GPU capture across render nodes, physical hotplug during streaming, and suspend, resume and reboot.
