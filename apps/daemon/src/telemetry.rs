//! Bounded, local-only host observations. Event labels and messages are
//! static literals so a service payload, credential, or IP cannot leak here.
use std::collections::{HashMap, HashSet, VecDeque};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use lowlat::admission::{GuestInfo, Metrics, Outcome};
use serde_json::{Value, json};

use crate::{Admission, Introduced, app, approval, channel, policy, protocol};

const HISTORY: usize = 64;
const PUBLISH: Duration = Duration::from_millis(250);
const SAMPLE: Duration = Duration::from_secs(1);

pub(crate) fn timestamp_ms() -> u64 {
    u64::try_from(
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis(),
    )
    .unwrap_or(u64::MAX)
}

struct Sample {
    at: Instant,
    frames: u32,
    secondary_frames: u32,
}

impl Sample {
    fn fps(&self, now: Instant, frames: u32) -> Option<f64> {
        let elapsed = now.saturating_duration_since(self.at).as_secs_f64();
        (elapsed > 0.0).then_some(f64::from(frames) / elapsed)
    }
}

fn client(id: u32, m: Metrics, now: Instant, before: Option<&Sample>) -> Value {
    let mut v = json!({
        "id":id,
        "frames":m.frames,
        "mbps":m.video.bitrate_mbps,
        "delivered_mbps":m.delivered_mbps,
        "rtt":m.network_ms,
        "packets_sent":m.video.packets_sent,
        "retransmits":u64::from(m.video.fast_rts) + u64::from(m.video.slow_rts),
        "retransmits_nack":m.video.fast_rts,
        "retransmits_timeout":m.video.slow_rts,
        "dropped_frames":m.dropped_frames,
        "audio_mbps":m.audio.bitrate_mbps,
        "audio_drops":m.audio_drops,
        "stale":m.stale,
        "congestion_events":m.cg_events,
    });
    // The counters distinguish startup defaults from a real measurement
    // rounded down to zero. Never seed a timing window with startup zeros.
    if m.frames > 0 {
        v["capture_ms"] = json!(m.capture_ms);
        v["encode_ms"] = json!(m.encoder_ms);
        v["capture_to_bitstream_ms"] = json!(m.video.encode_ms);
    }
    if m.audio.packets_sent > 0 {
        v["audio_encode_ms"] = json!(m.audio.encode_ms);
    }
    if m.video.decode_ms > 0.0 {
        v["decode_ms"] = json!(m.video.decode_ms);
    }
    if let Some(before) = before
        && let Some(delta) = m.frames.checked_sub(before.frames)
        && let Some(fps) = before.fps(now, delta)
    {
        v["fps"] = json!(fps);
    }
    if m.secondary_frames > 0 {
        v["mbps2"] = json!(m.secondary_mbps);
        v["frames2"] = json!(m.secondary_frames);
        if let Some(before) = before
            && before.secondary_frames > 0
            && let Some(delta) = m.secondary_frames.checked_sub(before.secondary_frames)
            && let Some(fps) = before.fps(now, delta)
        {
            v["fps2"] = json!(fps);
        }
    }
    v
}

pub(crate) struct Monitor {
    protocol: &'static str,
    signaling: &'static str,
    counter: u64,
    history: VecDeque<Value>,
    dirty: bool,
    shown: app::Shown,
    last_publish: Option<Instant>,
    last_sample: Option<Instant>,
    previous: HashMap<u32, Sample>,
    telemetry: Value,
}

impl Monitor {
    pub(crate) fn new(protocol: &'static str) -> Self {
        Self {
            protocol,
            signaling: "connecting",
            counter: 0,
            history: VecDeque::new(),
            dirty: true,
            shown: app::Shown::default(),
            last_publish: None,
            last_sample: None,
            previous: HashMap::new(),
            telemetry: json!({"version":1,"timestamp_ms":timestamp_ms(),"clients":[]}),
        }
    }

    pub(crate) fn next_attempt(&mut self) -> u64 {
        self.counter = self.counter.saturating_add(1);
        self.counter
    }

    pub(crate) fn note(
        &mut self,
        attempt: Option<u64>,
        stage: &'static str,
        event: &'static str,
        message: &'static str,
        code: Option<i32>,
    ) {
        let mut item = json!({"timestamp_ms": timestamp_ms(), "stage":stage, "event":event, "message":message});
        if let Some(code) = code {
            item["code"] = json!(code);
        }
        if let Some(id) = attempt {
            item["attempt"] = json!(id);
        }
        if self.history.len() == HISTORY {
            self.history.pop_front();
        }
        self.history.push_back(item);
        self.dirty = true;
    }

