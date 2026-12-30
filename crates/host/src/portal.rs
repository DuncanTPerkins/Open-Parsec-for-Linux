//! Attended screencast. Each service admission consumes exactly one grant.
//! A stream can reopen the frame source on rebuild, but the guest owns the
//! grant. Dropping that guest shuts down every descriptor for this session.
mod dmabuf;

use std::io::{self, Read, Write};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use lowlat_capture::{Frame, Plane};
use lowlat_common::clock::Time;
use lowlat_inject::event::Permissions;

// OPV2 is tightly packed SDR NV12 with limited-range BT.709 samples.
// Header integers are little endian. The first complete frame and the
// first frame after every encoder rebuild must always contain both planes.
const HEADER_BYTES: usize = 24;
const MAX_AXIS: u32 = 8192;
const MAX_PIXELS: u32 = 7680 * 4320;
const INPUT: u8 = 1;
const AUDIO: u8 = 2;
const CLIPBOARD: u8 = 4;
const SECOND: u8 = 8;
const MODES: u8 = 16;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Video {
    pub width: u32,
    pub height: u32,
    pub refresh: u32,
    luma_bytes: usize,
    frame_bytes: usize,
}

impl Video {
    fn parse(header: &[u8; HEADER_BYTES]) -> io::Result<(Self, u8)> {
        let flags = header[4];
        if &header[..4] != b"OPV2"
            || flags & !(INPUT | AUDIO | CLIPBOARD | SECOND | MODES) != 0
            || (flags & CLIPBOARD != 0 && flags & INPUT == 0)
            || header[5..8] != [0; 3]
        {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let read = |offset: usize| {
            u32::from_le_bytes([
                header[offset],
                header[offset + 1],
                header[offset + 2],
                header[offset + 3],
            ])
        };
        let (width, height, num, den) = (read(8), read(12), read(16), read(20));
        if width.min(height) < 64
            || width.max(height) > MAX_AXIS
            || (width | height) & 1 != 0
            || !(1..=1_000_000).contains(&den)
            || num > 1_000_000_000
            || (num == 0 && den != 1)
        {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let pixels = width
            .checked_mul(height)
            .filter(|n| *n <= MAX_PIXELS)
            .ok_or(io::ErrorKind::InvalidData)?;
        let luma_bytes = usize::try_from(pixels).map_err(|_| io::ErrorKind::InvalidData)?;
        let frame_bytes = luma_bytes
            .checked_add(luma_bytes / 2)
            .ok_or(io::ErrorKind::InvalidData)?;
        // The host's pacer and client metadata are integral. Round the
        // source's rational rate once so a 60000/1001 source reports 60.
        let refresh = if num == 0 {
            0
        } else {
            ((num + den / 2) / den).max(1)
        };
        Ok((
            Self {
                width,
                height,
                refresh,
                luma_bytes,
                frame_bytes,
            },
            flags,
        ))
    }

    pub(crate) fn fps(self, asked: u32, software: bool) -> u32 {
        let ceiling = if software {
            lowlat_encode::software::MAX_FPS
        } else {
            240
        };
        crate::stream::paced(asked, self.refresh).min(ceiling)
    }
}

pub(crate) fn enabled() -> bool {
    lowlat_common::devices::portal()
}

#[derive(Debug)]
pub(crate) struct Slot {
    grant: Mutex<Weak<Grant>>,
    pub(crate) attended: bool,
    audio: Arc<AtomicBool>,
}

impl Default for Slot {
    fn default() -> Self {
        Self {
            grant: Mutex::default(),
            attended: enabled(),
            audio: Arc::new(AtomicBool::new(!enabled())),
        }
    }
}

#[derive(Debug)]
pub(crate) struct Grant {
    socket: UnixStream,
    dma: Option<UnixStream>,
    packed: AtomicBool,
    fallback: Mutex<Option<&'static str>>,
    pub(crate) input: bool,
    pub(crate) second: bool,
    video: Mutex<Video>,
    modes: bool,
    requested_size: AtomicU32,
    last_requested: AtomicU32,
    requested_fps: AtomicU32,
    software: AtomicBool,
    share_clipboard: bool,
    active: AtomicBool,
    revoked: AtomicBool,
    share_audio: bool,
    audio: Arc<AtomicBool>,
}

impl Slot {
    pub(crate) fn allows_audio(&self) -> bool {
        self.audio.load(Ordering::Acquire)
    }

    pub(crate) fn reserve(&self, secondary: bool) -> io::Result<Arc<Grant>> {
        self.attach_for(
            lowlat_common::devices::owner_socket("open-parsec-portal.sock")?,
            secondary,
        )
    }

    pub(crate) fn current(&self) -> Option<Arc<Grant>> {
        self.grant
            .lock()
            .ok()?
            .upgrade()
            .filter(|grant| !grant.revoked.load(Ordering::Acquire))
    }

    #[cfg(test)]
    pub(crate) fn attach(&self, socket: UnixStream) -> io::Result<Arc<Grant>> {
        self.attach_for(socket, false)
    }

    fn attach_for(&self, mut socket: UnixStream, secondary: bool) -> io::Result<Arc<Grant>> {
        let mut slot = self
            .grant
            .lock()
            .map_err(|_| io::Error::other("portal unavailable"))?;
        if slot.upgrade().is_some() {
            return Err(io::ErrorKind::AlreadyExists.into());
        }
        socket.set_read_timeout(Some(Duration::from_millis(500)))?;
        socket.set_write_timeout(Some(Duration::from_millis(500)))?;
        socket.write_all(if secondary { b"2" } else { b"S" })?;
        let mut header = [0; HEADER_BYTES];
        let (count, channel) = dmabuf::receive(&socket, &mut header)?;
        socket.read_exact(&mut header[count..])?;
        let dma = if let Some(fd) = channel {
            if rustix::net::sockopt::socket_type(&fd)? != rustix::net::SocketType::SEQPACKET {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let channel = UnixStream::from(fd);
            channel.set_read_timeout(Some(Duration::from_secs(5)))?;
            Some(channel)
        } else {
            None
        };
        let (video, flags) = Video::parse(&header)?;
        // Only the primary endpoint grants desktop capabilities.
        if secondary && flags & !MODES != 0 {
            return Err(io::ErrorKind::InvalidData.into());
        }
        self.audio.store(false, Ordering::Release);
        let grant = Arc::new(Grant {
            socket,
            dma,
            packed: AtomicBool::new(false),
            fallback: Mutex::new(None),
            video: Mutex::new(video),
            modes: flags & MODES != 0,
            requested_size: AtomicU32::new(0),
            last_requested: AtomicU32::new(0),
            input: flags & INPUT != 0,
            second: flags & SECOND != 0,
            share_audio: flags & AUDIO != 0,
            requested_fps: AtomicU32::new(0),
            software: AtomicBool::new(false),
            share_clipboard: flags & CLIPBOARD != 0,
            active: AtomicBool::new(false),
            revoked: AtomicBool::new(false),
            audio: self.audio.clone(),
        });
        *slot = Arc::downgrade(&grant);
        Ok(grant)
    }

    pub(crate) fn source(&self) -> io::Result<Source> {
        let grant = self.current().ok_or(io::ErrorKind::NotConnected)?;
        let socket = grant.socket.try_clone()?;
        socket.set_read_timeout(Some(Duration::from_secs(5)))?;
        let dma = if grant.offers_dma() {
            grant.dma.as_ref().map(UnixStream::try_clone).transpose()?
        } else {
            None
        };
        Ok(Source {
            video: grant.video(),
            fallback: grant
                .fallback
                .lock()
                .ok()
                .and_then(|reason| *reason)
                .or_else(|| {
                    if grant.offers_dma() {
                        Some("The encoder could not register the portal GPU surfaces.")
                    } else {
                        Some("The portal supplied system-memory NV12.")
                    }
                }),
            convert_ms: None,
            gpu_wait_ms: None,
            grant: Arc::downgrade(&grant),
            socket,
            dma,
            pixels: Vec::new(),
            index: 0,
        })
    }
}

pub(crate) fn valid_size(width: u32, height: u32) -> bool {
    width.min(height) >= 64
        && width.max(height) <= MAX_AXIS
        && (width | height) & 1 == 0
        && width * height <= MAX_PIXELS
}

impl Grant {
    pub(crate) fn video(&self) -> Video {
        *self
            .video
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    pub(crate) fn last_requested(&self) -> Option<(u32, u32)> {
        let size = self.last_requested.load(Ordering::Acquire);
        (size != 0).then_some((size >> 16, size & 0xffff))
    }

    // Only a size crosses the boundary. The desktop agent chooses a mode
    // from the selected monitor's list and owns the restore on EOF.
    pub(crate) fn request_size(&self, width: u32, height: u32) -> bool {
        if !valid_size(width, height) {
            return false;
        }
        // Retain only validated dimensions. An unsupported request must be
        // observable without turning it into a compositor command.
        self.last_requested
            .store(width << 16 | height, Ordering::Release);
        let video = self.video();
        if (width, height) == (video.width, video.height) {
            return false;
        }
        if !self.modes {
            lowlat_common::log_warn!(
                "stream: {width}x{height} requested, no display control for this monitor"
            );
            return false;
        }
        lowlat_common::log_info!("stream: owner requested display mode {width}x{height}");
        self.requested_size
            .store(width << 16 | height, Ordering::Release);
        true
    }

    /// Only the encode thread reads the frame socket. A mode change is a
    /// barrier between encoders and returns a fresh header on the same grant.
    pub(crate) fn apply_size(&self) -> io::Result<Video> {
        let size = self.requested_size.swap(0, Ordering::AcqRel);
        if size == 0 {
            return Ok(self.video());
        }
        let mut socket = &self.socket;
        let mut response = [0; HEADER_BYTES];
        let mut request = [b'M'; 5];
        request[1..].copy_from_slice(&size.to_le_bytes());
        socket.set_read_timeout(Some(Duration::from_secs(12)))?;
        let (video, flags) = socket
            .write_all(&request)
            .and_then(|()| socket.read_exact(&mut response))
            .and_then(|()| Video::parse(&response))
            .inspect_err(|_| self.revoke())?;
        if flags != 0 {
            self.revoke();
            return Err(io::ErrorKind::InvalidData.into());
        }
        *self
            .video
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = video;
        lowlat_common::log_info!(
            "stream: requested {}x{}, desktop supplied {}x{}",
            size >> 16,
            size & 0xffff,
            video.width,
            video.height
        );
        Ok(video)
    }

    // Keep "native" (zero) separate from the live pace. A codec rebuild,
    // including a CPU fallback, may change the ceiling during one grant.
    pub(crate) fn set_fps(&self, requested: u32) -> u32 {
        self.requested_fps.store(requested, Ordering::Release);
        self.video()
            .fps(requested, self.software.load(Ordering::Acquire))
    }

    pub(crate) fn select_encoder(&self, software: bool) -> u32 {
        self.software.store(software, Ordering::Release);
        self.video()
            .fps(self.requested_fps.load(Ordering::Acquire), software)
    }

    pub(crate) fn offers_dma(&self) -> bool {
        self.dma.is_some() && !self.packed.load(Ordering::Acquire)
    }

    fn revoke(&self) {
        self.revoked.store(true, Ordering::Release);
        self.active.store(false, Ordering::Release);
        self.audio.store(false, Ordering::Release);
        let _ = self.socket.shutdown(Shutdown::Both);
        if let Some(channel) = &self.dma {
            let _ = channel.shutdown(Shutdown::Both);
        }
    }

    pub(crate) fn clipboard(&self) -> bool {
        self.share_clipboard && self.active.load(Ordering::Acquire)
    }

    pub(crate) fn limit(&self, permissions: &mut Permissions) {
        permissions.gamepad = false;
        permissions.pointer &= self.input;
        permissions.keyboard &= self.input;
    }
}

impl Drop for Grant {
    fn drop(&mut self) {
        self.revoke();
    }
}

pub(crate) struct Source {
    pub(crate) video: Video,
    grant: Weak<Grant>,
    pub(crate) fallback: Option<&'static str>,
    pub(crate) convert_ms: Option<f64>,
    pub(crate) gpu_wait_ms: Option<f64>,
    socket: UnixStream,
    dma: Option<UnixStream>,
    pixels: Vec<u8>,
    index: u64,
}

impl Drop for Source {
    fn drop(&mut self) {
        if let Some(grant) = self.grant.upgrade() {
            grant.active.store(false, Ordering::Release);
            grant.audio.store(false, Ordering::Release);
        }
    }
}

impl Source {
    pub(crate) fn resizing(&self) -> bool {
        self.grant
            .upgrade()
            .is_some_and(|g| g.requested_size.load(Ordering::Acquire) != 0)
    }

    pub(crate) fn packed(&mut self) {
        self.convert_ms = None;
        self.gpu_wait_ms = None;
        if self.dma.take().is_some() {
            if let Some(grant) = self.grant.upgrade() {
                grant.packed.store(true, Ordering::Release);
                if let Ok(mut reason) = grant.fallback.lock() {
                    *reason = self.fallback;
                }
            }
            self.index = 0;
            lowlat_common::log_info!("stream: portal using system-memory NV12");
        }
    }

    /// Some(changed) means the registered GPU target is ready. None asks
    /// the caller to use the same monitor's packed path for this grant.
    pub(crate) fn acquire_gpu(
        &mut self,
        gpu: &mut crate::display::PortalGpu,
        pending: usize,
    ) -> io::Result<Option<bool>> {
        let Some(channel) = &self.dma else {
            return Ok(None);
        };
        let first = self.index == 0;
        let reply = self
            .socket
            .write_all(if first { b"D" } else { b"d" })
            .and_then(|()| dmabuf::read(channel, self.video, first))
            .inspect_err(|_| {
                if let Some(grant) = self.grant.upgrade() {
                    grant.revoke();
                }
            })?;
        match reply {
            dmabuf::Reply::Repeat => return Ok(Some(false)),
            dmabuf::Reply::Frame(frame) => {
                let began = Time::now();
                if !frame.ready() {
                    self.fallback =
                        Some("The DMA-BUF producer fence was unavailable or timed out.");
                    self.packed();
                    return Ok(None);
                }
                let ready = Time::now();
                self.gpu_wait_ms = Some(lowlat_common::clock::diff_ms(began, ready));
                match gpu.convert(frame.fd, frame.format, frame.modifier, frame.plane, pending) {
                    Ok(()) => {
                        self.convert_ms = Some(lowlat_common::clock::elapsed_ms(ready));
                        self.activate()?;
                        if first {
                            lowlat_common::log_info!(
                                "stream: portal DMA-BUF {} modifier={:#x} -> Vulkan -> registered NV12",
                                frame.format,
                                frame.modifier
                            );
                        }
                        return Ok(Some(true));
                    }
                    Err(error) => {
                        self.fallback =
                            Some("Vulkan could not import or convert the DMA-BUF image.");
                        lowlat_common::log_warn!(
                            "stream: DMA-BUF import or conversion failed: {error}"
                        );
                    }
                }
            }
            dmabuf::Reply::Packed => {
                self.fallback = Some("The capture source switched to packed NV12.");
            }
        }
        self.packed();
        Ok(None)
    }

    /// A frame request returns a fresh NV12 image or a repeat indication.
    /// Revocation, EOF and partial frames all end the stream.
    pub(crate) fn acquire(&mut self) -> io::Result<(Frame<'_>, bool)> {
        self.packed();
        if self.pixels.is_empty() {
            self.pixels
                .try_reserve_exact(self.video.frame_bytes)
                .map_err(io::Error::other)?;
            self.pixels.resize(self.video.frame_bytes, 0);
        }
        let captured_at = Time::now();
        let changed = self.read_frame().inspect_err(|_| {
            // A truncated response loses framing. Do not reopen a source
            // on the same socket, even if a guest is still retiring.
            if let Some(grant) = self.grant.upgrade() {
                grant.revoke();
            }
        })?;
        self.frame(changed, captured_at)
    }

    fn read_frame(&mut self) -> io::Result<bool> {
        self.socket
            .write_all(if self.index == 0 { b"K" } else { b"F" })?;
        let mut response = [0; 1];
        self.socket.read_exact(&mut response)?;
        match response {
            [b'F'] => {
                self.socket.read_exact(&mut self.pixels)?;
                Ok(true)
            }
            [b'='] if self.index > 0 => Ok(false),
            _ => Err(io::ErrorKind::InvalidData.into()),
        }
    }

    fn activate(&mut self) -> io::Result<u64> {
        // Never start system audio before the first authorized picture.
        let grant = self
            .grant
            .upgrade()
            .filter(|g| !g.revoked.load(Ordering::Acquire))
            .ok_or(io::ErrorKind::NotConnected)?;
        if self.index == 0 {
            grant.active.store(true, Ordering::Release);
            grant.audio.store(grant.share_audio, Ordering::Release);
        }
        let index = self.index;
        self.index = self.index.wrapping_add(1);
        Ok(index)
    }

    fn frame(&mut self, changed: bool, captured_at: Time) -> io::Result<(Frame<'_>, bool)> {
        let index = self.activate()?;
        let (y, uv) = self.pixels.split_at(self.video.luma_bytes);
        let stride = self.video.width as usize;
        Ok((
            Frame {
                width: self.video.width,
                height: self.video.height,
                luma: Plane { bytes: y, stride },
                chroma: Plane { bytes: uv, stride },
                captured_at,
                index,
            },
            changed,
        ))
    }
}

#[cfg(test)]
pub(crate) fn header(flags: u8, width: u32, height: u32, num: u32, den: u32) -> [u8; HEADER_BYTES] {
    let mut header = [0; HEADER_BYTES];
    header[..4].copy_from_slice(b"OPV2");
    header[4] = flags;
    for (chunk, value) in header[8..]
        .chunks_exact_mut(4)
        .zip([width, height, num, den])
    {
        chunk.copy_from_slice(&value.to_le_bytes());
    }
    header
}

#[cfg(test)]
mod tests {
    use super::*;
    const Y: usize = 1920 * 1080;
    const BYTES: usize = Y * 3 / 2;

    #[test]
    fn negotiated_rate_and_shape_are_bounded_before_allocation() {
        let parse = |w, h, n, d| Video::parse(&header(0, w, h, n, d)).map(|v| v.0);
        let source = parse(3840, 2160, 144000, 1000).unwrap();
        assert_eq!(
            (source.width, source.height, source.refresh),
            (3840, 2160, 144)
        );
        assert_eq!(source.fps(0, false), 144);
        assert_eq!(source.fps(120, false), 120);
        assert_eq!(source.fps(240, false), 144);
        assert_eq!(source.fps(0, true), 60);
        assert_eq!(source.frame_bytes, 3840 * 2160 * 3 / 2);
        assert_eq!(parse(640, 360, 60000, 1001).unwrap().fps(0, false), 60);
        assert_eq!(parse(7680, 4320, 360, 1).unwrap().fps(0, false), 240);
        assert_eq!(parse(854, 480, 0, 1).unwrap().fps(90, false), 90);
        for (w, h, n, d) in [
            (0, 0, 1, 1),
            (1, 64, 60, 1),
            (1921, 1080, 60, 1),
            (1280, 721, 60, 1),
            (u32::MAX, 1080, 60, 1),
            (8192, 8192, 60, 1),
            (8200, 600, 60, 1),
            (800, 600, 1, 0),
            (640, 480, u32::MAX, 1),
            (640, 480, 60, u32::MAX),
        ] {
            assert!(parse(w, h, n, d).is_err());
        }
        assert!(Video::parse(&header(CLIPBOARD, 1920, 1080, 60, 1)).is_err());
        for byte in [0, 4, 7] {
            let mut data = header(0, 800, 600, 60, 1);
            data[byte] = 0xff;
            assert!(Video::parse(&data).is_err());
        }
    }

    #[test]
    fn monitor_request_renegotiates_video_on_the_original_grant() {
        let slot = Slot::default();
        let (local, mut service) = UnixStream::pair().unwrap();
        service
            .write_all(&header(INPUT | MODES, 3440, 1440, 240, 1))
            .unwrap();
        let grant = slot.attach(local).unwrap();
        let source = slot.source().unwrap();
        assert_eq!(grant.last_requested(), None);
        assert!(!grant.request_size(3440, 1440));
        assert_eq!(grant.last_requested(), Some((3440, 1440)));
        assert!(!grant.request_size(1921, 1080));
        assert!(!grant.request_size(u32::MAX, 720));
        assert_eq!(grant.last_requested(), Some((3440, 1440)));
        assert!(grant.request_size(1920, 1080));
        assert_eq!(grant.last_requested(), Some((1920, 1080)));
        assert!(source.resizing());
        drop(source);
        service.write_all(&header(0, 1920, 1080, 120, 1)).unwrap();
        let updated = grant.apply_size().unwrap();
        let mut request = [0; 6];
        service.read_exact(&mut request).unwrap();
        assert_eq!(&request[..2], b"SM");
        assert_eq!(&request[2..], &((1920u32 << 16) | 1080).to_le_bytes());
        assert_eq!(
            (updated.width, updated.height, updated.refresh),
            (1920, 1080, 120)
        );
        assert_eq!(grant.select_encoder(false), 120);
        assert_eq!(slot.source().unwrap().video, updated);
        assert!(grant.input);
        service
            .write_all(&header(INPUT, 3440, 1440, 240, 1))
            .unwrap();
        assert!(grant.request_size(3440, 1440));
        assert!(grant.apply_size().is_err());
        assert!(slot.current().is_none());
    }

    #[test]
    fn second_grant_is_video_only_and_has_its_own_geometry() {
        let (main, mut first) = UnixStream::pair().unwrap();
        first
            .write_all(&header(INPUT | SECOND, 3840, 2160, 120, 1))
            .unwrap();
        let first_grant = Slot::default().attach(main).unwrap();
        assert!(first_grant.second && first_grant.input);
        for flags in [0, INPUT, AUDIO, SECOND] {
            let (host, mut agent) = UnixStream::pair().unwrap();
            agent.write_all(&header(flags, 1080, 1920, 60, 1)).unwrap();
            let result = Slot::default().attach_for(host, true);
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"2");
            assert_eq!(result.is_ok(), flags == 0);
            if let Ok(second) = result {
                assert_eq!(second.video().width, 1080);
                assert_eq!(second.video().height, 1920);
                assert!(!second.input && !second.second);
            }
        }
    }

    #[test]
    fn a_grant_is_bound_to_one_guest_and_closes_on_departure() {
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let worker = std::thread::spawn(move || {
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"S");
            agent.write_all(&header(0, 1920, 1080, 60, 1)).unwrap();
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"K");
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
        assert_eq!(
            (frame.width, frame.height, frame.luma.stride),
            (1920, 1080, 1920)
        );
        assert_eq!(frame.luma.bytes.len(), Y);
        assert_eq!(frame.chroma.bytes.len(), Y / 2);
        assert_eq!(frame.chroma.bytes[0], 42);
        // The exact borrowed planes handed to the encoder must produce a
        // decodable first access unit without a DRM node or a GPU.
        use lowlat_encode::{Encoder, Poll};
        let mut codec = lowlat_encode::software::Encoder::new(1920, 1080, 60, 5_000_000).unwrap();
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
    fn rebuild_requests_full_pixels_and_disconnect_interrupts_a_blocked_read() {
        // Low-resolution input keeps its original, non-aligned width.
        const SIZE: usize = 854 * 480 * 3 / 2;
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let (started, ready) = std::sync::mpsc::channel();
        let feed = std::thread::spawn(move || {
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            agent.write_all(&header(0, 854, 480, 144, 1)).unwrap();
            for colour in [64, 96] {
                agent.read_exact(&mut command).unwrap();
                assert_eq!(command, *b"K");
                agent.write_all(b"F").unwrap();
                agent.write_all(&vec![colour; SIZE]).unwrap();
            }
            agent.read_exact(&mut command).unwrap();
            assert_eq!(command, *b"F");
            started.send(()).unwrap();
            assert_eq!(agent.read(&mut command).unwrap(), 0);
        });
        let grant = slot.attach(host).unwrap();
        assert_eq!(grant.set_fps(120), 120);
        let mut original = slot.source().unwrap();
        assert_eq!(original.acquire().unwrap().0.luma.bytes[0], 64);
        drop(original);
        assert_eq!(grant.select_encoder(true), 60);
        assert_eq!(grant.select_encoder(false), 120);
        let mut reopened = slot.source().unwrap();
        let (frame, _) = reopened.acquire().unwrap();
        assert_eq!(frame.chroma.stride, 854);
        assert_eq!(frame.luma.bytes[0], 96);
        let (ended, result) = std::sync::mpsc::channel();
        let reader = std::thread::spawn(move || ended.send(reopened.acquire().is_err()).unwrap());
        ready.recv_timeout(Duration::from_secs(2)).unwrap();
        drop(grant);
        assert!(result.recv_timeout(Duration::from_secs(1)).unwrap());
        reader.join().unwrap();
        feed.join().unwrap();
        assert!(slot.current().is_none());
    }

    #[test]
    fn audio_requires_consent_and_a_live_frame() {
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let worker = std::thread::spawn(move || {
            let mut command = [0];
            agent.read_exact(&mut command).unwrap();
            agent
                .write_all(&header(INPUT | AUDIO | CLIPBOARD, 1920, 1080, 60, 1))
                .unwrap();
            agent.read_exact(&mut command).unwrap();
            agent.write_all(b"F").unwrap();
            agent.write_all(&vec![42; BYTES]).unwrap();
        });
        let grant = slot.attach(host).unwrap();
        assert!(grant.input);
        assert!(!slot.allows_audio());
        let mut source = slot.source().unwrap();
        source.acquire().unwrap();
        assert!(slot.allows_audio());
        assert!(grant.clipboard());
        drop(source);
        assert!(!slot.allows_audio());
        assert!(!grant.clipboard());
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
                agent.write_all(&header(INPUT, 1920, 1080, 60, 1)).unwrap();
                agent.read_exact(&mut command).unwrap();
                agent.write_all(response).unwrap();
            });
            let grant = slot.attach(host).unwrap();
            assert!(grant.input);
            assert!(slot.source().unwrap().acquire().is_err());
            assert!(slot.source().is_err());
            worker.join().unwrap();
        }
    }
}
