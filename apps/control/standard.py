"""In-sandbox worker. No native service, host subprocess or system bus needed."""
from collections import deque
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import threading
import tempfile

from gi.repository import GLib
import audio
import backends
import bridge
import control
import displays
import host_setup
import portal
import portal_input

APP = 'io.github.DuncanTPerkins.OpenParsec'
DAEMON = '/app/bin/open-parsecd'
LOGIN = Path(__file__).with_name('login.py')
SECRET_ERRORS = (GLib.Error, ValueError, ImportError, OSError)
DEFAULT_STREAM = dict(fps=0, bitrate=40)


def keyring(operation, token=None):
    # libsecret's Flatpak backend encrypts the private collection with a key
    # from org.freedesktop.portal.Secret. Never fall back to a plaintext file.
    import gi
    gi.require_version('Secret', '1')
    from gi.repository import Secret
    schema = Secret.Schema.new(APP + '.Session', Secret.SchemaFlags.NONE,
                               {'profile': Secret.SchemaAttributeType.STRING})
    attrs = {'profile': 'standard'}
    if operation == 'lookup':
        return Secret.password_lookup_sync(schema, attrs, None)
    if operation == 'store':
        return Secret.password_store_sync(schema, attrs, Secret.COLLECTION_DEFAULT,
                                          'Parallax hosting', token, None)
    if operation == 'clear':
        return Secret.password_clear_sync(schema, attrs, None)
    raise ValueError('Unknown session operation')


def authenticate():
    import login
    parent, child = socket.socketpair()
    with parent, child:
        subprocess.run([sys.executable, '-B', str(LOGIN), '--standard-fd', str(child.fileno())],
                       stdin=subprocess.DEVNULL, pass_fds=(child.fileno(),), check=True, timeout=600)
        child.close()
        with parent.makefile('rb') as stream:
            return login.valid_token(stream.read(login.MAX_TOKEN + 1).decode('ascii'))


def settings(config):
    return control.checked(dict(config, owner_uid=os.getuid(), portal_capture=True, dual=False,
                                max_guests=1, output='', output2='', audio_backend='pulse',
                                hdr_tonemap=False, full_range=False))


def _read_config(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 65536:
        raise PermissionError('Expected a small, user-owned settings file.')
    try:
        value = json.loads(path.read_text())
    except RecursionError as error:
        raise ValueError('Invalid settings structure.') from error
    if isinstance(value, dict) and 'second_output' in value:
        value.setdefault('output2', value.pop('second_output'))
    return settings(control.checked(value))


def has_backup(directory):
    try:
        _read_config(directory / 'standard' / 'settings.backup.json')
        return True
    except (OSError, ValueError):
        return False


def recover_settings(directory, backup=False):
    folder = directory / 'standard'
    value = _read_config(folder / 'settings.backup.json') if backup else settings(DEFAULT_STREAM)
    # Recovery must survive an app restart without enabling automatic hosting.
    control.atomic(folder / 'review-settings', '')
    original = folder / 'settings.json'
    if original.is_file() and not original.is_symlink():
        fd, _ = tempfile.mkstemp(dir=folder, prefix='settings-original-', suffix='.json')
        with os.fdopen(fd, 'wb') as copy, original.open('rb') as source:
            shutil.copyfileobj(source, copy)
    return control.save(folder, value)


def worker_command(config):
    # Reuse exactly the validated launch policy used by the system service.
    values = dict(line.split('=', 1) for line in control.environment(settings(config)).splitlines()
                  if line and not line.startswith('#'))
    values.pop('PULSE_SERVER')  # use the Flatpak PulseAudio socket
    argv = [DAEMON, *shlex.split(json.loads(values.pop('LOWLATD_ARGS')))]
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('KESSEL_', 'LOWLAT_', 'OPEN_PARSEC_')) and k != 'CREDENTIALS_DIRECTORY'}
    # The worker uses headless Vulkan. An inherited game overlay can crash
    # when its devices close during a codec change.
    env.pop('MANGOHUD', None)
    if env.get('LIBVA_DRIVER_NAME') == 'nvidia':
        env.pop('LIBVA_DRIVER_NAME')
    env.update(values, OPEN_PARSEC_STANDARD='1', OPEN_PARSEC_RUNTIME_DIR=os.environ['OPEN_PARSEC_RUNTIME_DIR'])
    return argv, env


