//! A request holds the exact offer to be admitted. A second offer with the
//! same wire ID can neither replace it nor inherit its local approval.
use std::io::Read;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use crate::policy::{AdmissionPolicy, ApprovalPolicy};
use crate::protocol::{Failure, Offer, Route, Signaling};
use crate::telemetry::{Monitor, timestamp_ms};
use crate::{Admission, Introduced, app, occupancy};
use std::collections::HashMap;

const TIMEOUT: Duration = Duration::from_secs(20);
const MAX_WAITING: usize = 16;
const MAX_ROUTES: usize = 64;

struct Request {
    id: String,
    attempt: u64,
    expires: Instant,
    expires_ms: u64,
    offer: Offer,
    routes: Vec<Route>,
}

fn token() -> std::io::Result<String> {
    let mut bytes = [0; 16];
    std::fs::File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(format!("{:032x}", u128::from_ne_bytes(bytes)))
}

pub(crate) fn decision(body: &[u8]) -> Option<(String, bool)> {
    if body.len() > 256 {
        return None;
    }
    let frame: Value = serde_json::from_slice(body).ok()?;
    let action = frame.get("approval")?;
    let id = action.get("id")?.as_str()?;
    let allow = action.get("allow")?.as_bool()?;
    if id.len() != 32 || !id.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    Some((id.to_owned(), allow))
}

pub(crate) struct Gate {
    policy: AdmissionPolicy,
    approval: ApprovalPolicy,
    pending: Vec<Request>,
}

impl Gate {
    pub(crate) fn new(policy: AdmissionPolicy, approval: ApprovalPolicy) -> Self {
        Self {
            policy,
            approval,
            pending: Vec::new(),
        }
    }

    pub(crate) fn approval_required(&self) -> bool {
        self.approval.required
    }

    pub(crate) fn state(&self) -> Value {
        Value::Array(self.pending.iter().map(|r| json!({
            "id": r.id, "account": r.offer.account.map(|v| v.to_string()).unwrap_or_default(),
            "name": r.offer.name, "owner": r.offer.peer.owner, "expires_ms":r.expires_ms,
        })).collect())
    }

    pub(crate) fn cancel(&mut self, attempt: &str) -> Option<u64> {
        let pos = self
            .pending
            .iter()
            .position(|r| r.offer.attempt == attempt)?;
        Some(self.pending.remove(pos).attempt)
    }

    pub(crate) fn disconnect(&mut self, monitor: &mut Monitor) {
        for r in self.pending.drain(..) {
            monitor.note(
                Some(r.attempt),
                "approval",
                "cancelled",
                "Signaling disconnected before approval.",
                None,
            );
        }
    }

    pub(crate) fn candidate(&mut self, seam: &mut Admission, attempt: &str, route: Route) {
        if let Some(r) = self.pending.iter_mut().find(|r| r.offer.attempt == attempt) {
            if r.routes.len() < MAX_ROUTES {
                r.routes.push(route);
            }
        } else {
            seam.add_candidate(attempt, route.address, route.ready, route.kind);
        }
    }

    pub(crate) fn offer(
        &mut self,
        ctx: &mut Context<'_, impl Signaling>,
        offer: Offer,
    ) -> Result<(), Failure> {
        if ctx.peers.contains_key(&offer.attempt)
            || self
                .pending
                .iter()
                .any(|r| r.offer.attempt == offer.attempt)
        {
            return Ok(());
        }
        let attempt = ctx.monitor.next_attempt();
        ctx.monitor.note(
            Some(attempt),
            "signaling",
            "offer",
            "Received a connection request.",
            None,
        );
        if !self.policy.allows(offer.peer.owner) {
            return ctx.decline(
                &offer,
                attempt,
                "policy",
                "Admission policy declined this request.",
            );
        }
        if !self.approval.must_ask(offer.account) {
            return ctx.admit(offer, attempt, Vec::new());
        }
        if self.pending.len() >= MAX_WAITING {
            return ctx.decline(&offer, attempt, "busy", "The approval queue is full.");
        }
        let Ok(id) = token() else {
            return ctx.decline(
                &offer,
                attempt,
                "failed",
                "Could not create an approval request.",
            );
        };
        self.pending.push(Request {
            id,
            attempt,
            expires: Instant::now() + TIMEOUT,
            expires_ms: timestamp_ms().saturating_add(TIMEOUT.as_secs() * 1000),
            offer,
            routes: Vec::new(),
        });
        ctx.monitor.note(
            Some(attempt),
            "approval",
            "pending",
            "Waiting for local approval.",
            None,
        );
        Ok(())
    }

