//! Private device broker transport. There is no listening socket or pathname.
//! Only the service and its device child inherit the two ends. The server never
//! receives rights from the worker and never interprets an arbitrary device path.

use rustix::io::retry_on_intr;
use rustix::net::{
    self, AddressFamily, RecvAncillaryBuffer, RecvAncillaryMessage, RecvFlags, SendAncillaryBuffer,
    SendAncillaryMessage, SendFlags, SocketFlags, SocketType, sockopt,
};
use std::io::{self, IoSlice, IoSliceMut};
use std::mem::MaybeUninit;
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

/// A portal-selected service never opens DRM capture or virtual input nodes.
/// Unknown nonzero selections fail closed, including an empty value.
pub fn portal() -> bool {
    std::env::var_os("OPEN_PARSEC_PORTAL_CAPTURE").is_some_and(|v| v != "0")
}

fn runtime(uid: u32, standard: bool) -> io::Result<std::path::PathBuf> {
    use std::os::unix::fs::MetadataExt;
    use std::path::{Component, PathBuf};
    let mut path = PathBuf::from(format!("/run/user/{uid}"));
    if standard {
        if let Some(xdg) = std::env::var_os("XDG_RUNTIME_DIR") {
            path = xdg.into();
        }
        path.push("app/io.github.DuncanTPerkins.OpenParsec/host");
        if !path.is_absolute()
            || path.components().any(|part| part == Component::ParentDir)
            || std::env::var_os("OPEN_PARSEC_RUNTIME_DIR").as_deref() != Some(path.as_os_str())
        {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
    }
    let metadata = path.symlink_metadata()?;
    if !metadata.is_dir() || metadata.uid() != uid || metadata.mode() & 0o077 != 0 {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    Ok(path)
}

/// Connect to one of the desktop companion's per-user endpoints. Only the
/// worker's own UID is trusted, even if the named socket has been replaced.
pub fn owner_socket(name: &str) -> io::Result<std::os::unix::net::UnixStream> {
    // SAFETY: geteuid reads process credentials without any pointer arguments.
    let uid = unsafe { libc::geteuid() };
    if uid == 0 || !matches!(name, "open-parsec-portal.sock" | "open-parsec-input.sock") {
        return Err(io::Error::from(io::ErrorKind::PermissionDenied));
    }
    let standard = std::env::var_os("OPEN_PARSEC_STANDARD").is_some_and(|s| s == "1");
    let address = net::SocketAddrUnix::new(runtime(uid, standard)?.join(name))?;
    let fd = net::socket_with(
        AddressFamily::UNIX,
        SocketType::STREAM,
        SocketFlags::CLOEXEC | SocketFlags::NONBLOCK,
        None,
    )?;
    net::connect(&fd, &address)?;
    let peer = sockopt::socket_peercred(&fd)?;
    // SAFETY: getppid only reads the calling process's parent PID.
    if peer.uid.as_raw() != uid || (standard && peer.pid.as_raw_pid() != unsafe { libc::getppid() })
    {
        return Err(io::Error::from(io::ErrorKind::PermissionDenied));
    }
    let socket = std::os::unix::net::UnixStream::from(fd);
    socket.set_nonblocking(false)?;
    Ok(socket)
}

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub enum Request {
    Ready,
    OpenCard(u32),
    Scan { card: u32, plane: u32 },
    CloseCard(u32),
    Input,
    Console,
}

impl Request {
    fn words(self) -> [u32; 3] {
        match self {
            Self::Ready => [0, 0, 0],
            Self::OpenCard(index) => [1, index, 0],
            Self::Scan { card, plane } => [2, card, plane],
            Self::CloseCard(index) => [3, index, 0],
            Self::Input => [4, 0, 0],
            Self::Console => [5, 0, 0],
        }
    }

    fn decode(words: [u32; 3]) -> io::Result<Self> {
        Ok(match words {
            [0, 0, 0] => Self::Ready,
            [1, index @ 0..=63, 0] => Self::OpenCard(index),
            [2, card, plane] if plane != 0 => Self::Scan { card, plane },
            [3, index, 0] => Self::CloseCard(index),
            [4, 0, 0] => Self::Input,
            [5, 0, 0] => Self::Console,
            _ => return Err(io::Error::from_raw_os_error(libc::EINVAL)),
        })
    }
}

/// Device slot for OpenCard, or the fixed scanout fields for Scan. No pointers,
/// native struct padding or pixel data cross this boundary.
pub type Data = [u32; 19];
pub type Reply = (Data, Option<OwnedFd>);

static CLIENT: OnceLock<Client> = OnceLock::new();

pub fn client() -> Option<&'static Client> {
    CLIENT.get()
}

#[derive(Debug)]
pub struct Client(Mutex<Option<OwnedFd>>);

pub fn pair() -> io::Result<(Client, OwnedFd)> {
    let (worker, server) = net::socketpair(
        AddressFamily::UNIX,
        SocketType::SEQPACKET,
        SocketFlags::CLOEXEC,
        None,
    )?;
    for timeout in [sockopt::Timeout::Recv, sockopt::Timeout::Send] {
        sockopt::set_socket_timeout(&worker, timeout, Some(Duration::from_secs(5)))?;
    }
    Ok((Client(Mutex::new(Some(worker))), server))
}

fn unpack<const N: usize>(bytes: &[u8]) -> [u32; N] {
    let mut words = [0; N];
    for (word, bytes) in words.iter_mut().zip(bytes.chunks_exact(4)) {
        *word = u32::from_ne_bytes(bytes.try_into().expect("four-byte chunk"));
    }
    words
}

impl Client {
    pub fn install(self) -> io::Result<()> {
        self.call(Request::Ready)?;
        CLIENT
            .set(self)
            .map_err(|_| io::Error::other("device broker already installed"))
    }

    pub fn call(&self, request: Request) -> io::Result<Reply> {
        // Serialize request/reply pairs across the primary, secondary and input
        // threads. A failed transfer permanently closes the channel. This avoids
        // associating a late reply or device descriptor with the next request.
        let mut socket = self
            .0
            .lock()
            .map_err(|_| io::Error::other("device broker unavailable"))?;
        let Some(fd) = socket.as_ref() else {
            return Err(io::Error::from_raw_os_error(libc::EPIPE));
        };
        let (words, right) = match exchange(fd.as_fd(), request) {
            Ok(reply) => reply,
            Err(error) => {
                socket.take();
                return Err(error);
            }
        };
        if words[0] != 0 {
            return Err(io::Error::from_raw_os_error(
                i32::try_from(words[0]).unwrap_or(libc::EIO),
            ));
        }
        if matches!(request, Request::OpenCard(_) | Request::Input) != right.is_some() {
            return Err(io::Error::from_raw_os_error(libc::EPROTO));
        }
        Ok((words[1..].try_into().expect("fixed reply"), right))
    }
}

fn exchange(fd: BorrowedFd<'_>, request: Request) -> io::Result<([u32; 20], Option<OwnedFd>)> {
    let outgoing = request.words().map(u32::to_ne_bytes);
    retry_on_intr(|| net::send(fd, outgoing.as_flattened(), SendFlags::NOSIGNAL))?;
    let mut bytes = [0; 80];
    let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(1))];
    let mut ancillary = RecvAncillaryBuffer::new(&mut space);
    let result = retry_on_intr(|| {
        net::recvmsg(
            fd,
            &mut [IoSliceMut::new(&mut bytes)],
            &mut ancillary,
            RecvFlags::CMSG_CLOEXEC,
        )
    })?;
    if result.bytes != bytes.len()
        || result
            .flags
            .intersects(net::ReturnFlags::TRUNC | net::ReturnFlags::CTRUNC)
    {
        return Err(io::Error::from_raw_os_error(libc::EPROTO));
    }
    let mut right = None;
    for cmsg in ancillary.drain() {
        if let RecvAncillaryMessage::ScmRights(mut rights) = cmsg {
            right = rights.next();
        }
    }
    Ok((unpack(&bytes), right))
}