    pub(crate) fn connecting(&mut self) {
        self.signaling = "connecting";
        self.note(
            None,
            "signaling",
            "connecting",
            "Connecting to signaling.",
            None,
        );
    }

    pub(crate) fn online(&mut self) {
        self.signaling = "online";
        self.note(
            None,
            "signaling",
            "online",
            "Registered with signaling.",
            None,
        );
    }

    pub(crate) fn offline(&mut self, error: Option<protocol::Failure>) {
        self.signaling = "offline";
        let status = error.and_then(|e| e.status).map(i32::from);
        let message = match status {
            Some(401 | 403) => "Signaling refused authorization. Check the account session.",
            Some(_) => "Signaling rejected the connection. The host will retry.",
            None if error.is_some() => "Signaling failed. Check network connectivity, DNS and TLS.",
            None => "Signaling closed the connection. The host will retry.",
        };
        self.note(None, "signaling", "offline", message, status);
        lowlat_common::log_info!("lowlatd: {message} status={status:?}");
    }

    pub(crate) fn ended(&mut self, attempt: u64, outcome: Outcome) {
        let (stage, event, message, code) = match outcome {
            Outcome::NoCandidates => (
                "signaling",
                "no_candidates",
                "The client provided no usable network addresses before the deadline.",
                None,
            ),
            Outcome::ConnectivityFailed => (
                "connectivity",
                "failed",
                "No network path was found. Check LAN routing, UDP, NAT and firewall settings.",
                None,
            ),
            Outcome::PeerGone => ("transport", "timeout", "The peer stopped responding.", None),
            Outcome::HandshakeFailed => (
                "handshake",
                "failed",
                "Could not establish the secure media connection.",
                None,
            ),
            Outcome::Undeliverable => (
                "transport",
                "timeout",
                "The peer stopped acknowledging outstanding packets.",
                None,
            ),
            Outcome::PeerLeft(0) => ("session", "left", "The client disconnected.", Some(0)),
            Outcome::PeerLeft(code) => (
                "session",
                "left",
                policy::error_hint(code).unwrap_or("The client disconnected with a status code."),
                Some(code),
            ),
            Outcome::NeverDeclared => (
                "negotiation",
                "timeout",
                "The client did not declare its video capabilities.",
                None,
            ),
            Outcome::TransportFailed => (
                "transport",
                "failed",
                "The host network socket failed.",
                None,
            ),
            Outcome::ControlStalled => (
                "control",
                "failed",
                "The control stream stopped responding.",
                None,
            ),
            Outcome::Kicked(-14003) => (
                "capture",
                "failed",
                if lowlat_common::devices::portal() {
                    "The shared screen ended or PipeWire stopped sending frames. Start a new share on the host."
                } else {
                    "The host could not capture a display."
                },
                Some(-14003),
            ),
            Outcome::Kicked(code @ (-15000 | -15002 | -15110)) => (
                "encoder",
                "failed",
                "The selected encoder could not produce video. Check host encoder support.",
                Some(code),
            ),
            Outcome::Kicked(code) => (
                "session",
                "kicked",
                "The host ended this connection.",
                Some(code),
            ),
        };
        self.note(Some(attempt), stage, event, message, code);
    }

    fn sample(&mut self, guests: &[GuestInfo], established: &HashSet<String>, now: Instant) {
        let online = || guests.iter().filter(|g| established.contains(&g.attempt));
        let same = online().count() == self.previous.len()
            && online().all(|g| self.previous.contains_key(&g.number));
        if same
            && (self.previous.is_empty()
                || self
                    .last_sample
                    .is_some_and(|t| now.duration_since(t) < SAMPLE))
        {
            return;
        }
        let mut next = HashMap::new();
        let clients: Vec<_> = online()
            .map(|g| {
                next.insert(
                    g.number,
                    Sample {
                        at: now,
                        frames: g.metrics.frames,
                        secondary_frames: g.metrics.secondary_frames,
                    },
                );
                client(g.number, g.metrics, now, self.previous.get(&g.number))
            })
            .collect();
        self.previous = next;
        self.last_sample = Some(now);
        self.telemetry = json!({"version":1,"timestamp_ms":timestamp_ms(),"clients":clients});
    }

