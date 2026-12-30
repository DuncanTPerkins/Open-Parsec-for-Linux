//! Attended screencast. Each service admission consumes exactly one grant.
//! A stream can reopen the frame source on rebuild, but the guest owns the
//! grant. Dropping that guest shuts down every descriptor for this session.
use std::io::{self, Read, Write};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use lowlat_capture::{Frame, Plane};
use lowlat_common::clock::Time;
use lowlat_inject::event::Permissions;

const WIDTH: usize = 1280;
const HEIGHT: usize = 720;
const Y: usize = WIDTH * HEIGHT;
const BYTES: usize = Y * 3 / 2;

pub(crate) fn enabled() -> bool {
    lowlat_common::devices::portal()
}

#[derive(Debug)]
pub(crate) struct Slot {
    grant: Mutex<Weak<Grant>>,
    audio: Arc<AtomicBool>,
}

impl Default for Slot {
    fn default() -> Self {
        Self {
            grant: Mutex::default(),
            audio: Arc::new(AtomicBool::new(!enabled())),
        }
    }
}

#[derive(Debug)]
pub(crate) struct Grant {
    socket: UnixStream,
    pub(crate) input: bool,
    share_audio: bool,
    audio: Arc<AtomicBool>,
}

impl Slot {
    pub(crate) fn allows_audio(&self) -> bool {
        self.audio.load(Ordering::Acquire)
    }

    pub(crate) fn reserve(&self) -> io::Result<Arc<Grant>> {
        self.attach(lowlat_common::devices::owner_socket(
            "open-parsec-portal.sock",
        )?)
    }

    fn attach(&self, mut socket: UnixStream) -> io::Result<Arc<Grant>> {
        let mut slot = self
            .grant
            .lock()
            .map_err(|_| io::Error::other("portal unavailable"))?;
        if slot.upgrade().is_some() {
            return Err(io::ErrorKind::AlreadyExists.into());
        }
        socket.set_read_timeout(Some(Duration::from_millis(500)))?;
        socket.set_write_timeout(Some(Duration::from_millis(500)))?;
        socket.write_all(b"R")?;
        let mut kind = [0; 1];
        socket.read_exact(&mut kind)?;
        let (input, share_audio) = match kind {
            [b'I'] => (true, false),
            [b'V'] => (false, false),
            [b'A'] => (false, true),
            [b'B'] => (true, true),
            _ => return Err(io::ErrorKind::PermissionDenied.into()),
        };
        self.audio.store(false, Ordering::Release);
        let grant = Arc::new(Grant {
            socket,
            input,
            share_audio,
            audio: self.audio.clone(),
        });
        *slot = Arc::downgrade(&grant);
        Ok(grant)
    }

    pub(crate) fn source(&self) -> io::Result<Source> {
        let grant = self
            .grant
            .lock()
            .ok()
            .and_then(|s| s.upgrade())
            .ok_or(io::ErrorKind::NotConnected)?;
        let socket = grant.socket.try_clone()?;
        socket.set_read_timeout(Some(Duration::from_secs(5)))?;
        Ok(Source {
            grant: Arc::downgrade(&grant),
            socket,
            pixels: vec![0; BYTES],
            index: 0,
        })
    }
}

impl Grant {
    pub(crate) fn limit(&self, permissions: &mut Permissions) {
        permissions.gamepad = false;
        permissions.pointer &= self.input;
        permissions.keyboard &= self.input;
    }
}

impl Drop for Grant {
    fn drop(&mut self) {
        self.audio.store(false, Ordering::Release);
        let _ = self.socket.shutdown(Shutdown::Both);
    }
}

pub(crate) struct Source {
    grant: Weak<Grant>,
    socket: UnixStream,
    pixels: Vec<u8>,
    index: u64,
}

impl Drop for Source {
    fn drop(&mut self) {
        if let Some(grant) = self.grant.upgrade() {
            grant.audio.store(false, Ordering::Release);
        }
    }
}

