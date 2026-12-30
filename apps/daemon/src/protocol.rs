//! Application-facing signaling contract and the Parsec wire adapter.
//! An adapter vouches for account identity and permissions. These fields
//! must originate with authenticated signaling, never the peer's offer data.
use std::net::SocketAddr;
use std::num::NonZeroU64;

use lowlat::admission::{HostCredentials, Kind, Peer, Transport};

pub(crate) struct Offer {
    pub attempt: String,
    pub from: String,
    pub name: String,
    pub account: Option<NonZeroU64>,
    pub peer: Peer,
}

pub(crate) enum Signal {
    Offer(Offer),
    Candidate { attempt: String, route: Route },
    Cancel(String),
    Closed,
    Malformed,
    Ignored,
}

#[derive(Clone, Copy)]
pub(crate) struct Route {
    pub address: SocketAddr,
    pub ready: bool,
    pub kind: Kind,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Failure {
    pub status: Option<u16>,
}

pub(crate) trait Signaling {
    async fn receive(&mut self) -> Signal;
    fn advertise(&self, name: &str, capacity: u32, players: u32) -> Result<(), Failure>;
    fn answer(&self, attempt: &str, to: &str, host: Option<HostCredentials>)
    -> Result<(), Failure>;
    fn candidate(
        &self,
        attempt: &str,
        to: &str,
        addr: SocketAddr,
        lan: bool,
        from_stun: bool,
    ) -> Result<(), Failure>;
    fn ready(&self, attempt: &str, to: &str) -> Result<(), Failure>;
}

pub(crate) trait Connector {
    const NAME: &'static str;
    async fn connect(&self) -> Result<impl Signaling, Failure>;
}

use crate::read;
pub(crate) use lowlat_kessel::Backoff;
use lowlat_kessel::message::{
    Answer, AnswerData, CancelRelay, Candex, CandexRelay, CandidateData, ConnUpdate, Credentials,
    HostDataBase, Inbound, OfferRelay, Relayed, no_credentials,
};
use lowlat_kessel::{Client, Connect, Role};

pub(crate) struct Parsec(Connect);

impl Parsec {
    pub(crate) fn new(server: String, session: String) -> Self {
        Self(Connect {
            server,
            session_id: session,
            role: Role::Host,
            build: APP_V.to_string(),
            sdk_version: SDK_V,
            keepalive: lowlat_kessel::client::KEEPALIVE,
        })
    }
}

impl From<lowlat_kessel::Error> for Failure {
    fn from(err: lowlat_kessel::Error) -> Self {
        Self {
            status: match err {
                lowlat_kessel::Error::Upgrade(status) => status,
                _ => None,
            },
        }
    }
}

impl Connector for Parsec {
    const NAME: &'static str = "parsec";

    async fn connect(&self) -> Result<impl Signaling, Failure> {
        let client = Client::connect(&self.0).await?;
        // The service uses this bare greeting to register every new connection.
        client.send_text("__ping__")?;
        Ok(client)
    }
}

impl Signaling for Client {
    async fn receive(&mut self) -> Signal {
        match self.recv().await {
            Some(message) => decode(message).unwrap_or(Signal::Malformed),
            None => Signal::Closed,
        }
    }

    fn advertise(&self, name: &str, capacity: u32, players: u32) -> Result<(), Failure> {
        self.send("conn_update", &advertisement(name, capacity, players))?;
        Ok(())
    }

    fn answer(
        &self,
        attempt: &str,
        to: &str,
        host: Option<HostCredentials>,
    ) -> Result<(), Failure> {
        let approved = host.is_some();
        let creds = host.map_or_else(no_credentials, |host| Credentials {
            aes256: (!host.aes256.is_empty()).then_some(host.aes256),
            fingerprint: host.fingerprint,
            ice_ufrag: host.ufrag,
            ice_pwd: host.pwd,
        });
        self.send(
            "answer",
            &Answer {
                approved,
                attempt_id: attempt,
                data: AnswerData {
                    base: HostDataBase::default(),
                    creds: &creds,
                },
                to,
            },
        )?;
        Ok(())
    }

    fn candidate(
        &self,
        attempt: &str,
        to: &str,
        addr: SocketAddr,
        lan: bool,
        from_stun: bool,
    ) -> Result<(), Failure> {
        self.send(
            "candex",
            &candex(
                attempt,
                to,
                addr.ip().to_string(),
                addr.port(),
                lan,
                from_stun,
                false,
            ),
        )?;
        Ok(())
    }

