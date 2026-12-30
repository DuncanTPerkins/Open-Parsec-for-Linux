//! System service device broker. Opening a DRM card creates a fresh handle
//! table. Both processes share that open description so GETFB2 can return
//! handles without sending descriptors for each plane of every frame.

use drm_ffi::drm_mode_fb_cmd2 as Fb;
use lowlat_common::devices::{self, Data, Reply, Request};
use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::{AsFd, BorrowedFd};
use std::os::unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt};
use std::path::Path;

/// Linux UAPI operations the device child needs. The service also filters
/// ioctl arguments at the syscall boundary, independent of protocol parsing.
#[allow(
    clippy::cast_possible_truncation,
    clippy::cast_sign_loss,
    reason = "Linux ioctl codes are 32-bit on every supported ABI"
)]
pub const DRM_REQUESTS: [u32; 3] = [
    libc::_IO(b'd' as u32, 0x1f) as u32,
    libc::_IOWR::<drm_ffi::drm_mode_get_plane>(b'd' as u32, 0xb6) as u32,
    libc::_IOWR::<Fb>(b'd' as u32, 0xce) as u32,
];

fn device(path: &Path, device_number: libc::dev_t) -> io::Result<File> {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW | libc::O_NOCTTY)
        .open(path)?;
    let meta = file.metadata()?;
    if !meta.file_type().is_char_device() || meta.rdev() != device_number {
        return Err(io::Error::from_raw_os_error(libc::ENODEV));
    }
    Ok(file)
}

// The caller controls neither the device path nor the framebuffer ID. Read
// the current framebuffer from the kernel for every request, including when
// the worker has just enumerated the planes.
fn scan(card: &File, plane: u32) -> io::Result<Data> {
    let info = drm_ffi::mode::get_plane(card.as_fd(), plane, None)?;
    if info.fb_id == 0 || info.crtc_id == 0 {
        return Ok(Data::default());
    }
    let fb = drm_ffi::mode::get_framebuffer2(card.as_fd(), info.fb_id)?;
    Ok(pack(&fb))
}

fn pack(fb: &Fb) -> Data {
    let mut words = Data::default();
    words[..5].copy_from_slice(&[fb.fb_id, fb.width, fb.height, fb.pixel_format, fb.flags]);
    words[5..9].copy_from_slice(&fb.handles);
    words[9..13].copy_from_slice(&fb.pitches);
    words[13..17].copy_from_slice(&fb.offsets);
    // The DRM format modifier applies to the entire framebuffer.
    words[17] = u32::try_from(fb.modifier[0] & 0xffff_ffff).expect("lower modifier bits");
    words[18] = (fb.modifier[0] >> 32) as u32;
    words
}

pub(crate) fn unpack(words: Data) -> Fb {
    Fb {
        fb_id: words[0],
        width: words[1],
        height: words[2],
        pixel_format: words[3],
        flags: words[4],
        handles: words[5..9].try_into().expect("four handles"),
        pitches: words[9..13].try_into().expect("four pitches"),
        offsets: words[13..17].try_into().expect("four offsets"),
        modifier: [u64::from(words[17]) | (u64::from(words[18]) << 32); 4],
    }
}

const MAX_CARDS: usize = 128;

fn free_slot<T>(cards: &[Option<T>; MAX_CARDS]) -> io::Result<usize> {
    cards
        .iter()
        .position(Option::is_none)
        .ok_or_else(|| io::Error::from_raw_os_error(libc::EMFILE))
}

fn invalid_card() -> io::Error {
    io::Error::from_raw_os_error(libc::EBADF)
}

/// Serve a single inherited socket until the worker exits. No network,
/// user-supplied paths, raw ioctl requests or client-supplied descriptors.
pub fn serve(socket: BorrowedFd<'_>, console_mode: fn() -> bool) -> io::Result<()> {
    // Bound the number of descriptors retained for a worker, even if it never
    // closes any cards. The kernel releases the remaining ones on disconnect.
    let mut cards: [Option<File>; MAX_CARDS] = std::array::from_fn(|_| None);
    devices::serve(socket, |request| -> io::Result<Reply> {
        let mut data = Data::default();
        let mut right = None;
        match request {
            Request::Ready => {}
            Request::OpenCard(index) => {
                let slot = free_slot(&cards)?;
                let path = format!("/dev/dri/card{index}");
                let file = device(Path::new(&path), libc::makedev(226, index))?;
                // A card opened before the greeter may have acquired master.
                // Yield it before handing over the fd. EINVAL means our file
                // was never master (the usual case with a compositor).
                if let Err(e) = drm_ffi::auth::release_master(file.as_fd())
                    && e.raw_os_error() != Some(libc::EINVAL)
                {
                    return Err(e);
                }
                cards[slot] = Some(file.try_clone()?);
                data[0] = u32::try_from(slot).expect("bounded card slots");
                right = Some(file.into());
            }
            Request::Scan { card, plane } => {
                let file = cards
                    .get(card as usize)
                    .and_then(Option::as_ref)
                    .ok_or_else(invalid_card)?;
                data = scan(file, plane)?;
            }
            Request::CloseCard(slot) => {
                cards
                    .get_mut(slot as usize)
                    .and_then(Option::take)
                    .ok_or_else(invalid_card)?;
            }
            Request::Input => {
                right = Some(device(Path::new("/dev/uinput"), libc::makedev(10, 223))?.into());
            }
            Request::Console => data[0] = u32::from(console_mode()),
        }
        Ok((data, right))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn card_slots_are_bounded_and_reusable() {
        let mut cards = [Some(()); MAX_CARDS];
        assert_eq!(
            free_slot(&cards).unwrap_err().raw_os_error(),
            Some(libc::EMFILE)
        );
        cards[5].take();
        assert_eq!(free_slot(&cards).unwrap(), 5);
    }

    #[test]
    fn cannot_substitute_another_device() {
        let bad = device(Path::new("/dev/null"), libc::makedev(10, 223)).unwrap_err();
        assert_eq!(bad.raw_os_error(), Some(libc::ENODEV));
    }

    #[test]
    fn service_refuses_invalid_slots_without_opening_real_devices() {
        let (client, server) = devices::pair().unwrap();
        let worker = std::thread::spawn(move || serve(server.as_fd(), || true));
        for req in [
            Request::CloseCard(0),
            Request::Scan {
                card: u32::MAX,
                plane: 1,
            },
        ] {
            assert_eq!(
                client.call(req).unwrap_err().raw_os_error(),
                Some(libc::EBADF)
            );
        }
        assert_eq!(client.call(Request::Console).unwrap().0[0], 1);
        drop(client);
        worker.join().unwrap().unwrap();
    }

    #[test]
    fn framebuffer_preserves_every_plane_and_modifier_bits() {
        let words = std::array::from_fn(|i| 0xf000_0000 + u32::try_from(i).unwrap());
        let info = unpack(words);
        assert_eq!(info.modifier[0], 0xf000_0012_f000_0011);
        assert_eq!(pack(&info), words);
    }
}
