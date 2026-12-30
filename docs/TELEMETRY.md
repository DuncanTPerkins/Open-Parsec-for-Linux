# Host diagnostics and local approval

The host sends the existing local channel's state frame to authenticated tray connections. Open Parsec 0.3 adds fields and keeps the existing guest, display and permission fields. These local diagnostics do not change the client's wire format. No client needs an update.

## State

- `capture_backend` (`drm` or `portal`) and `approval_required` report the active service settings. `capabilities` lists worker support. Check the companion's features separately for desktop dependencies.
- `protocol` names the active signaling adapter. `parsec` is the supplied implementation.
- `signaling` is `connecting`, `online` or `offline`. An established media path can remain active during signaling reconnects. Credentials missing before service startup are reported by the setup checks. WebSocket upgrade refusals include a numeric HTTP status when available.
- `diagnostics` holds up to 64 events, oldest first, in host memory. Each has `timestamp_ms` (Unix milliseconds), `stage`, `event` and `message`. Numeric `code` is optional. `attempt` is a process-local sequence beginning with the arrival of an offer. It links application policy, approval, negotiation, connectivity, session and failure events. It is independent of the guest number.
- `telemetry` has `version` 1, `timestamp_ms` and a `clients` array keyed by guest `id`. Only established clients appear. Samples refresh once per second while observed and on membership changes. Local state publishes at most four times per second except for signaling transitions, with identical state suppressed.
- `guests[].account` is a decimal account ID supplied by the signaling service or an empty string. Names, account IDs and approval tokens stay out of the event history. Do not export the entire state as a diagnostic report.

### Per-stream measurements

The main stream is the top-level state and `secondary` describes the optional second screen. Each publishes `active_encoder` (`nvenc`, `vaapi`, `vulkan` or `software`) and `frame_transport` (`dma-buf` or `system-memory`) only after the concrete encoder accepts an input. Both are null while the stream is inactive. `transport_reason` describes the worker's fallback when applicable. The companion separately reports which memory type PipeWire supplied.

Each stream's `frame_timings` contains the most recent worker measurements in milliseconds. Missing stages have no value. A measured zero is valid. These durations overlap and can represent different frames in flight.

| Field | Measurement |
| --- | --- |
| `capture_ms` | Acquisition through the local frame request and response for portal capture. Includes synchronous GPU work on the portal path. |
| `gpu_wait_ms` | Time to obtain and wait for the DMA-BUF producer fence. |
| `convert_ms` | Portal Vulkan import and conversion through completion, or the time waiting for an outstanding direct display conversion. |
| `encode_ms` | Encoder submission through collection of the encoded picture. |
| `collect_ms` | Time in the successful encoder poll, included in `encode_ms`. |

Each active screen in `portal-status` also reports `frame_timings.source_ms` for fetching and preparing a sample and `frame_timings.transfer_ms` for sending its pixels or descriptor. The latter includes socket backpressure. A repeat marker leaves the previous full-frame timing unchanged. Neither metric includes time spent waiting inside the compositor. Driver-wide usage and latency can include unrelated applications and cannot identify a stream's encoder.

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

Counters start with a guest and narrow to the SDK's 32-bit telemetry fields. The video and audio timing fields are absent until their first sent frame or packet. The host cannot infer a client's decoder failure from a silent disconnect.

## Admission

`OPEN_PARSEC_REQUIRE_APPROVAL=1` makes every untrusted request, including an owner's, wait up to 20 seconds. Its default is off. `OPEN_PARSEC_TRUSTED_USERS` is a comma-separated set of canonical positive decimal account IDs up to 18446744073709551615. Trust applies to that account across devices. The owner-only or reject policy still runs first. A missing or zero ID can never satisfy trust. Peer-provided names, addresses, nested offer data and skip flags cannot grant access.

A pending entry exposes `id` (a 128-bit random single-use token), `name`, `owner`, `account` and `expires_ms`. Send `{"approval":{"id":"<token>","allow":true}}` or the equivalent with false on the local tray channel. The host uses a monotonic deadline, consumes exactly one matching pending offer and ignores stale decisions. The queue holds at most 16 requests, each with up to 64 early network candidates. No guest socket opens until admission. Cancellation, losing signaling or expiry retires the decision. Closing the panel leaves an unattended request to time out.

## Adapter boundary

`apps/daemon/src/protocol.rs` implements `Connector` and `Signaling` for Parsec. The service drives these traits during reconnect, approval, candidate exchange and withdrawal. Any additional adapter must validate its own service identity, report authenticated account IDs and permissions, and implement cancellation-safe receiving. The media engine and client-specific application messages still implement the existing Parsec protocol.

## Portal capture

Standard hosting and Enhanced portal mode both use the [desktop sharing flow](PORTAL.md). The worker reads the negotiated monitor size and refresh before announcing the stream. It receives DMA-BUF descriptors or packed SDR NV12 frames from the authorized PipeWire session and uses the selected [encoder and frame rate](ENCODING.md).

The companion accepts `portal-start(input, audio, remember, clipboard)`, `portal-status()`, `portal-stop()`, `portal-resume()` and `portal-forget()`. The response includes `active`, `input`, `audio`, `remembered`, `clipboard`, `width`, `height` and `fps`. The status omits the restore token. Source FPS can be unknown. Use live telemetry to check what the client actually receives.

Each selected portal screen reports `mode_available`, `mode_reason`, `current`, `mode_requested`, `mode_applied` and `mode_error`. Requests contain `width` and `height`. When known, the physical modes also carry `refresh` in Hz. The worker retains the latest validated owner request in `mode_requested` even if mode control is unavailable. A rejected size leaves the existing mode visible. The last restore results in `mode_restores` include `monitor`, `original`, `current`, `ok` and `error`. They remain in companion memory after cancellation. A missing monitor can have a null current mode.
