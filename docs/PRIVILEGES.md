# Parallax service privileges

Parallax requires the system service for direct capture and remote input. See [Flatpak setup](FLATPAK.md) and [migration from desktop sharing](PORTAL.md).

## System service startup and identity

The system service starts a single-threaded launcher. It requires `OPEN_PARSEC_OWNER_UID` to identify an existing non-root account with a non-root primary group. The installer writes that setting. The service fails if it cannot establish the configured identity.

1. In direct mode the launcher starts a clean copy of its own binary as the device broker, with an empty environment and a private Unix socket as stdin. Portal mode skips this step.
2. The launcher reads the session token from the systemd credential and binds `/run/lowlatd/session` in the root-owned runtime directory. Linux records the listening identity at this point. The companion and session helpers check the root UID using `SO_PEERCRED`.
3. Before starting Tokio or accepting connections, the launcher replaces supplementary groups and sets the real, effective and saved GID and UID to the desktop account. It clears all permitted, effective and inheritable capabilities, disables dumping, verifies the resulting identity and requires `NoNewPrivileges`. The same process becomes the network worker.
4. The worker handles signaling, media, account policy and local messages. It accepts local commands only from the configured owner or root, checking credentials before reading a hello. The login token stays in the worker's memory.

The worker has the account's primary group. Direct mode also uses `render` and `video` where available. The service hides `/home` and `/root`. The desktop account's runtime directory remains accessible for its audio server, Wayland sockets and companion. Treat all processes running as this account as part of the user's trust boundary. The systemd unit can still run the vendor's fixed `nvidia-modprobe` pre-start command as root to prepare the encoder.

## Direct capture

The device child keeps only `CAP_SYS_ADMIN` in its permitted and effective sets. Linux uses this capability to authorize framebuffer handles when the compositor holds DRM master. The child drops master if opening the card acquired it. [Linux framebuffer implementation](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/drm_framebuffer.c) and [DRM master handling](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/drm_auth.c).

A private `SOCK_SEQPACKET` pair carries fixed-size commands. There is no broker listener. The child accepts no paths, file descriptors, shell commands, raw ioctl numbers or user-supplied framebuffer IDs.

| Operation | Scope |
| --- | --- |
| Open or close a card | Primary `/dev/dri/card0` through `card63`, validated by character device number. At most 128 open card slots. |
| Describe scanout | The broker reads the current plane and looks up its framebuffer with `GETFB2`. The worker and broker share the same open file description via `SCM_RIGHTS`, so returned GEM handles refer to the correct card. |
| Open virtual input | Only `/dev/uinput` with its expected character device number. Device setup and event handling run in the worker. |
| Check secure attention | Read the keyboard mode from `/dev/tty0`. The worker gets a boolean and never receives the terminal descriptor. |

Seccomp restricts the broker to its inherited communication endpoint, file and memory operations and four specific ioctl commands. The broker cannot create sockets, execute programs or mount filesystems. Closing a card releases the broker's reference. Disconnect releases every remaining slot. If the broker dies the worker exits with an error so systemd can restart the unit.

**Remaining authority** includes capture of the physical seat even when the greeter or another user's session is visible. A compromised direct worker can request those frames and virtual input devices. The privilege split limits general administrative access and preserves this intended direct-mode authority. The worker cannot query another user's private Wayland layout. At a greeter, absolute pointer coordinates can therefore be approximate on multi-monitor systems.

## Verification

The isolated test `bash tests/vm/worker.sh <kernel-image> <built-open-parsecd>` boots a disposable VM with fixture credentials, no network and no host-device passthrough. It checks the UID and GID transition, worker capabilities, root listener identity, broker sandbox, broker-death handling and absence of the child in portal mode. The unit tests cover malformed control packets, descriptor lifecycle, card-slot limits, seccomp and portal input routing.

On an installed machine, inspect the main process and any children using the following read-only commands.

```sh
worker=$(systemctl show open-parsecd.service -p MainPID --value)
ps -o pid,ppid,user,group,comm -p "$worker" --ppid "$worker"
grep -E '^(Uid|Gid|Groups|CapEff|CapPrm|NoNewPrivs|Seccomp):' "/proc/$worker/status"
```

The main process should have the configured UID, zero effective and permitted capabilities and `NoNewPrivs: 1`. Direct mode has a separate `--device-broker` process with effective capability mask `0000000000200000` and `Seccomp: 2`. Confirm real hardware capture, input and login-screen behavior on the target desktop separately.