impl Source {
    /// A frame request returns a fresh NV12 image or a repeat indication.
    /// Revocation, EOF and partial frames all end the stream.
    pub(crate) fn acquire(&mut self) -> io::Result<(Frame<'_>, bool)> {
        let captured_at = Time::now();
        self.socket.write_all(b"F")?;
        let mut response = [0; 1];
        self.socket.read_exact(&mut response)?;
        let changed = match response {
            [b'F'] => {
                self.socket.read_exact(&mut self.pixels)?;
                true
            }
            [b'='] if self.index > 0 => false,
            _ => return Err(io::ErrorKind::InvalidData.into()),
        };
        // Never start system audio before the first authorized picture.
        if self.index == 0 {
            let grant = self.grant.upgrade().ok_or(io::ErrorKind::NotConnected)?;
            grant.audio.store(grant.share_audio, Ordering::Release);
        }
        let index = self.index;
        self.index = self.index.wrapping_add(1);
        let (y, uv) = self.pixels.split_at(Y);
        Ok((
            Frame {
                width: 1280,
                height: 720,
                luma: Plane {
                    bytes: y,
                    stride: WIDTH,
                },
                chroma: Plane {
                    bytes: uv,
                    stride: WIDTH,
                },
                captured_at,
                index,
            },
            changed,
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_grant_is_bound_to_one_guest_and_closes_on_departure() {
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let worker = std::thread::spawn(move || {
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"R");
            agent.write_all(b"V").unwrap();
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"F");
            agent.write_all(b"F").unwrap();
            agent.write_all(&vec![42; BYTES]).unwrap();
            agent.read_exact(&mut command).unwrap();
            agent.write_all(b"=").unwrap();
            assert_eq!(agent.read(&mut command).unwrap(), 0);
        });
        assert!(slot.source().is_err());
        let grant = slot.attach(host).unwrap();
        assert!(!slot.allows_audio());
        let mut permissions = Permissions {
            pointer: true,
            keyboard: true,
            gamepad: true,
        };
        grant.limit(&mut permissions);
        assert!(!permissions.pointer && !permissions.keyboard && !permissions.gamepad);
        assert!(slot.attach(UnixStream::pair().unwrap().0).is_err());
        let mut source = slot.source().unwrap();
        let (frame, changed) = source.acquire().unwrap();
        assert!(changed);
        assert_eq!(frame.luma.bytes.len(), Y);
        assert_eq!(frame.chroma.bytes.len(), Y / 2);
        assert_eq!(frame.chroma.bytes[0], 42);
        // The exact borrowed planes handed to the encoder must produce a
        // decodable first access unit without a DRM node or a GPU.
        use lowlat_encode::{Encoder, Poll};
        let mut codec = lowlat_encode::software::Encoder::new(1280, 720, 30, 5_000_000).unwrap();
        codec.submit(&frame, true).unwrap();
        let deadline = std::time::Instant::now() + Duration::from_secs(3);
        loop {
            if let Poll::Ready {
                bitstream,
                keyframe,
            } = codec.poll().unwrap()
            {
                assert!(keyframe && bitstream.starts_with(&[0, 0, 0, 1]));
                break;
            }
            assert!(std::time::Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(1));
        }
        assert!(!source.acquire().unwrap().1);
        assert!(!slot.allows_audio());
        drop(grant);
        worker.join().unwrap();
        assert!(source.acquire().is_err());
        assert!(slot.source().is_err());
    }

    #[test]
    fn audio_requires_consent_and_a_live_frame() {
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let worker = std::thread::spawn(move || {
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            agent.write_all(b"A").unwrap();
            agent.read_exact(&mut command).unwrap();
            agent.write_all(b"F").unwrap();
            agent.write_all(&vec![42; BYTES]).unwrap();
        });
        let grant = slot.attach(host).unwrap();
        assert!(!grant.input);
        assert!(!slot.allows_audio());
        let mut source = slot.source().unwrap();
        source.acquire().unwrap();
        assert!(slot.allows_audio());
        drop(source);
        assert!(!slot.allows_audio());
        worker.join().unwrap();
    }

    #[test]
    fn invalid_or_incomplete_frames_never_become_a_picture() {
        for response in [b"=".as_slice(), b"Fshort", b"X"] {
            let slot = Slot::default();
            let (host, mut agent) = UnixStream::pair().unwrap();
            let worker = std::thread::spawn(move || {
                let mut command = [0];
                agent.read_exact(&mut command).unwrap();
                agent.write_all(b"I").unwrap();
                agent.read_exact(&mut command).unwrap();
                agent.write_all(response).unwrap();
            });
            let grant = slot.attach(host).unwrap();
            assert!(grant.input);
            assert!(slot.source().unwrap().acquire().is_err());
            worker.join().unwrap();
        }
    }
}
