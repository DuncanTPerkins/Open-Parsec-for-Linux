#!/usr/bin/python3 -I
"""Host inventory and legacy archive installer. Flatpak setup uses the desktop agent."""
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zipfile

VERSION = '0.4.0-6'
PACKAGED = ('pacman', 'dpkg', 'rpm')
DIGEST = None  # Pinned by scripts/bundle-host.py in the deployed executable.
UNIT = 'open-parsecd.service'
SESSION = 'open-parsec-session.service'
CLIP = 'openparsec-clipboard.service'
DBUS = 'io.github.DuncanTPerkins.OpenParsecHost'
SERVICE = Path('/usr/share/dbus-1/services', DBUS + '.service')
OPT = Path('/opt/open-parsec')
ARCH = Path('/usr/lib/open-parsec')
ETC = Path('/etc/openparsec')
ACTIONS = ('install', 'reinstall', 'uninstall')
MODES = ('boot', 'on-demand')
PACKAGES = {
    'arch': 'python-gobject gtk3 pyside6 qt6-declarative qt6-svg desktop-file-utils vulkan-icd-loader libglvnd mesa libpulse opus openssl ca-certificates libva libkscreen iw xdg-desktop-portal libei gst-plugin-pipewire gst-plugins-base gst-python',
    'ubuntu': 'pulseaudio-utils iw python3-gi gir1.2-gtk-3.0 libgl1 libdbus-1-3 libfontconfig1 libgssapi-krb5-2 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 desktop-file-utils libvulkan1 libegl1 libgbm1 libpulse0 libopus0 libssl3t64 ca-certificates xdg-desktop-portal libei1 pipewire-bin gstreamer1.0-pipewire gstreamer1.0-plugins-base gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 python3-gst-1.0',
    'fedora': 'pulseaudio-utils iw python3-gobject gtk3 python3-pyside6 qt6-qtdeclarative qt6-qtsvg desktop-file-utils vulkan-loader mesa-libEGL mesa-libgbm pulseaudio-libs opus openssl-libs ca-certificates xdg-desktop-portal libei pipewire-utils pipewire-gstreamer gstreamer1-plugins-base python3-gstreamer1',
}


def run(*args, check=True, timeout=30, **kwargs):
    proc = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=timeout, **kwargs)
    if check and proc.returncode:
        raise ValueError(proc.stderr.strip()[-650:] or proc.stdout.strip()[-350:] or f'{args[0]} failed')
    return proc


def distro():
    info = platform.freedesktop_os_release()
    if info['ID'] == 'arch' or 'arch' in info.get('ID_LIKE', '').split():
        return 'arch'
    if info['ID'] == 'ubuntu' and info.get('VERSION_ID', '').split('.')[0] in ('24', '25', '26'):
        return 'ubuntu'
    if info['ID'] == 'fedora' and not Path('/run/ostree-booted').exists():
        return 'fedora'
    return ''


def components(s):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(\d+))?", s or "")
    return tuple(map(int, match.groups('0'))) if match else None


def newer(candidate, installed):
    a, b = components(candidate), components(installed)
    return bool(a and b and a > b)


def installation():
    local = OPT.exists() or Path('/etc/systemd/system', UNIT).exists()
    if OPT.is_symlink() or (OPT.exists() and not any(p.exists() for p in (
            OPT / 'bin/open-parsecd', OPT / 'apps/control/control.py', OPT / 'open-parsec'))):
        return 'unknown'
    package = ARCH.exists() or (shutil.which('pacman') and run('pacman', '-Qq', 'open-parsec', check=False).returncode == 0)
    if local and package:
        return 'mixed'
    if package:
        marker = ARCH / 'PACKAGE_MANAGER'
        kind = marker.read_text().strip() if marker.is_file() else 'pacman'
        return kind if kind in PACKAGED else 'unknown'
    return 'native' if local else 'missing'


def unit_state(unit, user=False):
    args = ['systemctl'] + (['--user'] if user else [])
    return run(*args, 'is-active', unit, check=False, timeout=5).stdout.strip() or 'unknown'


