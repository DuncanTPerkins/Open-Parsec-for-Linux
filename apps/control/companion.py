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
try:
    from gi.repository import GioUnix
except ImportError:
    GioUnix = Gio
if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio
import backends
import bridge
import control
import displays
import video
import host_setup
import portal_restore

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


def direct_settings(previous):
    # Keep the previous access list available for manual recovery, but do
    # not grant those clients unattended access on a new capture path.
    control.atomic(DIR / 'before-direct.json', json.dumps(previous, indent=2) + '\n')
    return dict(previous, portal_capture=False, allow_guests=False,
                trusted_users=[], dual=False, max_guests=1)


def configure_host(action, mode, preferences=None):
    if action not in host_setup.ACTIONS or mode not in host_setup.MODES or not CONFIGURE.is_file():
        raise ValueError('Invalid setup operation.')
    info = host_setup.inspect_host()
    if info['kind'] not in host_setup.PACKAGED or (action != 'uninstall' and info['blocked']):
        raise ValueError(info['blocked'] or 'Install the distribution package first.')
    removing = action == 'uninstall'
    previous = control.load(DIR) if not removing else None
    created = not (DIR / 'settings.json').exists()
    if not removing:
        if previous.get('portal_capture') and preferences is None:
            raise ValueError('Set up direct capture before enabling hosting.')
        if preferences is not None:
            if info.get('service') not in ('inactive', 'failed'):
                raise ValueError('Stop hosting before configuring direct capture.')
            # Prefer existing native settings, even if the Flatpak has an
            # older copy. A portal guest grant does not cover direct control.
            if created:
                config = control.checked(preferences)
            elif previous.get('portal_capture'):
                config = direct_settings(previous)
            else:
                config = previous
        else:
            config = previous
        control.save(DIR, config)
    try:
        result = command('/usr/bin/pkexec', '--disable-internal-agent', str(CONFIGURE),
                         'uninstall' if removing else mode, timeout=550)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        if not removing:
            if created:
                for filename in ('settings.json', 'settings.env'):
                    (DIR / filename).unlink(missing_ok=True)
            else:
                control.save(DIR, previous)
        raise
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


def mixer(config, active, action, args, grant_status=None):
    """Only the applied source of a running, audio-authorized host may route apps."""
    if action == 'audio-stop' and not args:
        return audio.stop()
    if action == 'audio-start' and not args:
        update = True
    elif action == 'audio-list' and len(args) == 1 and type(args[0]) is bool:
        update = args[0]
    elif (action == 'audio-toggle' and len(args) == 2 and isinstance(args[0], str)
          and 0 < len(args[0]) <= 512 and type(args[1]) is bool):
        audio.toggle(*args)
        update = True
    else:
        raise ValueError('Invalid mixer operation.')
    if update:
        allowed = config['audio_device'] == audio.MONITOR and active()
        if allowed and config.get('portal_capture'):
            grant = grant_status() if grant_status else {}
            allowed = grant.get('active') and grant.get('audio')
        if allowed:
            # Recheck the physical sink and any late-starting applications.
            audio.ensure()
        else:
            audio.stop()
            if action == 'audio-start':
                raise ValueError('Apply selected application audio and enable audio sharing first.')
    if action == 'audio-list':
        return sorted({audio.plain(name) for _, name, _ in audio.apps()}), audio.selected()


def client_command():
    if os.access('/usr/bin/parsecd', os.X_OK):
        return ['/usr/bin/parsecd']
    if os.access('/usr/bin/flatpak', os.X_OK):
        try:
            if GioUnix.DesktopAppInfo.new('com.parsecgaming.parsec.desktop'):
                return ['/usr/bin/flatpak', 'run', 'com.parsecgaming.parsec']
        except (TypeError, GLib.Error):
            # PyGObject can raise TypeError on a missing desktop entry.
            pass
    return None


