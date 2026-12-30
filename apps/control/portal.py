"""One explicitly authorized portal share, owned by the desktop companion.

The PipeWire handle and the optional EIS handle stay in this process. Only
the authenticated worker can request frames. Restoration is opt-in.
"""
from contextlib import ExitStack, suppress
import os
import secrets
import select
import socket
import threading
import time

from gi.repository import Gio, GLib
import portal_input
import portal_modes
import portal_clipboard
import portal_restore
from portal_media import DmaFrame, UnsupportedBuffer, Video, dma_formats, plugins as _gst, send_fd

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


def _identity(props):
    # PipeWire node numbers are transient. Only restore a specific output
    # from a portal stream identifier or an unambiguous mapping identifier.
    for key in ('id', 'mapping_id'):
        value = props.get(key)
        if isinstance(value, str) and value:
            return key + '=' + value
    return None


def _label(index, props):
    label = f'Monitor {index + 1}'
    name = props.get('mapping_id', '')
    if isinstance(name, str) and 0 < len(name) <= 32 and name.isprintable() and '<' not in name:
        label += ' · ' + name
    if 'size' in props:
        label += ' · %d×%d' % tuple(props['size'])
    if 'position' in props:
        label += ' · (%d, %d)' % tuple(props['position'])
    return label


def cursor_mode(modes, interactive):
    hidden, embedded, metadata = 1, 2, 4
    order = (hidden, metadata, embedded) if interactive else (embedded, hidden, metadata)
    return next((mode for mode in order if modes & mode), None)