    pub(crate) fn expire(&mut self, ctx: &mut Context<'_, impl Signaling>) -> Result<(), Failure> {
        // Deadlines are monotonic and queued in arrival order.
        while self
            .pending
            .first()
            .is_some_and(|r| r.expires <= Instant::now())
        {
            let r = self.pending.remove(0);
            ctx.decline(&r.offer, r.attempt, "expired", "Local approval timed out.")?;
        }
        Ok(())
    }

    pub(crate) fn decide(
        &mut self,
        ctx: &mut Context<'_, impl Signaling>,
        id: &str,
        allow: bool,
    ) -> Result<(), Failure> {
        let Some(pos) = self.pending.iter().position(|r| r.id == id) else {
            return Ok(());
        };
        let r = self.pending.remove(pos);
        if r.expires <= Instant::now() {
            ctx.decline(&r.offer, r.attempt, "expired", "Local approval timed out.")
        } else if !allow {
            ctx.decline(
                &r.offer,
                r.attempt,
                "denied",
                "The host denied this request.",
            )
        } else {
            ctx.admit(r.offer, r.attempt, r.routes)
        }
    }
}

/// Borrowed only while dispatching an offer or a local decision.
pub(crate) struct Context<'a, S> {
    pub seam: &'a mut Admission,
    pub client: &'a S,
    pub peers: &'a mut HashMap<String, Introduced>,
    pub monitor: &'a mut Monitor,
    pub settings: &'a app::Settings,
}