def request(action, *args):
    # Only explicit operations. No externally supplied commands, paths, units
    # or authentication material. The privileged helper validates settings again.
    if action == 'describe' and not args:
        info = backends.describe()
        if client_command():
            info['client'] = 'Parsec'
        return dict(major=bridge.API_MAJOR, minor=bridge.API_MINOR, version=host_setup.VERSION,
                    features=backends.features(info) + ['direct-setup'] +
                    (['managed-setup'] if CONFIGURE.is_file() else []), backends=info)
    if action == 'inspect-host' and not args:
        return host_setup.inspect_host()
    if action == 'configure-direct' and len(args) == 2:
        mode, preferences = args
        if (mode not in host_setup.MODES or not isinstance(preferences, dict)
                or set(preferences) - set(control.IMPORT_KEYS)):
            raise ValueError('Invalid direct capture settings.')
        control.checked(preferences)
        with apply_lock:
            if CONFIGURE.is_file():
                return configure_host('install', mode, preferences)
            # Archive installations already have a service. Conversion must
            # neither start it nor change its startup policy.
            previous = control.load(DIR)
            if not previous.get('portal_capture') or request('active'):
                raise ValueError('Stop the existing host before changing capture.')
            try:
                control.save(DIR, direct_settings(previous))
                command('/usr/bin/pkexec', HELPER, 'apply-if-running', timeout=300)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                control.save(DIR, previous)
                raise
            return dict(signed_in=bool(host_setup.inspect_host().get('sealed')), running=False)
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
    if action.startswith('portal-'):
        raise ValueError('Screen sharing through the desktop portal is no longer supported.')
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
            if config.get('portal_capture') or previous.get('portal_capture'):
                raise ValueError('Set up direct capture before applying settings.')
            if config['owner_uid'] != os.getuid():
                raise ValueError('Invalid owner')
            # The helper restores the installed policy on restart failure.
            try:
                control.save(DIR, config)
                result = command('/usr/bin/pkexec', HELPER, 'apply-if-running' if on_demand() else 'apply', timeout=300)
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                try:
                    control.save(DIR, previous)
                except (OSError, ValueError) as recovery:
                    raise OSError(f'{error}. Could not restore saved settings ({recovery}).') from error
                raise
            if previous['audio_device'] == audio.MONITOR and config['audio_device'] != audio.MONITOR:
                audio.stop(sys.stderr.write)
            return result
    if action == 'service':
        verb, = args
        if verb not in ('start', 'stop', 'restart'):
            raise ValueError('Invalid service action')
        if verb != 'stop':
            if control.load(DIR).get('portal_capture'):
                raise ValueError('Set up direct capture before starting the host.')
            command('systemctl', '--user', 'start', 'open-parsec-session.service')
        command('/usr/bin/pkexec', HELPER, verb, timeout=300)
        if verb in ('stop', 'restart'):
            audio.stop(sys.stderr.write)
        if on_demand() and verb == 'stop':
            command('systemctl', '--user', 'stop', 'open-parsec-session.service')
        return
    if action == 'active':
        return subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], timeout=5).returncode == 0
    if action == 'setup-login' and not args:
        result = command(LOGIN, '--gui', '--no-start', timeout=600)
        portal_restore.forget()
        return result
    if action == 'login' and not args:
        if control.load(DIR).get('portal_capture'):
            raise ValueError('Set up direct capture before signing in.')
        extra = ['--no-start'] if on_demand() and not request('active') else []
        portal_restore.forget()
        return command(LOGIN, '--gui', *extra, timeout=600)
    if action == 'logout' and not args:
        portal_restore.forget()
        result = command('/usr/bin/pkexec', '--disable-internal-agent', LOGIN, '--logout', timeout=300)
        audio.stop(sys.stderr.write)
        return result
    if action == 'client' and not args:
        argv = client_command()
        if not argv:
            raise ValueError('The Parsec client is not installed.')
        subprocess.Popen(argv)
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
    if action in ('audio-start', 'audio-stop', 'audio-list', 'audio-toggle'):
        with apply_lock:
            config = {} if action == 'audio-stop' else control.load(DIR)
            return mixer(config, lambda: request('active'), action, args)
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
        if not pending and not trial.current and time.monotonic() - last > 60:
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
        workers.shutdown()


if __name__ == '__main__':
    serve()
