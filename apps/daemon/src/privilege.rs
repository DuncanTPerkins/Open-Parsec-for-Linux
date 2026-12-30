//! The system service starts single-threaded. Only the private device child
//! stays privileged. No runtime, local message handler or network protocol
//! starts until the parent has irreversibly dropped its credentials.

use lowlat_common::devices;
use rustix::net::{SocketType, sockopt};
use rustix::process::{self, DumpableBehavior, Gid, Uid};
use rustix::thread::{self, CapabilitySet, CapabilitySets};
use std::io;
use std::os::fd::AsFd;
use std::os::unix::net::UnixListener;
use std::path::Path;
use std::process::{Command, Stdio};

mod sandbox;

pub(crate) const BROKER: &str = "--device-broker";

pub(crate) struct Launch {
    pub(crate) listener: UnixListener,
    pub(crate) session: String,
}

fn owner(value: Option<&str>) -> io::Result<Uid> {
    value
        .filter(|s| s.bytes().all(|b| b.is_ascii_digit()))
        .and_then(|s| s.parse::<u32>().ok())
        .filter(|uid| (1..u32::MAX).contains(uid))
        .map(Uid::from_raw)
        .ok_or_else(|| {
            io::Error::other("set OPEN_PARSEC_OWNER_UID to the desktop user's non-root UID")
        })
}

fn groups(uid: Uid) -> io::Result<(Gid, Vec<Gid>)> {
    // SAFETY: startup is single-threaded. Copy out only the numeric GID
    // before the next NSS call can invalidate the static record.
    let primary = unsafe {
        libc::getpwuid(uid.as_raw())
            .as_ref()
            .map(|entry| entry.pw_gid)
    };
    let Some(primary) = primary.filter(|gid| (1..u32::MAX).contains(gid)) else {
        return Err(io::Error::other(
            "service owner needs an existing account and non-root primary group",
        ));
    };
    // Never inherit the installer's groups or the owner's admin groups.
    // GPU drivers may open additional render nodes before a user logs in.
    let mut graphics = Vec::new();
    for name in [c"render", c"video"] {
        // SAFETY: constant C string, copy the numeric result synchronously.
        let gid = unsafe {
            libc::getgrnam(name.as_ptr())
                .as_ref()
                .map(|entry| entry.gr_gid)
        };
        if let Some(id) = gid.filter(|gid| (1..u32::MAX).contains(gid))
            && id != primary
        {
            graphics.push(Gid::from_raw(id));
        }
    }
    Ok((Gid::from_raw(primary), graphics))
}

fn single_threaded() -> io::Result<()> {
    // rustix set_thread_* deliberately operates on the calling thread only.
    if std::fs::read_dir("/proc/self/task")?.count() != 1 {
        return Err(io::Error::other(
            "refusing a multithreaded privilege transition",
        ));
    }
    Ok(())
}

fn capabilities(allowed: CapabilitySet) -> CapabilitySets {
    CapabilitySets {
        effective: allowed,
        permitted: allowed,
        inheritable: CapabilitySet::empty(),
    }
}

fn verify_worker() -> io::Result<()> {
    if process::getuid().is_root()
        || process::geteuid().is_root()
        || process::getgid().is_root()
        || process::getegid().is_root()
        || thread::capabilities(None)? != capabilities(CapabilitySet::empty())
        || !thread::no_new_privs()?
    {
        return Err(io::Error::other("refusing privileged network host"));
    }
    Ok(())
}

pub(crate) fn standard() -> bool {
    std::env::var("OPEN_PARSEC_STANDARD").as_deref() == Ok("1")
}

// The GUI keeps the pipe open as the worker's lifetime lease. Secrets are
// never placed in the process environment, command line or a settings file.
fn read_token(mut pipe: impl io::BufRead) -> io::Result<String> {
    use io::{BufRead, Read};
    let mut line = String::new();
    pipe.by_ref().take(8193).read_line(&mut line)?;
    if !line.ends_with('\n')
        || line.len() < 2
        || !line
            .trim_end_matches('\n')
            .bytes()
            .all(|c| c.is_ascii_graphic())
    {
        return Err(io::Error::other("invalid sign-in response"));
    }
    line.pop();
    Ok(line)
}

