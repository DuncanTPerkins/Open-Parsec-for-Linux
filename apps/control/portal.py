"""One explicitly authorized portal share, owned by the desktop companion.

The PipeWire handle and the optional EIS handle stay in this process. Only
the authenticated worker can request frames. Restoration is opt-in.
"""
from contextlib import suppress
import os
import secrets
import select
import socket
import threading
import time

from gi.repository import Gio, GLib
import portal_input
import portal_clipboard
import portal_restore
from portal_media import Video, plugins as _gst

DESKTOP = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
CAST = 'org.freedesktop.portal.ScreenCast'
REMOTE = 'org.freedesktop.portal.RemoteDesktop'
SESSION = 'org.freedesktop.portal.Session'
REQUEST = 'org.freedesktop.portal.Request'
IDLE_SECONDS = 120
PICK_SECONDS = 90


def _properties(bus, iface):
    result = bus.call_sync(DESKTOP, PATH, 'org.freedesktop.DBus.Properties', 'GetAll',
                           GLib.Variant('(s)', (iface,)), GLib.VariantType.new('(a{sv})'),
                           Gio.DBusCallFlags.NONE, 1200, None)
    return result.unpack()[0]


def capabilities():
    """Probe only properties and installed plugins. Never open a session."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        cast = _properties(bus, CAST)
        if not cast.get('AvailableSourceTypes', 0) & 1:
            return []
        _gst()
    except (ImportError, OSError, ValueError, GLib.Error):
        return []
    features = ['portal-capture']
    if cast.get('version', 0) >= 4:
        features.append('portal-restore')
    try:
        info = _properties(bus, REMOTE)
        if info.get('version', 0) >= 2 and info.get('AvailableDeviceTypes', 0) & 3 == 3 and portal_input.available():
            features.append('portal-input')
            if _properties(bus, portal_clipboard.IFACE).get('version', 0) >= 1:
                features.append('portal-clipboard')
    except (ImportError, OSError, ValueError, GLib.Error):
        pass
    return features


def _close(bus, path, iface):
    if path:
        with suppress(GLib.Error):
            bus.call_sync(DESKTOP, path, iface, 'Close', None, None,
                          Gio.DBusCallFlags.NO_AUTO_START, 1000, None)


def _token():
    return 'openparsec_' + secrets.token_hex(16)


class Share:
    def __init__(self, enable_input, audio=False, remember=False, clipboard=False, fps=0, encoder='auto'):
        self.enable_input = enable_input
        self.audio = audio
        self.remember = remember
        self.want_clipboard = clipboard
        self.fps, self.encoder = fps, encoder
        self.restore = self.rotated = None
        self.repeat = False
        self.cancelled = threading.Event()
        self.ready = threading.Event()
        self.finished = threading.Event()
        self.bus = self.session = self.video = self.input = self.clipboard = None
        self.listener = self.path = self.client = self.fd = None
        self.closed_signal = self.owner_signal = None
        self.deadline = time.monotonic() + PICK_SECONDS

    def cancel(self, *_):
        self.cancelled.set()
        if self.input:
            self.input.cancel()
        if self.clipboard:
            self.clipboard.cancel()
        if self.client is not None:
            with suppress(OSError):
                self.client.shutdown(socket.SHUT_RDWR)

    def revoke(self, *_):
        # A desktop-side revocation also disarms restoration. A queued
        # callback from a previous session must not affect its replacement.
        with _lock:
            self.cancel()
            if self.remember and _share is self:
                portal_restore.forget()

    def _request(self, iface, method, signature, args, **options):
        """Subscribe before sending. A fast portal can respond before call_sync returns."""
        if self.cancelled.is_set() or time.monotonic() >= self.deadline:
            raise ValueError('Screen sharing cancelled or timed out.')
        token = _token()
        sender = self.bus.get_unique_name()[1:].replace('.', '_')
        expected = f'{PATH}/request/{sender}/{token}'
        options['handle_token'] = GLib.Variant('s', token)
        done = threading.Event()
        reply = []

        def received(_connection, _sender, _path, _interface, _signal, params, *_):
            reply.append(params.unpack())
            done.set()

        signal = self.bus.signal_subscribe(DESKTOP, REQUEST, 'Response', expected, None,
                                           Gio.DBusSignalFlags.NONE, received)
        try:
            handle, = self.bus.call_sync(
                DESKTOP, PATH, iface, method, GLib.Variant(signature, (*args, options)),
                GLib.VariantType.new('(o)'), Gio.DBusCallFlags.NONE, 5000, None).unpack()
            if handle != expected:
                _close(self.bus, handle, REQUEST)
                raise ValueError('Unexpected desktop portal request handle.')
            while not done.wait(.1):
                if self.cancelled.is_set() or time.monotonic() >= self.deadline:
                    _close(self.bus, handle, REQUEST)
                    raise ValueError('Screen sharing cancelled or timed out.')
            response, result = reply[0]
            if response:
                raise ValueError('Screen sharing was cancelled or denied by the desktop.')
            return result
        finally:
            self.bus.signal_unsubscribe(signal)

    def _authorize(self):
        interface = REMOTE if self.enable_input else CAST
        result = self._request(interface, 'CreateSession', '(a{sv})', (),
                               session_handle_token=GLib.Variant('s', _token()))
        self.session = result['session_handle']
        self.closed_signal = self.bus.signal_subscribe(
            DESKTOP, SESSION, 'Closed', self.session, None, Gio.DBusSignalFlags.NONE, self.revoke)
        persist = {}
        if self.remember:
            persist['persist_mode'] = GLib.Variant('u', 2)
            if self.restore:
                persist['restore_token'] = GLib.Variant('s', self.restore)
                self.restore = None
        options = dict(types=GLib.Variant('u', 1), multiple=GLib.Variant('b', False))
        if self.enable_input:
            # RemoteDesktop owns persistence for a combined session. XDP
            # rejects these options on SelectSources in that case.
            self._request(REMOTE, 'SelectDevices', '(oa{sv})', (self.session,),
                          types=GLib.Variant('u', 3), **persist)
        else:
            options.update(persist)
        if _properties(self.bus, CAST).get('AvailableCursorModes', 0) & 2:
            options['cursor_mode'] = GLib.Variant('u', 2)
        self._request(CAST, 'SelectSources', '(oa{sv})', (self.session,), **options)
        if self.want_clipboard:
            portal_clipboard.request(self.bus, self.session)
        result = self._request(interface, 'Start', '(osa{sv})', (self.session, ''))
        streams = result.get('streams', [])
        if len(streams) != 1 or streams[0][1].get('source_type', 1) != 1:
            raise ValueError('Choose exactly one monitor.')
        node, properties = streams[0]
        if self.remember:
            self.rotated = result.get('restore_token')
            self.repeat = portal_restore.valid_token(self.rotated)
        if self.enable_input:
            if result.get('devices', 0) & 3 != 3:
                raise ValueError('The desktop did not allow keyboard and pointer input.')
            if self.want_clipboard and result.get('clipboard_enabled') is not True:
                raise ValueError('The desktop did not allow clipboard access.')
            self.input = portal_input.start(self.bus, self.session, dict(properties, node_id=node), self.repeat)
        return node, properties

    def open(self):
        self.gst = _gst()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # Session.Closed cannot arrive after a portal crash. Stop when the
        # bus name changes owner as well, even if the last frame was static.
        self.owner_signal = self.bus.signal_subscribe(
            'org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
            '/org/freedesktop/DBus', DESKTOP, Gio.DBusSignalFlags.NONE, self.revoke)
        node, props = self._authorize()
        result, files = self.bus.call_with_unix_fd_list_sync(
            DESKTOP, PATH, CAST, 'OpenPipeWireRemote', GLib.Variant('(oa{sv})', (self.session, {})),
            GLib.VariantType.new('(h)'), Gio.DBusCallFlags.NONE, 5000, None, None)
        self.fd = files.get(result.unpack()[0])
        self.video = Video(self.gst, self.fps, self.encoder)
        self.video.configure(self.fd, node, props)
        # Capture the first real image before a guest can reserve this share.
        # Logical portal dimensions and requested FPS are only hints.
        self.video.start(self._valid)
        if self.want_clipboard:
            self.clipboard = portal_clipboard.Clipboard(self.bus, self.session)
        self.listener, self.path = portal_input.listener('open-parsec-portal.sock')
        with _lock:
            if not self._valid():
                raise ValueError('The desktop ended screen sharing.')
            if self.remember:
                if self.repeat:
                    portal_restore.save(self.rotated, self.enable_input, self.audio, self.want_clipboard)
                self.rotated = None
            else:
                # An explicitly temporary share replaces an older startup grant.
                portal_restore.forget()
            self.ready.set()

    def _valid(self):
        return (not self.cancelled.is_set() and not self.bus.is_closed()
                and (not self.input or self.input.status() in ('ready', 'active'))
                and (not self.clipboard or not self.clipboard.stopped.is_set()))

    def _stream(self, peer):
        peer.settimeout(1)
        if peer.recv(1) != b'S' or not self._valid():
            return
        flags = int(bool(self.input)) | (int(self.audio) << 1) | (int(bool(self.clipboard)) << 2)
        peer.sendall(self.video.header(flags))
        idle = time.monotonic() + IDLE_SECONDS
        while self._valid() and time.monotonic() < idle:
            if not select.select([peer], [], [], .1)[0]:
                self.video.check()
                continue
            request = peer.recv(1)
            if request not in (b'F', b'K'):
                return
            pixels = self.video.pull(force=request == b'K')
            if not self._valid():
                return
            if pixels is None:
                peer.sendall(b'=')
            else:
                peer.sendall(b'F')
                peer.sendall(pixels)
            idle = time.monotonic() + 10

    def _serve(self):
        deadline = time.monotonic() + IDLE_SECONDS
        while self._valid() and (self.repeat or time.monotonic() < deadline):
            self.video.check()
            if not select.select([self.listener], [], [], .2)[0]:
                continue
            peer, _ = self.listener.accept()
            with peer:
                if not portal_input.service_peer(peer):
                    continue
                self.client = peer
                if not self.repeat:
                    self.listener.close()
                try:
                    self._stream(peer)
                except OSError:
                    # A disconnected peer leaves a remembered desktop grant
                    # intact. Every new connection authenticates separately.
                    pass
                finally:
                    self.client = None
                    if self.clipboard:
                        self.clipboard.reset()
            if not self.repeat:
                return

    def run(self):
        try:
            self._serve()
            if not self.cancelled.is_set() and (self.bus.is_closed() or
                    (self.input and self.input.status().startswith('error:'))):
                self.revoke()
        except (OSError, ValueError, GLib.Error):
            self.revoke()
        finally:
            self.close()

    def close(self):
        self.cancel()
        self.restore = self.rotated = None
        try:
            for endpoint in (self.listener, self.client):
                if endpoint is not None:
                    endpoint.close()
            if self.path:
                with suppress(OSError):
                    if self.path.is_socket():
                        self.path.unlink(missing_ok=True)
            if self.input:
                self.input.close()
            if self.clipboard:
                self.clipboard.close()
            for signal in (self.closed_signal, self.owner_signal):
                if signal is not None:
                    self.bus.signal_unsubscribe(signal)
            _close(self.bus, self.session, SESSION)
            if self.video:
                self.video.close()
            if self.fd is not None:
                with suppress(OSError):
                    os.close(self.fd)
        finally:
            self.finished.set()


_lock = threading.Lock()
_share = None


def status():
    current = _share
    active = bool(current and current.ready.is_set() and not current.cancelled.is_set())
    return dict(active=active, input=active and current.enable_input, audio=active and current.audio,
                clipboard=active and bool(current.clipboard), remembered=portal_restore.remembered(),
                width=current.video.width if active else 0, height=current.video.height if active else 0,
                fps=float(current.video.fps) if active else 0)


def start(enable_input=False, audio=False, remember=False, clipboard=False, fps=0, encoder='auto'):
    if any(type(flag) is not bool for flag in (enable_input, audio, remember, clipboard)):
        raise ValueError('Invalid sharing options.')
    if clipboard and not enable_input:
        raise ValueError('The clipboard requires a Remote Desktop input grant.')
    return _start(Share(enable_input, audio, remember, clipboard, fps, encoder))


def resume(fps=0, encoder='auto'):
    """One explicit startup attempt, without retries or a fresh-session fallback."""
    if not portal_restore.remembered():
        return status()
    return _start(Share(False, remember=True, fps=fps, encoder=encoder), restore_only=True)


def _start(current, restore_only=False):
    global _share
    if type(current.fps) is not int or not (current.fps == 0 or 15 <= current.fps <= 240):
        raise ValueError('The frame rate must be native or between 15 and 240.')
    if current.encoder not in ('auto', 'software', 'vaapi', 'nvenc'):
        raise ValueError('Invalid encoder.')
    with _lock:
        if _share and not _share.finished.is_set():
            if restore_only:
                return status()
            raise ValueError('A desktop share is already in progress.')
        if current.remember:
            saved = portal_restore.take()
            if restore_only and not saved:
                return status()
            if saved:
                scope = saved['input'], saved['audio'], saved['clipboard']
                if restore_only:
                    current.enable_input, current.audio, current.want_clipboard = scope
                if scope == (current.enable_input, current.audio, current.want_clipboard):
                    current.restore = saved['token']
        _share = current
    try:
        features = capabilities()
        if ('portal-capture' not in features
                or (current.enable_input and 'portal-input' not in features)
                or (current.want_clipboard and 'portal-clipboard' not in features)
                or (current.remember and not current.enable_input and 'portal-restore' not in features)):
            raise ValueError('The selected sharing mode is unavailable on this desktop.')
        current.open()
        threading.Thread(target=current.run, daemon=True).start()
        return status()
    except Exception:
        current.close()
        raise


def _stop(forget_permission):
    with _lock:
        current = _share
        if current and not current.finished.is_set():
            current.cancel()
        if forget_permission:
            portal_restore.forget()
    if current and not current.finished.is_set():
        current.finished.wait(timeout=5)
    return status()


def stop():
    return _stop(False)


def forget():
    return _stop(True)
