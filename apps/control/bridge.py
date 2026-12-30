"""Narrow session-bus interface between the sandbox and the native user session."""
import json
from pathlib import Path
import socket
import struct
import subprocess
import host_setup
from gi.repository import Gio, GLib

SANDBOX = Path('/.flatpak-info').exists()
NAME = 'io.github.DuncanTPerkins.OpenParsecHost'
PATH = '/' + NAME.replace('.', '/')
INTERFACE = NAME + '1'
API_MAJOR = 1
API_MINOR = 1
# Native packages and Flatpak share the agent. Uninstalled source checkouts
# can exercise the same handlers without requiring D-Bus activation files.
USE_AGENT = SANDBOX or Path(__file__).resolve().parent in (
    Path('/opt/open-parsec/apps/control'), Path('/usr/lib/open-parsec/apps/control'))
SOCKET = '/run/lowlatd/session'
MISSING = 'Install the matching Open Parsec native host and reopen this panel.'


def manage(action, mode='on-demand'):
    """The bootstrap works even without an installed D-Bus companion."""
    if not SANDBOX:
        if action == 'check':
            return host_setup.inspect_host()
        raise ValueError('Open the Flatpak to manage the installation.')
    if action not in ('check', *host_setup.ACTIONS) or mode not in host_setup.MODES:
        raise ValueError('Invalid setup operation.')
    info = GLib.KeyFile.new()
    info.load_from_file('/.flatpak-info', GLib.KeyFileFlags.NONE)
    deployment = Path(info.get_string('Instance', 'app-path'))
    if not deployment.is_absolute():
        raise ValueError('Invalid Flatpak deployment.')
    setup = deployment / 'libexec/open-parsec-setup'
    args = [action] if action == 'check' else [action, mode]
    proc = subprocess.run(['/usr/bin/flatpak-spawn', '--host', '--directory=/', '/usr/bin/python3',
                           '-I', str(setup), *args], capture_output=True, text=True, errors='replace',
                          timeout=30 if action == 'check' else 2150)
    if proc.returncode:
        raise OSError(proc.stderr.strip()[-700:] or 'Check the Flatpak host permission and host Python 3 installation.')
    return json.loads(proc.stdout)


def describe(bus):
    try:
        result = bus.call_sync(NAME, PATH, INTERFACE, 'Describe', None,
                               GLib.VariantType.new('(uusasa{ss})'), Gio.DBusCallFlags.NONE, 12000, None)
    except GLib.Error as error:
        # Original agents predate Describe but already implement the Host1 transport.
        if Gio.DBusError.get_remote_error(error) != 'org.freedesktop.DBus.Error.UnknownMethod':
            raise
        return dict(major=1, minor=0, version=call('version'), features=[], backends={})
    major, minor, version, features, backends = result.unpack()
    return dict(major=major, minor=minor, version=version, features=features, backends=backends)


def call(action, *args, timeout=15):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if action == 'describe' and not args:
            return describe(bus)
        result = bus.call_sync(NAME, PATH, INTERFACE, 'Request',
                               GLib.Variant('(ss)', (action, json.dumps(args))),
                               GLib.VariantType.new('(s)'), Gio.DBusCallFlags.NONE,
                               timeout * 1000, None)
        return json.loads(result.unpack()[0])
    except GLib.Error as error:
        name = Gio.DBusError.get_remote_error(error)
        Gio.DBusError.strip_remote_error(error)
        raise OSError(error.message if name == INTERFACE + '.Failed' else MISSING) from None


def connection(*, agent=False):
    # Ask for a fresh connection on every reconnect. Binding /run/lowlatd into
    # a sandbox would pin a stale directory after a service restart.
    if USE_AGENT and not agent:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            result, fds = bus.call_with_unix_fd_list_sync(
                NAME, PATH, INTERFACE, 'Connect', None, GLib.VariantType.new('(h)'),
                Gio.DBusCallFlags.NONE, 3000, None, None)
            return socket.socket(fileno=fds.get(result.unpack()[0]))
        except GLib.Error as error:
            raise OSError(MISSING) from error
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(2)
        sock.connect(SOCKET)
        # Flatpak maps the host's root UID to the overflow UID. Authenticate
        # here, in the host namespace, before giving the panel its tray socket.
        _, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != 0:
            raise PermissionError('Local server is not root-owned')
        from host_channel import send
        send(sock, {'version': 1, 'role': 'tray', 'can': []})
        sock.settimeout(None)
        return sock
    except OSError:
        sock.close()
        raise
