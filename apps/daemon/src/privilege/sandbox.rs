//! A classic seccomp filter for the single-threaded device child. After
//! startup it cannot open a socket, connect, execute a program, change
//! credentials or namespaces, mount a filesystem or issue arbitrary ioctls.

use std::io;
use std::os::fd::{AsRawFd, BorrowedFd};

#[cfg(target_arch = "x86_64")]
const ARCH: u32 = 0xc000_003e; // AUDIT_ARCH_X86_64
#[cfg(target_arch = "aarch64")]
const ARCH: u32 = 0xc000_00b7; // AUDIT_ARCH_AARCH64
#[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
const ARCH: u32 = 0; // Fail closed until the ABI has been reviewed.

const DENY: u32 = libc::SECCOMP_RET_ERRNO | libc::EPERM as u32;
const LOAD: u32 = libc::BPF_LD | libc::BPF_W | libc::BPF_ABS;
const EQUAL: u32 = libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K;
const RETURN: u32 = libc::BPF_RET | libc::BPF_K;

fn op(code: u32, value: u32, jt: u8, jf: u8) -> libc::sock_filter {
    libc::sock_filter {
        code: code.try_into().expect("BPF opcode"),
        jt,
        jf,
        k: value,
    }
}

fn instruction(code: u32, value: u32) -> libc::sock_filter {
    op(code, value, 0, 0)
}

fn number(value: libc::c_long) -> u32 {
    value.try_into().expect("Linux syscall number")
}

fn allow(filter: &mut Vec<libc::sock_filter>, value: u32) {
    filter.push(op(EQUAL, value, 0, 1));
    filter.push(instruction(RETURN, libc::SECCOMP_RET_ALLOW));
}

// If this is the given syscall, check a 32-bit argument and return immediately.
// Otherwise skip the whole block, leaving the syscall number in the accumulator.
fn restricted(
    filter: &mut Vec<libc::sock_filter>,
    syscall: libc::c_long,
    arg: u32,
    values: &[u32],
) {
    let skip = u8::try_from(2 + 2 * values.len()).expect("short allowlist");
    filter.push(op(EQUAL, number(syscall), 0, skip));
    filter.push(instruction(LOAD, 16 + arg * 8)); // seccomp_data.args[arg], low word
    for &value in values {
        allow(filter, value);
    }
    filter.push(instruction(RETURN, DENY));
}

pub(super) fn install(socket: BorrowedFd<'_>) -> io::Result<()> {
    if ARCH == 0 || cfg!(target_endian = "big") {
        return Err(io::Error::from(io::ErrorKind::Unsupported));
    }
    let mut filter = vec![
        instruction(LOAD, 4), // seccomp_data.arch
        op(EQUAL, ARCH, 1, 0),
        instruction(RETURN, libc::SECCOMP_RET_KILL_PROCESS),
        instruction(LOAD, 0), // seccomp_data.nr
    ];
    let fd = u32::try_from(socket.as_raw_fd()).expect("open socket");
    restricted(&mut filter, libc::SYS_recvfrom, 0, &[fd]);
    restricted(&mut filter, libc::SYS_sendmsg, 0, &[fd]);
    restricted(&mut filter, libc::SYS_write, 0, &[2]); // error logging only
    let [drop_master, plane, framebuffer] = lowlat_capture::broker::DRM_REQUESTS;
    restricted(
        &mut filter,
        libc::SYS_ioctl,
        1,
        &[drop_master, plane, framebuffer, 0x4b44],
    ); // KDGKBMODE
    // std::fs uses openat on these targets. Allow no creation or truncation.
    filter.extend([
        op(EQUAL, number(libc::SYS_openat), 0, 4),
        instruction(LOAD, 32), // flags
        op(
            libc::BPF_JMP | libc::BPF_JSET | libc::BPF_K,
            (libc::O_CREAT | libc::O_TRUNC) as u32,
            0,
            1,
        ),
        instruction(RETURN, DENY),
        instruction(RETURN, libc::SECCOMP_RET_ALLOW),
    ]);
    for syscall in [
        libc::SYS_close,
        libc::SYS_fcntl,
        libc::SYS_fstat,
        libc::SYS_newfstatat,
        libc::SYS_statx,
        libc::SYS_brk,
        libc::SYS_mmap,
        libc::SYS_mremap,
        libc::SYS_munmap,
        libc::SYS_madvise,
        libc::SYS_futex,
        libc::SYS_rt_sigreturn,
        libc::SYS_rt_sigprocmask,
        libc::SYS_sigaltstack,
        libc::SYS_restart_syscall,
        libc::SYS_exit,
        libc::SYS_exit_group,
    ] {
        allow(&mut filter, number(syscall));
    }
    filter.push(instruction(RETURN, DENY));
    let program = libc::sock_fprog {
        len: filter.len().try_into().expect("bounded seccomp filter"),
        filter: filter.as_mut_ptr(),
    };
    // SAFETY: the kernel copies this bounded filter during prctl. Both the
    // descriptor and its instruction storage live until the call returns.
    let status = unsafe {
        libc::prctl(
            libc::PR_SET_SECCOMP,
            libc::SECCOMP_MODE_FILTER,
            &raw const program,
            0,
            0,
        )
    };
    if status != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use lowlat_common::devices::{self, Data, Request};
    use std::os::fd::AsFd;

    #[test]
    fn sandbox_permits_device_transfer_and_denies_socket_creation() {
        // seccomp and no_new_privs are per thread. The test thread exits after
        // this exchange. No change to the test harness or any live service.
        let (client, broker) = devices::pair().unwrap();
        let task = std::thread::spawn(move || {
            rustix::thread::set_no_new_privs(true).unwrap();
            install(broker.as_fd()).unwrap();
            let error = std::os::unix::net::UnixStream::pair().unwrap_err();
            assert_eq!(error.raw_os_error(), Some(libc::EPERM));
            devices::serve(broker.as_fd(), |_| {
                let null = std::fs::OpenOptions::new()
                    .read(true)
                    .write(true)
                    .open("/dev/null")?;
                let _ = null.metadata()?;
                // The kernel sees the approved requests on a harmless file
                // (ENOTTY). A different command is intercepted by seccomp.
                for request in lowlat_capture::broker::DRM_REQUESTS
                    .into_iter()
                    .chain([0x4b44, 0])
                {
                    // SAFETY: /dev/null implements none of these operations.
                    let rc = unsafe { libc::ioctl(null.as_raw_fd(), request as libc::Ioctl, 0) };
                    assert_eq!(rc, -1);
                    let expected = if request == 0 {
                        libc::EPERM
                    } else {
                        libc::ENOTTY
                    };
                    assert_eq!(io::Error::last_os_error().raw_os_error(), Some(expected));
                }
                let duplicate = null.try_clone()?;
                Ok((Data::default(), Some(duplicate.into())))
            })
        });
        assert!(client.call(Request::Input).unwrap().1.is_some());
        drop(client);
        task.join().unwrap().unwrap();
    }
}
