#!/usr/bin/python3 -I
"""D-Bus activated user helper for host operations unavailable in Flatpak."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import threading
import secrets

from gi.repository import Gio, GLib
if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio
import bridge
import control
import displays
import video
import host_setup

UNIT = 'open-parsecd.service'
DIR = Path.home() / '.config/openparsec'
HELPER = '/usr/lib/open-parsec/openparsec-apply'
if not Path(HELPER).is_file():
    HELPER = '/usr/local/libexec/openparsec-apply'
LOGIN = '/usr/bin/open-parsec-login' if Path('/usr/bin/open-parsec-login').is_file() else '/usr/local/bin/open-parsec-login'
XML = f"""<node><interface name="{bridge.INTERFACE}">
    <method name="Request">
        <arg type="s" direction="in" name="action"/>
        <arg type="s" direction="in" name="arguments"/>
        <arg type="s" direction="out" name="result"/>
    </method>
    <method name="Connect"><arg type="h" direction="out" name="socket"/></method>
</interface></node>"""


def command(*argv, timeout=10):
    done = subprocess.run(argv, capture_output=True, text=True, errors='replace', timeout=timeout)
    if done.returncode:
        raise ValueError(done.stderr.strip()[-400:] or 'Host operation cancelled or failed.')
    return done.stdout[-600000:]


def on_demand():
    return (DIR / 'on-demand').exists()


class ModeTrial:
    """Keep rollback state on the host, even if the sandbox quits."""
    def __init__(self):
        self.lock = threading.Lock()
        self.current = None

    def begin(self, modes):
        if not isinstance(modes, dict) or not 1 <= len(modes) <= 16 or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in modes.items()):
            raise ValueError('Invalid mode request')
        with self.lock:
            if self.current:
                raise ValueError('Another display change is pending')
            before = displays.snapshot()
            try:
                for name, ident in modes.items():
                    displays.apply(displays.with_mode(name, ident), displays.TEMPORARY)
            except displays.ERRORS:
                displays.apply(before, displays.TEMPORARY)
                raise
            ident = secrets.token_hex(16)
            timer = threading.Timer(18, self.finish, args=(ident, False))
            timer.daemon = True
            self.current = ident, before, timer
            timer.start()
            return ident

    def finish(self, ident, keep):
        with self.lock:
            if not self.current or ident != self.current[0] or type(keep) is not bool:
                raise ValueError('Display change expired')
            _, before, timer = self.current
            timer.cancel()
            self.current = None
            if keep:
                try:
                    displays.apply(displays.snapshot(), displays.PERSISTENT)
                    return
                except displays.ERRORS:
                    displays.apply(before, displays.TEMPORARY)
                    raise
            displays.apply(before, displays.TEMPORARY)


trial = ModeTrial()


def request(action, *args):
    # Only explicit operations. No externally supplied commands, paths, units
    # or authentication material. The privileged helper validates settings again.
    if action == 'version' and not args:
        return host_setup.VERSION
    if action == 'setup':
        return control.load(DIR), on_demand(), displays.PLASMA
    if action == 'try-modes':
        return trial.begin(*args)
    if action == 'finish-modes':
        return trial.finish(*args)
    if action == 'ports':
        return list(displays.ports())
    if action == 'displays':
        return displays.inventory()
    if action == 'apply':
        config, = args
        config = control.checked(config)
        if config['owner_uid'] != os.getuid():
            raise ValueError('Invalid owner')
        control.save(DIR, config)
        return command('/usr/bin/pkexec', HELPER, 'apply-if-running' if on_demand() else 'apply', timeout=300)
    if action == 'service':
        verb, = args
        if verb not in ('start', 'stop', 'restart'):
            raise ValueError('Invalid service action')
        if on_demand() and verb != 'stop':
            command('systemctl', '--user', 'start', 'open-parsec-session.service')
        command('/usr/bin/pkexec', HELPER, verb, timeout=300)
        if on_demand() and verb == 'stop':
            command('systemctl', '--user', 'stop', 'open-parsec-session.service')
        return
    if action == 'active':
        return subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], timeout=5).returncode == 0
    if action == 'setup-login' and not args:
        return command(LOGIN, '--gui', '--no-start', timeout=600)
    if action == 'login' and not args:
        extra = ['--no-start'] if on_demand() and not request('active') else []
        return command(LOGIN, '--gui', *extra, timeout=600)
    if action == 'client':
        if Path('/usr/bin/parsecd').is_file():
            subprocess.Popen(['/usr/bin/parsecd'])
        else:
            command('/usr/bin/flatpak', 'info', 'com.parsecgaming.parsec')
            subprocess.Popen(['/usr/bin/flatpak', 'run', 'com.parsecgaming.parsec'])
        return
    if action == 'clipboard':
        if not args:
            return subprocess.run(['systemctl', '--user', 'is-enabled', '--quiet',
                                   'openparsec-clipboard.service'], timeout=5).returncode == 0
        if len(args) == 1 and type(args[0]) is bool:
            return command('systemctl', '--user', 'enable' if args[0] else 'disable', '--now',
                           'openparsec-clipboard.service')
    if action == 'journal':
        return command('journalctl', '-u', UNIT, '-b', '-n', '1500', '-o', 'short', '--no-pager')
    if action == 'stats':
        return command('journalctl', '-u', UNIT, '--since=-5s', '-o', 'cat', '--no-pager')
    if action == 'gpu':
        return command('nvidia-smi', '--query-gpu=utilization.encoder,encoder.stats.sessionCount,encoder.stats.averageLatency',
                       '--format=csv,noheader,nounits')
    if action == 'hardware':
        return video.probe()
    if action == 'audio-start':
        audio.ensure()
        return
    if action == 'audio-stop':
        if audio.RUNTIME.exists():
            audio.teardown()
        return
    if action == 'audio-list':
        update, = args
        if update is True:
            audio.apply()
        return sorted({audio.plain(name) for _, name, _ in audio.apps()}), audio.selected()
    if action == 'audio-toggle':
        name, active = args
        if isinstance(name, str) and len(name) <= 512 and type(active) is bool:
            return audio.toggle(name, active)
    raise ValueError('Unknown host operation')


def serve():
    if os.geteuid() == 0 or bridge.SANDBOX:
        sys.exit('The companion requires the native desktop user session.')
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    workers = ThreadPoolExecutor(max_workers=4)
    pending = set()
    last = time.monotonic()

    def respond(invocation, job):
        pending.remove(job)
        try:
            reply = json.dumps(job.result())
            invocation.return_value(GLib.Variant('(s)', (reply,)))
        except Exception as error:
            invocation.return_dbus_error(bridge.INTERFACE + '.Failed', str(error)[:512])

    def handle(_bus, _sender, _path, _iface, method, parameters, invocation):
        nonlocal last
        last = time.monotonic()
        try:
            if method == 'Connect':
                with bridge.connection() as sock:
                    fds = Gio.UnixFDList.new()
                    index = fds.append(sock.fileno())
                    invocation.return_value_with_unix_fd_list(GLib.Variant('(h)', (index,)), fds)
                return
            action, raw = parameters.unpack()
            if len(raw) > 8192 or len(pending) >= 12:
                raise ValueError('Request too large or host busy')
            args = json.loads(raw)
            if not isinstance(args, list):
                raise ValueError('Expected an argument list')
            job = workers.submit(request, action, *args)
            pending.add(job)
            job.add_done_callback(lambda done: GLib.idle_add(respond, invocation, done))
        except Exception as error:
            invocation.return_dbus_error(bridge.INTERFACE + '.Failed', str(error)[:512])

    def idle():
        if not pending and time.monotonic() - last > 60:
            loop.quit()
        return True

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    bus.register_object(bridge.PATH, info.interfaces[0], handle, None, None)
    Gio.bus_own_name_on_connection(bus, bridge.NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                   None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(30, idle)
    loop.run()
    workers.shutdown()


if __name__ == '__main__':
    serve()
