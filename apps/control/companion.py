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
import backends
import bridge
import control
import displays
import video
import host_setup
import portal

UNIT = 'open-parsecd.service'
DIR = Path.home() / '.config/openparsec'
HELPER = '/usr/lib/open-parsec/openparsec-apply'
if not Path(HELPER).is_file():
    HELPER = '/usr/local/libexec/openparsec-apply'
LOGIN = '/usr/bin/open-parsec-login' if Path('/usr/bin/open-parsec-login').is_file() else '/usr/local/bin/open-parsec-login'
XML = f"""<node><interface name="{bridge.INTERFACE}">
    <method name="Describe">
        <arg type="u" direction="out" name="major"/>
        <arg type="u" direction="out" name="minor"/>
        <arg type="s" direction="out" name="release"/>
        <arg type="as" direction="out" name="features"/>
        <arg type="a{{ss}}" direction="out" name="backends"/>
    </method>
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
apply_lock = threading.Lock()


CONFIGURE = Path('/usr/lib/open-parsec/openparsec-configure')


def configure_host(action, mode):
    if action not in host_setup.ACTIONS or mode not in host_setup.MODES or not CONFIGURE.is_file():
        raise ValueError('Invalid setup operation.')
    info = host_setup.inspect_host()
    if info['kind'] not in host_setup.PACKAGED or (action != 'uninstall' and info['blocked']):
        raise ValueError(info['blocked'] or 'Install the distribution package first.')
    removing = action == 'uninstall'
    if not removing:
        control.save(DIR, control.load(DIR))
    result = command('/usr/bin/pkexec', '--disable-internal-agent', str(CONFIGURE),
                     'uninstall' if removing else mode, timeout=550)
    portal.stop()
    marker = DIR / 'on-demand'
    if mode == 'on-demand' and not removing:
        control.atomic(marker, '')
    else:
        marker.unlink(missing_ok=True)
    command('systemctl', '--user', 'daemon-reload')
    if removing:
        subprocess.run(['systemctl', '--user', 'stop', host_setup.SESSION, host_setup.CLIP],
                       check=False, timeout=20)
    else:
        # The host and session are started together after signing in.
        if mode == 'boot':
            command('systemctl', '--user', 'enable', host_setup.SESSION)
        else:
            command('systemctl', '--user', 'disable', '--now', host_setup.SESSION)
    return dict(signed_in='signed-in' in result.splitlines(), running=False)


def request(action, *args):
    # Only explicit operations. No externally supplied commands, paths, units
    # or authentication material. The privileged helper validates settings again.
    if action == 'describe' and not args:
        info = backends.describe()
        return dict(major=bridge.API_MAJOR, minor=bridge.API_MINOR, version=host_setup.VERSION,
                    features=backends.features(info) + ['portal-video', 'portal-multi'] +
                    (['managed-setup'] if CONFIGURE.is_file() else []), backends=info)
    if action == 'inspect-host' and not args:
        return host_setup.inspect_host()
    if action == 'configure-host' and len(args) == 2:
        with apply_lock:
            return configure_host(*args)
    if action == 'version' and not args:
        return host_setup.VERSION
    if action == 'setup' and args in ((), (1,)):
        config = control.load(DIR)
        if not args:
            # Keep pre-Describe panels usable without letting their old defaults
            # overwrite new fields when they submit changes.
            for key in ('require_approval', 'trusted_users', 'audio_backend', 'portal_capture'):
                config.pop(key, None)
        return config, on_demand(), displays.PLASMA
    if action == 'portal-status' and not args:
        return portal.status()
    if action == 'portal-select' and len(args) == 2:
        return portal.choose(*args)
    if action == 'portal-forget' and not args:
        return portal.forget()
    if ((action == 'portal-start' and len(args) <= 4) or (action == 'portal-resume' and not args)):
        config = control.load(DIR)
        if not config.get('portal_capture'):
            raise ValueError('Apply portal capture before sharing.')
        method = portal.start if action == 'portal-start' else portal.resume
        return method(*args, fps=config['fps'], encoder=config['encoder'], fps2=config['fps2'])
    if action == 'portal-stop' and not args:
        return portal.stop()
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
        # A version 1.0 panel doesn't know the admission fields. Never let a
        # partial update disable an existing approval policy.
        with apply_lock:
            previous = control.load(DIR)
            config = control.checked(previous | config if isinstance(config, dict) else config)
            if config['owner_uid'] != os.getuid():
                raise ValueError('Invalid owner')
            portal.stop()
            try:
                control.save(DIR, config)
                return command('/usr/bin/pkexec', HELPER, 'apply-if-running' if on_demand() else 'apply', timeout=300)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                # Cancelling authentication must not leave an unapplied
                # approval policy visible as the saved configuration.
                control.save(DIR, previous)
                raise
    if action == 'service':
        verb, = args
        if verb not in ('start', 'stop', 'restart'):
            raise ValueError('Invalid service action')
        if verb in ('stop', 'restart'):
            portal.stop()
        if verb != 'stop':
            command('systemctl', '--user', 'start', 'open-parsec-session.service')
        command('/usr/bin/pkexec', HELPER, verb, timeout=300)
        if on_demand() and verb == 'stop':
            command('systemctl', '--user', 'stop', 'open-parsec-session.service')
        return
    if action == 'active':
        return subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], timeout=5).returncode == 0
    if action == 'setup-login' and not args:
        result = command(LOGIN, '--gui', '--no-start', timeout=600)
        portal.forget()
        return result
    if action == 'login' and not args:
        extra = ['--no-start'] if on_demand() and not request('active') else []
        portal.forget()
        return command(LOGIN, '--gui', *extra, timeout=600)
    if action == 'logout' and not args:
        portal.forget()
        return command('/usr/bin/pkexec', '--disable-internal-agent', LOGIN, '--logout', timeout=300)
    if action == 'client' and not args:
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
            if method == 'Describe':
                info = request('describe')
                invocation.return_value(GLib.Variant('(uusasa{ss})', (
                    info['major'], info['minor'], info['version'], info['features'], info['backends'])))
                return
            if method == 'Connect':
                with bridge.connection(agent=True) as sock:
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
        sharing = portal.status()
        if not pending and not trial.current and not (sharing['active'] or sharing.get('choices')) and time.monotonic() - last > 60:
            loop.quit()
        return True

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    bus.register_object(bridge.PATH, info.interfaces[0], handle, None, None)
    Gio.bus_own_name_on_connection(bus, bridge.NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                   None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(30, idle)
    try:
        loop.run()
    finally:
        portal.stop()
        workers.shutdown()


if __name__ == '__main__':
    serve()
