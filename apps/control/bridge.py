"""Narrow session-bus interface between the sandbox and the native user session."""
import json
from pathlib import Path
import socket
import struct
from gi.repository import Gio, GLib

SANDBOX = Path('/.flatpak-info').exists()
NAME = 'io.github.DuncanTPerkins.OpenParsecHost'
PATH = '/' + NAME.replace('.', '/')
INTERFACE = NAME + '1'
SOCKET = '/run/lowlatd/session'
MISSING = 'Install the matching Open Parsec native host and reopen this panel.'


def call(action, *args, timeout=15):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(NAME, PATH, INTERFACE, 'Request',
                               GLib.Variant('(ss)', (action, json.dumps(args))),
                               GLib.VariantType.new('(s)'), Gio.DBusCallFlags.NONE,
                               timeout * 1000, None)
        return json.loads(result.unpack()[0])
    except GLib.Error as error:
        name = Gio.DBusError.get_remote_error(error)
        Gio.DBusError.strip_remote_error(error)
        raise OSError(error.message if name == INTERFACE + '.Failed' else MISSING) from None


def connection():
    # Ask for a fresh connection on every reconnect. Binding /run/lowlatd into
    # a sandbox would pin a stale directory after a service restart.
    if SANDBOX:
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