class Share:
    def __init__(self, enable_input, audio=False, remember=False, clipboard=False, fps=0, encoder='auto', fps2=60):
        self.enable_input = enable_input
        self.audio = audio
        self.remember = remember
        self.want_clipboard = clipboard
        self.fps, self.encoder, self.fps2 = fps, encoder, fps2
        self.saved_outputs = None
        self.choices = {}
        self.labels = {}
        self.selected = []
        self.monitors = {}
        self.mode_error = ''
        self.mode_lock = threading.Lock()
        self.mode_results = [{}, {}]
        self.formats = ()
        self.reasons = ['', '']
        self.frame_timings = [{}, {}]
        self.sockets = ()
        self.timer = None
        self.other = self.other_fd = None
        self.restore = self.rotated = None
        self.repeat = False
        self.interrupted = False
        self.on_interrupted = None
        self.cancelled = threading.Event()
        self.ready = threading.Event()
        self.released = threading.Event()
        self.finished = threading.Event()
        self.bus = self.session = self.video = self.input = self.clipboard = None
        self.listener = self.path = self.client = self.fd = None
        self.closed_signal = self.owner_signal = None
        self.deadline = time.monotonic() + PICK_SECONDS

    def cancel(self, *_):
        self.cancelled.set()
        self._interrupt_io()
        if self.input:
            self.input.cancel()
        if self.clipboard:
            self.clipboard.cancel()
        if self.client is not None:
            with suppress(OSError):
                self.client.shutdown(socket.SHUT_RDWR)

    def owner_changed(self, _bus, _sender, _path, _interface, _signal, parameters, *_):
        # The portal service can restart on wake. Its initial activation and
        # callbacks queued for a previous share must leave this session alone.
        _, old, _ = parameters.unpack()
        if not old:
            return
        with _lock:
            if _share is not self or self.cancelled.is_set():
                return
            self.interrupted = self.ready.is_set() and self.repeat
            self.cancel()
        self.expire()

    def revoke(self, *_):
        # A desktop-side revocation also disarms restoration. A queued
        # callback from a previous session must not affect its replacement.
        with _lock:
            if self.cancelled.is_set():
                return
            self.cancel()
            if self.remember and _share is self:
                portal_restore.forget()
        self.expire()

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

    def _consume_restore(self):
        if self.restore:
            with _lock:
                if self.cancelled.is_set() or not portal_restore.take(self.restore):
                    raise ValueError('Saved screen access changed. Check sharing permissions.')
                self.restore = None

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
        options = dict(types=GLib.Variant('u', 1), multiple=GLib.Variant('b', True))
        if self.enable_input:
            # RemoteDesktop owns persistence for a combined session. XDP
            # rejects these options on SelectSources in that case.
            self._consume_restore()
            self._request(REMOTE, 'SelectDevices', '(oa{sv})', (self.session,),
                          types=GLib.Variant('u', 3), **persist)
        else:
            options.update(persist)
        # Interactive clients draw their own pointer. A view-only stream
        # needs the host pointer embedded so viewers can follow it.
        modes = _properties(self.bus, CAST).get('AvailableCursorModes', 0)
        mode = cursor_mode(modes, self.enable_input)
        if mode:
            options['cursor_mode'] = GLib.Variant('u', mode)
        if not self.enable_input:
            self._consume_restore()
        self._request(CAST, 'SelectSources', '(oa{sv})', (self.session,), **options)
        if self.want_clipboard:
            portal_clipboard.request(self.bus, self.session)
        result = self._request(interface, 'Start', '(osa{sv})', (self.session, ''))
        streams = result.get('streams', [])
        if not 1 <= len(streams) <= 32 or any(
                type(node) is not int or not 0 < node < 0xffffffff or not isinstance(props, dict)
                or props.get('source_type', 1) != 1 for node, props in streams
        ) or len({node for node, _ in streams}) != len(streams):
            raise ValueError('The desktop did not return distinct monitor streams.')
        if self.remember:
            self.rotated = result.get('restore_token')
            self.repeat = portal_restore.valid_token(self.rotated)
        if self.enable_input:
            if result.get('devices', 0) & 3 != 3:
                raise ValueError('The desktop did not allow keyboard and pointer input.')
            if self.want_clipboard and result.get('clipboard_enabled') is not True:
                raise ValueError('The desktop did not allow clipboard access.')
        return streams

    def open(self):
        self.gst = _gst()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # A portal restart invalidates the live connection, not the user's
        # saved consent. Only Session.Closed on a live share revokes it.
        self.owner_signal = self.bus.signal_subscribe(
            'org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
            '/org/freedesktop/DBus', DESKTOP, Gio.DBusSignalFlags.NONE, self.owner_changed)
        streams = self._authorize()
        keys = [_identity(props) for _, props in streams]
        self.labels = {node: _label(i, props) for i, (node, props) in enumerate(streams)}
        self.identities = {node: key if key and keys.count(key) == 1 else None
                           for (node, _), key in zip(streams, keys)}
        if self.saved_outputs and all(keys.count(k) == 1 for k in self.saved_outputs):
            self.activate([streams[keys.index(k)] for k in self.saved_outputs])
        elif len(streams) == 1 and self.saved_outputs is None:
            self.activate(streams)
        else:
            # KDE may grant all monitors. Never guess the first monitor, or
            # open PipeWire/EIS for a larger selection than the user chose.
            with _lock:
                if not self._valid():
                    raise ValueError('The desktop ended screen sharing.')
                # Store the rotated token even if the panel closes during
                # monitor selection. An empty selection always needs confirmation.
                if self.repeat:
                    portal_restore.save(self.rotated, self.enable_input, self.audio, self.want_clipboard, [])
                self.choices = {_token(): item for item in streams}
                self.timer = threading.Timer(IDLE_SECONDS, self.expire)
                self.timer.daemon = True
                self.timer.start()

    def expire(self):
        with _lock:
            if not self.choices:
                return
            self.choices = {}
            self.timer.cancel()
        self.close()

    def _remote(self):
        result, files = self.bus.call_with_unix_fd_list_sync(
            DESKTOP, PATH, CAST, 'OpenPipeWireRemote', GLib.Variant('(oa{sv})', (self.session, {})),
            GLib.VariantType.new('(h)'), Gio.DBusCallFlags.NONE, 5000, None, None)
        return files.get(result.unpack()[0])

    def _open_video(self, index, formats=()):
        fd = self._remote()
        video = None
        try:
            video = Video(self.gst, self.fps2 if index else self.fps, self.encoder)
            video.configure(fd, *self.streams[index], formats=formats)
            video.start(self._valid)
            return video, fd
        except BaseException:
            if video:
                video.close()
            os.close(fd)
            raise

    def _capture(self, index, formats):
        try:
            return self._open_video(index, formats)
        except UnsupportedBuffer as error:
            if not formats or self.cancelled.is_set():
                raise
            self.reasons[index] = str(error)
            return self._open_video(index)

    def _packed(self, video):
        # A legacy worker, software encoder or failed import needs NV12.
        # Request a fresh remote on the existing session for the same node.
        index = int(video is self.other)
        replacement, fd = self._open_video(index)
        if not self._valid() or (replacement.width, replacement.height) != (video.width, video.height):
            replacement.close()
            os.close(fd)
            raise ValueError('The selected monitor changed during negotiation.')
        if not self.reasons[index]:
            self.reasons[index] = 'The worker requested packed NV12 instead of DMA-BUF.'
        return self._replace(index, replacement, fd)

    def _replace(self, index, replacement, fd):
        video = self.other if index else self.video
        old = self.other_fd if index else self.fd
        if index:
            self.other, self.other_fd = replacement, fd
        else:
            self.video, self.fd = replacement, fd
        self.frame_timings[index] = {}
        if isinstance(replacement.last, DmaFrame):
            self.reasons[index] = ''
        video.close()
        os.close(old)
        return replacement

    def activate(self, streams):
        self.selected = [node for node, _ in streams]
        # Start has already rotated the desktop token. Commit it before
        # opening EIS, PipeWire or the clipboard, which can fail independently.
        with _lock:
            if not self._valid():
                raise ValueError('The desktop ended screen sharing.')
            if self.repeat:
                outputs = [self.identities[node] for node in self.selected]
                if not all(outputs):
                    outputs = [] if len(self.identities) > 1 else None
                portal_restore.save(self.rotated, self.enable_input, self.audio, self.want_clipboard, outputs)
            elif not self.remember:
                portal_restore.forget()
            self.rotated = None
        if self.enable_input:
            if len(streams) == 2:
                a, b = (props for _, props in streams)
                if (a.get('mapping_id') and a.get('mapping_id') == b.get('mapping_id')
                        or not a.get('mapping_id') and not b.get('mapping_id') and
                        a.get('position') == b.get('position') and a.get('size') == b.get('size')):
                    raise ValueError('The desktop cannot distinguish the selected input regions.')
            targets = tuple(dict(props, node_id=node) for node, props in streams)
            self.input = portal_input.start(self.bus, self.session, targets, self.repeat)
        self.streams = streams
        formats = dma_formats() if self.encoder != 'software' else ()
        self.formats = formats
        self.video, self.fd = self._capture(0, formats)
        if len(streams) == 2:
            self.other, self.other_fd = self._capture(1, formats)
        if self.input:
            self.monitors = portal_modes.bind(streams, (self.video, self.other))
        if self.want_clipboard:
            self.clipboard = portal_clipboard.Clipboard(self.bus, self.session)
        self.listener, self.path = portal_input.listener('open-parsec-portal.sock')
        with _lock:
            if not self._valid():
                raise ValueError('The desktop ended screen sharing.')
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
        with ExitStack() as stack:
            pipes = {}
            channels = {}

            def offer(connection, video, bits):
                pipes[connection] = video
                index = int(video is self.other)
                available = not portal_modes.unavailable(bool(self.input), self.monitors.get(index), self.encoder)
                header = video.header(bits | (16 if available else 0))
                if not isinstance(video.last, DmaFrame):
                    connection.sendall(header)
                    return
                # Legacy readers discard the ancillary fd and request K/F.
                # New workers receive only selected frame descriptors here.
                sender, receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
                channels[connection] = stack.enter_context(sender)
                sender.settimeout(1)
                with receiver:
                    send_fd(connection, header, receiver.fileno())

            offer(peer, self.video, flags | (8 if self.other else 0))
            if self.other:
                if not select.select([self.listener], [], [], 2)[0]:
                    return
                other = stack.enter_context(self.listener.accept()[0])
                other.settimeout(1)
                if not portal_input.service_peer(other) or other.recv(1) != b'2' or not self._valid():
                    return
                offer(other, self.other, 0)
            try:
                self._pump(pipes, channels)
            finally:
                # Restore before closing or accepting a subsequent guest,
                # including on malformed frames, revoked input and EOF.
                self._restore_modes()

    def _capture_mode(self, index, formats):
        monitor = self.monitors[index]
        expected = monitor.pixels(monitor.current)
        until = time.monotonic() + 3
        # KWin can publish the new output mode before PipeWire has
        # renegotiated the selected node. Retry only on that same node.
        while self._valid() and time.monotonic() < until:
            try:
                video, fd = self._capture(index, formats)
            except ValueError:
                pass  # _open_video already closed the failed pipeline.
            else:
                if (video.width, video.height) == expected and self._valid():
                    return self._replace(index, video, fd)
                video.close()
                os.close(fd)
            time.sleep(.05)
        raise ValueError('The selected PipeWire node did not follow the display mode.')

    def _mode(self, index, size, dma):
        monitor = self.monitors[index]
        old = self.other if index else self.video
        chosen = monitor.select(size) if portal_modes.fits(size, self.encoder) else None
        result = dict(mode_requested=dict(width=size[0], height=size[1]), mode_error='')
        self.mode_error = ''
        if chosen != monitor.current:
            if chosen:
                self.input.expect_mode(index, size, monitor.scale)
            if not chosen or not monitor.apply(chosen):
                self.mode_error = f'{monitor.name} cannot switch to {size[0]} × {size[1]}.'
                result['mode_error'] = self.mode_error
                result['mode_applied'] = portal_modes.describe(monitor, monitor.observed)
                self.mode_results[index] = result
                return old
        result['mode_applied'] = portal_modes.describe(monitor, monitor.current)
        self.mode_results[index] = result
        if (old.width, old.height) == size:
            return old
        return self._capture_mode(index, self.formats if dma else ())

    def _restore_modes(self):
        global _last_restores
        changed, results = [], []
        for index, monitor in self.monitors.items():
            if monitor.current == monitor.original:
                continue
            original = portal_modes.describe(monitor, monitor.original)
            self.input.expect_mode(index, monitor.pixels(monitor.original), monitor.scale)
            # kde-mode compares connector, UUID and the last mode we set
            # before writing. Never adopt a manual change as the old mode.
            ok = monitor.restore()
            if ok:
                changed.append(index)
            error = '' if ok else (f"Could not restore {monitor.name} to {original['width']} × "
                                   f"{original['height']} at {original['refresh']:g} Hz. Check Display Settings.")
            results.append(dict(monitor=monitor.name, original=original, ok=ok, error=error,
                                current=portal_modes.describe(monitor, getattr(monitor, 'observed', None))))
        if results:
            _last_restores = tuple(results)
            self.mode_error = ' '.join(row['error'] for row in results if not row['ok'])
            if self.mode_error:
                # An unplug or manual edit invalidates the original binding.
                # Do not issue a second write on a subsequent connection.
                self.repeat = False
        if changed and self.repeat and self._valid():
            for index in changed:
                self._capture_mode(index, self.formats)

    def _screen(self, index, node, video):
        monitor = self.monitors.get(index)
        reason = portal_modes.unavailable(bool(self.input), monitor, self.encoder)
        dma = isinstance(video.last, DmaFrame)
        fallback = self.reasons[index]
        if not dma and not fallback:
            if self.encoder == 'software':
                fallback = 'Software encoding requires system memory.'
            elif getattr(video, 'scaled', False) is True:
                fallback = 'Scaling the selected monitor requires system memory.'
            elif not self.formats:
                fallback = 'No compatible DMA-BUF import formats were found.'
            else:
                fallback = 'PipeWire negotiated system memory.'
        result = dict(label=self.labels[node], width=video.width, height=video.height,
                      fps=float(video.fps), mode_available=not reason, mode_reason=reason,
                      mode_requested=None, mode_applied=None, mode_error='',
                      current=portal_modes.describe(monitor, monitor.observed) if monitor else None,
                      transport_reason='' if dma else fallback, frame_timings=self.frame_timings[index],
                      source_memory='dma-buf' if dma else 'system-memory')
        result.update(self.mode_results[index])
        return result

    def _pump(self, pipes, channels):
        # One bounded writer per selected node. An appsink keeps only the
        # newest pending sample. No queue ever owns a second in-flight lease.
        done = threading.Event()
        errors = []
        deadline = time.monotonic() + IDLE_SECONDS
        self.sockets = tuple(pipes) + tuple(channels.values())
        self.frame_timings = [{}, {}]

        def send(index, peer, video, channel):
            nonlocal deadline
            try:
                while not done.is_set() and self._valid() and time.monotonic() < deadline:
                    video.check()
                    if not select.select([peer], [], [], .1)[0]:
                        continue
                    request = peer.recv(1)
                    if done.is_set() or not self._valid():
                        return
                    if request == b'M':
                        if portal_modes.unavailable(bool(self.input), self.monitors.get(index), self.encoder):
                            return
                        raw = b''
                        while len(raw) < 4:
                            part = peer.recv(4 - len(raw))
                            if not part:
                                return
                            raw += part
                        packed = int.from_bytes(raw, 'little')
                        # Allow the same 12-second mode barrier as the
                        # worker even if the sibling stream is paused.
                        deadline = time.monotonic() + 12
                        # Serialize KWin changes, never the other sender.
                        with self.mode_lock:
                            if done.is_set() or not self._valid():
                                return
                            video = self._mode(index, (packed >> 16, packed & 0xffff), channel is not None)
                        peer.sendall(video.header(0))
                        deadline = time.monotonic() + 10
                        continue

                    dma = request in (b'D', b'd')
                    if (dma and channel is None) or (not dma and request not in (b'F', b'K')):
                        return
                    if dma and not isinstance(video.last, DmaFrame):
                        channel.sendall(b'C')
                        continue
                    if not dma and isinstance(video.last, DmaFrame):
                        video = self._packed(video)
                        channel = None
                    started = time.monotonic_ns()
                    try:
                        frame = video.pull(force=request in (b'K', b'D'))
                    except UnsupportedBuffer as error:
                        if not dma:
                            raise
                        self.reasons[index] = str(error)
                        channel.sendall(b'C')
                        continue
                    pulled = time.monotonic_ns()
                    if done.is_set() or not self._valid():
                        return
                    if frame is None:
                        (channel if dma else peer).sendall(b'=')
                    elif dma:
                        send_fd(channel, b'D' + frame.layout, frame.fd)
                    else:
                        sent = peer.sendmsg([b'F', frame])
                        if not sent:
                            raise OSError('Frame socket closed.')
                        if sent < len(frame) + 1:
                            peer.sendall(memoryview(frame)[sent - 1:])
                    if frame is not None:
                        self.frame_timings[index] = dict(
                            source_ms=(pulled - started) / 1e6,
                            transfer_ms=(time.monotonic_ns() - pulled) / 1e6)
                    # Video.last still owns a DMA sample until the next pull.
                    del frame
                    deadline = time.monotonic() + 10
            except Exception as error:
                if not done.is_set():
                    errors.append(error)
            finally:
                done.set()
                self._interrupt_io()

        writers = [(i, peer, video, channels.get(peer)) for i, (peer, video) in enumerate(pipes.items())]
        other = None
        try:
            if len(writers) == 2:
                other = threading.Thread(target=send, args=writers[1], name='portal-secondary', daemon=True)
                other.start()
            send(*writers[0])
        finally:
            done.set()
            self._interrupt_io()
            if other and other.ident is not None:
                other.join()
            self.sockets = ()
            self.frame_timings = [{}, {}]
        if errors:
            raise errors[0]

    def _interrupt_io(self):
        for peer in self.sockets:
            with suppress(OSError):
                peer.shutdown(socket.SHUT_RDWR)


    def _serve(self):
        deadline = time.monotonic() + IDLE_SECONDS
        while self._valid() and (self.repeat or time.monotonic() < deadline):
            self.video.check()
            if self.other:
                self.other.check()
            if not select.select([self.listener], [], [], .2)[0]:
                continue
            peer, _ = self.listener.accept()
            with peer:
                if not portal_input.service_peer(peer):
                    continue
                self.client = peer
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
        except (OSError, ValueError, GLib.Error):
            # A failed capture ends this stream. It does not mean that the
            # user withdrew the permission stored by the desktop.
            pass
        finally:
            with _lock:
                if not self.cancelled.is_set():
                    self.interrupted = self.repeat
            self.close()
            if self.interrupted and self.on_interrupted:
                self.on_interrupted()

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
            # All shared endpoints and consent are gone. A removed source
            # can take a full GStreamer negotiation timeout to reach NULL.
            # Its private pipeline must not block a replacement grant.
            self.released.set()
            for video in (self.video, self.other):
                if video:
                    video.close()
            for fd in (self.fd, self.other_fd):
                if fd is not None:
                    with suppress(OSError):
                        os.close(fd)
        finally:
            self.released.set()
            self.finished.set()