fn panel_worker() -> io::Result<Launch> {
    use io::Read;
    verify_worker()?;
    if !devices::portal()
        || owner(std::env::var("OPEN_PARSEC_OWNER_UID").ok().as_deref())? != process::geteuid()
    {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let session = read_token(io::stdin().lock())?;
    let listener = crate::channel::prebind()?;
    std::thread::Builder::new()
        .name("panel-watch".into())
        .spawn(|| {
            let _ = io::stdin().read_exact(&mut [0]);
            std::process::exit(0);
        })?;
    Ok(Launch { listener, session })
}

/// Called only for the hosting role. An ordinary user can still run the
/// standalone host directly, without gaining access to any additional device.
pub(crate) fn prepare() -> io::Result<Option<Launch>> {
    thread::set_no_new_privs(true)?;
    process::set_dumpable_behavior(DumpableBehavior::NotDumpable)?;
    if standard() {
        return panel_worker().map(Some);
    }
    if !process::geteuid().is_root() {
        verify_worker()?;
        return Ok(None);
    }

    let uid = owner(std::env::var("OPEN_PARSEC_OWNER_UID").ok().as_deref())?;
    let (gid, graphics) = groups(uid)?;
    single_threaded()?;
    let devices = if devices::portal() {
        None
    } else {
        let (client, broker) = devices::pair()?;
        // Start a clean image before reading the token or opening the control
        // socket. Its only command channel is stdin, a private Unix socketpair.
        let child = Command::new("/proc/self/exe")
            .arg(BROKER)
            .env_clear()
            .stdin(Stdio::from(broker))
            .stdout(Stdio::null())
            .spawn()?;
        Some((client, child))
    };
    let directory = std::env::var_os("CREDENTIALS_DIRECTORY");
    let session = crate::session_token(directory.as_deref().map(Path::new))?;
    let listener = crate::channel::prebind()?;

    thread::set_keep_capabilities(false)?;
    thread::set_thread_groups(&graphics)?;
    thread::set_thread_res_gid(gid, gid, gid)?;
    thread::set_thread_res_uid(uid, uid, uid)?;
    thread::set_capabilities(None, capabilities(CapabilitySet::empty()))?;
    // Linux can reset dumpability when credentials change.
    process::set_dumpable_behavior(DumpableBehavior::NotDumpable)?;
    verify_worker()?;
    if let Some((client, mut child)) = devices {
        client.install()?;
        // A broker failure must restart the unit. Continuing would advertise a
        // machine with no working capture/input, or tempt a privileged fallback.
        std::thread::Builder::new()
            .name("device-watch".into())
            .spawn(move || {
                let result = child.wait();
                lowlat_common::log_error!("open-parsecd: device broker exited: {result:?}");
                std::process::exit(1);
            })?;
        lowlat_common::log_info!(
            "open-parsecd: network worker uid={} with private device broker",
            uid.as_raw()
        );
    } else {
        lowlat_common::log_info!(
            "open-parsecd: portal-only worker uid={}, no device broker",
            uid.as_raw()
        );
    }
    Ok(Some(Launch { listener, session }))
}

/// No listener and no public broker mode. The other end must have been
/// created by our root parent before it changed credentials.
pub(crate) fn serve() -> io::Result<()> {
    single_threaded()?;
    let stdin = io::stdin();
    let fd = stdin.as_fd();
    if !process::geteuid().is_root()
        || sockopt::socket_domain(fd)? != rustix::net::AddressFamily::UNIX
        || sockopt::socket_type(fd)? != SocketType::SEQPACKET
    {
        return Err(io::Error::from(io::ErrorKind::PermissionDenied));
    }
    // Require a connected socket before reading a peer's process ID.
    let _ = rustix::net::getpeername(fd)?;
    let peer = sockopt::socket_peercred(fd)?;
    if !peer.uid.is_root() || Some(peer.pid) != process::getppid() {
        return Err(io::Error::from(io::ErrorKind::PermissionDenied));
    }
    thread::set_no_new_privs(true)?;
    thread::set_thread_groups(&[])?;
    thread::set_capabilities(None, capabilities(CapabilitySet::SYS_ADMIN))?;
    process::set_dumpable_behavior(DumpableBehavior::NotDumpable)?;
    sandbox::install(fd)?;
    lowlat_capture::broker::serve(fd, lowlat::inject::console_takes_the_chord)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn panel_pipe_requires_a_bounded_token_and_newline() {
        assert_eq!(read_token(&b"test-token\n"[..]).unwrap(), "test-token");
        for bad in ["", "partial", "\n", "a b\n", &("a".repeat(8193) + "\n")] {
            assert!(read_token(bad.as_bytes()).is_err());
        }
    }

    #[test]
    fn owner_parser_rejects_root_sentinels_and_missing_values() {
        for value in [
            None,
            Some("0"),
            Some("+1"),
            Some(""),
            Some("root"),
            Some("4294967295"),
        ] {
            assert!(owner(value).is_err());
        }
        assert_eq!(owner(Some("1000")).unwrap().as_raw(), 1000);
    }

    #[test]
    fn system_unit_keeps_only_startup_and_scanout_capabilities() {
        let unit = include_str!("../../../packaging/openparsec/open-parsecd.service");
        assert!(unit.lines().any(|line| line == "NoNewPrivileges=yes"));
        assert_eq!(
            unit.lines()
                .filter(|line| line.starts_with("CapabilityBoundingSet="))
                .collect::<Vec<_>>(),
            ["CapabilityBoundingSet=CAP_SETUID CAP_SETGID CAP_SYS_ADMIN"]
        );
        assert!(unit.lines().any(|line| line == "DeviceAllow=/dev/tty0 r"));
    }
}