    fn ready(&self, attempt: &str, to: &str) -> Result<(), Failure> {
        self.send(
            "candex",
            &candex(
                attempt,
                to,
                READY_PLACEHOLDER.to_string(),
                READY_PORT,
                false,
                false,
                true,
            ),
        )?;
        Ok(())
    }
}

fn decode(message: Inbound) -> serde_json::Result<Signal> {
    Ok(match message.action.as_str() {
        "offer_relay" => {
            let offer: OfferRelay = serde_json::from_value(message.payload)?;
            if offer.attempt_id.is_empty() || offer.from.is_empty() {
                return Ok(Signal::Malformed);
            }
            let transport = if offer.data.wants_web() {
                Transport::Web
            } else {
                Transport::Bud
            };
            Signal::Offer(Offer {
                attempt: offer.attempt_id,
                from: offer.from,
                name: offer
                    .user
                    .name
                    .chars()
                    .filter(|ch| !ch.is_control())
                    .take(80)
                    .collect(),
                account: NonZeroU64::new(offer.user.id),
                peer: Peer {
                    ufrag: offer.data.creds.ice_ufrag,
                    pwd: offer.data.creds.ice_pwd,
                    aes256: offer.data.creds.aes256,
                    transport,
                    fingerprint: offer.data.creds.fingerprint,
                    permissions: lowlat::inject::Permissions {
                        keyboard: offer.permissions.keyboard,
                        pointer: offer.permissions.mouse,
                        gamepad: offer.permissions.gamepad,
                    },
                    owner: offer.is_owner,
                },
            })
        }
        "candex_relay" => {
            let relay: CandexRelay = serde_json::from_value(message.payload)?;
            let route = match relay.data.read() {
                Relayed::Ready => Route {
                    address: UNREAD_MARKER_ADDRESS,
                    ready: true,
                    kind: Kind::Direct,
                },
                Relayed::Probe(address) => Route {
                    address,
                    ready: false,
                    kind: Kind::marked(relay.data.lan, relay.data.from_stun),
                },
                Relayed::Unreadable => return Ok(Signal::Ignored),
            };
            Signal::Candidate {
                attempt: relay.attempt_id,
                route,
            }
        }
        "offer_cancel_relay" => {
            let cancel: CancelRelay = serde_json::from_value(message.payload)?;
            Signal::Cancel(cancel.attempt_id)
        }
        "close" => Signal::Closed,
        _ => Signal::Ignored,
    })
}

/// The generation this host implements, as the wire wants it: a string.
const APP_V: &str = "150-104a";
const SDK_V: u32 = 0x0006_0000;

/// The address on a readiness marker is ignored by the receiver, so this is a
/// placeholder rather than anywhere we can be reached. A widely deployed peer
/// sends this exact value, which is what establishes that it is ignored.
const READY_PLACEHOLDER: &str = "1.2.3.4";
const READY_PORT: u16 = 1234;

/// Stands in for the address on an inbound readiness marker.
///
/// The marker's address is ignored and must never reach the candidate table,
/// so nothing is lost by not carrying it -- and passing a real-looking one
/// would invite somebody to start probing it.
const UNREAD_MARKER_ADDRESS: SocketAddr =
    SocketAddr::new(std::net::IpAddr::V6(std::net::Ipv6Addr::UNSPECIFIED), 0);

fn advertisement(name: &str, capacity: u32, players: u32) -> ConnUpdate {
    ConnUpdate {
        loader_v: 0,
        service_v: 0,
        os: "linux".to_string(),
        os_v: read("/proc/sys/kernel/osrelease"),
        platform: "linux".to_string(),
        app_v: APP_V.to_string(),
        sdk_v: SDK_V,
        device_id: read("/etc/machine-id"),
        mode: "desktop".to_string(),
        name: name.to_string(),
        desc: String::new(),
        game_id: String::new(),
        secret: String::new(),
        max_players: capacity,
        players,
        is_public: false,
        guests: Vec::new(),
    }
}

/// One outbound candidate, or a readiness marker.
fn candex<'a>(
    attempt: &'a str,
    to: &'a str,
    ip: String,
    port: u16,
    lan: bool,
    from_stun: bool,
    sync: bool,
) -> Candex<'a> {
    Candex {
        attempt_id: attempt,
        data: CandidateData {
            base: HostDataBase::default(),
            ip,
            port,
            lan,
            from_stun,
            sync,
        },
        to,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_relay_identity_controls_admission() {
        let mut message = Inbound {
            action: "offer_relay".into(),
            payload: json!({
                "attempt_id":"private-wire-id", "from":"42", "skip_approval":true,
                "data":{"creds":{"ice_ufrag":"test","ice_pwd":"sample"}, "user":{"id":42},"is_owner":true}
            }),
        };
        let Signal::Offer(peer) = decode(message.clone()).unwrap() else {
            panic!()
        };
        assert_eq!(peer.account, None);
        assert!(!peer.peer.owner);
        assert_eq!(peer.peer.transport, Transport::Bud);
        message.payload["user"] = json!({"id":0, "name":"alice"});
        let Signal::Offer(peer) = decode(message.clone()).unwrap() else {
            panic!()
        };
        assert_eq!(peer.account, None);
        message.payload["user"] = json!({"id":u64::MAX, "name":"a\nb"});
        message.payload["is_owner"] = json!(true);
        message.payload["permissions"] = json!({"keyboard":false,"mouse":false,"gamepad":true});
        message.payload["data"]["mode"] = json!(2);
        let Signal::Offer(peer) = decode(message).unwrap() else {
            panic!()
        };
        assert_eq!(peer.account, NonZeroU64::new(u64::MAX));
        assert_eq!(peer.name, "ab");
        assert!(peer.peer.owner && peer.peer.permissions.gamepad);
        assert!(!peer.peer.permissions.pointer && !peer.peer.permissions.keyboard);
        assert_eq!(peer.peer.transport, Transport::Web);
    }

    #[test]
    fn readiness_and_withdrawal_cannot_become_network_probes() {
        let mut msg = Inbound {
            action: "candex_relay".into(),
            payload: json!({
                "attempt_id":"offer","data":{"ip":"1.2.3.4","port":1234,"sync":true}
            }),
        };
        let Signal::Candidate { route, .. } = decode(msg.clone()).unwrap() else {
            panic!()
        };
        assert!(route.ready && route.address.ip().is_unspecified());
        msg.payload["data"]["sync"] = json!(false);
        msg.payload["data"]["from_stun"] = json!(true);
        let Signal::Candidate { route, .. } = decode(msg.clone()).unwrap() else {
            panic!()
        };
        assert!(!route.ready);
        assert_eq!(route.kind, Kind::marked(false, true));
        msg.action = "offer_cancel_relay".into();
        assert!(matches!(decode(msg).unwrap(), Signal::Cancel(id) if id == "offer"));
    }
}