_lock = threading.Lock()
_share = None
# Immutable snapshots survive cancellation and a subsequent portal restart.
_last_restores = ()


def status():
    current = _share
    active = bool(current and current.ready.is_set() and current._valid())
    info = dict(active=active, input=active and current.enable_input, audio=active and current.audio,
                clipboard=active and bool(current.clipboard), remembered=portal_restore.remembered(),
                width=current.video.width if active else 0, height=current.video.height if active else 0,
                fps=float(current.video.fps) if active else 0)
    if current and current.ready.is_set() and not active and info['remembered']:
        if current.interrupted and current.released.is_set():
            info['interrupted'] = True
        elif current.interrupted or not current.cancelled.is_set():
            # Wait for the old listener and EIS devices to close before resuming.
            info['releasing'] = True
    restores = _last_restores
    if restores:
        info['mode_restores'] = list(restores)
    failure = ' '.join(row['error'] for row in restores if not row['ok'])
    if failure or current and current.mode_error:
        info['mode_error'] = failure or current.mode_error
    if current and not current.cancelled.is_set():
        if current.choices:
            info['choices'] = [dict(id=key, label=current.labels[node])
                               for key, (node, _) in current.choices.items()]
        if active and current.selected:
            info['screens'] = [current._screen(index, node, video)
                               for index, (node, video) in enumerate(zip(current.selected, (current.video, current.other)))]
    return info


