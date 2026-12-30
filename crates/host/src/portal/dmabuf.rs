//! Optional SCM_RIGHTS transport on the authenticated per-monitor grant.
//! Only metadata crosses this channel. PipeWire and input stay in the agent.
use super::Video;
use lowlat_capture::{scanout::Fourcc, vulkan::PlaneLayout};
use rustix::net::{self, RecvAncillaryBuffer, RecvAncillaryMessage, RecvFlags};
use std::io::{self, IoSliceMut};
use std::mem::MaybeUninit;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::net::UnixStream;

pub(super) fn receive(
    socket: &UnixStream,
    data: &mut [u8],
) -> io::Result<(usize, Option<OwnedFd>)> {
    let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(1))];
    let mut control = RecvAncillaryBuffer::new(&mut space);
    let result = rustix::io::retry_on_intr(|| {
        net::recvmsg(
            socket,
            &mut [IoSliceMut::new(data)],
            &mut control,
            RecvFlags::CMSG_CLOEXEC,
        )
    })?;
    if result.bytes == 0
        || result
            .flags
            .intersects(net::ReturnFlags::TRUNC | net::ReturnFlags::CTRUNC)
    {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut fd = None;
    for item in control.drain() {
        let RecvAncillaryMessage::ScmRights(rights) = item else {
            return Err(io::ErrorKind::InvalidData.into());
        };
        for right in rights {
            if fd.replace(right).is_some() {
                return Err(io::ErrorKind::InvalidData.into());
            }
        }
    }
    Ok((result.bytes, fd))
}

pub(super) struct Picture {
    pub fd: OwnedFd,
    pub format: Fourcc,
    pub modifier: u64,
    pub plane: PlaneLayout,
}

pub(super) enum Reply {
    Frame(Picture),
    Repeat,
    Packed,
}

