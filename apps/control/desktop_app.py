#!/usr/bin/python3
"""Parallax Qt Quick desktop panel. Host operations run outside the GUI thread."""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

import telemetry

HERE = Path(__file__).resolve().parent
# Ubuntu installations without distribution PySide6 use the pinned private runtime.
if HERE in (Path('/opt/open-parsec/apps/control'), Path('/usr/lib/open-parsec/apps/control')) and (HERE.parents[1] / 'qt').is_dir():
    sys.path.insert(0, str(HERE.parents[1] / 'qt'))

from PySide6.QtCore import QObject, Property, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from gi.repository import Gio, GLib

import audio, bridge, control, displays, host_page, host_setup, i18n, system
from bridge import SANDBOX
from host_channel import Channel
from i18n import _
from qt_theme import Appearance
from tray import Tray

if bridge.USE_AGENT:
    def host(action, *args):
        return bridge.call(action, *args, timeout=610 if action in (
            'apply', 'service', 'setup-login', 'login', 'logout', 'hardware', 'portal-start', 'portal-resume', 'portal-select') else 20)
else:
    from companion import request as host

LOGO = HERE / 'assets' / 'openparsec.svg'
HELPER = next((p for p in ('/usr/lib/open-parsec/openparsec-apply', '/usr/local/libexec/openparsec-apply')
               if Path(p).exists()), '/usr/local/libexec/openparsec-apply')