def choose(main, second=''):
    with _lock:
        current = _share
        if (not current or not current.choices or not current._valid() or not isinstance(main, str)
                or not isinstance(second, str) or main not in current.choices
                or second and (main == second or second not in current.choices)):
            raise ValueError('Select distinct monitors from the current desktop grant.')
        streams = [current.choices[key] for key in (main, second) if key]
        current.choices = {}
        current.timer.cancel()
    try:
        current.activate(streams)
        threading.Thread(target=current.run, daemon=True).start()
        return status()
    except Exception:
        current.close()
        raise


def start(enable_input=False, audio=False, remember=False, clipboard=False, fps=0, encoder='auto', fps2=60,
          *, on_interrupted=None):
    if any(type(flag) is not bool for flag in (enable_input, audio, remember, clipboard)):
        raise ValueError('Invalid sharing options.')
    if clipboard and not enable_input:
        raise ValueError('The clipboard requires a Remote Desktop input grant.')
    current = Share(enable_input, audio, remember, clipboard, fps, encoder, fps2)
    current.on_interrupted = on_interrupted
    return _start(current)


def resume(fps=0, encoder='auto', fps2=60, *, on_interrupted=None):
    """One explicit startup attempt, without retries or a fresh-session fallback."""
    if not portal_restore.remembered():
        return status()
    current = Share(False, remember=True, fps=fps, encoder=encoder, fps2=fps2)
    current.on_interrupted = on_interrupted
    return _start(current, restore_only=True)