def inspect_host():
    kind = installation()
    root = ARCH if kind in PACKAGED else OPT
    version = root / 'VERSION'
    folder = root / 'apps/control'
    helper = ARCH if kind in PACKAGED else Path('/usr/local/libexec')
    login = '/usr/bin' if kind in PACKAGED else '/usr/local/bin'
    units = Path('/usr/lib/systemd' if kind in PACKAGED else '/etc/systemd')
    installed = all(p.is_file() for p in (
        units / 'system' / UNIT, units / 'user' / SESSION, root / 'bin/open-parsec-probe',
        root / 'bin/open-parsecd', folder / 'companion.py', SERVICE,
        folder / 'bridge.py', folder / 'host_setup.py',
        helper / 'openparsec-apply', Path(login, 'open-parsec-login'),
        Path('/usr/share/polkit-1/actions/org.openparsec.apply.policy')))
    enabled = run('systemctl', 'is-enabled', UNIT, check=False).stdout.strip() == 'enabled'
    system = distro()
    reason = ''
    if kind == 'mixed':
        reason = 'Both a distribution package and an /opt installation were found. Resolve the conflict before setup.'
    elif kind == 'unknown':
        reason = 'An unrecognized installation exists in /opt/open-parsec. It will not be modified.'
    elif (not system and kind not in PACKAGED) or platform.machine() != 'x86_64':
        reason = 'Setup requires x86-64 Arch Linux, Ubuntu 24–26 or Fedora Workstation.'
    elif not Path('/run/systemd/system').is_dir():
        reason = 'Setup requires systemd.'
    elif not Path('/usr/bin/pkexec').is_file():
        reason = 'Install pkexec (Polkit) from your software manager and try again.'
    elif unit_state('lowlatd.service') == 'active':
        reason = 'Stop the separate Lowlat service before setting up Parallax.'
    session = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid())))
    release = version.read_text().strip()[:40] if version.is_file() else ''
    sealed = None
    if (components(release) or ()) >= (0, 3, 0, 0):
        try:
            sealed = (ETC / 'session.cred').stat().st_size > 0
        except FileNotFoundError:
            sealed = False
        except OSError:
            pass
    return dict(kind=kind, version=release, sealed=sealed,
                files=installed, boot=enabled, blocked=reason, service=unit_state(UNIT),
                session=unit_state(SESSION, True), wayland=bool(os.getenv('WAYLAND_DISPLAY')),
                audio=(session / 'pulse/native').is_socket() or (session / 'pipewire-0').is_socket(), input=Path('/dev/uinput').exists(),
                outputs=sum(1 for p in Path('/sys/class/drm').glob('card*-*/enabled')
                            if p.read_text().strip() == 'enabled'))


def dependencies(system):
    packages = PACKAGES[system].split()
    if system == 'arch':
        # Never refresh only the package database or upgrade unrelated packages.
        missing = run('pacman', '-T', *packages, check=False)
        if missing.returncode == 0:
            return
        if missing.returncode != 127:
            raise ValueError('Could not check the pacman database.')
        required = [package for package in packages if package in missing.stdout.splitlines()]
        if not required:
            raise ValueError('Could not identify missing packages.')
        run('pacman', '-S', '--needed', '--noconfirm', *required, timeout=900)
    elif system == 'ubuntu':
        os.environ['DEBIAN_FRONTEND'] = 'noninteractive'
        run('apt-get', 'update', timeout=600)
        run('apt-get', 'install', '-y', '--no-remove', *packages, timeout=900)
    elif system == 'fedora':
        run('dnf', 'install', '-y', *packages, timeout=900)
    else:
        raise ValueError('Unsupported operating system.')


def unpack(payload, directory):
    if not DIGEST or hashlib.sha256(payload).hexdigest() != DIGEST:
        raise ValueError('Host bundle checksum failed. Reinstall the Flatpak.')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for entry in archive.infolist():
            name = Path(entry.filename)
            if name.is_absolute() or '..' in name.parts or entry.is_dir():
                raise ValueError('Invalid bundle path.')
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as out:
                out.write(archive.read(entry))
            if name.parts[0] == 'bin':
                target.chmod(0o755)


def system_action(action, mode):
    # No package name, path, UID or command is supplied by the panel.
    uid = int(os.environ.get('PKEXEC_UID', '0'))
    if os.geteuid() != 0 or uid <= 0 or action not in ACTIONS or mode not in MODES:
        raise ValueError('Administrator approval required.')
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME='/root', LANG='C.UTF-8', SUDO_UID=str(uid))
    os.umask(0o022)
    kind = installation()
    if kind in ('dpkg', 'rpm'):
        raise ValueError('Manage this installation with the system package manager.')
    if kind in ('unknown', 'mixed') or (kind == 'missing') != (action == 'install'):
        raise ValueError('Installation changed. Check again before proceeding.')
    if action == 'reinstall' and (OPT / 'VERSION').is_file() and newer((OPT / 'VERSION').read_text().strip(), VERSION):
        raise ValueError('The installed host is newer. Update the panel before repairing the host.')
    settings = ETC / 'settings.env'
    session = ETC / 'session.env'
    if settings.exists() and f'OPEN_PARSEC_OWNER_UID={uid}' not in settings.read_text().splitlines():
        raise ValueError('This host belongs to another account. Use the original desktop account.')
    signed_in = (ETC / 'session.cred').is_file() or session.exists() and any(line.startswith('KESSEL_SESSION=') and line.split('=', 1)[1]
                                          for line in session.read_text().splitlines())
    if signed_in and not settings.exists():
        raise ValueError('Cannot confirm the owner of the saved session.')
    with tempfile.TemporaryDirectory(prefix='open-parsec-', dir='/var/tmp') as tmp:
        unpack(sys.stdin.buffer.read(32 * 1024 * 1024), Path(tmp))
        state = unit_state(UNIT)
        active = state in ('active', 'activating')
        if action == 'uninstall':
            if state not in ('inactive', 'unknown'):
                run('systemctl', 'stop', UNIT, timeout=100)
            if kind == 'pacman':
                run('pacman', '-R', '--noconfirm', 'open-parsec', timeout=300)
                Path('/etc/polkit-1/rules.d/49-openparsec.rules').unlink(missing_ok=True)
                run('systemctl', 'daemon-reload')
            else:
                run('/bin/sh', 'scripts/uninstall-openparsec.sh', cwd=tmp)
        else:
            if kind == 'pacman':
                raise ValueError('Uninstall the pacman package before switching to the bundled host.')
            if unit_state('lowlatd.service') == 'active':
                raise ValueError('Stop Lowlat first.')
            dependencies(distro())
            run('/bin/sh', 'scripts/install-openparsec.sh', cwd=tmp, timeout=600)
            if not Path('/dev/uinput').exists() and shutil.which('modprobe'):
                run('modprobe', 'uinput', check=False)
            run('systemctl', 'enable' if mode == 'boot' else 'disable', UNIT)
            if active:
                run('systemctl', 'restart', UNIT, timeout=120)
    return {'signed_in': signed_in, 'running': active and action != 'uninstall'}