    /// Force signaling transitions into the channel's cache even if the
    /// next connect or backoff blocks. Otherwise coalesce rapid updates.
    pub(crate) fn publish(
        &mut self,
        seam: &Admission,
        peers: &HashMap<String, Introduced>,
        established: &HashSet<String>,
        gate: &approval::Gate,
        force: bool,
    ) {
        let now = Instant::now();
        if !force
            && ((!self.dirty && channel::trays() == 0)
                || self
                    .last_publish
                    .is_some_and(|t| now.duration_since(t) < PUBLISH))
        {
            return;
        }
        self.last_publish = Some(now);
        self.dirty = false;
        let guests = seam.guests();
        self.sample(&guests, established, now);
        let mut state = app::state(seam, &mut self.shown, &guests, peers, established);
        state["protocol"] = json!(self.protocol);
        state["capture_backend"] = json!(if lowlat_common::devices::portal() {
            "portal"
        } else {
            "drm"
        });
        state["approval_required"] = json!(gate.approval_required());
        // Worker support is independent of the session agent's runtime
        // plugin probes and an individual portal grant.
        state["capabilities"] = json!([
            "approval",
            "telemetry-v1",
            "connection-history",
            "portal-capture",
            "portal-input",
            "software-h264"
        ]);
        state["signaling"] = json!(self.signaling);
        state["pending"] = gate.state();
        state["diagnostics"] = json!(self.history);
        state["telemetry"] = self.telemetry.clone();
        channel::state(&state);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use lowlat::admission::ChannelMetrics;

    fn guest() -> GuestInfo {
        GuestInfo {
            number: 7,
            attempt: "private wire id".into(),
            owner: true,
            permissions: lowlat::inject::Permissions {
                keyboard: true,
                pointer: true,
                gamepad: false,
            },
            metrics: Metrics {
                frames: 80,
                network_ms: 12.0,
                capture_ms: 0.25,
                encoder_ms: 2.5,
                audio_drops: 2,
                video: ChannelMetrics {
                    packets_sent: 100,
                    fast_rts: 3,
                    slow_rts: 4,
                    bitrate_mbps: 10.0,
                    encode_ms: 3.5,
                    ..Default::default()
                },
                ..Default::default()
            },
        }
    }

    #[test]
    fn sample_only_connected_clients_and_reset_on_end() {
        let mut m = Monitor::new("test");
        let now = Instant::now();
        let mut guests = [guest()];
        m.sample(&guests, &HashSet::new(), now);
        assert_eq!(m.telemetry["clients"], json!([]));
        let connected = HashSet::from([guests[0].attempt.clone()]);
        m.sample(&guests, &connected, now);
        let v = &m.telemetry["clients"][0];
        assert_eq!(v["id"], 7);
        assert_eq!(v["retransmits"], 7);
        assert_eq!(v["encode_ms"], 2.5);
        assert_eq!(v["capture_ms"], 0.25);
        assert!(v.get("fps").is_none() && v.get("mbps2").is_none());
        assert!(!m.telemetry.to_string().contains("private"));
        guests[0].metrics.frames += 100;
        guests[0].metrics.secondary_frames = 32;
        guests[0].metrics.secondary_mbps = 1.5;
        m.sample(&guests, &connected, now + Duration::from_millis(900));
        assert_eq!(m.telemetry["clients"][0]["frames"], 80);
        m.sample(&guests, &connected, now + Duration::from_secs(2));
        assert_eq!(m.telemetry["clients"][0]["fps"], 50.0);
        assert_eq!(m.telemetry["clients"][0]["mbps2"], 1.5);
        m.sample(&guests, &HashSet::new(), now + Duration::from_secs(2));
        assert_eq!(m.telemetry["clients"], json!([]));
        assert!(m.previous.is_empty());
    }

    #[test]
    fn client_timings_require_a_real_picture_or_audio_packet() {
        let now = Instant::now();
        let mut m = Metrics::default();
        let empty = client(7, m, now, None);
        for key in [
            "capture_ms",
            "encode_ms",
            "capture_to_bitstream_ms",
            "audio_encode_ms",
        ] {
            assert!(empty.get(key).is_none());
        }
        m.frames = 1;
        m.audio.packets_sent = 1;
        let measured = client(7, m, now, None);
        assert_eq!(measured["encode_ms"], 0.0);
        assert_eq!(measured["capture_ms"], 0.0);
        assert_eq!(measured["audio_encode_ms"], 0.0);
    }

    #[test]
    fn diagnostics_are_bounded_correlated_and_include_status_codes() {
        let mut m = Monitor::new("test");
        for _ in 0..HISTORY + 2 {
            let n = m.next_attempt();
            m.ended(n, Outcome::ConnectivityFailed);
        }
        assert_eq!(m.history.len(), HISTORY);
        assert_eq!(m.history[0]["attempt"], 3);
        m.ended(1, Outcome::PeerLeft(-17));
        assert_eq!(m.history.back().unwrap()["code"], -17);
        m.offline(Some(protocol::Failure { status: Some(401) }));
        let latest = m.history.back().unwrap();
        assert_eq!(latest["code"], 401);
        assert!(latest["timestamp_ms"].as_u64().is_some_and(|t| t > 0));
        assert!(latest.get("attempt").is_none());
    }
}
