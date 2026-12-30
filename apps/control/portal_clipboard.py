"""Text-only Clipboard portal for a connected, authenticated host owner."""
from contextlib import suppress
import os
import queue
import select
import socket
import threading
import time

from gi.repository import Gio, GLib
import host_channel

DESKTOP = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
IFACE = 'org.freedesktop.portal.Clipboard'
TYPES = ('text/plain;charset=utf-8', 'text/plain', 'UTF8_STRING')
LIMIT = 524288


def request(bus, session):
    # This method has no Request handle. It must precede RemoteDesktop.Start.
    bus.call_sync(DESKTOP, PATH, IFACE, 'RequestClipboard',
                  GLib.Variant('(oa{sv})', (session, {})), None,
                  Gio.DBusCallFlags.NONE, 2000, None)


def owner_connected(state):
    guests = state.get('guests')
    return (state.get('clipboard_ready') is True and isinstance(guests, list)
            and any(guest.get('owner') is True and guest.get('connected') is True
                    for guest in guests if isinstance(guest, dict)))


def valid(text):
    if not isinstance(text, str) or not text or '\0' in text:
        return False
    try:
        return len(text.encode()) <= LIMIT
    except UnicodeError:
        return False


def transfer(fd, allowed, data=None):
    """Consume the portal FD with a deadline, cancellation and a hard size cap."""
    deadline = time.monotonic() + 1
    reading = data is None
    content = bytearray() if reading else memoryview(data)
    try:
        os.set_blocking(fd, False)
        while allowed() and time.monotonic() < deadline:
            readable, writable, _ = select.select([fd] if reading else [], [] if reading else [fd], [], .05)
            if not allowed():
                break
            if readable:
                chunk = os.read(fd, min(65536, LIMIT + 1 - len(content)))
                if not chunk:
                    return content.decode('utf-8')
                content.extend(chunk)
                if len(content) > LIMIT:
                    break
            if writable:
                content = content[os.write(fd, content):]
                if not content:
                    return True
    finally:
        os.close(fd)
    return None


class Clipboard:
    def __init__(self, bus, session):
        self.bus, self.session = bus, session
        self.stopped = threading.Event()
        self.owner = False
        self.serial = 0
        self.selected = self.sent = self.sock = None
        self.jobs = queue.Queue(maxsize=8)
        self.signals = []
        try:
            for name, callback in [('SelectionOwnerChanged', self._changed), ('SelectionTransfer', self._requested)]:
                self.signals.append(bus.signal_subscribe(
                    DESKTOP, IFACE, name, PATH, None, Gio.DBusSignalFlags.NONE, callback))
            threading.Thread(target=self._follow, daemon=True, name='portal-owner').start()
            threading.Thread(target=self._work, daemon=True, name='portal-clipboard').start()
        except Exception:
            self.close()
            raise

    def _follow(self):
        import bridge
        try:
            with bridge.connection(agent=True, clipboard=True) as sock:
                self.sock = sock
                while not self.stopped.is_set():
                    message = host_channel.receive(sock)
                    if isinstance(message, dict):
                        self.message(message)
        except (OSError, EOFError, ValueError, GLib.Error):
            pass
        finally:
            self.cancel()

    def message(self, message):
        state = message.get('state')
        if isinstance(state, dict):
            active = owner_connected(state)
            if self.owner != active:
                self.owner = active
                self.serial += 1
                self.selected = self.sent = None
        text = message.get('clipboard')
        if self.owner and valid(text) and text != self.sent:
            self.serial += 1
            self.selected = self.sent = text
            self._queue('set', self.serial, None)

    def _changed(self, _bus, _name, _path, _iface, _signal, params):
        session, options = params.unpack()
        # Only new selections while the owner is present. Never read the
        # clipboard at startup or in response to our own SetSelection.
        if session != self.session or not self.owner or options.get('session_is_owner'):
            return
        self.serial += 1
        self.selected = None
        types = options.get('mime_types', [])
        mime = next((item for item in TYPES if item in types), None)
        if mime and 'x-kde-passwordManagerHint' not in types:
            self._queue('read', self.serial, mime)

    def _requested(self, _bus, _name, _path, _iface, _signal, params):
        session, mime, ticket = params.unpack()
        if session == self.session:
            self._queue('write', self.serial, (mime, ticket))

    def _queue(self, kind, serial, value):
        if self.stopped.is_set():
            return
        try:
            self.jobs.put_nowait((kind, serial, value))
        except queue.Full:
            # Do not leave the portal waiting for unbounded queued transfers.
            self.cancel()

    def _fd(self, method, signature, value):
        result, files = self.bus.call_with_unix_fd_list_sync(
            DESKTOP, PATH, IFACE, method, GLib.Variant(signature, (self.session, value)),
            GLib.VariantType.new('(h)'), Gio.DBusCallFlags.NONE, 1000, None, None)
        return files.get(result.unpack()[0])

    def _call(self, method, signature, *args):
        self.bus.call_sync(DESKTOP, PATH, IFACE, method, GLib.Variant(signature, (self.session, *args)),
                           None, Gio.DBusCallFlags.NONE, 1000, None)

    def _process(self, kind, serial, value):
        def allowed():
            return not self.stopped.is_set() and self.owner and self.serial == serial

        if kind == 'write':
            mime, ticket = value
            success = False
            try:
                text = self.selected
                if allowed() and mime in TYPES and valid(text):
                    fd = self._fd('SelectionWrite', '(ou)', ticket)
                    success = bool(transfer(fd, allowed, text.encode()))
            finally:
                self._call('SelectionWriteDone', '(oub)', ticket, success)
        elif kind == 'set' and allowed():
            self._call('SetSelection', '(oa{sv})', {'mime_types': GLib.Variant('as', TYPES)})
        elif kind == 'read' and allowed():
            text = transfer(self._fd('SelectionRead', '(os)', value), allowed)
            if allowed() and valid(text) and text != self.sent:
                host_channel.send(self.sock, {'clipboard': text})
                self.sent = text

    def _work(self):
        while not self.stopped.is_set():
            try:
                self._process(*self.jobs.get(timeout=.1))
            except (queue.Empty, OSError, ValueError, GLib.Error):
                pass

    def reset(self):
        self.owner = False
        self.serial += 1
        self.selected = self.sent = None

    def cancel(self):
        self.stopped.set()
        self.reset()
        if self.sock is not None:
            with suppress(OSError):
                self.sock.shutdown(socket.SHUT_RDWR)

    def close(self):
        self.cancel()
        for signal in self.signals:
            self.bus.signal_unsubscribe(signal)
        self.signals.clear()
