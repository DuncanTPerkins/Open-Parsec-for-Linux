"""Install the matching native host from the running Flatpak deployment."""
import configparser
import hashlib
from pathlib import Path
import re
import shlex
import subprocess

import host_setup

FLATPAK_INFO = Path('/.flatpak-info')
PACKAGE_DIR = Path('share/io.github.DuncanTPerkins.OpenParsec/packages')
PACKAGES = Path('/app') / PACKAGE_DIR
OS_RELEASE = Path('/run/host/os-release')
FILENAMES = {
    'deb': 'open-parsec_{version}_amd64.deb',
    'rpm': 'open-parsec-{version}.x86_64.rpm',
    'pacman': 'open-parsec-{version}-x86_64.pkg.tar.zst',
}
MAGIC = {'deb': b'!<arch>\n', 'rpm': b'\xed\xab\xee\xdb', 'pacman': b'\x28\xb5\x2f\xfd'}


def _format():
    # /etc/os-release describes the sandbox runtime. Read the host copy
    # Flatpak exposes without asking for the host filesystem.
    info = {}
    for line in OS_RELEASE.read_text().splitlines():
        key, _, value = line.partition('=')
        if key in {'ID', 'ID_LIKE', 'VERSION_ID', 'VARIANT_ID'}:
            parsed = shlex.split(value, comments=True)
            if parsed:
                info[key] = parsed[0]
    distro = info.get('ID', '')
    version = info.get('VERSION_ID', '').split('.')[0]
    major = int(version) if version.isdecimal() else 0
    if (distro == 'ubuntu' and major >= 24) or (distro == 'debian' and major >= 13):
        return 'deb'
    if distro == 'fedora' and major >= 44 and info.get('VARIANT_ID', '') in {
            '', 'workstation', 'kde', 'server', 'basic', 'xfce', 'lxqt', 'sway', 'cinnamon', 'mate'}:
        return 'rpm'
    if distro == 'arch' or 'arch' in info.get('ID_LIKE', '').split():
        return 'pacman'
    return ''


def status():
    """Cheap capability check for the setup page. Verify bytes only on request."""
    try:
        kind = _format()
    except (OSError, ValueError):
        kind = ''
    if not kind:
        return dict(available=False, format='', package='',
                    reason='No matching native package for this Linux distribution.')
    name = FILENAMES[kind].format(version=host_setup.VERSION)
    available = (PACKAGES / name).is_file() and (PACKAGES / (name + '.sha256')).is_file()
    return dict(available=available, format=kind, package=name,
                reason='' if available else 'This Flatpak does not include the matching native package.')


def verify(file, kind, directory):
    """Check the type and digest of the embedded native package."""
    name = FILENAMES[kind].format(version=host_setup.VERSION)
    checksum = (directory / (name + '.sha256')).read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{64}  ' + re.escape(name), checksum):
        raise OSError('Invalid native package checksum record.')
    if file.read(len(MAGIC[kind])) != MAGIC[kind]:
        raise OSError('Invalid native package type.')
    file.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: file.read(1024 * 1024), b''):
        digest.update(block)
    file.seek(0)
    if digest.hexdigest() != checksum[:64]:
        raise OSError('Native package verification failed. Reinstall the Flatpak.')
    return digest.hexdigest()


def _host(*args, timeout=15):
    # No shell, terminal or password input. Let the package manager finish
    # even if the user closes the panel during a transaction.
    try:
        return subprocess.run(['/usr/bin/flatpak-spawn', '--host', *args],
                              stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise OSError('The host did not respond. Try again.') from exc


def _host_package(name, digest):
    # Use the pinned deployment that provided /app, never the active symlink
    # (which can change during an update) or a copy in a writable cache.
    config = configparser.ConfigParser(interpolation=None, strict=False, delimiters=('=',))
    try:
        config.read(FLATPAK_INFO)
        instance = config['Instance']
        root = Path(instance['app-path'])
        commit = instance['app-commit']
    except (configparser.Error, KeyError) as exc:
        raise OSError('Cannot locate the installed Flatpak.') from exc
    if (not root.is_absolute() or '..' in root.parts or root.name != 'files'
            or not re.fullmatch('[0-9a-f]{64}', commit) or root.parent.name != commit):
        raise OSError('Cannot locate the installed Flatpak.')
    package = str(root / PACKAGE_DIR / name)
    check = _host('/usr/bin/sha256sum', '--', package)
    if check.returncode or not check.stdout.startswith(digest + '  '):
        raise OSError('Cannot verify the host package. Check Flatpak host command access.')
    return package


def _manager(kind):
    if kind == 'pacman':
        return ['/usr/bin/pacman', '-U', '--noconfirm']
    if kind == 'deb':
        return ['/usr/bin/apt-get', 'install', '-y', '--no-remove', '--reinstall']
    if kind == 'rpm':
        version = _host('/usr/bin/rpm', '-q', '--qf', '%{VERSION}-%{RELEASE}', 'open-parsec')
        same = version.returncode == 0 and version.stdout.strip() == host_setup.VERSION
        return ['/usr/bin/dnf', 'reinstall' if same else 'install', '-y']
    raise OSError('Unsupported host package.')


def install():
    """Run on a worker thread. Only the package manager runs as administrator."""
    result = status()
    if not result['available']:
        raise OSError(result['reason'])
    kind, name = result['format'], result['package']
    with (PACKAGES / name).open('rb') as source:
        digest = verify(source, kind, PACKAGES)
    package = _host_package(name, digest)
    manager = _manager(kind)
    proc = _host('/usr/bin/pkexec', '--disable-internal-agent', *manager, package, timeout=None)
    if proc.returncode == 126:
        raise OSError('Administrator approval was cancelled.')
    if proc.returncode == 127:
        raise OSError('Administrator approval failed. Check your desktop Polkit agent.')
    if proc.returncode:
        detail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()
        raise OSError('Host installation failed.' + (' ' + detail[-1][:300] if detail else ''))

    # Reload activation files and release any old agent as the desktop user.
    refresh = _host('/usr/bin/python3', '-I', '/usr/lib/open-parsec/apps/control/host_setup.py',
                    'refresh-agent', timeout=30)
    if refresh.returncode:
        raise OSError('Host installed. Reopen Parallax to finish setup.')