class Host:
    def __init__(self, directory, on_interrupted=None):
        self.on_interrupted = on_interrupted
        self.directory = directory / 'standard'
        self.runtime = Path(os.environ['XDG_RUNTIME_DIR']) / 'app' / APP / 'host'
        self.runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.runtime.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError('Insecure runtime directory')
        os.environ.update(OPEN_PARSEC_STANDARD='1', OPEN_PARSEC_RUNTIME_DIR=str(self.runtime))
        self.process = self.token = None
        self.saved = False
        self.logs = deque(maxlen=1500)
        self.lock = threading.RLock()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not os.access(self.directory, os.R_OK | os.W_OK | os.X_OK):
            raise PermissionError('The host settings folder must be readable and writable.')
        self.needs_review = (self.directory / 'review-settings').exists()
        self.block_restore = self.directory / 'signed-out'
        try:
            self.config = _read_config(self.directory / 'settings.json')
        except FileNotFoundError:
            self.config = settings(DEFAULT_STREAM)
        audio.RUNTIME = self.runtime / 'audio.json'

    def restore(self):
        # A setup refresh must never replace a session-only sign-in with an
        # older keyring entry. Only a successful explicit login re-arms it.
        if self.token or self.block_restore.exists():
            return
        try:
            import login
            token = keyring('lookup')
            if token:
                self.token = login.valid_token(token)
                self.saved = True
        except SECRET_ERRORS:
            self.saved = False

    def _login(self):
        token = authenticate()
        running = self.active()
        control.atomic(self.block_restore, '')
        self.stop()
        portal.forget()
        self.token = token
        self.saved = False
        try:
            if keyring('store', token):
                self.block_restore.unlink(missing_ok=True)
                self.saved = True
        except SECRET_ERRORS:
            pass
        if not self.saved:
            try:
                keyring('clear')
            except SECRET_ERRORS:
                pass
        if running:
            self.start()
        return self.saved

    def _logout(self):
        token, self.token = self.token, None
        self.saved = False
        blocked = local = remote = False
        try:
            control.atomic(self.block_restore, '')
            blocked = True
        except OSError:
            pass
        self.stop()
        try:
            portal.forget()
            local = True
        except OSError:
            pass
        try:
            cleared = keyring('clear') or not keyring('lookup')
            local = local and cleared
            blocked = blocked or cleared
        except SECRET_ERRORS:
            local = False
        if token:
            try:
                import login
                login.call('DELETE', '/auth/sessions', token=token)
                remote = True
            except SECRET_ERRORS:
                pass
        return dict(local=local, remote=remote, blocked=blocked)

    def _apply(self, value):
        if not isinstance(value, dict):
            raise ValueError('Expected a settings object.')
        previous = self.config
        updated = settings(previous | value)
        running = self.active()
        previous_worker = self.process
        control.atomic(self.directory / 'settings.backup.json', json.dumps(previous))
        # The two files and the worker replacement are not one atomic action.
        # On a crash or failed disk rollback, require access review on launch.
        control.atomic(self.directory / 'review-settings', '')
        try:
            self.config = control.save(self.directory, updated)
            if running:
                self.stop()
                self.start()
            self._approve()
        except Exception as error:
            if running and self.process is not previous_worker and self.active():
                self.stop()
            self.config = previous
            failures = []
            try:
                control.save(self.directory, previous)
                if not self.needs_review:
                    self._approve()
            except (OSError, ValueError) as restore_error:
                failures.append(f'Could not restore the settings file ({restore_error}).')
            if running and not self.active():
                try:
                    self.start()
                except Exception as restart_error:
                    failures.append(f'Previous worker could not restart ({restart_error}).')
            result = ' '.join(failures) or ('Previous settings and hosting restored.' if running
                                            else 'Previous settings restored. Hosting remains stopped.')
            raise OSError(f'{error}. {result}') from error

    def _approve(self):
        (self.directory / 'review-settings').unlink(missing_ok=True)
        self.needs_review = False

    def active(self):
        return self.process is not None and self.process.poll() is None

    def health(self):
        return dict(kind='standard', version=host_setup.VERSION, files=Path(DAEMON).is_file(),
                    running=self.active(), saved=self.saved, signed_in=bool(self.token),
                    audio=Path(os.environ.get('PULSE_SERVER', '').removeprefix('unix:') or
                               str(Path(os.environ.get('XDG_RUNTIME_DIR', '')) / 'pulse/native')).is_socket(),
                    portal='portal-capture' in portal.capabilities(), sharing=portal.status()['active'])

    def _read(self, stream):
        with stream:
            for line in stream:
                self.logs.append(line[:2048].decode('utf-8', 'replace'))

    def _watch(self, process):
        process.wait()
        with self.lock:
            if self.process is process:
                self.stop()

    def start(self):
        if self.needs_review:
            raise ValueError('Review access settings before starting hosting.')
        if self.active():
            return
        if self.process:
            self.stop()
        if not self.token:
            raise ValueError('Sign in to Parsec first.')
        try:
            native_active = bridge.native('active', timeout=5)
        except OSError as error:
            if str(error) != bridge.MISSING:
                raise
            native_active = False
        if native_active:
            raise ValueError('The system service is already hosting. Open Settings → Hosting to connect to it.')
        argv, env = worker_command(self.config)
        self.process = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        threading.Thread(target=self._read, args=(self.process.stdout,), daemon=True).start()
        try:
            portal_input.standard_worker(self.process.pid)
            self.process.stdin.write(self.token.encode('ascii') + b'\n')
            self.process.stdin.flush()
            try:
                self.process.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                threading.Thread(target=self._watch, args=(self.process,), daemon=True).start()
                return
            raise OSError('Hosting exited during startup. See Log for details.')
        except Exception:
            self.stop()
            raise

    def stop(self):
        portal.stop()
        process, self.process = self.process, None
        portal_input.standard_worker(None)
        if process:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        audio.stop(self.logs.append)

    def request(self, action, *args):
        if action == 'describe':
            info = backends.describe()
            info.update(display='Desktop portal', capture='PipeWire', color='SDR',
                        input='RemoteDesktop' if 'portal-input' in portal.capabilities() else '',
                        audio='PulseAudio')
            features = [f for f in backends.features(info) if f not in ('hdr-tonemap', 'display-modes')]
            return dict(major=bridge.API_MAJOR, minor=bridge.API_MINOR, version=host_setup.VERSION,
                        features=features + ['portal-video', 'portal-multi'], backends=info)
        if action == 'setup':
            with self.lock:
                self.restore()
                return self.config, True, displays.PLASMA
        if action == 'active':
            return self.active()
        if action in ('stats', 'journal'):
            return ''.join(self.logs.copy())
        if action in ('displays', 'ports'):
            return []
        if action == 'clipboard':
            return False
        if action in ('audio-list', 'audio-toggle', 'audio-start', 'audio-stop'):
            from companion import mixer
            with self.lock:
                return mixer(self.config, self.active, action, args, portal.status)
        if action in ('gpu', 'hardware'):
            from companion import request
            return request(action, *args)
        if action == 'portal-status':
            return portal.status()
        with self.lock:
            return self._change(action, args)

    def _change(self, action, args):
        if action in ('login', 'setup-login'):
            return self._login()
        if action == 'logout':
            return self._logout()
        if action == 'approve-settings' and not args:
            return self._approve()
        if action == 'service' and args[0] in ('start', 'stop', 'restart'):
            if args[0] != 'start':
                self.stop()
            if args[0] != 'stop':
                self.start()
            return
        if action == 'apply':
            return self._apply(args[0])
        if action == 'portal-select' and len(args) == 2 and self.active():
            return portal.choose(*args)
        if action in ('portal-stop', 'portal-forget'):
            result = portal.stop() if action == 'portal-stop' else portal.forget()
            audio.stop(self.logs.append)
            return result
        if action in ('portal-start', 'portal-resume') and self.active():
            method = portal.start if action == 'portal-start' else portal.resume
            return method(*args, fps=self.config['fps'], encoder=self.config['encoder'],
                          fps2=self.config['fps2'], on_interrupted=self.on_interrupted)
        raise ValueError('This feature requires the system service.')