pub(super) fn read(channel: &UnixStream, video: Video, first: bool) -> io::Result<Reply> {
    let mut data = [0; 21];
    let (len, right) = receive(channel, &mut data)?;
    match (&data[..len], right) {
        (b"=", None) if !first => Ok(Reply::Repeat),
        (b"C", None) => Ok(Reply::Packed),
        ([b'D', layout @ ..], Some(fd)) if layout.len() == 20 => {
            let format = Fourcc(u32::from_le_bytes(layout[..4].try_into().unwrap()));
            let modifier = u64::from_le_bytes(layout[4..12].try_into().unwrap());
            let offset = u32::from_le_bytes(layout[12..16].try_into().unwrap());
            let pitch = u32::from_le_bytes(layout[16..].try_into().unwrap());
            if !matches!(
                format,
                Fourcc::XRGB8888 | Fourcc::ARGB8888 | Fourcc::XBGR8888 | Fourcc::ABGR8888
            ) || pitch < 4 * video.width
                || pitch > 1 << 20
                || (offset | pitch) & 3 != 0
            {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let end = u64::from(offset)
                + u64::from(pitch) * u64::from(video.height - 1)
                + u64::from(video.width) * 4;
            let file = std::fs::File::from(fd);
            if end > file.metadata()?.len() {
                return Err(io::ErrorKind::InvalidData.into());
            }
            Ok(Reply::Frame(Picture {
                fd: file.into(),
                format,
                modifier,
                plane: PlaneLayout { offset, pitch },
            }))
        }
        _ => Err(io::ErrorKind::InvalidData.into()),
    }
}

impl Picture {
    /// Snapshot the producer's implicit write fence before Vulkan samples.
    /// A regular file or unsupported exporter must never reach the importer.
    pub(super) fn ready(&self) -> bool {
        #[repr(C)]
        struct Export {
            flags: u32,
            fd: i32,
        }
        const EXPORT_SYNC_FILE: libc::Ioctl = libc::_IOWR::<Export>(b'b' as u32, 2);
        let mut request = Export { flags: 1, fd: -1 }; // DMA_BUF_SYNC_READ
        // SAFETY: the request is the writable linux/dma-buf.h export structure.
        if unsafe { libc::ioctl(self.fd.as_raw_fd(), EXPORT_SYNC_FILE, &mut request) } != 0
            || request.fd < 0
        {
            return false;
        }
        // SAFETY: the successful ioctl returned one new owned descriptor.
        let fence = unsafe { OwnedFd::from_raw_fd(request.fd) };
        let mut poll = libc::pollfd {
            fd: fence.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: a single initialized entry, borrowed until poll returns.
        (unsafe { libc::poll(&mut poll, 1, 100) }) == 1 && poll.revents == libc::POLLIN
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::portal::{Slot, header};
    use rustix::net::{
        AddressFamily, SendAncillaryBuffer, SendAncillaryMessage, SendFlags, SocketFlags,
        SocketType,
    };
    use std::io::{IoSlice, Read, Write};
    use std::os::fd::{AsFd, BorrowedFd};

    fn pair() -> (UnixStream, UnixStream) {
        let (a, b) = net::socketpair(
            AddressFamily::UNIX,
            SocketType::SEQPACKET,
            SocketFlags::CLOEXEC,
            None,
        )
        .unwrap();
        (a.into(), b.into())
    }

    fn send(tx: &UnixStream, data: &[u8], rights: &[BorrowedFd<'_>]) {
        let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(3))];
        let mut control = SendAncillaryBuffer::new(&mut space);
        if !rights.is_empty() {
            assert!(control.push(SendAncillaryMessage::ScmRights(rights)));
        }
        assert_eq!(
            net::sendmsg(tx, &[IoSlice::new(data)], &mut control, SendFlags::NOSIGNAL).unwrap(),
            data.len()
        );
    }

    #[test]
    fn rejects_bad_metadata_fd_counts_and_early_repeats() {
        let video = Video::parse(&header(0, 64, 64, 60, 1)).unwrap().0;
        let (tx, rx) = pair();
        let file = std::fs::File::open("/dev/null").unwrap();
        let mut body = [0; 21];
        body[..5].copy_from_slice(b"DXR24");
        body[17..].copy_from_slice(&256u32.to_le_bytes());
        for count in 0..=3 {
            send(&tx, &body, &vec![file.as_fd(); count]);
            assert!(read(&rx, video, true).is_err());
        }
        for malformed in [b"=".as_slice(), b"F", &body[..19], &[0; 22]] {
            send(&tx, malformed, &[]);
            assert!(read(&rx, video, true).is_err());
        }
        send(&tx, b"=", &[]);
        assert!(matches!(read(&rx, video, false), Ok(Reply::Repeat)));
        send(&tx, b"C", &[]);
        assert!(matches!(read(&rx, video, true), Ok(Reply::Packed)));
    }

    #[test]
    fn software_fallback_is_lazy_and_survives_a_rebuild() {
        let slot = Slot::default();
        let (host, mut agent) = UnixStream::pair().unwrap();
        let (mut tx, rx) = pair();
        let data = header(0, 64, 64, 60, 1);
        send(&agent, &data[..1], &[rx.as_fd()]);
        agent.write_all(&data[1..]).unwrap();
        drop(rx);
        let grant = slot.attach(host).unwrap();
        let mut command = [0];
        agent.read_exact(&mut command).unwrap();
        assert_eq!(&command, b"S");
        assert!(grant.offers_dma());
        for _ in 0..2 {
            let mut source = slot.source().unwrap();
            assert_eq!(source.pixels.capacity(), 0);
            agent.write_all(b"F").unwrap();
            agent.write_all(&[78; 64 * 64 * 3 / 2]).unwrap();
            assert_eq!(source.acquire().unwrap().0.luma.bytes[0], 78);
            agent.read_exact(&mut command).unwrap();
            assert_eq!(&command, b"K");
            assert!(!grant.offers_dma());
        }
        drop(grant);
        assert_eq!(tx.read(&mut command).unwrap(), 0);
    }

    #[test]
    fn a_control_disconnect_interrupts_blocked_gpu_reads() {
        let slot = Slot::default();
        let (host, agent) = UnixStream::pair().unwrap();
        let (_tx, rx) = pair();
        send(&agent, &header(0, 64, 64, 60, 1), &[rx.as_fd()]);
        let grant = slot.attach(host).unwrap();
        let source = slot.source().unwrap();
        let reader = std::thread::spawn(move || {
            read(source.dma.as_ref().unwrap(), source.video, true).is_err()
        });
        drop(grant);
        assert!(reader.join().unwrap());
    }
}
