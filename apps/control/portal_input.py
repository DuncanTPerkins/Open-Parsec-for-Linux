"""One attended EIS grant. The worker never receives the EIS descriptor."""
import ctypes as C
from functools import cache
import os
from pathlib import Path
import select
import socket
import stat
import struct
import threading
import time

# libei.so.1 public ABI. Require region mapping support (libei >= 1.1).
REL, ABS, KEY, SCROLL, BUTTON = 1, 2, 4, 16, 32
CAPS = (REL, ABS, KEY, SCROLL, BUTTON)
SECOND_ABS = -1  # local device slot, never sent to libei
DISCONNECTED, SEAT_ADDED, SEAT_REMOVED = 2, 3, 4
REMOVED, PAUSED, RESUMED = 6, 7, 8
EVENT = struct.Struct('<HHi')
CRED = struct.Struct('3i')
_standard_pid = None


def standard_worker(pid):
    """Called by the Standard launcher as its one child starts and exits."""
    global _standard_pid
    if pid is not None and (type(pid) is not int or pid <= 0):
        raise ValueError('Invalid worker process')
    _standard_pid = pid


def _standard():
    return os.environ.get('OPEN_PARSEC_STANDARD') == '1'


def _runtime(uid):
    base = Path(f'/run/user/{uid}')
    if not _standard():
        return base
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', str(base)))
    expected = runtime / 'app/io.github.DuncanTPerkins.OpenParsec/host'
    if not runtime.is_absolute() or '..' in runtime.parts or os.environ.get('OPEN_PARSEC_RUNTIME_DIR') != str(expected):
        raise PermissionError('Unexpected Standard runtime directory')
    return expected


def service_peer(sock):
    """Authenticate the Standard child or the Enhanced service PID."""
    def peer(connection):
        return CRED.unpack(connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, CRED.size))
    try:
        pid, uid, _ = peer(sock)
        if not uid or uid != os.geteuid():
            return False
        if _standard():
            return pid > 0 and pid == _standard_pid
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as control:
            control.settimeout(0.25)
            control.connect('/run/lowlatd/session')
            service_pid, owner, _ = peer(control)
            return owner == 0 and pid == service_pid
    except OSError:
        return False


@cache
def _library():
    api = C.CDLL('libei.so.1')
    ptr, u, i, d, b = C.c_void_p, C.c_uint32, C.c_int, C.c_double, C.c_bool
    for names, result, args in (
        ('new_sender unref get_event event_unref event_get_seat event_get_device device_ref device_unref', ptr, (ptr,)),
        ('configure_name', None, (ptr, C.c_char_p)),
        ('setup_backend_fd', i, (ptr, i)),
        ('get_fd event_get_type', i, (ptr,)),
        ('now', C.c_uint64, (ptr,)),
        ('dispatch seat_bind_capabilities device_stop_emulating', None, (ptr,)),
        ('device_has_capability', b, (ptr, i)),
        ('device_get_region', ptr, (ptr, C.c_size_t)),
        ('region_get_mapping_id', C.c_char_p, (ptr,)),
        ('region_get_x region_get_y region_get_width region_get_height', u, (ptr,)),
        ('device_start_emulating', None, (ptr, u)),
        ('device_frame', None, (ptr, C.c_uint64)),
        ('device_keyboard_key device_button_button', None, (ptr, u, b)),
        ('device_pointer_motion device_pointer_motion_absolute', None, (ptr, d, d)),
        ('device_scroll_discrete', None, (ptr, C.c_int32, C.c_int32)),
    ):
        for name in names.split():
            function = getattr(api, 'ei_' + name)
            function.argtypes, function.restype = args, result
    return api


def available():
    try:
        _library()
        return True
    except (OSError, AttributeError):
        return False