APP_ID = 'io.github.DuncanTPerkins.OpenParsec' if SANDBOX else 'org.openparsec.Desktop'
PROFILE_KEYS = ('fps', 'fps2', 'bitrate', 'bitrate2', 'codec', 'codec2', 'dual')
BUILTIN = {
    'Gaming': {'fps': 0, 'fps2': 0, 'bitrate': 50, 'bitrate2': 15, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
    'Desktop': {'fps': 60, 'fps2': 60, 'bitrate': 20, 'bitrate2': 10, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
    'Weak connection': {'fps': 60, 'fps2': 30, 'bitrate': 8, 'bitrate2': 4, 'codec': 'hevc', 'codec2': 'h264', 'dual': False},
    'Single screen': {'fps': 0, 'fps2': 60, 'bitrate': 30, 'bitrate2': 15, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
}


def display_state():
    # Qt Wayland supplies an unnamed placeholder when all outputs disappear.
    wayland = QApplication.platformName().startswith('wayland')
    outputs = tuple((s.name(), s.geometry().getRect()) for s in QApplication.screens()
                    if not s.geometry().isEmpty() and (s.name() or not wayland))
    # A Qt timeout queued before suspend can arrive before screenAdded on wake.
    suspended = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
    return outputs, suspended


def fps_text(value):
    return _('Native') if value == 0 else f'{value} FPS'


def codec_text(value):
    return 'HEVC' if value == 'hevc' else 'H.264'


def mode_text(mode):
    if not mode:
        return '—'
    return f"{mode['width']} × {mode['height']}  ·  {round(mode['refresh'])} Hz" + ('  ·  VRR' if mode['vrr'] else '')


class Stats:
    """GPU counters and the legacy journal fallback for pre-0.3 hosts."""
    GUEST = re.compile(r'guest: attempt=\S+ .*?\bcodec=(\w+) mbps=([\d.]+).*?\bencode_ms=([\d.]+).*?\bsrtt=([\d.]+)')
    SECOND = re.compile(r'dual: video 1 .*?\bmbps=([\d.]+)')

    @classmethod
    def sample(cls, legacy=True, gpu=True):
        result = {}
        try:
            lines = host('stats').splitlines() if legacy else []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            lines = []
        for line in lines:
            if match := cls.GUEST.search(line):
                result.update(mbps=float(match[2]), encode_ms=float(match[3]), rtt=float(match[4]))
            elif match := cls.SECOND.search(line):
                result['mbps2'] = float(match[1])
        if not gpu:
            return result
        try:
            out = host('gpu').strip()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            out = ''
        # Some drivers expose utilisation but omit latency. Prefer an active GPU.
        rows = [[p.strip() for p in line.split(',')] for line in out.splitlines()]
        samples = [row for row in rows if len(row) == 3 and row[0].isdigit()]
        if samples:
            load, sessions, latency = max(samples, key=lambda row: int(row[0]))
            result['nvenc'] = int(load)
            if sessions.isdigit():
                result['sessions'] = int(sessions)
            if latency.isdigit():
                result['nvenc_ms'] = int(latency) / 1000
        return result


class Panel(QObject):
    """Separate change signals keep live telemetry from resetting editable controls."""
    liveChanged = Signal()
    sessionsChanged = Signal()
    historyChanged = Signal()
    configChanged = Signal()
    outputsChanged = Signal()
    profilesChanged = Signal()
    audioChanged = Signal()
    logChanged = Signal()
    uiChanged = Signal()
    pageRequested = Signal(str)
    modeRequested = Signal(str)
    focusRequested = Signal()
    finished = Signal(object, object, object)
    received = Signal(bool, dict)
    shareInterrupted = Signal()
    quitRequested = Signal()
    switchRequested = Signal(str)
    restartRequested = Signal()
    stopRequested = Signal()
    quitRequestedByUser = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.directory = Path(GLib.get_user_config_dir()) / 'openparsec'
        mode = i18n.saved('hosting_mode') if SANDBOX else 'enhanced'
        self.resume_pending = False
        self.portal_epoch = 0
        self.connection_epoch = 0
        self.wait_for_reconnect = None
        self.restore_timeout = QTimer(self, singleShot=True, interval=15000)
        self.restore_timeout.timeout.connect(self.finish_restore_wait)
        self.display_timer = QTimer(self, singleShot=True, interval=2000)
        self.display_timer.timeout.connect(self.displays_settled)
        app = QApplication.instance()
        app.screenAdded.connect(self.display_changed)
        app.screenRemoved.connect(self.display_changed)
        self.timings = telemetry.RecentTimings()
        self.percentiles = {}
        self.last_mode_error = ''
        self.recovery_after = 0
        self.last_share_size = None
        self.share_on_connect = None
        self.start_timeout = QTimer(self, singleShot=True, interval=15000)
        self.start_timeout.timeout.connect(self.finish_share_start)
        self.share_draft = {}
        requested = i18n.saved('share_' + (mode or ''))
        close_to_tray = i18n.saved('close_to_tray')
        self.ui = dict(trayAvailable=False, minimizeToTray=i18n.saved('minimize_to_tray') is True,
                       closeToTray=close_to_tray if type(close_to_tray) is bool else not SANDBOX,
                       mode=mode or '', standard=mode == 'standard', installer={}, checking=False,
                       background=i18n.saved('start_at_login') is True, remembered=False, restoring=False, waitingDisplays=False,
                       paused=i18n.saved('paused_' + (mode or '')) is True, recovery=False, backup=False,
                       needsReview=False, restoreFailure='', choices=[], portalScreens=[], requested=requested if isinstance(requested, dict) else {},
                       source='', sharedClipboard=False, waitingInstall=False, folder=False,
                       sandbox=SANDBOX, version=host_setup.VERSION, language=i18n.LANGUAGE,
                       features=[], backends={}, sharing=False, remoteInput=False, sharedAudio=False, api='', hostVersion='', busy='', message='', step=i18n.saved('host_step') if SANDBOX else '',
                       available=False, loaded=False, upgrade=False, health={}, checks=[],
                       hardware='', clipboard=False, plasma=displays.PLASMA, onDemand=False,
                       wifi=None, update='', installed='', systemHelper=system.HELPER.exists(),
                       canApply=Path(HELPER).exists(), passwordFree=False)
        self.applied = dict(control.DEFAULT)
        self.config = dict(self.applied)
        self.outputs = []
        self.streams = []
        self.mode_trial = None
        self.health_tick = 0
        self.active_jobs = set()
        self.online = False
        self.channel = None
        self.state = {}
        self.metrics = {}
        self.history = telemetry.History(self.directory / 'connections.json')
        self.gpu = {}
        self.names = {}
        self.seen_state = False
        self.apps = []
        self.log = ''
        self.page = 'home'
        self.visible = False
        self.follow = False
        self.notifier = None
        self.tray = None
        self.uiChanged.connect(self.readinessChanged)
        self.liveChanged.connect(self.readinessChanged)
        self.configChanged.connect(self.readinessChanged)
        self.finished.connect(self.complete, Qt.QueuedConnection)
        self.received.connect(self.render, Qt.QueuedConnection)
        self.shareInterrupted.connect(self.refresh_portal, Qt.QueuedConnection)
        self.timer(2000, self.sample)
        self.timer(5000, self.watch)
        self.timer(3000, lambda: self.refresh_log() if self.visible and self.page == 'journal' and self.follow else None)

    def timer(self, delay, callback):
        timer = QTimer(self, interval=delay)
        timer.timeout.connect(callback)
        timer.start()

    def job(self, key, work, callback, busy='', failed=None):
        if key in self.active_jobs or (busy and self.ui['busy']):
            return
        self.active_jobs.add(key)
        if busy:
            self.update(busy=busy, message='')

        def run():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, str(exc) or type(exc).__name__
            try:
                self.finished.emit((key, callback, failed, busy), result, error)
            except RuntimeError:
                pass  # Window closed while a read was pending.
        threading.Thread(target=run, daemon=True, name=key).start()

    @Slot(object, object, object)
    def complete(self, task, result, error):
        key, callback, failed, busy = task
        self.active_jobs.discard(key)
        if busy:
            self.update(busy='')
        try:
            if error:
                (failed or self.tell)(error)
            else:
                callback(result)
        except (ValueError, OSError, KeyError, TypeError, GLib.Error) as exc:
            self.tell(str(exc))

    def update(self, **changes):
        self.ui.update(changes)
        self.uiChanged.emit()

    def tell(self, message):
        self.update(message=str(message))

    @Property('QVariantMap', notify=uiChanged)
    def status(self):
        return self.ui

    @Property('QVariantMap', notify=configChanged)
    def settings(self):
        return self.config

    @Property('QVariantMap', notify=configChanged)
    def activeSettings(self):
        return self.applied

    @Slot()
    def dismiss(self):
        self.tell('')

    @Property(bool, notify=configChanged)
    def dirty(self):
        return self.config != self.applied

    @Property('QVariantList', notify=outputsChanged)
    def monitors(self):
        return self.outputs

    @Property('QVariantList', notify=outputsChanged)
    def screens(self):
        return self.streams

    @Property('QVariantList', notify=audioChanged)
    def applications(self):
        return self.apps

    @Property(str, notify=logChanged)
    def journal(self):
        return self.log

    readinessChanged = Signal()

    @Property('QVariantMap', notify=readinessChanged)
    def access(self):
        return host_page.readiness(self.ui, self.live, self.applied, self.dirty)

    @Property('QStringList', notify=readinessChanged)
    def issues(self):
        return self.access['issues']

    @Property('QVariantMap', notify=uiChanged)
    def shareOptions(self):
        wizard = self.ui['sandbox'] and self.ui['step'] in ('start', 'verify')
        choices = dict(input=wizard, audio=False, remember=wizard or self.ui['remembered'], clipboard=False)
        choices.update(self.ui['requested'])
        choices.update(self.share_draft)
        features = self.ui['features']
        remote = bool(choices['input'] and 'portal-input' in features)
        return dict(input=remote, audio=bool(choices['audio']),
                    remember=bool(choices['remember'] and 'portal-restore' in features),
                    clipboard=bool(remote and choices['clipboard'] and 'portal-clipboard' in features))

    @Slot(str, bool)
    def setShareOption(self, name, value):
        if not self.ui['busy'] and name in ('input', 'audio', 'remember', 'clipboard'):
            self.share_draft[name] = value
            self.uiChanged.emit()

    @Property('QVariantMap', notify=liveChanged)
    def live(self):
        direct = not self.applied.get('portal_capture')
        backend = self.state.get('capture_backend', '')
        mismatch = self.online and (
            (not direct and backend != 'portal') or (direct and backend == 'portal')
            or bool(self.applied.get('require_approval')) != bool(self.state.get('approval_required')))
        return dict(online=self.online, signaling=self.state.get('signaling', ''),
                    pending=self.pending, percentiles=self.percentiles, portal=backend == 'portal', policyMismatch=mismatch,
                    structured=self.state.get('telemetry', {}).get('version') == 1, guests=self.state.get('guests', []),
                    clipboard=self.state.get('clipboard_ready', False), stats=self.metrics,
                    hostname=socket.gethostname() if self.applied['name'] in ('Open Parsec', control.DEFAULT['name'])
                    else self.applied['name'],
                    feeds=[self.state, self.state.get('secondary') or {}])

    @Property('QVariantList', notify=historyChanged)
    def events(self):
        return list(reversed(self.history.items))

    @Property('QVariantList', notify=sessionsChanged)
    def guests(self):
        return self.state.get('guests', [])

    @Property('QVariantList', notify=sessionsChanged)
    def pending(self):
        return self.state.get('pending', [])

    @Slot()
    def clearHistory(self):
        try:
            self.history.clear()
        except OSError as error:
            self.tell(error)
        self.historyChanged.emit()

    @Slot(str, bool)
    def decide(self, ident, allow):
        if any(r['id'] == ident and r['expires_ms'] > time.time() * 1000 for r in self.pending):
            self.request({'approval': {'id': ident, 'allow': allow}})

    @Slot(str, bool)
    def trustAccount(self, account, enable):
        if 'approval' not in self.ui['features'] or 'trusted_users' not in self.config:
            return
        trusted = self.config['trusted_users']
        if enable:
            if account in trusted or not any(g.get('connected') and g.get('account') == account for g in self.guests):
                return
            trusted = [*trusted, account]
        else:
            trusted = [a for a in trusted if a != account]
        try:
            control.checked({'trusted_users': trusted})
        except ValueError as error:
            self.tell(error)
            return
        self.change('trusted_users', trusted)

    @Slot(str, result=str)
    def trText(self, text):
        return _(text)

    def initialize(self):
        if SANDBOX and not self.ui['mode']:
            self.update(loaded=True)
            self.pageRequested.emit('host')
            return
        if self.ui['standard']:
            import standard
            import resource
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            try:
                bridge.standard = standard.Host(self.directory, self.shareInterrupted.emit)
            except (OSError, ValueError, TypeError) as error:
                self.update(loaded=True, available=False, recovery=True, backup=standard.has_backup(self.directory),
                            message=_('Cannot read stream settings: {}').format(error))
                self.focusRequested.emit()
                self.pageRequested.emit('host')
                return
            self.update(needsReview=bridge.standard.needs_review, recovery=False)
        def ready(result):
            config, on_demand, plasma, api = result
            self.applied = dict(config)
            self.config = dict(config)
            displays.PLASMA = plasma
            displays.WLR = api['backends'].get('display') == 'wlr-randr'
            restoring = bool(not self.ui['needsReview'] and not self.ui['paused'] and self.ui['standard'] and self.ui['background'] and not self.ui['step']
                             and bridge.standard.token and config.get('portal_capture')
                             and 'portal-restore' in api['features'])
            self.update(available=True, loaded=True, onDemand=on_demand, plasma=plasma, restoring=restoring,
                        hostVersion=api['version'], features=api['features'], backends=api['backends'],
                        api=f"{api['major']}.{api['minor']}")
            self.configChanged.emit()
            self.profilesChanged.emit()
            self.liveChanged.emit()
            self.refresh_screens()
            self.channel = Channel(self.received.emit)
            self.resume_pending = bool(self.applied.get('portal_capture') and not self.ui['step']
                                       and not self.ui['paused'] and not self.ui['needsReview'])
            if restoring:
                # Wait for worker telemetry before claiming access is missing.
                self.restore_timeout.start()
            else:
                self.refresh_portal()
            self.check_host()
            if self.applied['audio_device'] == audio.MONITOR:
                self.refresh_audio()
            if self.ui['standard']:
                if not bridge.standard.token:
                    self.save_step('login')
                elif self.ui['step'] == 'login':
                    self.save_step('start')
                if self.ui['needsReview']:
                    self.pageRequested.emit('access')
                    self.focusRequested.emit()
                elif self.ui['background'] and bridge.standard.token and not self.ui['step']:
                    self.service('start')
            elif self.ui['step'] == 'install':
                self.save_step('configure' if 'managed-setup' in api['features'] else '')
            if self.ui['step'] and not self.ui['needsReview']:
                self.pageRequested.emit('host')
            if not plasma and not self.ui['standard']:
                self.job('clip', lambda: host('clipboard'), lambda value: self.update(clipboard=value))
            if not SANDBOX:
                self.read_system()
            self.sample()

        def setup():
            api = host('describe')
            if api['major'] != bridge.API_MAJOR:
                raise ValueError(_('The host uses an incompatible API. Update the panel or host.'))
            config, demand, plasma = host('setup', 1) if api['minor'] >= 1 else host('setup')
            return config, demand, plasma, api

        def failed(error):
            self.update(loaded=True, available=False, message='' if error == bridge.MISSING else error)
            self.pageRequested.emit('host')

        self.job('initialize', setup, ready, failed=failed)

    @Slot(bool)
    def recoverSettings(self, backup):
        if not self.ui['recovery'] or not self.ui['standard'] or self.ui['busy']:
            return
        import standard
        try:
            standard.recover_settings(self.directory, backup)
        except (OSError, ValueError) as error:
            self.tell(error)
            return
        self.reopen()

    @Slot()
    def approveSettings(self):
        if not self.ui['needsReview'] or self.dirty:
            return
        def done(_result):
            self.update(needsReview=False)
            self.pageRequested.emit('host' if self.ui['step'] else 'home')
        self.job('review', lambda: host('approve-settings'), done, _('Saving settings…'))

    @Slot(str)
    def selected(self, page):
        self.page = page
        if page == 'home':
            self.sample()
        elif page in ('host', 'diagnostics'):
            self.check_host()
        elif page == 'audio':
            self.refresh_audio()
        elif page == 'journal':
            self.refresh_log()
        elif page == 'settings' and not SANDBOX:
            self.read_system()

    @Slot(bool)
    def visibility(self, visible):
        self.visible = visible
        if visible and self.ui['available']:
            self.refresh_screens()
            self.sample()
            if not SANDBOX:
                self.read_system()

    def sample(self):
        background = self.ui['trayAvailable'] and self.online and bool(self.names)
        if self.ui['available'] and ((self.visible and self.page == 'home') or background):
            clients = set(self.names)

            legacy = telemetry.aggregate(self.state, clients) is None

            def done(value):
                current = telemetry.aggregate(self.state, clients)
                if clients == self.names.keys() and (current is None) == legacy:
                    self.gpu = {} if legacy else value
                    self.metrics = value if legacy else value | current
                    self.liveChanged.emit()
            gpu = (self.applied.get('encoder') not in ('software', 'vaapi') and
                   self.state.get('active_encoder') not in ('software', 'vaapi') and
                   (not self.ui['standard'] or bool(shutil.which('nvidia-smi'))))
            if legacy or gpu:
                self.job('metrics', lambda: Stats.sample(legacy, gpu), done)
            else:
                self.gpu = {}

    @Slot(bool, dict)
    def render(self, online, state):
        changed = self.online != online
        if online and changed:
            self.connection_epoch += 1
        previous = self.names
        previous_guests, previous_pending = self.guests, self.pending
        self.online, self.state = online, state if online else {}
        if self.pending != previous_pending:
            self.notify_pending(previous_pending)
        if self.guests != previous_guests or self.pending != previous_pending:
            self.sessionsChanged.emit()
        try:
            if self.history.add(self.state.get('diagnostics')):
                self.historyChanged.emit()
        except OSError as error:
            self.tell(error)
            self.historyChanged.emit()
        if online:
            self.notify_guests(state.get('guests', []))
        else:
            self.names, self.seen_state = {}, False
        if changed or previous.keys() != self.names.keys():
            self.metrics = {}
            self.timings = telemetry.RecentTimings()
            self.gpu = {}
            if self.names:
                self.sample()
        current = telemetry.aggregate(self.state, self.names)
        self.percentiles = self.timings.observe(self.state, current if self.names else None)
        if current is not None:
            self.metrics = self.gpu | current
        self.liveChanged.emit()
        if online and self.share_on_connect is not None:
            self.finish_share_start()
        elif online and self.resume_pending:
            self.resume_share()
        if changed and self.online and not self.applied.get('portal_capture'):
            self.sync_mixer()
        if changed and self.page in ('host', 'diagnostics'):
            self.check_host()

    def notify_pending(self, previous):
        old = {r['id'] for r in previous}
        current = {r['id'] for r in self.pending}
        if self.notifier:
            for ident in old - current:
                self.notifier.withdraw_notification('request-' + ident)
            for request in self.pending:
                if request['id'] in old:
                    continue
                note = Gio.Notification.new(_('Connection request'))
                note.set_body(request.get('name') or _('Remote client'))
                note.set_default_action('app.show')
                self.notifier.send_notification('request-' + request['id'], note)
        if current - old:
            self.pageRequested.emit('home')
            self.focusRequested.emit()

    def notify_guests(self, guests):
        names = {g['id']: str(g.get('name') or _('Remote client')) for g in guests if g.get('connected')}
        if self.notifier and self.seen_state:
            for ident in names.keys() - self.names.keys():
                note = Gio.Notification.new(_('Parsec client connected'))
                owner = any(g.get('owner') and g.get('id') == ident for g in guests)
                note.set_body(names[ident] + (_(' (owner)') if owner else ''))
                note.set_default_action('app.show')
                if isinstance(ident, int) and -(2**31) <= ident < 2**31:
                    note.add_button_with_target(_('Disconnect'), 'app.kick', GLib.Variant('i', ident))
                self.notifier.send_notification(f'guest-{ident}', note)
            for ident in self.names.keys() - names.keys():
                self.notifier.withdraw_notification(f'guest-{ident}')
                note = Gio.Notification.new(_('Parsec client disconnected'))
                note.set_body(self.names[ident])
                self.notifier.send_notification(f'left-{ident}', note)
        self.names, self.seen_state = names, True

    def request(self, message):
        if not self.channel:
            return
        try:
            self.channel.request(message)
            self.tell(_('Request sent to the host.'))
        except (OSError, ValueError) as exc:
            self.tell(exc)

    @Slot(str, 'QVariant')
    def change(self, key, value):
        if key not in self.config or key == 'owner_uid':
            return
        self.config[key] = value
        if key in ('output', 'output2', 'dual'):
            self.rebuild()
        self.configChanged.emit()
        if key == 'portal_capture':
            self.profilesChanged.emit()
        if key == 'audio_device':
            self.refresh_audio()

    @Slot()
    def discard(self):
        self.config = dict(self.applied)
        self.rebuild()
        self.configChanged.emit()
        self.refresh_audio()
        self.profilesChanged.emit()
        self.tell(_('Changes discarded.'))

    @Slot()
    def apply(self, start_after=False):
        if self.ui['busy'] or (not self.dirty and not self.ui['needsReview']):
            return
        try:
            submitted = control.checked(dict(self.config, output2=self.connectors()[1] or ''))
            # Skip fields that a legacy host does not accept.
            for key in ('hdr_tonemap', 'require_approval', 'trusted_users', 'audio_backend', 'portal_capture'):
                if key not in self.applied:
                    submitted.pop(key, None)
        except ValueError as error:
            self.tell(error)
            return

        # Remember intent before restarting. The old worker may disconnect
        # before or after the reply. The new one must report its policy first.
        restore = (self.ui['sharing'] or self.ui['waitingDisplays']) and not self.ui['paused']
        connection = self.connection_epoch
        old = self.applied
        self.cancel_restore()

        def work():
            host('apply', submitted)

        def settle(config, failed=False):
            if restore and config.get('portal_capture') and 'portal-restore' in self.ui['features']:
                # The new worker needs a fresh mixer even for the same grant.
                self.update(sharedAudio=False)
                # An authorization failure can leave the original worker and
                # grant intact. A successful apply always replaces the worker.
                self.arm_restore(None if failed else connection)
            else:
                self.refresh_portal()
            if old['audio_device'] == audio.MONITOR and config['audio_device'] != audio.MONITOR:
                self.job('mix', lambda: host('audio-stop'), lambda _: self.refresh_audio())
            elif not config.get('portal_capture'):
                self.sync_mixer()
            self.refresh_audio()
            self.check_host()

        def done(_result):
            self.applied = submitted
            self.config = dict(submitted)
            self.update(needsReview=False)
            self.configChanged.emit()
            self.liveChanged.emit()
            self.rebuild()
            self.tell(_('Settings applied.'))
            settle(submitted)
            if start_after and not self.online:
                self.service('start')

        def failed(error):
            settle(old, failed=True)
            self.tell(_('Could not apply: {}').format(error))

        self.job('apply', work, done, _('Applying settings…'), failed)

    @Slot()
    def startSetup(self):
        if self.dirty:
            self.apply(start_after=True)
        elif not self.online:
            self.service('start')
        else:
            self.save_step('verify')

    @Slot(str)
    def service(self, verb, quitting=False, share_request=None):
        if verb not in ('start', 'stop', 'restart') or not self.ui['available']:
            return

        if verb != 'stop' and self.ui['needsReview']:
            self.pageRequested.emit('access')
            return
        self.cancel_restore()
        connection = self.connection_epoch if verb == 'restart' else None

        def work():
            if not quitting or host('active'):
                host('service', verb)

        def done(_result):
            if quitting:
                self.quitRequested.emit()
                return
            if self.ui['step'] and verb != 'stop':
                self.save_step('verify')
            if share_request is not None:
                # The worker and its first state update can arrive in either order.
                # Continue this one explicit request instead of also restoring a grant.
                self.share_on_connect = share_request
                if self.online:
                    self.finish_share_start()
                else:
                    self.update(busy=_('Starting host…'))
                    self.start_timeout.start()
                return
            self.recovery_after = 0
            self.update(sharedAudio=False)
            self.tell({'start': _('Service started.'), 'stop': _('Service stopped.'),
                       'restart': _('Service restarted.')}[verb])
            if verb != 'stop' and self.applied.get('portal_capture') and not self.ui['paused']:
                self.arm_restore(connection)
            else:
                self.update(restoring=False)
                self.refresh_portal()
            self.check_host()

        def error(reason):
            self.update(restoring=False)
            self.focusRequested.emit()
            self.tell(_('Service not changed: {}').format(reason))
        self.job('service', work, done, _('Starting host…') if share_request else _('Please wait…'), error)

    @Slot(str, bool)
    def setTrayOption(self, option, enabled):
        key = {'minimizeToTray': 'minimize_to_tray', 'closeToTray': 'close_to_tray'}.get(option)
        if key and self.ui['trayAvailable']:
            try:
                i18n.save(key, enabled)
                self.update(**{option: enabled})
            except OSError as error:
                self.tell(error)

    @Slot()
    def hideToTray(self):
        if (self.tray and self.ui['trayAvailable'] and self.ui['available']
                and not self.ui['busy'] and not self.mode_trial):
            self.tray.window.hide()

    @Slot(bool)
    def close(self, force):
        if self.ui['busy'] or self.mode_trial:
            self.tell(_('Wait for host setup to finish.'))
        elif not force and self.ui['trayAvailable'] and self.ui['available'] and self.ui['closeToTray']:
            self.hideToTray()
        elif self.ui['available'] and self.ui['onDemand']:
            if self.access['count']:
                self.focusRequested.emit()
                self.quitRequestedByUser.emit()
            else:
                self.quitHost()
        else:
            self.quitRequested.emit()

    @Slot()
    def quitHost(self):
        self.service('stop', quitting=True)

    def connectors(self):
        lit = [(m['card'], m['drm']) for m in self.outputs if m['enabled'] and m['card']]
        primary = displays.main_screen([m for m in self.outputs if m['enabled']])
        return displays.choose(self.config, lit, primary)

    def finish_share_start(self):
        request, self.share_on_connect = self.share_on_connect, None
        if request is None:
            return
        self.start_timeout.stop()
        self.update(busy='')
        if not self.online:
            self.tell(_('The host did not connect. Check the host and try again.'))
        elif self.access['phase'] != 'request' or request != self.shareOptions:
            self.tell(_('Sharing settings changed. Review access and try again.'))
        else:
            self.start_share(request)

    def cancel_restore(self):
        self.portal_epoch += 1
        self.resume_pending = False
        self.wait_for_reconnect = None
        self.restore_timeout.stop()
        self.display_timer.stop()
        self.update(restoring=False, waitingDisplays=False)

    def wait_for_displays(self):
        # Do not spend the single-use grant while the compositor is tearing
        # down outputs. Worker updates also call resume_share during this wait.
        self.portal_epoch += 1
        self.resume_pending = True
        self.restore_timeout.stop()
        self.update(sharing=False, portalScreens=[], source='', remoteInput=False,
                    sharedClipboard=False, sharedAudio=False, restoring=True, waitingDisplays=True)
        self.display_changed()

    def display_changed(self, *_):
        if self.ui['waitingDisplays']:
            self.display_snapshot = display_state()
            self.display_timer.start()

    def displays_settled(self):
        if not self.ui['waitingDisplays']:
            return
        outputs, suspended = display_state()
        previous, before = self.display_snapshot
        if not outputs or outputs != previous or abs(suspended - before) > 0.5 or self.ui['busy']:
            self.display_changed()
            return
        if (self.ui['paused'] or self.dirty or not self.applied.get('portal_capture')
                or self.live['policyMismatch'] or 'portal-restore' not in self.ui['features']):
            self.cancel_restore()
            self.refresh_portal()
            return
        # Start the cooldown after wake, not when the old display dropped.
        self.recovery_after = time.monotonic() + 10
        self.update(waitingDisplays=False)
        self.restore_timeout.start()
        if self.online:
            self.resume_share()

    def arm_restore(self, previous=None):
        if self.ui['paused'] or 'portal-restore' not in self.ui['features']:
            self.refresh_portal()
            return
        self.resume_pending = True
        self.wait_for_reconnect = previous
        self.update(restoring=True)
        self.restore_timeout.start()
        if self.online:
            self.resume_share()

    def finish_restore_wait(self):
        if self.ui['restoring'] and self.resume_pending:
            self.resume_pending = False
            self.update(restoring=False)
            self.refresh_portal()

    def resume_share(self):
        if self.ui['waitingDisplays'] or self.wait_for_reconnect == self.connection_epoch:
            return
        if self.ui['paused'] or self.ui['busy'] or not self.resume_pending or not self.live['portal'] or self.live['policyMismatch']:
            return
        if not self.ui['choices'] and 'portal-restore' in self.ui['features'] and not display_state()[0]:
            self.wait_for_displays()
            return
        self.resume_pending = False
        self.restore_timeout.stop()
        self.wait_for_reconnect = None
        if self.ui['choices']:
            self.update(restoring=False)
        elif 'portal-restore' in self.ui['features']:
            self.update(restoring=True)
            self.job('resume', lambda: host('portal-resume'), self.portal_result,
                     _('Restoring screen access…'), self.share_error)

    def portal_result(self, result):
        # Only recover from an interrupted live share. Do not retry a denial,
        # a stopped share, an explicit revocation or a failed restore.
        if self.ui['waitingDisplays']:
            if result.get('interrupted') and result.get('remembered'):
                return
            self.cancel_restore()
        if result.get('releasing'):
            self.update(restoring=True, sharing=False, portalScreens=[])
            QTimer.singleShot(300, self.refresh_portal)
            return
        if result['active']:
            size = result.get('width'), result.get('height')
            if time.monotonic() >= self.recovery_after or (self.last_share_size and size != self.last_share_size):
                self.recovery_after = 0
            self.last_share_size = size
        if (not self.ui['paused'] and result.get('interrupted') and result.get('remembered') and self.online
                and self.live['portal'] and not self.live['policyMismatch']
                and 'portal-restore' in self.ui['features'] and not self.ui['busy']
                and not self.recovery_after and not self.dirty):
            self.wait_for_reconnect = None
            self.update(remembered=True)
            self.wait_for_displays()
            return
        source = ''
        if result.get('width') and result.get('height'):
            source = f"{result['width']} × {result['height']}"
            if result.get('fps'):
                source += f"  ·  {result['fps']:.2f}".rstrip('0').rstrip('.') + ' FPS'
        screens = []
        for i, entry in enumerate(result.get('screens', [])):
            mode = f"{entry['width']} × {entry['height']}"
            if entry.get('fps'):
                mode += "  ·  " + _('Capture limit') + f" {entry['fps']:g} FPS"
            screens.append(dict(entry, number=i, connector=entry['label'], name=_('Shared screen'),
                                sourceMemory=entry.get('source_memory', ''),
                                mode=mode + '  ·  SDR', configurable=False, choices=[], customs=[], modes=[]))
        error = result.get('mode_error', '')
        if error and self.last_mode_error != error:
            self.tell(error)
        self.last_mode_error = error
        failed = [m for m in result.get('mode_restores', []) if not m.get('ok')]
        if failed:
            self.update(restoreFailure=' '.join(m.get('error') or _('Check Display Settings.') for m in failed))
        elif result.get('mode_restores'):
            self.update(restoreFailure='')
        was_audio = self.ui['sharedAudio']
        self.update(choices=result.get('choices', []), portalScreens=screens, restoring=False,
                    sharing=bool(result['active']), remoteInput=bool(result['input']),
                    sharedAudio=bool(result.get('audio')), sharedClipboard=bool(result.get('clipboard')),
                    source=source, remembered=bool(result.get('remembered')))
        if was_audio != self.ui['sharedAudio']:
            self.sync_mixer()
        if self.ui['step'] in ('start', 'verify') and result['active'] and self.live['portal'] and not self.ui['needsReview']:
            self.save_step('')
            if self.page == 'host':
                self.pageRequested.emit('home')
            self.check_host()

    @Slot(str, str)
    def selectScreens(self, main, second):
        if self.ui['choices'] and self.live['portal'] and not self.live['policyMismatch'] and not self.dirty:
            self.job('share', lambda: host('portal-select', main, second), self.explicit_share,
                     _('Checking monitor streams and input…'), self.share_error)

    def share_error(self, reason):
        if 'Invalid session' in reason:
            reason = _('The desktop ended screen sharing. Choose a screen again.')
        self.update(sharing=False, restoring=False, remoteInput=False, sharedAudio=False, sharedClipboard=False,
                    source='', choices=[], portalScreens=[], message=reason)
        self.refresh_portal()

    @Slot()
    def forgetShare(self):
        self.set_paused(True)
        self.job('share', lambda: host('portal-forget'), self.portal_result, _('Removing saved permission…'))


    def refresh_portal(self):
        if self.ui['restoring'] and self.resume_pending:
            return
        if 'portal-capture' in self.ui['features'] and self.active_jobs.isdisjoint(('share', 'resume', 'portal-check')):
            epoch = self.portal_epoch
            def result(value):
                if epoch == self.portal_epoch and not self.ui['busy'] and self.active_jobs.isdisjoint(('share', 'resume')):
                    self.portal_result(value)
            self.job('portal-check', lambda: host('portal-status'), result,
                     failed=lambda _: result(dict(active=False, input=False)))

    @Slot()
    def requestAccess(self):
        if self.ui['busy'] or self.access['phase'] != 'request':
            return
        if self.ui['needsReview']:
            self.pageRequested.emit('access')
            return
        self.cancel_restore()
        if self.online:
            self.start_share(self.shareOptions)
        else:
            self.service('start', share_request=self.shareOptions)

    def start_share(self, request):
        self.recovery_after = 0
        try:
            i18n.save('share_' + self.ui['mode'], request)
        except OSError as error:
            self.tell(error)
            return
        self.share_draft.clear()
        self.update(requested=request)
        extra = (request['remember'], request['clipboard']) if 'portal-video' in self.ui['features'] else ()
        self.job('share', lambda: host('portal-start', request['input'], request['audio'], *extra),
                 self.explicit_share, _('Choose screens in the desktop dialog…'), self.share_error)

    def set_paused(self, paused):
        self.cancel_restore()
        self.update(paused=paused)
        try:
            i18n.save('paused_' + self.ui['mode'], paused)
        except OSError as error:
            self.tell(error)

    def explicit_share(self, result):
        if result['active']:
            self.set_paused(False)
        self.portal_result(result)

    @Slot()
    def stopShare(self):
        self.set_paused(True)
        self.job('share', lambda: host('portal-stop'), self.portal_result, _('Stopping screen sharing…'))

    def watch(self):
        if self.ui['waitingInstall'] and not self.ui['checking'] and not self.ui['busy']:
            self.check_host()
        if not self.ui['available'] or self.mode_trial or self.ui['busy']:
            return
        if self.resume_pending and self.online:
            self.resume_share()
        self.health_tick += 1
        if self.health_tick % 6 == 0 and not self.ui['checking']:
            self.check_host()
        if self.ui['sharing'] or self.ui['choices'] or self.applied.get('portal_capture'):
            self.refresh_portal()
        if self.visible and self.page == 'screens':
            self.refresh_screens()
        elif self.visible and not self.ui['standard']:
            def ports(items):
                if [tuple(x) for x in items] != [(m['card'], m['drm'], m['enabled']) for m in self.outputs if m['card']]:
                    self.refresh_screens()
            self.job('ports', lambda: host('ports'), ports, failed=lambda _: None)
        if self.page == 'audio' or self.applied['audio_device'] == audio.MONITOR:
            self.refresh_audio()

    @Slot()
    def refresh_screens(self):
        def done(items):
            if items != self.outputs:
                self.outputs = items
                self.rebuild()
        self.job('screens', lambda: host('displays'), done,
                 failed=lambda err: self.tell(_('Screens unreadable: {}').format(err)))

    def rebuild(self):
        main, second = self.connectors()
        if self.config['dual']:
            self.config['output2'] = second or ''
            self.configChanged.emit()
        active = [m for m in self.outputs if m['enabled'] and m['card']]
        self.streams = []
        for idx, drm in enumerate((main, second)):
            if not drm:
                continue
            connector = displays.session_name(drm)
            choices = [m['drm'] for m in active if m['drm'] != main] if idx else (
                [''] + [m['card'] + ':' + m['drm'] for m in active])
            selected = second if idx else self.config['output']
            if selected not in choices:
                choices.append(selected)
            match = next((m for m in active if m['drm'] == drm and
                          (idx or not selected or m['card'] + ':' + drm == selected)), None)
            monitor = match or {}
            modes = sorted(monitor.get('modes', []), key=lambda m: (-m['width']*m['height'], -m['refresh'], m['vrr']))
            customs = self.custom_modes().get(connector, [])
            self.streams.append(dict(
                number=idx, connector=connector, drm=drm, selected=selected, choices=choices,
                name=monitor.get('name', _('Saved display offline')), current=monitor.get('current'),
                mode=mode_text(monitor.get('current')), configurable=monitor.get('configurable', False),
                modes=[dict(m, label=mode_text(m) + (_('   (current)') if m['current'] else '') +
                            ('   ★' if m['preferred'] else '')) for m in modes],
                customs=[dict(spec=s, active=bool(self.listed(match, s))) for s in customs]))
        self.outputsChanged.emit()

    @Slot(str, str)
    def tryMode(self, connector, ident):
        if ident:
            self.begin_trial({connector: ident}, None)

    def begin_trial(self, modes, after):
        if self.mode_trial:
            return
        def done(token):
            self.mode_trial = token, after
            self.uiChanged.emit()
            if not self.visible:
                self.focusRequested.emit()
            self.modeRequested.emit(', '.join(f'{c}  ·  {m}' for c, m in modes.items()))
        def refused(reason):
            self.tell(_('Mode refused: {}').format(reason))
            if after:
                after()
        self.job('modes', lambda: host('try-modes', modes), done, _('Please wait…'), refused)

    @Slot(bool)
    def finishMode(self, keep):
        if not self.mode_trial:
            return
        token, after = self.mode_trial
        self.mode_trial = None
        def done(_result):
            self.tell(_('Display mode saved.') if keep else _('Previous mode restored.'))
            QTimer.singleShot(800, self.refresh_screens)
            if after:
                after()
        self.job('modes', lambda: host('finish-modes', token, keep), done, _('Please wait…'))

    @Slot(str, str, str, str)
    def customMode(self, connector, drm, operation, spec):
        if SANDBOX or not Path(HELPER).exists():
            self.tell(_('Needs the one-time install (Settings page).'))
            return
        data = self.custom_modes()
        saved = data.get(connector, [])
        if operation == 'add':
            if not re.fullmatch(r'\d{3,4}x\d{3,4}@\d{2,3}', spec):
                return
            if spec not in saved:
                if len(saved) >= 6:
                    self.tell(_('At most 6 custom resolutions per screen.'))
                    return
                saved.append(spec)
        elif operation == 'remove':
            saved = [v for v in saved if v != spec]
        elif operation != 'restore':
            return
        def done(_result):
            data[connector] = saved
            self.save_custom_modes(data)
            self.rebuild()
            def refreshed(items):
                self.outputs = items
                self.rebuild()
                if operation != 'add':
                    return
                monitor = next((m for m in items if m['connector'] == connector), {})
                match = next((m for m in monitor.get('modes', []) if not m['vrr'] and
                              self.listed({'modes': [m]}, spec)), None)
                if match:
                    self.tryMode(connector, match['id'])
                else:
                    self.tell(_('Mode {} was added but the desktop does not list it: the screen or the link refused it.').format(spec))
            QTimer.singleShot(2000, lambda: self.job('custom-scan', lambda: host('displays'), refreshed))
        self.job('custom', lambda: privileged(HELPER, 'modes', drm, *saved), done,
                 _('Updating the screen’s modes…'))

    def custom_file(self): return self.directory / 'custom-modes.json'

    def custom_modes(self):
        try:
            data = json.loads(self.custom_file().read_text())
            return {k: [m for m in v if isinstance(m, str) and re.fullmatch(r'\d{3,4}x\d{3,4}@\d{2,3}', m)][:6]
                    for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_custom_modes(self, data):
        control.atomic(self.custom_file(), json.dumps(data, indent=2) + '\n')

    @staticmethod
    def listed(monitor, spec):
        width, height, hz = (int(v) for v in re.split('[x@]', spec))
        return monitor and any(m['width'] == width and m['height'] == height and abs(m['refresh'] - hz) < 0.6 for m in monitor['modes'])

    def profiles_file(self): return self.directory / 'profiles.json'

    def custom_profiles(self):
        try:
            data = json.loads(self.profiles_file().read_text())
            return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def profiles(self): return BUILTIN | self.custom_profiles()

    def profile_label(self, name): return _(name) if name in BUILTIN else name

    def describe(self, profile):
        parts = [_('Main {} · {} Mbit/s').format(fps_text(profile.get('fps', 0)), profile.get('bitrate', 15)) + ' · ' + codec_text(profile.get('codec', 'h264'))]
        parts.append(_('Second {} · {} Mbit/s').format(fps_text(profile.get('fps2', 60)), profile.get('bitrate2', 15)) + ' · ' + codec_text(profile.get('codec2', 'h264'))
                     if self.config.get('portal_capture') or profile.get('dual', True) else _('Second screen off'))
        if profile.get('modes') and not self.config.get('portal_capture'): parts.append(_('Modes: {}').format(', '.join(f'{k} {v}' for k, v in profile['modes'].items())))
        return '   ·   '.join(parts)

    @Property('QVariantList', notify=profilesChanged)
    def savedProfiles(self):
        return [dict(name=name, label=self.profile_label(name), description=self.describe(value),
                     custom=name not in BUILTIN) for name, value in self.profiles().items()
                if name != 'Single screen' or not self.config.get('portal_capture')]

    @Slot(str, bool, result=bool)
    def saveProfile(self, name, include):
        name = name.strip()
        if not re.fullmatch(r'[\w .-]{1,40}', name) or name in BUILTIN or name in {_(b) for b in BUILTIN}:
            self.tell(_('Invalid or reserved profile name.'))
            return False
        profile = {k: self.config[k] for k in PROFILE_KEYS}
        if include and not self.config.get('portal_capture') and any(m['configurable'] for m in self.outputs):
            profile['modes'] = {m['connector']: m['current']['id'] for m in self.outputs
                                if m['current'] and m['configurable']}
        data = self.custom_profiles()
        data[name] = profile
        return self.write_profiles(data, _('Profile “{}” saved.').format(name))

    def write_profiles(self, data, message):
        try:
            control.atomic(self.profiles_file(), json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        except OSError as error:
            self.tell(error)
            return False
        self.tell(message)
        self.profilesChanged.emit()
        return True

    @Slot(str)
    def deleteProfile(self, name):
        data = self.custom_profiles()
        data.pop(name, None)
        self.write_profiles(data, _('Profile “{}” deleted.').format(name))

    @Slot(str)
    def applyProfile(self, name):
        profile = self.profiles().get(name)
        if not profile or self.ui['busy']:
            return
        if self.dirty:
            self.tell(_('Apply or discard your changes first.'))
            self.focusRequested.emit()
            return
        def submit():
            self.config.update({key: profile[key] for key in PROFILE_KEYS if key in profile
                                and (key != 'dual' or not self.config.get('portal_capture'))})
            self.rebuild()
            self.configChanged.emit()
            self.pageRequested.emit('screens')
            self.focusRequested.emit()
            self.tell(_('Profile loaded. Review the stream settings before applying.'))
        if profile.get('modes') and not self.config.get('portal_capture'):
            self.begin_trial(profile['modes'], submit)
        else:
            submit()

    @Slot('QVariant')
    def kick(self, ident):
        self.request({'kick': ident})

    @Slot('QVariant', str, bool)
    def permission(self, ident, device, enable):
        guest = next((g for g in self.state.get('guests', []) if g['id'] == ident), None)
        if not guest or 'perms' not in guest or device not in ('keyboard', 'mouse', 'gamepad'):
            return
        if self.live['portal'] and (device == 'gamepad' or not self.ui['remoteInput']):
            return
        values = {**guest['perms'], device: enable}
        self.request({'permissions': dict(guest=ident, keyboard=bool(values.get('keyboard')),
                                          pointer=bool(values.get('mouse')), gamepad=bool(values.get('gamepad')) and not self.live['portal'])})

    def mixer_usable(self):
        return self.online and (not self.applied.get('portal_capture') or
                                (self.ui['sharing'] and self.ui['sharedAudio']))

    def sync_mixer(self):
        if self.applied['audio_device'] != audio.MONITOR:
            return
        enable = self.mixer_usable()
        def done(_):
            if enable != self.mixer_usable():
                self.sync_mixer()
            else:
                self.refresh_audio()
        self.job('mix', lambda: host('audio-start' if enable else 'audio-stop'), done)

    @Slot()
    def refresh_audio(self):
        if self.config['audio_device'] != audio.MONITOR:
            self.apps = []
            self.audioChanged.emit()
            return
        def done(result):
            playing, selected = result
            apps = [dict(name=n, chosen=n in selected, playing=n in playing)
                    for n in sorted(set(playing) | set(selected))]
            if self.apps != apps:
                self.apps = apps
                self.audioChanged.emit()
        update = self.applied['audio_device'] == audio.MONITOR and self.mixer_usable()
        self.job('audio-list', lambda: host('audio-list', update),
                 done, failed=lambda err: self.tell(_('Audio unavailable: {}').format(err)))

    @Slot(str, bool)
    def toggleAudio(self, name, on):
        if self.applied['audio_device'] != audio.MONITOR or not self.mixer_usable():
            return
        def done(_result):
            self.audioChanged.emit()
            self.refresh_audio()
        def failed(error):
            self.tell(_('Audio unavailable: {}').format(error))
            done(None)
        self.job('app-audio', lambda: host('audio-toggle', name, on), done, _('Please wait…'), failed)

    @Slot(bool)
    def audioMode(self, enabled):
        self.change('audio_device', audio.MONITOR if enabled else '')

    @Slot(result=str)
    def monitorName(self):
        return audio.MONITOR

    @Slot(bool)
    def followLog(self, follow):
        self.follow = follow

    @Slot()
    def refresh_log(self):
        def done(value):
            if value != self.log:
                self.log = value
                self.logChanged.emit()
        self.job('journal', lambda: host('journal'), done)

    @Slot(str, bool, result=str)
    def filtered(self, term, quiet):
        noisy = ('the roster', 'suppressed', 'dual: video 1', 'guest: attempt=', 'stages ms',
                 'refresh over', 'serving ', 'too_large=', 'convert=')
        lines = [line[:400] for line in self.log.splitlines() if term.lower() in line.lower()
                 and not (quiet and any(key in line for key in noisy))]
        return '\n'.join(lines[-400:]) or _('No lines.')

    @Slot()
    def hardware(self):
        def done(results):
            summary = '\n'.join(f'{backend}  ·  {codec}   ' + (error.splitlines()[0] if error else 'OK')
                                for backend, codec, error in results)
            self.update(hardware=summary)
        self.update(hardware=_('Testing hardware…'))
        self.job('hardware', lambda: host('hardware'), done, failed=lambda err: self.update(hardware=err))

    @Slot(bool)
    def setClipboard(self, active):
        self.job('clipboard', lambda: host('clipboard', active),
                 lambda _: self.update(clipboard=active, message=i18n._('Clipboard updated.')),
                 _('Please wait…'))

    @Property(bool, notify=uiChanged)
    def clientAvailable(self):
        return not self.ui['standard'] and bool(self.ui['backends'].get('client'))

    @Slot()
    def openClient(self):
        if self.clientAvailable:
            self.job('client', lambda: host('client'), lambda _: None,
                     failed=lambda err: self.tell(_('Could not open Parsec: {}').format(err)))

    @Slot(str)
    def language(self, value):
        if value in i18n.LANGUAGES and value != self.ui['language']:
            try:
                i18n.save('language', value)
            except OSError as error:
                self.tell(error)
                return
            self.update(language=value, message=_('Language changes take effect next launch.'))

    @Slot()
    def reopen(self):
        if self.channel:
            self.channel.stop.set()
        if bridge.standard:
            with bridge.standard.lock:
                bridge.standard.stop()
        os.execv(sys.executable, [sys.executable, '-B', str(HERE / 'desktop_app.py')])

    def read_system(self):
        def inspect():
            free = subprocess.run(['pkcheck', '--action-id', 'org.openparsec.apply', '--process',
                                   str(os.getpid())], capture_output=True, timeout=5).returncode == 0 if Path(HELPER).exists() else False
            return system.wifi_power_saving(), system.installed(), free
        self.job('system', inspect, lambda result: self.update(wifi=result[0], installed=result[1],
                                                               passwordFree=result[2]))

    @Slot(bool)
    def wifi(self, saving):
        if not SANDBOX:
            self.job('wifi', lambda: privileged(str(system.HELPER), 'wifi-power-save', 'on' if saving else 'off'),
                     lambda _: self.read_system(), _('Please wait…'))

    @Slot()
    def checkUpdate(self):
        if not SANDBOX:
            self.job('updates', system.latest,
                     lambda result: self.update(update=result or '', message='' if result else _('up to date')),
                     _('Checking…'))

    @Slot()
    def installUpdate(self):
        version = self.ui['update']
        if not version or SANDBOX:
            return
        def work():
            privileged(str(system.HELPER), 'update', version, timeout=None)
            if system.installed() != version:
                raise ValueError(_('Not updated: {}').format(version))
            subprocess.run(['systemctl', '--user', 'daemon-reload'], timeout=20)
            subprocess.run(['systemctl', '--user', 'try-restart', 'open-parsec-session.service',
                            'openparsec-clipboard.service'], timeout=30)
        self.job('install-update', work, lambda _: self.reopen(), _('Downloading and installing…'))

    @Slot(str)
    def chooseHosting(self, mode):
        if not SANDBOX or mode not in ('standard', 'enhanced') or self.ui['busy']:
            return
        if self.dirty:
            self.tell(_('Apply or discard your changes first.'))
            return
        if self.online:
            self.tell(_('Stop hosting before switching modes.'))
            return
        if self.ui['standard'] and self.ui['background']:
            self.switchRequested.emit(mode)
        elif self.ui['mode'] == 'enhanced' and self.ui['available']:
            def checked(info):
                if self.online or info.get('service') == 'active':
                    self.tell(_('Stop hosting before switching modes.'))
                elif info.get('boot') is True:
                    self.switchRequested.emit(mode)
                elif info.get('boot') is False:
                    self.switch_mode(mode)
                else:
                    self.tell(_('Could not verify automatic startup.'))
            self.job('startup-check', lambda: bridge.manage('check'), checked, _('Checking this computer…'))
        else:
            self.switch_mode(mode)

    @Slot(str)
    def disableStartupAndSwitch(self, mode):
        if self.online or self.dirty or self.ui['busy'] or not SANDBOX:
            return
        def disable():
            if mode == 'enhanced' and self.ui['standard']:
                import standard
                if standard.autostart(False) is not False:
                    raise ValueError(_('Could not disable automatic startup.'))
                i18n.save('start_at_login', False)
            elif mode == 'standard' and not self.ui['standard']:
                bridge.manage('install', 'on-demand')
                if bridge.manage('check').get('boot') is not False:
                    raise ValueError(_('Could not disable automatic startup.'))
            else:
                raise ValueError(_('Invalid hosting mode.'))
        self.job('switch', disable, lambda _: self.switch_mode(mode), _('Waiting for approval…'))

    def switch_mode(self, mode):
        i18n.save('hosting_mode', mode)
        self.save_step('start' if mode == 'standard' else 'install')
        self.reopen()

    @Slot(bool)
    def setBackground(self, enabled):
        if not self.ui['standard']:
            return
        import standard
        def done(value):
            i18n.save('start_at_login', value)
            self.update(background=value)
        self.job('background', lambda: standard.autostart(enabled), done,
                 _('Waiting for the desktop…'), lambda reason: self.update(message=reason))

    @Slot(bool)
    def openInstaller(self, folder):
        if not SANDBOX or self.ui['mode'] != 'enhanced' or self.online:
            return
        import enhanced_install
        def done(result):
            self.update(waitingInstall=not self.ui['available'], folder=bool(result.get('folder')))
            self.check_host()
        self.job('installer', lambda: enhanced_install.open_installer(show_folder=folder), done,
                 _('Opening the desktop installer…'))

    @Slot()
    def check_host(self):
        if not self.ui['mode'] or self.ui['recovery']:
            return

        def check():
            try:
                api = host('describe')
            except (ValueError, OSError):
                if not SANDBOX or self.ui['standard']:
                    raise
                import enhanced_install
                return dict(kind='missing', installer=enhanced_install.status()), False
            if SANDBOX and api['minor'] < 2:
                return dict(kind='legacy', version=api['version'], current=True, files=True), True
            info = dict(bridge.manage('check'), features=api.get('features', []))
            return info, api['major'] == bridge.API_MAJOR

        def done(result):
            info, companion = result
            if info['kind'] == 'missing':
                self.update(health=info, installer=info['installer'], checking=False)
                return
            if self.ui['waitingInstall'] or (not self.ui['available'] and not self.ui['message']):
                self.update(waitingInstall=False, checking=False)
                if companion:
                    self.reopen()
                return
            info['current'] = info['files'] and companion
            info['companion'] = companion
            if info['kind'] == 'standard':
                items = host_page.standard_checks(info)
            elif info['kind'] == 'legacy':
                items = []
            else:
                items = host_page.checks(info, self.online, companion, self.applied.get('portal_capture'))
            checks = [dict(title=label, state='idle' if ok is None else 'ok' if ok else 'warn', value=detail)
                      for label, ok, detail in items]
            if 'features' in info:
                # Refresh capabilities after a portal backend restarts.
                portal_features = [key for key in info.pop('features') if key.startswith('portal-')]
                features = [key for key in self.ui['features'] if not key.startswith('portal-')]
                self.ui['features'] = features + portal_features
            self.update(health=info, checks=checks, checking=False, healthFailed=False)
        self.update(checking=True)
        self.job('health', check, done, failed=lambda err: self.update(checking=False, healthFailed=True, message=err))

    def save_step(self, step):
        if SANDBOX:
            i18n.save('host_step', step)
        self.update(step=step)

    @Slot()
    def finishSetup(self):
        self.save_step('')
        self.pageRequested.emit('home')

    @Slot()
    def logout(self):
        if 'logout' not in self.ui['features'] or self.ui['busy']:
            return
        self.cancel_restore()

        def done(result):
            if self.ui['standard']:
                self.save_step('login')
                self.pageRequested.emit('host')
            warnings = []
            if isinstance(result, dict):
                if not result.get('blocked', True):
                    warnings.append(_('The old sign-in may return after restart.'))
                if not result.get('local', True):
                    warnings.append(_('Check your desktop keyring to remove the saved sign-in.'))
                if not result.get('remote', True):
                    warnings.append(_('Revoke the previous session in your Parsec account.'))
            self.tell(' '.join([_('Hosting stopped.')] + warnings) if warnings else _('Signed out. Hosting stopped.'))
            self.check_host()
        self.job('logout', lambda: host('logout'), done, _('Revoking the saved session…'),
                 lambda _: self.tell(_('Sign-out could not be confirmed. Check the host and your Parsec account.')))

    @Slot(bool)
    def login(self, setup):
        def done(result):
            if setup:
                self.save_step('start')
                self.check_host()
            self.tell(_('Signed in for this run. The desktop keyring is unavailable.') if self.ui['standard'] and not result else _('Signed in.'))
        self.job('login', lambda: host('setup-login' if setup else 'login'), done,
                 _('Waiting for sign-in…'), lambda err: self.tell(_('Sign-in cancelled or failed.')))

    @Slot(str, bool)
    def manage(self, action, boot):
        if not SANDBOX or action not in host_setup.ACTIONS:
            return
        if self.dirty:
            self.tell(_('Apply or discard your changes first.'))
            return
        def done(result):
            if action == 'uninstall':
                i18n.save('hosting_mode', '')
            self.save_step('removed' if action == 'uninstall' else 'login' if not result['signed_in']
                           else 'verify' if result['running'] else 'start')
            self.reopen()
        def failed(reason):
            self.tell(reason)
            self.check_host()
        message = (_('Waiting for approval and removing the host…') if action == 'uninstall'
                   else _('Waiting for approval and installing the host…'))
        self.job('manage', lambda: bridge.manage(action, 'boot' if boot else 'on-demand'), done, message, failed)


def privileged(*args, timeout=300):
    proc = subprocess.run(['/usr/bin/pkexec', '--disable-internal-agent', *args], capture_output=True,
                          text=True, errors='replace', timeout=timeout)
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[-500:] or _('Administrator approval was cancelled.'))


def register(panel):
    # Retain the existing application ID, notification actions and single-instance activation.
    instance = Gio.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    installed = Path(__file__).stat().st_ctime_ns

    def activate(*_args):
        # Reopen an outdated tray process after a package upgrade, without losing edits.
        if not SANDBOX and not (panel.dirty or panel.ui['busy'] or panel.mode_trial):
            try:
                if Path(__file__).stat().st_ctime_ns != installed:
                    panel.reopen()
            except OSError:
                pass
        panel.focusRequested.emit()

    instance.connect('activate', activate)
    for name in ('show', 'kick'):
        action = Gio.SimpleAction.new(name, GLib.VariantType.new('i') if name == 'kick' else None)
        action.connect('activate', lambda a, value: panel.kick(value.get_int32()) if value is not None else panel.focusRequested.emit())
        instance.add_action(action)
    try:
        instance.register(None)
    except GLib.Error:
        return True
    if instance.get_is_remote():
        instance.activate()
        return False
    panel.notifier = instance
    return True


def launch():
    QQuickStyle.setStyle('Fusion')
    app = QApplication(sys.argv)
    app.setApplicationName('Parallax')
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(LOGO)))
    app.setQuitOnLastWindowClosed(False)
    if '--background' in sys.argv and SANDBOX and (i18n.saved('hosting_mode') != 'standard'
                                                    or i18n.saved('start_at_login') is not True):
        return 0
    panel = Panel(app)
    if not register(panel):
        return 0
    look = Appearance(app, displays.PLASMA and not SANDBOX)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty('panel', panel)
    engine.rootContext().setContextProperty('look', look)
    engine.load(str(HERE / 'qml' / 'Main.qml'))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]
    panel.tray = Tray(panel, window, app.windowIcon())
    panel.quitRequested.connect(lambda: app.exit(0))
    if '--background' not in sys.argv or not panel.ui['trayAvailable']:
        window.show()
    app.screenAdded.connect(lambda *_: QTimer.singleShot(600, panel.refresh_screens))
    app.screenRemoved.connect(lambda *_: QTimer.singleShot(600, panel.refresh_screens))
    panel.initialize()
    return app.exec()


if __name__ == '__main__':
    sys.exit(launch())