def retire_companion():
    """Release a stale session-bus owner, including pre-wizard releases.

    Pin the PID before checking its exact script and owner. Never target a
    native panel, another user, or a process selected by name alone.
    """
    if not hasattr(os, 'pidfd_open'):
        return
    result = run('busctl', '--user', 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                 'org.freedesktop.DBus', 'GetConnectionUnixProcessID', 's', DBUS, check=False)
    fields = result.stdout.split()
    if result.returncode or len(fields) != 2 or fields[0] != 'u' or not fields[1].isdigit():
        return
    pid = int(fields[1])
    try:
        fd = os.pidfd_open(pid)
        try:
            process = Path('/proc', str(pid))
            argv = (process / 'cmdline').read_bytes().split(b'\0')
            scripts = [os.fsencode(root / 'apps/control/companion.py') for root in (OPT, ARCH)]
            if process.stat().st_uid == os.getuid() and any(
                    argv == [b'/usr/bin/python3', b'-I', script, b''] for script in scripts):
                signal.pidfd_send_signal(fd, signal.SIGTERM)
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        pass


def desktop_action(action, mode):
    if os.getuid() == 0 or action not in ACTIONS or mode not in MODES or not DIGEST:
        raise ValueError('Invalid setup request.')
    info = inspect_host()
    if info['blocked'] and (action != 'uninstall' or info['kind'] in ('unknown', 'mixed')):
        raise ValueError(info['blocked'])
    here = Path(__file__).resolve()
    with here.with_name('host.zip').open('rb') as payload:
        # No terminal fallback, no password or token passes through the panel.
        proc = run('/usr/bin/pkexec', '--disable-internal-agent', str(here), '--system', action, mode,
                   stdin=payload, check=False, timeout=2100)
    if proc.returncode in (126, 127):
        raise ValueError('Administrator approval was cancelled or unavailable. Check your desktop Polkit agent.')
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[-700:] or 'Host setup failed.')
    result = json.loads(proc.stdout)
    config = Path.home() / '.config'
    startup = config / 'autostart/org.openparsec.Desktop.desktop'
    marker = config / 'openparsec/on-demand'
    user = ['systemctl', '--user']
    if action == 'uninstall':
        for service in (SESSION, CLIP):
            run(*user, 'disable', '--now', service, check=False)
            run(*user, 'stop', service, check=False)
        startup.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
    else:
        marker.parent.mkdir(exist_ok=True, parents=True)
        run(*user, 'daemon-reload')
        if mode == 'on-demand':
            marker.touch()
            startup.unlink(missing_ok=True)
            run(*user, 'disable', SESSION)
        else:
            marker.unlink(missing_ok=True)
            run(*user, 'enable', SESSION)
        if mode == 'boot' or result['running']:
            run(*user, 'restart', SESSION)
        else:
            run(*user, 'stop', SESSION)
    refresh_agent()
    return result


def refresh_agent():
    run('systemctl', '--user', 'daemon-reload', timeout=8)
    retire_companion()
    # A newly installed service file may not have been picked up by the bus yet.
    run('busctl', '--user', 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
        'org.freedesktop.DBus', 'ReloadConfig', check=False, timeout=8)


if __name__ == '__main__':
    try:
        args = sys.argv[1:]
        if args == ['check'] and os.getuid() != 0:
            result = inspect_host()
        elif args == ['refresh-agent'] and os.getuid() != 0:
            refresh_agent()
            sys.exit(0)
        elif len(args) == 3 and args[0] == '--system':
            result = system_action(*args[1:])
        elif len(args) == 2:
            result = desktop_action(*args)
        else:
            raise ValueError('Unknown setup action.')
        print(json.dumps(result))
    except (OSError, ValueError, subprocess.TimeoutExpired, zipfile.BadZipFile) as error:
        sys.exit(str(error))
