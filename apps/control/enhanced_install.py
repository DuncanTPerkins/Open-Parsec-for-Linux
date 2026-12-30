"""Hand a matching, bundled native package to the user's desktop installer.

The chooser runs through the OpenURI portal. A successful handoff never
implies that the package was installed or that the host is ready.
"""
import hashlib
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import tempfile

import host_setup

PACKAGES = Path('/app/share/io.github.DuncanTPerkins.OpenParsec/packages')
OS_RELEASE = Path('/run/host/os-release')
FILENAMES = {
    'deb': 'open-parsec_{version}_amd64.deb',
    'rpm': 'open-parsec-{version}.x86_64.rpm',
    'pacman': 'open-parsec-{version}-x86_64.pkg.tar.zst',
}
MAGIC = {'deb': b'!<arch>\n', 'rpm': b'\xed\xab\xee\xdb', 'pacman': b'\x28\xb5\x2f\xfd'}

BUS = 'org.freedesktop.portal.Desktop'
OBJECT = '/org/freedesktop/portal/desktop'
REQUEST = 'org.freedesktop.portal.Request'
OPEN_URI = 'org.freedesktop.portal.OpenURI'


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
    """Cheap capability check for the setup page. Verify bytes on handoff."""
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
    """Check the exact file descriptor sent to the portal against the bundle."""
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


def _open_file(file, parent_window, show_folder):
    from gi.repository import Gio, GLib

    # A private main context receives the response even on a worker thread
    # with no GLib loop. Subscribe before sending the file to avoid a race.
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    token = 'openparsec_' + secrets.token_hex(16)
    sender = bus.get_unique_name()[1:].replace('.', '_')
    expected = f'{OBJECT}/request/{sender}/{token}'
    options = {'handle_token': GLib.Variant('s', token)}
    if not show_folder:
        options['ask'] = GLib.Variant('b', True)
    method = 'OpenDirectory' if show_folder else 'OpenFile'
    descriptors = Gio.UnixFDList.new()
    index = descriptors.append(file.fileno())
    context = GLib.MainContext.new()
    loop = GLib.MainLoop.new(context, False)
    timer = GLib.timeout_source_new_seconds(120)
    responses = []

    def received(_bus, _sender, _path, _iface, _signal, params, *_):
        responses.append(params.unpack()[0])
        loop.quit()

    context.push_thread_default()
    subscription = bus.signal_subscribe(BUS, REQUEST, 'Response', expected, None,
                                         Gio.DBusSignalFlags.NONE, received)
    try:
        reply, _ = bus.call_with_unix_fd_list_sync(
            BUS, OBJECT, OPEN_URI, method, GLib.Variant('(sha{sv})', (parent_window, index, options)),
            GLib.VariantType.new('(o)'), Gio.DBusCallFlags.NONE, 5000, descriptors, None)
        handle, = reply.unpack()
        if handle == expected:
            timer.set_callback(lambda *_: loop.quit())
            timer.attach(context)
            if not responses:
                loop.run()
        if not responses:
            bus.call(BUS, handle, REQUEST, 'Close', None, None, Gio.DBusCallFlags.NONE, 1000, None)
            raise OSError('The desktop did not answer the package installer request.')
        if responses[0] == 1:
            raise OSError('Package selection cancelled.')
        if responses[0] != 0:
            raise OSError('Choose a graphical package installer for your distribution.')
    finally:
        timer.destroy()
        bus.signal_unsubscribe(subscription)
        context.pop_thread_default()


def open_installer(parent_window='', *, show_folder=False):
    """Run on a worker thread. Wait for the desktop chooser, never run host commands."""
    from gi.repository import GLib

    result = status()
    if not result['available']:
        raise OSError(result['reason'])
    # Many desktops associate pacman files with an archive browser. Octopi
    # accepts a package dragged onto its window from the file manager.
    show_folder = show_folder or result['format'] == 'pacman'
    name = result['package']
    # An installer may keep reading after the portal returns. Give it a
    # stable, user-private path visible outside /app, with the right suffix.
    cache = Path(GLib.get_user_cache_dir()) / 'enhanced'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as staging:
        destination = cache / name
        with (PACKAGES / name).open('rb') as source, (Path(staging) / name).open('xb') as out:
            shutil.copyfileobj(source, out)
        with (Path(staging) / name).open('rb') as file:
            verify(file, result['format'], PACKAGES)
            os.replace(file.name, destination)
            try:
                _open_file(file, parent_window, show_folder)
            except GLib.Error as error:
                raise OSError('Could not open the desktop package chooser.') from error
    return dict(result, opened=True, folder=show_folder)
