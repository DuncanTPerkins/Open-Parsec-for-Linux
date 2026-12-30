//! Select the input path for a guest. An attended portal share can only use
//! the companion's existing consent-bound libei sender. Failure or revocation
//! leaves the guest view-only for the remainder of its connection.

use crate::event::{Device, Event, Sink};
use crate::uinput;
use lowlat_common::devices;
use std::io::{self, Read, Write};
use std::os::unix::net::UnixStream;
use std::time::Duration;

#[derive(Debug)]
#[allow(
    clippy::large_enum_variant,
    reason = "one inline sink per guest without allocation on the event path"
)]
pub enum Devices {
    Kernel(uinput::Devices),
    Portal(Option<UnixStream>, bool),
}

impl Devices {
    pub fn forward_reports(&mut self, to: crate::Forward) {
        if let Self::Kernel(devices) = self {
            devices.forward_reports(to);
        }
    }

    pub fn written(&mut self) -> Option<crate::PadWritten> {
        match self {
            Self::Kernel(devices) => devices.written(),
            Self::Portal(..) => None,
        }
    }

    pub fn create(guest: &str) -> Result<Self, String> {
        if devices::portal() {
            Self::attended()
                .map_err(|error| format!("portal input unavailable, view-only ({error})"))
        } else {
            uinput::Devices::create(guest)
                .map(Self::Kernel)
                .map_err(|error| error.to_string())
        }
    }

    fn attended() -> io::Result<Self> {
        let mut socket = devices::owner_socket("open-parsec-input.sock")?;
        socket.set_read_timeout(Some(Duration::from_millis(750)))?;
        let mut version = [0; 4];
        socket.read_exact(&mut version)?;
        if version != *b"OEI1" && version != *b"OEI2" {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
        socket.set_nonblocking(true)?;
        Ok(Self::Portal(Some(socket), false))
    }

    pub fn tick(&mut self) {
        if let Self::Kernel(devices) = self {
            devices.tick();
        }
    }

    pub fn rumble(&mut self) -> Option<uinput::Rumble> {
        match self {
            Self::Kernel(devices) => devices.rumble(),
            Self::Portal(..) => None,
        }
    }
}

impl Sink for Devices {
    fn set_secondary(&mut self, secondary: bool) {
        if let Self::Portal(_, target) = self {
            *target = secondary;
        }
    }

    fn emit(&mut self, device: Device, events: &[Event]) {
        match self {
            Self::Kernel(devices) => devices.emit(device, events),
            Self::Portal(Some(socket), secondary)
                if !events.is_empty() && !matches!(device, Device::Gamepad(_)) =>
            {
                if let Err(error) = send(socket, events, *secondary) {
                    // A partial packet cannot be retried as a new one. Close the
                    // lease so the companion releases held buttons and keys.
                    *self = Self::Portal(None, false);
                    lowlat_common::log_warn!("inject: portal input ended, view-only ({error})");
                }
            }
            Self::Portal(..) => {}
        }
    }

    fn takes_reports(&self) -> bool {
        matches!(self, Self::Kernel(devices) if devices.takes_reports())
    }

    fn report(&mut self, pad: u32, inbound: &lowlat_core::pad::Inbound<'_>) {
        if let Self::Kernel(devices) = self {
            devices.report(pad, inbound);
        }
    }

    fn unplug(&mut self, pad: u32) {
        if let Self::Kernel(devices) = self {
            devices.unplug(pad);
        }
    }
}

/// One count byte and up to 64 little-endian (kind, code, value) tuples.
/// The injector already enforces the guest's permissions and tracks releases.
fn send(socket: &mut UnixStream, events: &[Event], secondary: bool) -> io::Result<()> {
    let mut packet = [0; 1 + 64 * 8];
    let mut remaining = &mut packet[..];
    let count = u8::try_from(events.len()).map_err(|_| io::ErrorKind::InvalidData)?;
    if !(1..=64).contains(&count) {
        return Err(io::ErrorKind::InvalidData.into());
    }
    // OEI2 reserves the high bit for the secondary monitor.
    remaining.write_all(&[count | (u8::from(secondary) << 7)])?;
    for event in events {
        remaining.write_all(&event.kind.to_le_bytes())?;
        remaining.write_all(&event.code.to_le_bytes())?;
        remaining.write_all(&event.value.to_le_bytes())?;
    }
    let len = 1 + 8 * events.len();
    socket.write_all(packet.get(..len).ok_or(io::ErrorKind::InvalidData)?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn attended_input_skips_gamepads_and_stays_disabled_on_revoke() {
        let (client, mut peer) = UnixStream::pair().unwrap();
        let mut sink = Devices::Portal(Some(client), false);
        assert!(!sink.takes_reports());
        let key = Event {
            kind: 1,
            code: 30,
            value: 1,
        };
        sink.emit(Device::Gamepad(0), &[key]);
        sink.emit(Device::Keyboard, &[key]);
        let mut packet = [0; 9];
        peer.read_exact(&mut packet).unwrap();
        assert_eq!(packet, [1, 1, 0, 30, 0, 1, 0, 0, 0]);
        sink.set_secondary(true);
        sink.emit(Device::Keyboard, &[key]);
        peer.read_exact(&mut packet).unwrap();
        assert_eq!(packet[0], 0x81);
        sink.set_secondary(false);
        sink.emit(Device::Keyboard, &[key]);
        peer.read_exact(&mut packet).unwrap();
        assert_eq!(packet[0], 1);
        peer.set_nonblocking(true).unwrap();
        assert_eq!(
            peer.read(&mut packet).unwrap_err().kind(),
            io::ErrorKind::WouldBlock
        );
        drop(peer);
        sink.emit(Device::Keyboard, &[key]);
        assert!(matches!(sink, Devices::Portal(None, _)));
        assert!(sink.rumble().is_none());
    }
}