pub fn serve(
    fd: BorrowedFd<'_>,
    mut handle: impl FnMut(Request) -> io::Result<Reply>,
) -> io::Result<()> {
    loop {
        let mut bytes = [0; 12];
        let (_, size) = retry_on_intr(|| net::recv(fd, &mut bytes, RecvFlags::TRUNC))?;
        if size == 0 {
            return Ok(());
        }
        if size != bytes.len() {
            return Err(io::Error::from_raw_os_error(libc::EPROTO));
        }
        let mut words = [0u32; 20];
        let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(1))];
        let mut ancillary = SendAncillaryBuffer::new(&mut space);
        let device;
        let rights;
        match Request::decode(unpack(&bytes)).and_then(&mut handle) {
            Ok((data, right)) => {
                words[1..].copy_from_slice(&data);
                if let Some(file) = right {
                    device = file;
                    rights = [device.as_fd()];
                    if !ancillary.push(SendAncillaryMessage::ScmRights(&rights)) {
                        return Err(io::Error::from_raw_os_error(libc::EMSGSIZE));
                    }
                }
            }
            Err(error) => {
                words[0] = error
                    .raw_os_error()
                    .and_then(|n| n.try_into().ok())
                    .unwrap_or(5);
            }
        }
        let outgoing = words.map(u32::to_ne_bytes);
        retry_on_intr(|| {
            net::sendmsg(
                fd,
                &[IoSlice::new(outgoing.as_flattened())],
                &mut ancillary,
                SendFlags::NOSIGNAL,
            )
        })?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standard_child_authenticates_its_parent_and_rejects_public_directories() {
        use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
        use std::os::unix::net::UnixListener;
        const CHILD: &str = "OPEN_PARSEC_TEST_STANDARD_CHILD";
        if let Ok(expected) = std::env::var(CHILD) {
            assert_eq!(
                owner_socket("open-parsec-portal.sock").is_ok(),
                expected == "accept"
            );
            return;
        }
        // SAFETY: query the current test user. The Standard worker refuses root.
        if unsafe { libc::geteuid() } == 0 {
            return;
        }
        let root = std::env::temp_dir().join(format!("op-sock-{}", std::process::id()));
        let directory = root.join("app/io.github.DuncanTPerkins.OpenParsec/host");
        std::fs::DirBuilder::new()
            .mode(0o700)
            .create(&root)
            .unwrap();
        std::fs::DirBuilder::new()
            .mode(0o700)
            .recursive(true)
            .create(&directory)
            .unwrap();
        let listener = UnixListener::bind(directory.join("open-parsec-portal.sock")).unwrap();
        let mut run = std::process::Command::new(std::env::current_exe().unwrap());
        run.args(["--exact", "devices::tests::standard_child_authenticates_its_parent_and_rejects_public_directories"])
            .env("XDG_RUNTIME_DIR", &root)
            .env("OPEN_PARSEC_STANDARD", "1")
            .env("OPEN_PARSEC_RUNTIME_DIR", &directory);
        assert!(run.env(CHILD, "accept").status().unwrap().success());
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(run.env(CHILD, "deny").status().unwrap().success());
        drop(listener);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn private_pair_authenticates_the_creator_without_a_shared_path() {
        let (_client, server) = pair().unwrap();
        assert_eq!(
            sockopt::socket_domain(&server).unwrap(),
            AddressFamily::UNIX
        );
        assert_eq!(
            sockopt::socket_type(&server).unwrap(),
            SocketType::SEQPACKET
        );
        let _ = net::getpeername(&server).unwrap();
        let peer = sockopt::socket_peercred(&server).unwrap();
        // SAFETY: plain reads of process credentials.
        let (uid, pid) = unsafe { (libc::geteuid(), libc::getpid()) };
        assert_eq!(peer.uid.as_raw(), uid);
        assert_eq!(peer.pid.as_raw_pid(), pid);
        assert!(owner_socket("../unexpected").is_err());
    }

    #[test]
    fn rejects_unrecognized_or_noncanonical_operations() {
        for words in [[6, 0, 0], [1, 64, 0], [4, 1, 0], [2, 8, 0], [0, 0, 1]] {
            assert!(Request::decode(words).is_err());
        }
    }

    #[test]
    fn device_transfer_errors_and_shutdown_without_privilege() {
        let (client, server) = pair().unwrap();
        let worker = std::thread::spawn(move || {
            serve(server.as_fd(), |request| match request {
                Request::Ready => Ok((Data::default(), None)),
                Request::Input => Ok((
                    Data::default(),
                    Some(std::fs::File::open("/dev/null")?.into()),
                )),
                Request::Scan { card, plane } => {
                    let mut data = Data::default();
                    data[0] = card;
                    data[18] = plane;
                    Ok((data, None))
                }
                _ => Err(io::Error::from_raw_os_error(libc::EPERM)),
            })
        });
        assert_eq!(
            client
                .call(Request::OpenCard(0))
                .unwrap_err()
                .raw_os_error(),
            Some(libc::EPERM)
        );
        let fd = client.call(Request::Input).unwrap().1.unwrap();
        assert!(
            rustix::io::fcntl_getfd(&fd)
                .unwrap()
                .contains(rustix::io::FdFlags::CLOEXEC)
        );
        let data = client
            .call(Request::Scan {
                card: 13,
                plane: 19,
            })
            .unwrap()
            .0;
        assert_eq!((data[0], data[18]), (13, 19));
        drop(client);
        worker.join().unwrap().unwrap();
    }

    #[test]
    fn transferred_devices_are_not_leaked_by_the_transport() {
        use std::io::Read;
        let (client, server) = pair().unwrap();
        let (mut observer, device) = std::os::unix::net::UnixStream::pair().unwrap();
        observer
            .set_read_timeout(Some(Duration::from_secs(1)))
            .unwrap();
        let worker = std::thread::spawn(move || {
            let mut right = Some(device.into());
            serve(server.as_fd(), |_| Ok((Data::default(), right.take())))
        });
        drop(client.call(Request::Input).unwrap());
        client.call(Request::Ready).unwrap();
        // EOF while the broker still lives proves all duplicate rights are closed.
        assert_eq!(observer.read(&mut [0; 1]).unwrap(), 0);
        drop(client);
        worker.join().unwrap().unwrap();
    }

    #[test]
    fn malformed_packets_cannot_be_truncated_into_valid_requests() {
        for size in [8, 13, 80] {
            let (client, server) = pair().unwrap();
            let worker = std::thread::spawn(move || {
                serve(server.as_fd(), |_| {
                    panic!("invalid request reached the handler")
                })
            });
            let socket = client.0.lock().unwrap();
            let packet = [0; 80];
            net::send(
                socket.as_ref().unwrap(),
                &packet[..size],
                SendFlags::NOSIGNAL,
            )
            .unwrap();
            assert_eq!(
                worker.join().unwrap().unwrap_err().raw_os_error(),
                Some(libc::EPROTO)
            );
        }
    }

    #[test]
    fn dropping_broker_fails_closed() {
        let (client, server) = pair().unwrap();
        drop(server);
        assert!(client.call(Request::Ready).is_err());
        assert!(client.call(Request::Input).is_err());
    }
}