def _region(api, device, stream):
    """Never infer which screen to control from the first device."""
    mapping = stream.get('mapping_id')
    match = None
    for index in range(64):
        region = api.ei_device_get_region(device, index)
        if not region:
            break
        rect = (api.ei_region_get_x(region), api.ei_region_get_y(region),
                api.ei_region_get_width(region), api.ei_region_get_height(region))
        if not rect[2] or not rect[3]:
            continue
        if mapping:
            if api.ei_region_get_mapping_id(region) != mapping.encode('utf-8'):
                continue
        elif tuple(stream.get('position', ())) != rect[:2]:
            continue
        elif tuple(stream.get('size', ())) != rect[2:]:
            # KWin replaces the absolute pointer device on a mode change.
            # Match the same origin and expected logical size, allowing for
            # fractional scaling rounded to a Wayland fixed-point number.
            expected = stream.get('resizing')
            if not expected or time.monotonic() > expected[0] or any(
                    abs(a - b) > 4 for a, b in zip(rect[2:], expected[1])):
                continue
            stream['size'] = rect[2:]
        if match is not None:
            raise RuntimeError('Ambiguous desktop input region. Share the screens again.')
        match = rect
    return match


class Sender:
    """Thread-confined libei sender. Keep explicit device refs across events."""
    def __init__(self, api, fd, stream):
        self.api = api
        self.streams = stream if isinstance(stream, tuple) else (stream,)
        self.devices, self.held = {}, set()
        self.rect = self.rect2 = None
        self.active = False
        self.sequence = 0
        self.revoked = set()
        self.context = api.ei_new_sender(None)
        if not self.context:
            os.close(fd)
            raise RuntimeError('Cannot create a libei sender')
        api.ei_configure_name(self.context, b'Open Parsec')
        # libei takes ownership, including on a failed handshake.
        if api.ei_setup_backend_fd(self.context, fd) != 0:
            api.ei_unref(self.context)
            raise RuntimeError('The desktop refused the EIS connection')
        self.fd = api.ei_get_fd(self.context)

    def dispatch(self, resizing=False):
        api = self.api
        api.ei_dispatch(self.context)
        while event := api.ei_get_event(self.context):
            try:
                kind = api.ei_event_get_type(event)
                if kind == SEAT_ADDED:
                    # The variadic ABI ends with a pointer-sized NULL.
                    api.ei_seat_bind_capabilities(api.ei_event_get_seat(event),
                                                  *(C.c_int(c) for c in CAPS), C.c_void_p())
                elif kind in (DISCONNECTED, SEAT_REMOVED):
                    self.revoked.update(self.devices.values())
                    raise RuntimeError('The desktop revoked remote input')
                elif kind in (REMOVED, PAUSED):
                    device = api.ei_event_get_device(event)
                    if device in self.devices.values():
                        keys = [k for k, ref in self.devices.items() if ref == device]
                        # An explicit output change can replace absolute EIS
                        # regions. Never treat loss of the seat as a resize.
                        if (resizing and (ABS in keys or SECOND_ABS in keys)
                                and all(k in (ABS, SECOND_ABS, SCROLL, BUTTON) for k in keys)):
                            # Plasma can put scroll and buttons on the same device.
                            self.held = {pair for pair in self.held if pair[0] not in keys}
                            for key in keys:
                                api.ei_device_unref(self.devices.pop(key))
                        else:
                            self.revoked.add(device)
                            raise RuntimeError('The desktop paused or removed an input device')
                elif kind == RESUMED:
                    device = api.ei_event_get_device(event)
                    known = device in self.devices.values()
                    for cap in CAPS:
                        if not api.ei_device_has_capability(device, cap):
                            continue
                        if cap == ABS:
                            self._bind_regions(device)
                        elif cap not in self.devices:
                            self.devices[cap] = api.ei_device_ref(device)
                    if self.active and not known and device in self.devices.values():
                        self.sequence = (self.sequence + 1) & 0xffffffff
                        api.ei_device_start_emulating(device, self.sequence)
            finally:
                api.ei_event_unref(event)

    def _bind_regions(self, device):
        # Mutter can expose separate devices, KWin can expose regions on one.
        for key, stream in zip((ABS, SECOND_ABS), self.streams):
            rect = _region(self.api, device, stream)
            if rect is None:
                continue
            if key in self.devices or (key == SECOND_ABS and self.devices.get(ABS) == device
                                       and rect == self.rect):
                raise RuntimeError('Ambiguous monitor mapping for remote input.')
            self.devices[key] = self.api.ei_device_ref(device)
            if key == ABS:
                self.rect = rect
            else:
                self.rect2 = rect

    def begin(self):
        for device in set(self.devices.values()):
            self.sequence = (self.sequence + 1) & 0xffffffff
            self.api.ei_device_start_emulating(device, self.sequence)
        self.active = True

    def key(self, cap, code, down):
        key = (cap, code)
        if down == (key in self.held):
            return
        send = self.api.ei_device_keyboard_key if cap == KEY else self.api.ei_device_button_button
        send(self.devices[cap], code, down)
        if down:
            self.held.add(key)
        else:
            self.held.remove(key)

    def emit(self, events, secondary=False):
        touched, axes = set(), {}
        api, dev = self.api, self.devices
        for kind, code, value in events:
            if kind == 1 and value in (0, 1):
                if not (0 < code < 256 or 0x110 <= code <= 0x114):
                    raise ValueError('Unknown input code')
                cap = KEY if code < 256 else BUTTON
                if cap not in dev:
                    continue
                self.key(cap, code, bool(value))
                touched.add(dev[cap])
            elif kind in (2, 3):
                axes[kind, code] = value
            elif kind == 0 and code == 0:  # SYN_REPORT
                if (3, 0) in axes or (3, 1) in axes:
                    target = SECOND_ABS if secondary else ABS
                    if target not in dev:
                        axes.clear()
                        continue
                    x, y, w, h = self.rect2 if secondary else self.rect
                    a, b = axes.get((3, 0), -1), axes.get((3, 1), -1)
                    if not (0 <= a <= 65535 and 0 <= b <= 65535):
                        raise ValueError('Invalid absolute position')
                    api.ei_device_pointer_motion_absolute(dev[target], x + a * (w - 1) / 65535, y + b * (h - 1) / 65535)
                    touched.add(dev[target])
                if (2, 0) in axes or (2, 1) in axes:
                    api.ei_device_pointer_motion(dev[REL], axes.get((2, 0), 0), axes.get((2, 1), 0))
                    touched.add(dev[REL])
                # The injector supplies both coarse and high-resolution wheel
                # events. Send the high-resolution value just once.
                if SCROLL in dev and ((2, 11) in axes or (2, 12) in axes):
                    api.ei_device_scroll_discrete(dev[SCROLL], axes.get((2, 12), 0), -axes.get((2, 11), 0))
                    touched.add(dev[SCROLL])
                for device in touched:
                    api.ei_device_frame(device, api.ei_now(self.context))
                touched.clear()
                axes.clear()

    def end(self):
        api = self.api
        if self.active:
            for cap, code in list(self.held):
                if self.devices[cap] in self.revoked:
                    continue
                self.key(cap, code, False)
                api.ei_device_frame(self.devices[cap], api.ei_now(self.context))
            for device in set(self.devices.values()) - self.revoked:
                api.ei_device_stop_emulating(device)
        self.held.clear()
        self.active = False

    def close(self):
        self.end()
        for reference in self.devices.values():
            self.api.ei_device_unref(reference)
        self.api.ei_unref(self.context)


