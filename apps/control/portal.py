"""One explicitly authorized portal share, owned by the desktop companion.

The PipeWire handle and the optional EIS handle stay in this process. Only
the authenticated service can request frames. No persistent portal tokens.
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

DESKTOP = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
CAST = 'org.freedesktop.portal.ScreenCast'
REMOTE = 'org.freedesktop.portal.RemoteDesktop'
SESSION = 'org.freedesktop.portal.Session'
REQUEST = 'org.freedesktop.portal.Request'
FRAME_SIZE = 1280 * 720 * 3 // 2
IDLE_SECONDS = 120
PICK_SECONDS = 90
PLUGINS = ('pipewiresrc', 'videorate', 'videoconvert', 'videoscale', 'appsink')
CONVERT = (' ! videorate drop-only=true max-rate=30 ! videoconvert ! videoscale name=scaler add-borders=true'
           ' ! video/x-raw,format=NV12,width=1280,height=720,pixel-aspect-ratio=1/1,colorimetry=bt709'
           ' ! appsink name=frames max-buffers=1 sync=false drop=true')


def _gst():
    import gi
    gi.require_version('Gst', '1.0')
    gi.require_version('GstApp', '1.0')
    from gi.repository import Gst, GstApp
    Gst.init(None)
    if not GstApp.AppSink or not all(Gst.ElementFactory.find(name) for name in PLUGINS):
        raise ValueError('Install the GStreamer PipeWire and base plugins.')
    return Gst


def _properties(bus, iface):
    result = bus.call_sync(DESKTOP, PATH, 'org.freedesktop.DBus.Properties', 'GetAll',
                           GLib.Variant('(s)', (iface,)), GLib.VariantType.new('(a{sv})'),
                           Gio.DBusCallFlags.NONE, 1200, None)
    return result.unpack()[0]


def capabilities():
    """Probe only properties and installed plugins. Never open a session."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if not _properties(bus, CAST).get('AvailableSourceTypes', 0) & 1:
            return []
        _gst()
    except (ImportError, OSError, ValueError, GLib.Error):
        return []
    features = ['portal-capture']
    try:
        info = _properties(bus, REMOTE)
        if info.get('version', 0) >= 2 and info.get('AvailableDeviceTypes', 0) & 3 == 3 and portal_input.available():
            features.append('portal-input')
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
    def __init__(self, enable_input, audio=False):
        self.enable_input = enable_input
        self.audio = audio
        self.cancelled = threading.Event()
        self.ready = threading.Event()
        self.finished = threading.Event()
        self.bus = self.session = self.pipeline = self.input = None
        self.listener = self.path = self.client = self.fd = None
        self.closed_signal = self.owner_signal = None
        self.started = False
        self.has_frame = False
        self.deadline = time.monotonic() + PICK_SECONDS

    def cancel(self, *_):
        self.cancelled.set()
        if self.input:
            self.input.cancel()
        if self.client is not None:
            with suppress(OSError):
                self.client.shutdown(socket.SHUT_RDWR)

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
            DESKTOP, SESSION, 'Closed', self.session, None, Gio.DBusSignalFlags.NONE, self.cancel)
        if self.enable_input:
            self._request(REMOTE, 'SelectDevices', '(oa{sv})', (self.session,), types=GLib.Variant('u', 3))
        options = dict(types=GLib.Variant('u', 1), multiple=GLib.Variant('b', False))
        if _properties(self.bus, CAST).get('AvailableCursorModes', 0) & 2:
            options['cursor_mode'] = GLib.Variant('u', 2)
        self._request(CAST, 'SelectSources', '(oa{sv})', (self.session,), **options)
        result = self._request(interface, 'Start', '(osa{sv})', (self.session, ''))
        streams = result.get('streams', [])
        if len(streams) != 1 or streams[0][1].get('source_type', 1) != 1:
            raise ValueError('Choose exactly one monitor.')
        node, properties = streams[0]
        if self.enable_input:
            if result.get('devices', 0) & 3 != 3:
                raise ValueError('The desktop did not allow keyboard and pointer input.')
            self.input = portal_input.start(self.bus, self.session, dict(properties, node_id=node))
        return node, properties

    def open(self):
        self.gst = _gst()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        node, props = self._authorize()
        # Session.Closed cannot arrive after a portal crash. Stop when the
        # bus name changes owner as well, even if the last frame was static.
        self.owner_signal = self.bus.signal_subscribe(
            'org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
            '/org/freedesktop/DBus', DESKTOP, Gio.DBusSignalFlags.NONE, self.cancel)
        result, files = self.bus.call_with_unix_fd_list_sync(
            DESKTOP, PATH, CAST, 'OpenPipeWireRemote', GLib.Variant('(oa{sv})', (self.session, {})),
            GLib.VariantType.new('(h)'), Gio.DBusCallFlags.NONE, 5000, None, None)
        self.fd = files.get(result.unpack()[0])
        self.pipeline = self.gst.parse_launch('pipewiresrc name=source' + CONVERT)
        # Absolute input maps the full frame onto the selected EIS region.
        # Retain the monitor aspect ratio when there is no input grant.
        if self.enable_input:
            self.pipeline.get_by_name('scaler').set_property('add-borders', False)
        source = self.pipeline.get_by_name('source')
        source.set_property('fd', self.fd)
        if props.get('pipewire-serial') and source.find_property('target-object'):
            source.set_property('target-object', str(props['pipewire-serial']))
        else:
            source.set_property('path', str(node))
        self.sink = self.pipeline.get_by_name('frames')
        if not self._valid():
            raise ValueError('The desktop ended screen sharing.')
        self.listener, self.path = portal_input.listener('open-parsec-portal.sock')
        self.ready.set()

    def _valid(self):
        return (not self.cancelled.is_set() and not self.bus.is_closed()
                and (not self.input or self.input.status() in ('ready', 'active')))

    def _frame(self):
        # Avoid video conversion while the share is waiting for a client.
        if not self.started:
            if self.pipeline.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
                raise ValueError('The PipeWire stream could not start.')
            self.started = True
        sample = self.sink.try_pull_sample(0 if self.has_frame else 4 * self.gst.SECOND)
        if self.pipeline.get_bus().pop_filtered(self.gst.MessageType.ERROR | self.gst.MessageType.EOS):
            raise ValueError('The desktop ended the PipeWire stream.')
        if not sample:
            if self.has_frame:
                return None
            raise ValueError('PipeWire did not deliver the first frame.')
        buffer = sample.get_buffer()
        if buffer.get_size() != FRAME_SIZE:
            raise ValueError('Unexpected PipeWire frame layout.')
        self.has_frame = True
        return buffer.extract_dup(0, FRAME_SIZE)

    def _serve(self):
        deadline = time.monotonic() + IDLE_SECONDS
        while self._valid() and time.monotonic() < deadline:
            if not select.select([self.listener], [], [], .2)[0]:
                continue
            peer, _ = self.listener.accept()
            if not portal_input.service_peer(peer):
                peer.close()
                continue
            self.client = peer
            peer.settimeout(1)
            if peer.recv(1) != b'R' or not self._valid():
                return
            # A grant belongs to this one service connection. Even a
            # disconnect during negotiation consumes the authorization.
            self.listener.close()
            modes = {(False, False): b'V', (True, False): b'I', (False, True): b'A', (True, True): b'B'}
            peer.sendall(modes[bool(self.input), self.audio])
            idle = time.monotonic() + IDLE_SECONDS
            while self._valid() and time.monotonic() < idle:
                if not select.select([peer], [], [], .1)[0]:
                    continue
                if peer.recv(1) != b'F':
                    return
                pixels = self._frame()
                if not self._valid():
                    return
                if pixels is None:
                    peer.sendall(b'=')
                else:
                    peer.sendall(b'F')
                    peer.sendall(pixels)
                idle = time.monotonic() + 10
            return

    def run(self):
        try:
            self._serve()
        except (OSError, ValueError, GLib.Error):
            # Closing the socket is the host's revocation signal.
            pass
        finally:
            self.close()

    def close(self):
        self.cancel()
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
            for signal in (self.closed_signal, self.owner_signal):
                if signal is not None:
                    self.bus.signal_unsubscribe(signal)
            _close(self.bus, self.session, SESSION)
            if self.pipeline is not None:
                self.pipeline.set_state(self.gst.State.NULL)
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
    return {'active': active, 'input': active and current.enable_input, 'audio': active and current.audio}


def start(enable_input=False, audio=False):
    global _share
    if type(enable_input) is not bool or type(audio) is not bool:
        raise ValueError('Invalid input selection.')
    features = capabilities()
    if 'portal-capture' not in features or (enable_input and 'portal-input' not in features):
        raise ValueError('The selected sharing mode is unavailable on this desktop.')
    with _lock:
        if _share and not _share.finished.is_set():
            raise ValueError('A desktop share is already in progress.')
        _share = current = Share(enable_input, audio)
    try:
        current.open()
        threading.Thread(target=current.run, daemon=True).start()
        return status()
    except Exception:
        current.close()
        raise


def stop():
    current = _share
    if current and not current.finished.is_set():
        current.cancel()
        current.finished.wait(timeout=5)
    return status()