impl<S: Signaling> Context<'_, S> {
    fn decline(
        &mut self,
        offer: &Offer,
        attempt: u64,
        event: &'static str,
        message: &'static str,
    ) -> Result<(), Failure> {
        self.monitor
            .note(Some(attempt), "approval", event, message, None);
        self.client.answer(&offer.attempt, &offer.from, None)
    }

    fn admit(&mut self, offer: Offer, attempt: u64, routes: Vec<Route>) -> Result<(), Failure> {
        let Offer {
            attempt: key,
            from,
            name,
            account,
            peer,
        } = offer;
        if occupancy(self.seam) == 0 && !self.settings.output.is_empty() {
            self.seam.select_output(Some(self.settings.output.clone()));
        }
        let result = self.seam.new_attempt(&key, peer).and_then(|()| {
            for route in routes {
                self.seam
                    .add_candidate(&key, route.address, route.ready, route.kind);
            }
            // Port zero requests the configured base.
            self.seam
                .begin_p2p(&key, 0)
                .inspect_err(|_| self.seam.end_connection(&key))
        });
        match result {
            Ok(host) => {
                self.peers.insert(
                    key.clone(),
                    Introduced {
                        from: from.clone(),
                        name,
                        account,
                        local_id: attempt,
                    },
                );
                self.client.answer(&key, &from, Some(host))?;
                self.monitor.note(
                    Some(attempt),
                    "connectivity",
                    "negotiating",
                    "Accepted the request. Looking for a network path.",
                    None,
                );
            }
            Err(err) => {
                use lowlat::admission::Error;
                let message = match err {
                    Error::AtCapacity => "The host is at its guest limit.",
                    Error::Withdrawn => "The client withdrew the offer.",
                    Error::Fingerprint => {
                        "The browser's certificate fingerprint was missing or invalid."
                    }
                    Error::PortalUnavailable => {
                        "No attended share is available. Start screen sharing on the host."
                    }
                    Error::Io => "Could not start the network socket or guest thread.",
                    Error::Crypto => "Could not prepare session credentials.",
                    _ => "The host could not start this connection.",
                };
                self.monitor
                    .note(Some(attempt), "admission", "failed", message, None);
                self.client.answer(&key, &from, None)?;
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::Signal;
    use lowlat::admission::{Config, HostCredentials, Kind, Peer, Transport};
    use std::cell::RefCell;
    use std::net::SocketAddr;
    use std::num::NonZeroU64;

    #[derive(Default)]
    struct Mock(RefCell<Vec<(String, bool)>>);

    impl Signaling for Mock {
        async fn receive(&mut self) -> Signal {
            Signal::Closed
        }
        fn advertise(&self, _: &str, _: u32, _: u32) -> Result<(), Failure> {
            Ok(())
        }
        fn answer(&self, _: &str, to: &str, host: Option<HostCredentials>) -> Result<(), Failure> {
            self.0.borrow_mut().push((to.into(), host.is_some()));
            Ok(())
        }
        fn candidate(
            &self,
            _: &str,
            _: &str,
            _: SocketAddr,
            _: bool,
            _: bool,
        ) -> Result<(), Failure> {
            unreachable!()
        }
        fn ready(&self, _: &str, _: &str) -> Result<(), Failure> {
            unreachable!()
        }
    }

    fn offer(id: u64, owner: bool) -> Offer {
        Offer {
            attempt: "wire-secret".into(),
            from: format!("address-{id}"),
            name: "Alice".into(),
            account: NonZeroU64::new(id),
            peer: Peer {
                ufrag: "opaque".into(),
                pwd: "private".into(),
                aes256: None,
                transport: Transport::Bud,
                fingerprint: None,
                permissions: lowlat::inject::Permissions {
                    pointer: false,
                    gamepad: false,
                    keyboard: false,
                },
                owner,
            },
        }
    }

    fn with_gate(f: impl FnOnce(&mut Gate, &mut Context<'_, Mock>)) {
        let mut gate = Gate::new(
            AdmissionPolicy {
                reject_all: false,
                allow_guests: false,
            },
            ApprovalPolicy::parse(true, "42"),
        );
        // Zero capacity exercises the actual admission call after approval
        // without binding sockets or opening input devices in tests.
        let mut ctx = Context {
            seam: &mut Admission::new(Config {
                pad_sink: None,
                microphone: None,
                exclusive_pointer: false,
                rumble_probe: false,
                exclusive_hold_ms: 100.0,
                cg_level: 1,
                base_port: 0,
                shared_address_space: false,
                max_guests: 0,
                servers: vec![],
                stream: None,
            }),
            client: &Mock::default(),
            peers: &mut HashMap::new(),
            monitor: &mut Monitor::new("mock"),
            settings: &app::Settings {
                output: String::new(),
                bitrate_mbps: 10,
                fps: 60,
                full_fps: true,
                host_os: 0,
                accept_microphone: false,
                guest_clipboard: app::Clipboard::Off,
                fake_output: false,
            },
        };
        f(&mut gate, &mut ctx);
    }

    #[test]
    fn duplicate_cannot_replace_the_original_or_inherit_approval() {
        with_gate(|gate, ctx| {
            gate.offer(ctx, offer(12, true)).unwrap();
            gate.offer(ctx, offer(42, true)).unwrap();
            assert!(ctx.client.0.borrow().is_empty());
            assert!(ctx.peers.is_empty());
            assert_eq!(gate.pending.len(), 1);
            let state = gate.state();
            assert_eq!(state[0]["account"], "12");
            for field in ["wire-secret", "address-", "private", "opaque"] {
                assert!(!state.to_string().contains(field));
            }
            let id = state[0]["id"].as_str().unwrap();
            gate.decide(ctx, "wire-secret", true).unwrap();
            assert_eq!(gate.pending.len(), 1);
            gate.decide(ctx, id, true).unwrap();
            gate.decide(ctx, id, true).unwrap();
            assert!(gate.pending.is_empty());
            assert_eq!(*ctx.client.0.borrow(), vec![("address-12".into(), false)]);
            gate.offer(ctx, offer(12, true)).unwrap();
            gate.decide(ctx, id, true).unwrap();
            assert_eq!(gate.pending.len(), 1);
            assert_ne!(gate.pending[0].id, id);
        });
    }

    #[test]
    fn policy_applies_before_trust_and_expiry_precedes_actions() {
        with_gate(|gate, ctx| {
            gate.offer(ctx, offer(42, false)).unwrap();
            assert_eq!(*ctx.client.0.borrow(), vec![("address-42".into(), false)]);
            gate.offer(ctx, offer(42, true)).unwrap();
            assert!(gate.pending.is_empty());
            assert_eq!(ctx.client.0.borrow().len(), 2);
            gate.offer(ctx, offer(0, true)).unwrap();
            assert_eq!(gate.state()[0]["account"], "");
            let id = gate.pending[0].id.clone();
            gate.pending[0].expires = Instant::now();
            gate.decide(ctx, &id, true).unwrap();
            assert!(gate.pending.is_empty());
            gate.offer(ctx, offer(0, true)).unwrap();
            gate.pending[0].expires = Instant::now();
            gate.expire(ctx).unwrap();
            assert!(gate.pending.is_empty());
            assert_eq!(ctx.client.0.borrow().len(), 4);
            assert!(ctx.client.0.borrow().iter().all(|(_, approved)| !*approved));
        });
    }

    #[test]
    fn cancellation_drops_routes_and_stale_decisions() {
        with_gate(|gate, ctx| {
            gate.offer(ctx, offer(3, true)).unwrap();
            let id = gate.pending[0].id.clone();
            for _ in 0..MAX_ROUTES + 3 {
                gate.candidate(
                    ctx.seam,
                    "wire-secret",
                    Route {
                        address: "127.0.0.1:1".parse().unwrap(),
                        kind: Kind::Direct,
                        ready: false,
                    },
                );
            }
            assert_eq!(gate.pending[0].routes.len(), MAX_ROUTES);
            assert!(gate.cancel("wire-secret").is_some());
            gate.decide(ctx, &id, true).unwrap();
            assert!(ctx.client.0.borrow().is_empty());
            gate.offer(ctx, offer(4, true)).unwrap();
            gate.disconnect(ctx.monitor);
            assert!(gate.pending.is_empty());
            gate.offer(ctx, offer(5, true)).unwrap();
            let id = gate.pending[0].id.clone();
            gate.decide(ctx, &id, false).unwrap();
            assert_eq!(*ctx.client.0.borrow(), vec![("address-5".into(), false)]);
        });
    }

    #[test]
    fn decisions_may_arrive_in_reverse_order() {
        with_gate(|gate, ctx| {
            gate.offer(ctx, offer(12, true)).unwrap();
            let mut other = offer(13, true);
            other.attempt = "different-wire-id".into();
            gate.offer(ctx, other).unwrap();
            let first = gate.pending[0].id.clone();
            let second = gate.pending[1].id.clone();
            gate.decide(ctx, &second, false).unwrap();
            gate.decide(ctx, &second, true).unwrap();
            assert_eq!(gate.pending[0].id, first);
            gate.decide(ctx, &first, false).unwrap();
            assert_eq!(
                *ctx.client.0.borrow(),
                vec![("address-13".into(), false), ("address-12".into(), false)]
            );
        });
    }

    #[test]
    fn local_decisions_require_a_boolean_and_token() {
        let id = token().unwrap();
        let frame = |allow| {
            json!({"approval":{"id":id,"allow":allow}})
                .to_string()
                .into_bytes()
        };
        assert_eq!(decision(&frame(json!(false))), Some((id.clone(), false)));
        assert!(decision(&frame(json!("true"))).is_none());
        assert!(decision(br#"{"approval":{"id":"12","allow":true}}"#).is_none());
    }
}