def _start(current, restore_only=False):
    global _share
    if any(type(fps) is not int or not (fps == 0 or 15 <= fps <= 240) for fps in (current.fps, current.fps2)):
        raise ValueError('The frame rate must be native or between 15 and 240.')
    if current.encoder not in ('auto', 'software', 'vaapi', 'nvenc'):
        raise ValueError('Invalid encoder.')
    with _lock:
        if _share and not _share.released.is_set():
            if restore_only:
                return status()
            raise ValueError('A desktop share is already in progress.')
        if current.remember:
            saved = portal_restore.read()
            if restore_only and not saved:
                return status()
            if saved:
                scope = saved['input'], saved['audio'], saved['clipboard']
                if restore_only:
                    current.enable_input, current.audio, current.want_clipboard = scope
                if scope == (current.enable_input, current.audio, current.want_clipboard):
                    current.restore = saved['token']
                    current.saved_outputs = saved.get('outputs')
                else:
                    # An explicit change of permissions must never restore
                    # the old, possibly broader, scope on the next launch.
                    portal_restore.forget()
        _share = current
    try:
        features = capabilities()
        if ('portal-capture' not in features
                or (current.enable_input and 'portal-input' not in features)
                or (current.want_clipboard and 'portal-clipboard' not in features)
                or (current.remember and not current.enable_input and 'portal-restore' not in features)):
            raise ValueError('The selected sharing mode is unavailable on this desktop.')
        current.open()
        if current.ready.is_set():
            threading.Thread(target=current.run, daemon=True).start()
        return status()
    except Exception:
        current.close()
        raise


def _stop(forget_permission):
    with _lock:
        current = _share
        if current:
            current.interrupted = False
            if not current.released.is_set():
                current.cancel()
        if forget_permission:
            portal_restore.forget()
    if current and not current.released.is_set():
        current.expire()
        current.released.wait(timeout=5)
    return status()


def stop():
    return _stop(False)


def forget():
    return _stop(True)