def autostart(enable):
    """Request a desktop-managed login entry for this Flatpak only."""
    from gi.repository import Gio
    import secrets
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    token = 'openparsec_' + secrets.token_hex(16)
    sender = bus.get_unique_name()[1:].replace('.', '_')
    expected = f'{portal.PATH}/request/{sender}/{token}'
    done = threading.Event()
    reply = []

    def received(_bus, _sender, _path, _iface, _signal, params, *_):
        reply.append(params.unpack())
        done.set()

    signal = bus.signal_subscribe(portal.DESKTOP, portal.REQUEST, 'Response', expected, None,
                                  Gio.DBusSignalFlags.NONE, received)
    try:
        options = {'handle_token': GLib.Variant('s', token),
                   'autostart': GLib.Variant('b', enable),
                   'reason': GLib.Variant('s', 'Start Parallax hosting when you sign in.'),
                   'commandline': GLib.Variant('as', ['open-parsec-panel', '--background'])}
        path, = bus.call_sync(portal.DESKTOP, portal.PATH, 'org.freedesktop.portal.Background',
                              'RequestBackground', GLib.Variant('(sa{sv})', ('', options)),
                              GLib.VariantType.new('(o)'), Gio.DBusCallFlags.NONE, 5000, None).unpack()
        if path != expected or not done.wait(120):
            portal._close(bus, path, portal.REQUEST)
            raise ValueError('Desktop did not confirm the startup change.')
        code, result = reply[0]
        if code or result.get('autostart') != enable or (enable and not result.get('background')):
            raise ValueError('The desktop declined background hosting.')
        return enable
    finally:
        bus.signal_unsubscribe(signal)