def listener(name):
    uid = os.geteuid()
    if not uid or name not in ('open-parsec-portal.sock', 'open-parsec-input.sock'):
        raise PermissionError('Unexpected portal endpoint')
    directory = _runtime(uid)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise PermissionError('The desktop runtime directory must be private')
    path = directory / name
    try:
        old = path.lstat()
        if old.st_uid != os.geteuid() or not stat.S_ISSOCK(old.st_mode):
            raise PermissionError('Unsafe portal socket path')
        path.unlink()
    except FileNotFoundError:
        pass
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(1)
        return listener, path
    except Exception:
        listener.close()
        raise


def _events(buffer):
    for _, events in _packets(buffer, False):
        yield events


def _packets(buffer, dual):
    """Decode the count-prefixed event packets from lowlat-inject."""
    while buffer:
        secondary = bool(buffer[0] & 128)
        count = buffer[0] & 127 if dual else buffer[0]
        if not 1 <= count <= 64:
            raise ValueError('Invalid portal event count')
        end = 1 + count * EVENT.size
        if len(buffer) < end:
            return
        yield secondary, EVENT.iter_unpack(bytes(buffer[1:end]))
        del buffer[:end]


class Grant:
    def __init__(self, api, fd, stream, repeat=False):
        self.repeat = repeat
        self.streams = stream if isinstance(stream, tuple) else (stream,)
        self.mode_deadline = 0
        self.stop, self.ready = threading.Event(), threading.Event()
        self.state = 'waiting'
        self.thread = threading.Thread(target=self._run, args=(api, fd, stream), daemon=True)
        self.thread.start()
        if not self.ready.wait(4) or self.state not in ('ready', 'active'):
            error = self.state
            self.close()
            raise RuntimeError(error if error.startswith('error:') else 'No matching EIS devices for the selected display')

    def expect_mode(self, index, size, scale):
        deadline = time.monotonic() + 4
        logical = tuple(round(axis / (scale or 1)) for axis in size)
        self.streams[index]['resizing'] = (deadline, logical)
        self.mode_deadline = deadline

    def status(self):
        return self.state

    def cancel(self):
        self.stop.set()

    def close(self):
        self.cancel()
        self.thread.join(timeout=1)

    def _run(self, api, fd, stream):
        sender = server = client = path = None
        buffer = bytearray()
        try:
            sender = Sender(api, fd, stream)
            dual = isinstance(stream, tuple) and len(stream) == 2
            while not self.stop.is_set():
                endpoint = client or server
                sources = [sender.fd] + ([endpoint] if endpoint else [])
                ready = select.select(sources, [], [], 0.05)[0]
                resizing = time.monotonic() < self.mode_deadline
                if sender.fd in ready:
                    sender.dispatch(resizing)
                if server and not resizing and len(sender.devices) != len(CAPS) + int(dual):
                    raise RuntimeError('The desktop did not restore the selected input regions.')
                if self.stop.is_set():
                    break
                if not server and len(sender.devices) == len(CAPS) + int(dual):
                    server, path = listener('open-parsec-input.sock')
                    self.state = 'ready'
                    self.ready.set()
                if client and client in ready:
                    try:
                        data = client.recv(4096)
                    except ConnectionError:
                        data = b''
                    if not data:
                        if not self.repeat:
                            break
                        sender.end()
                        client.close()
                        client = None
                        buffer.clear()
                        self.state = 'ready'
                        continue
                    buffer.extend(data)
                    for secondary, events in _packets(buffer, dual):
                        if self.stop.is_set():
                            break
                        sender.emit(events, secondary)
                elif not client and server in ready:
                    peer, _ = server.accept()
                    if not service_peer(peer) or self.stop.is_set():
                        peer.close()
                        continue
                    client = peer
                    client.settimeout(.25)
                    sender.begin()
                    client.sendall(b'OEI2' if dual else b'OEI1')
                    self.state = 'active'
                    if not self.repeat:
                        server.close()
            self.state = 'ended'
        except (OSError, ValueError, RuntimeError, TypeError, C.ArgumentError) as error:
            self.state = f'error: {error}'
        finally:
            self.ready.set()
            if client:
                client.close()
            if server:
                server.close()
            if sender:
                sender.close()
            if path:
                path.unlink(missing_ok=True)


def start(bus, session_handle, stream_properties, repeat=False):
    from gi.repository import Gio, GLib
    api = _library()
    result, files = bus.call_with_unix_fd_list_sync(
        'org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop',
        'org.freedesktop.portal.RemoteDesktop', 'ConnectToEIS',
        GLib.Variant('(oa{sv})', (session_handle, {})), GLib.VariantType.new('(h)'),
        Gio.DBusCallFlags.NONE, 3000, None, None)
    return Grant(api, files.get(result.unpack()[0]), stream_properties, repeat)
