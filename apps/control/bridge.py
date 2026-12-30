"""Narrow session-bus interface between the sandbox and the native user session."""
import json
from pathlib import Path
import socket
import struct
import os
import host_setup
from gi.repository import Gio, GLib

SANDBOX = Path('/.flatpak-info').exists()
NAME = 'io.github.DuncanTPerkins.OpenParsecHost'
PATH = '/' + NAME.replace('.', '/')
INTERFACE = NAME + '1'
API_MAJOR = 1
API_MINOR = 2
# Native packages and Flatpak share the agent. Uninstalled source checkouts
# can exercise the same handlers without requiring D-Bus activation files.
USE_AGENT = SANDBOX or Path(__file__).resolve().parent in (
    Path('/opt/open-parsec/apps/control'), Path('/usr/lib/open-parsec/apps/control'))
SOCKET = '/run/lowlatd/session'
MISSING = 'Install the matching Open Parsec native host and reopen this panel.'


standard = None


def manage(action, mode='on-demand'):
    if action == 'check':
        if standard:
            return standard.health()
        if not SANDBOX:
            return host_setup.inspect_host()
        return call('inspect-host')
    if action not in host_setup.ACTIONS or mode not in host_setup.MODES or standard:
        raise ValueError('Invalid setup operation.')
    return call('configure-host', action, mode, timeout=600)


def describe(bus):
    try:
        result = bus.call_sync(NAME, PATH, INTERFACE, 'Describe', None,
                               GLib.VariantType.new('(uusasa{ss})'), Gio.DBusCallFlags.NONE, 12000, None)
    except GLib.Error as error:
        # Original agents predate Describe but already implement the Host1 transport.
        if Gio.DBusError.get_remote_error(error) != 'org.freedesktop.DBus.Error.UnknownMethod':
            raise
        return dict(major=1, minor=0, version=native('version'), features=[], backends={})
    major, minor, version, features, backends = result.unpack()
    return dict(major=major, minor=minor, version=version, features=features, backends=backends)


def call(action, *args, timeout=15):
    if standard:
        return standard.request(action, *args)
    return native(action, *args, timeout=timeout)


def native(action, *args, timeout=15):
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


def connection(*, agent=False, clipboard=False):
    # Ask for a fresh connection on every reconnect. Binding /run/lowlatd into
    # a sandbox would pin a stale directory after a service restart.
    if USE_AGENT and not agent and not standard:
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
        worker = standard.process if standard else None
        if standard and (not worker or worker.poll() is not None):
            raise ConnectionError("Hosting stopped")
        sock.connect(str(standard.runtime / "session") if standard else SOCKET)
        # Flatpak maps the host's root UID to the overflow UID. Authenticate
        # here, in the host namespace, before giving the panel its tray socket.
        pid, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if worker:
            if uid != os.getuid() or pid != worker.pid or worker.poll() is not None:
                raise PermissionError("Unexpected hosting worker")
        elif uid != 0:
            raise PermissionError('Local server is not root-owned')
        from host_channel import send
        send(sock, {'version': 1, 'role': 'tray', 'can': [], 'portal_clipboard': clipboard})
        sock.settimeout(None)
        return sock
    except OSError:
        sock.close()
        raise
