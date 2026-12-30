# Host diagnostics and local approval

The host sends the existing local channel's state frame to authenticated tray connections. Open Parsec 0.3 adds fields and keeps the existing guest, display and permission fields. These local diagnostics do not change the client's wire format. No client needs an update.

## State

- `capture_backend` (`drm` or `portal`) and `approval_required` report the active service settings. `capabilities` lists worker support. Check the companion's features separately for desktop dependencies.
- `protocol` names the active signaling adapter. `parsec` is the supplied implementation.
- `signaling` is `connecting`, `online` or `offline`. An established media path can remain active during signaling reconnects. Credentials missing before service startup are reported by the setup checks. WebSocket upgrade refusals include a numeric HTTP status when available.
- `diagnostics` holds up to 64 events, oldest first, in host memory. Each has `timestamp_ms` (Unix milliseconds), `stage`, `event` and `message`. Numeric `code` is optional. `attempt` is a process-local sequence beginning with the arrival of an offer. It links application policy, approval, negotiation, connectivity, session and failure events. It is independent of the guest number.
- `telemetry` has `version` 1, `timestamp_ms` and a `clients` array keyed by guest `id`. Only established clients appear. Samples refresh once per second while observed and on membership changes. Local state publishes at most four times per second except for signaling transitions, with identical state suppressed.
- `guests[].account` is a decimal account ID supplied by the signaling service or an empty string. Names, account IDs and approval tokens stay out of the event history. Do not export the entire state as a diagnostic report.

### Per-client measurements

| Fields | Units and interpretation |
| --- | --- |
| `frames`, `fps` | Primary video frames sent and measured send rate over a monotonic interval. FPS is absent until a second sample. Static desktops can send fewer frames than the configured ceiling. |
| `mbps`, `delivered_mbps` | Primary sent and acknowledged video rates in decimal Mbit/s. |
| `mbps2`, `frames2`, `fps2` | Secondary video sent rate and frame count after it starts, with measured FPS after a second sample. |
| `rtt`, `stale`, `congestion_events` | Smoothed round trip in milliseconds, current overdue fragments and cumulative controller rate cuts. |
| `packets_sent`, `retransmits`, `retransmits_nack`, `retransmits_timeout` | Primary video first transmissions, cumulative resends and the split by request versus timeout. A fragment may be resent repeatedly. These counts cannot determine exact packet loss. |
| `capture_ms`, `encode_ms`, `capture_to_bitstream_ms` | Latest measured acquisition, encoder submission through collection, and total capture through collection. Acquisition excludes asynchronous color conversion wait. A shared encode serves all clients. |
| `decode_ms` | Optional client-reported decoder latency. |
| `dropped_frames` | Primary video queue or transport refusals after frame admission. Excludes intentional suppression and frames never submitted. |
| `audio_mbps`, `audio_encode_ms`, `audio_drops` | Audio send rate, latest encoding duration and cumulative packets skipped by the transport. |

Counters start with a guest and narrow to the SDK's 32-bit telemetry fields. Latencies and rates may be zero before the first observation. The host cannot infer a client's decoder failure from a silent disconnect.

## Admission

`OPEN_PARSEC_REQUIRE_APPROVAL=1` makes every untrusted request, including an owner's, wait up to 20 seconds. Its default is off. `OPEN_PARSEC_TRUSTED_USERS` is a comma-separated set of canonical positive decimal account IDs up to 18446744073709551615. Trust applies to that account across devices. The owner-only or reject policy still runs first. A missing or zero ID can never satisfy trust. Peer-provided names, addresses, nested offer data and skip flags cannot grant access.

A pending entry exposes `id` (a 128-bit random single-use token), `name`, `owner`, `account` and `expires_ms`. Send `{"approval":{"id":"<token>","allow":true}}` or the equivalent with false on the local tray channel. The host uses a monotonic deadline, consumes exactly one matching pending offer and ignores stale decisions. The queue holds at most 16 requests, each with up to 64 early network candidates. No guest socket opens until admission. Cancellation, losing signaling or expiry retires the decision. Closing the panel leaves an unattended request to time out.

## Adapter boundary

`crates/daemon/src/protocol.rs` implements `Connector` and `Signaling` for Parsec. The service drives these traits during reconnect, approval, candidate exchange and withdrawal. Any additional adapter must validate its own service identity, report authenticated account IDs and permissions, and implement cancellation-safe receiving. The media engine and client-specific application messages still implement the existing Parsec protocol.

## Attended capture

Turn on **Use the desktop sharing dialog**, apply the settings and start hosting. Select **Choose screen** to grant one monitor to a single client. The companion waits up to 90 seconds for consent and ends an unclaimed share after two minutes. It stores no restore token. The share ends on disconnect, desktop revocation or **Stop sharing**. An unsuccessful connection can consume a share during negotiation. Start another share before retrying.

The 0.3 portal path uses GStreamer's PipeWire source, video rate, scale and conversion plugins and an application sink in the user session. The worker requests tightly packed NV12 frames over an authenticated Unix socket and encodes software H.264 at 1280 × 720, SDR, up to 30 FPS. Frame acquisition time here measures the worker's local request through receipt of a frame. The service cannot measure how long the compositor held it beforehand.

View-only sharing preserves aspect ratio. Optional input uses the RemoteDesktop portal and libei, stretching the selected screen to match absolute pointer coordinates. Clipboard transfer, secure attention, gamepads, secondary capture and remote mode changes are disabled. The **Include audio** option grants access to the host's independently configured audio source and can include all applications routed to it. The host defaults to silence and waits for an authorized picture before activating that source.

The companion takes `portal-start(inputRequested, audioRequested)`, `portal-status()` and `portal-stop()`. Each returns booleans `active`, `input` and `audio`. A feature probe only checks installed plugins and portal properties. Live sharing also requires a functioning desktop backend and PipeWire session. See [privileges](PRIVILEGES.md) for the connection checks.
