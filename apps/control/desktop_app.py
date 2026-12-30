#!/usr/bin/env python3
"""Open Parsec native management UI, using the authenticated local host channel."""
import ctypes, json, os, re, signal, socket, subprocess, threading, time, sys
from pathlib import Path
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib, Gio, GdkPixbuf, Pango
import audio, control, displays, host_setup, i18n, system, theme
from i18n import _
from host_channel import Channel
from host_page import HostPage
from bridge import SANDBOX
if SANDBOX:
    from bridge import call as host
else:
    from companion import request as host

LOGO = Path(__file__).with_name('assets') / 'openparsec.png'
HELPER = next((p for p in ('/usr/lib/open-parsec/openparsec-apply', '/usr/local/libexec/openparsec-apply')
               if Path(p).exists()), '/usr/local/libexec/openparsec-apply')

UNIT = 'open-parsecd.service'
APP_ID = 'io.github.DuncanTPerkins.OpenParsec' if SANDBOX else 'org.openparsec.Desktop'
SUGGESTED = (10, 20, 50, 100)  # Mbit/s; more than the last comes with a warning.
PASSWORD_WAIT = 300  # Seconds to type a password into the system's prompt.
# Config keys of each screen: FPS, bitrate, codec, role.
SCREENS = (('fps', 'bitrate', 'codec', 'Main screen'), ('fps2', 'bitrate2', 'codec2', 'Second screen'))
# Terminals that run a command, and what goes before it.
TERMINALS = (('xdg-terminal-exec',), ('x-terminal-emulator', '-e'), ('konsole', '-e'), ('gnome-terminal', '--'),
             ('kgx', '--'), ('ptyxis', '--'), ('alacritty', '-e'), ('kitty', '-e'), ('foot', '-e'), ('xterm', '-e'))
PROFILE_KEYS = ('fps', 'fps2', 'bitrate', 'bitrate2', 'codec', 'codec2', 'dual')
BUILTIN = {
    'Gaming': {'fps': 0, 'fps2': 0, 'bitrate': 50, 'bitrate2': 15, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
    'Desktop': {'fps': 60, 'fps2': 60, 'bitrate': 20, 'bitrate2': 10, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
    'Weak connection': {'fps': 60, 'fps2': 30, 'bitrate': 8, 'bitrate2': 4, 'codec': 'hevc', 'codec2': 'h264', 'dual': False},
    'Single screen': {'fps': 0, 'fps2': 60, 'bitrate': 30, 'bitrate2': 15, 'codec': 'h264', 'codec2': 'h264', 'dual': False},
}


def run(argv, timeout=8):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def background(argv, done, timeout=60):
    """Run a command off the UI thread and hand (code, output) back to it."""
    threading.Thread(target=lambda: GLib.idle_add(done, *run(argv, timeout)), daemon=True).start()


def later(work, done):
    """Run a function off the UI thread and hand (result, error) back to it."""
    def body():
        try: result = (work(), None)
        except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.TimeoutExpired) as error: result = (None, error)
        GLib.idle_add(lambda: done(*result) and False)
    threading.Thread(target=body, daemon=True).start()


def host_task(action, done, *args):
    def work():
        if SANDBOX:
            return host(action, *args, timeout=610)
        return host(action, *args)
    later(work, lambda result, error: done(1, str(error)) if error else done(0, result or ''))


def panel_mark(pid):
    """Which panel runs, and from which install: a package update changes the file's ctime."""
    return f'{pid} {os.stat(__file__).st_ctime_ns}'


def mark_file(): return Path(GLib.get_user_runtime_dir()) / 'open-parsec-panel'


def replace_old():
    """Close a panel left over from before an update, or one that hangs.

    Opening the panel only wakes the one already running, so without this an
    old one keeps the new one from ever appearing."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        ask = lambda name, path, face, method, args, wait: bus.call_sync(name, path, face, method, args, None, 0, wait, None).unpack()
        daemon = ('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus')
        name = GLib.Variant('(s)', (APP_ID,))
        pid = ask(*daemon, 'GetConnectionUnixProcessID', name, 3000)[0]
        if b'desktop_app.py' not in Path(f'/proc/{pid}/cmdline').read_bytes(): return
    except (GLib.Error, OSError): return  # Nothing runs.
    try:
        if mark_file().read_text() == panel_mark(pid):
            ask(APP_ID, '/org/openparsec/Desktop', 'org.gtk.Actions', 'List', None, 3000); return
    except (GLib.Error, OSError): pass
    for how, tries in ((signal.SIGTERM, 30), (signal.SIGKILL, 30)):
        try:
            os.kill(pid, how)
            for _try in range(tries):
                if not ask(*daemon, 'NameHasOwner', name, 3000)[0]: return
                time.sleep(0.1)
        except (GLib.Error, OSError): return


def fps_text(value):
    return _('Native') if value == 0 else f'{value} FPS'


def codec_text(value):
    return 'HEVC' if value == 'hevc' else 'H.264'


def mode_text(mode):
    if not mode:
        return '—'
    return f"{mode['width']} × {mode['height']}  ·  {round(mode['refresh'])} Hz" + ('  ·  VRR' if mode['vrr'] else '')


def last_line(output):
    return output.strip().splitlines()[-1] if output.strip() else '?'


class Stats:
    """Live figures read every two seconds from the service journal and the GPU."""
    GUEST = re.compile(r'guest: attempt=\S+ .*?\bcodec=(\w+) mbps=([\d.]+).*?\bencode_ms=([\d.]+).*?\bsrtt=([\d.]+)')
    SECOND = re.compile(r'dual: video 1 .*?\bmbps=([\d.]+)')

    def __init__(self, callback):
        self.callback = callback
        self.active = threading.Event()
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            self.active.wait()
            GLib.idle_add(self.callback, self.sample())
            threading.Event().wait(2)

    def sample(self):
        result = {}
        try:
            lines = host('stats').splitlines()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            lines = []
        for line in lines:
            if match := self.GUEST.search(line):
                result.update(mbps=float(match[2]), encode_ms=float(match[3]), rtt=float(match[4]))
            elif match := self.SECOND.search(line):
                result['mbps2'] = float(match[1])
        try:
            out = host('gpu').strip()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            out = ''
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(',')]
            if len(parts) == 3 and all(p.isdigit() for p in parts):
                result.update(nvenc=int(parts[0]), sessions=int(parts[1]), nvenc_ms=int(parts[2]) / 1000)
        return result


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.directory = Path(GLib.get_user_config_dir()) / 'openparsec'
        self.on_demand = (self.directory / 'on-demand').exists()
        self.state = {}; self.online = False; self.stats = {}
        self.host_transaction = False
        self.setup_error = None
        self.host_upgrade = False
        if SANDBOX:
            try:
                self.config, self.on_demand, displays.PLASMA = host('setup')
                try:
                    self.host_upgrade = host('version') != host_setup.VERSION
                except OSError:
                    self.host_upgrade = True
            except OSError as error:
                self.setup_error = str(error)
                self.config = control.DEFAULT.copy()
        else:
            self.config = control.load(self.directory)
        self.applied = dict(self.config)
        self.outputs = []
        self.rescan_timer = None
        self.loading = False; self.wifi_saving = None; self.wifi_loading = self.wifi_busy = self.update_busy = False; self.update_found = self.update_text = None
        self.seen_state = False; self.connected = set(); self.guest_names = {}; self.guest_signature = None
        self.background = '--background' in sys.argv
        self.connect('activate', self.activate_ui)

    # ---------- window ----------
    def activate_ui(self, *_args):
        if hasattr(self, 'window'):
            self.window.show_all(); self.window.present()
            if not self.setup_error: self.reload_screens()
            return
        self.hold()
        try:
            if not SANDBOX: mark_file().write_text(panel_mark(os.getpid()))
        except OSError: pass
        kick = Gio.SimpleAction.new('kick', GLib.VariantType.new('i'))
        kick.connect('activate', lambda _a, ident: self.request({'kick': ident.get_int32()}))
        self.add_action(kick)
        show = Gio.SimpleAction.new('show', None); show.connect('activate', lambda *_a: self.activate()); self.add_action(show)
        self.window = Gtk.ApplicationWindow(application=self, title='Open Parsec')
        self.window.set_icon_from_file(str(LOGO)); self.window.set_default_size(1060, 760)
        self.window.connect('delete-event', self.close_window)
        self.window.connect('notify::visible', lambda *_a: self.watch_stats())
        self.theme = theme.Theme(self.window.get_screen(), displays.PLASMA and not SANDBOX)

        header = Gtk.HeaderBar(show_close_button=True, title='Open Parsec', subtitle=_('Connecting to the service…'))
        self.header = header; self.window.set_titlebar(header)
        self.service_button = Gtk.Button(label=_('Start')); self.service_button.connect('clicked', lambda *_a: self.toggle_service())
        header.pack_end(self.service_button)
        restart = Gtk.Button(label=_('Restart')); restart.connect('clicked', lambda *_a: self.service('restart')); header.pack_end(restart)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); outer.get_style_context().add_class('main'); self.window.add(outer)
        self.pending = Gtk.InfoBar(message_type=Gtk.MessageType.INFO, show_close_button=False)
        self.pending.get_content_area().add(Gtk.Label(label=_('Unapplied changes. Applying restarts the service and disconnects the current session.'), xalign=0, wrap=True))
        self.pending.add_button(_('Cancel'), Gtk.ResponseType.CANCEL)
        apply_button = self.pending.add_button(_('Apply'), Gtk.ResponseType.OK); apply_button.get_style_context().add_class('primary')
        self.pending.connect('response', lambda _b, r: self.apply() if r == Gtk.ResponseType.OK else self.discard())
        self.pending.set_revealed(False); self.pending.set_no_show_all(True)
        outer.pack_start(self.pending, False, False, 0)

        body = Gtk.Box(); outer.pack_start(body, True, True, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        sidebar = Gtk.StackSidebar(stack=self.stack); sidebar.set_size_request(210, -1)
        body.pack_start(sidebar, False, False, 0); body.pack_start(self.stack, True, True, 0)
        self.message = Gtk.Label(xalign=0, margin=10, wrap=True); self.message.get_style_context().add_class('dim')
        outer.pack_end(self.message, False, False, 0)

        if self.setup_error:
            header.set_subtitle(_('Host setup'))
            for widget in (self.service_button, restart, sidebar):
                widget.set_no_show_all(True)
                widget.hide()
            self.indicator = None
            self.window.set_default_size(710, 620)
            self.host_page = HostPage(self, later, host, host_task)
            if not self.background:
                self.window.show_all()
            return
        self.scan_outputs()
        self.window.get_screen().connect('monitors-changed', self.monitors_changed)
        GLib.timeout_add_seconds(5, self.watch_connectors)
        self.dashboard_page(); self.screens_page(); self.profiles_page()
        self.sessions_page(); self.audio_page(); self.journal_page(); self.settings_page()
        self.stack.show_all()
        self.host_page = HostPage(self, later, host, host_task)
        if self.applied['audio_device'] == audio.MONITOR and not self.on_demand:
            self.prepare_audio()
        self.tray()
        self.stats_reader = Stats(self.render_stats)
        self.channel = Channel(lambda online, state: GLib.idle_add(self.render, online, state))
        if not self.background:
            self.window.show_all()
        self.background = False
        self.adopt_second(); self.refresh_dirty()

    def page(self, title, key):
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=24)
        scroll.add(box); self.stack.add_titled(scroll, key, title); return box

    def card(self, parent, title=None, subtitle=None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10); card.get_style_context().add_class('card')
        parent.pack_start(card, False, False, 0)
        if title:
            label = Gtk.Label(label=title, xalign=0); label.get_style_context().add_class('heading'); card.pack_start(label, False, False, 0)
        if subtitle:
            self.text(card, subtitle, 'dim')
        return card

    def text(self, box, text, style=None):
        label = Gtk.Label(label=text, xalign=0, wrap=True); label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if style: label.get_style_context().add_class(style)
        box.pack_start(label, False, False, 0); return label

    def button(self, box, text, fn, style=None):
        button = Gtk.Button(label=text); button.connect('clicked', lambda *_a: fn())
        if style: button.get_style_context().add_class(style)
        box.pack_start(button, False, False, 0); return button

    def row(self, grid, line, title, widget, hint=None):
        label = Gtk.Label(label=title, xalign=0); label.set_size_request(190, -1); grid.attach(label, 0, line, 1, 1)
        widget.set_hexpand(True); grid.attach(widget, 1, line, 1, 1)
        if hint:
            note = Gtk.Label(label=hint, xalign=0, wrap=True); note.get_style_context().add_class('dim'); grid.attach(note, 1, line + 1, 1, 1); return note

    def clear(self, box):
        for child in box.get_children(): box.remove(child)

    def tell(self, text): self.message.set_text(text)

    # ---------- settings model ----------
    def change(self, key, value):
        if self.loading: return
        self.config[key] = value; self.refresh_dirty()

    def refresh_dirty(self):
        if not hasattr(self, 'pending'): return
        dirty = self.config != self.applied
        self.pending.set_no_show_all(False); self.pending.set_visible(dirty)
        if dirty: self.pending.show_all()
        self.pending.set_revealed(dirty)

    def discard(self):
        self.config = dict(self.applied); self.fill_screens(); self.fill_settings(); self.refresh_dirty()
        self.audio_enable.set_active(self.config['audio_device'] == audio.MONITOR)
        self.tell(_('Changes discarded.'))

    def apply(self, config=None):
        config = dict(config or self.config)
        # The host is told a connector, so "the other screen" is settled here.
        config['output2'] = self.connectors()[1] or ''
        try:
            if config['audio_device'] == audio.MONITOR and not self.prepare_audio():
                return
            if SANDBOX and 'hdr_tonemap' not in self.applied:
                # An older native companion rejects unknown settings.
                config = control.checked(config)
                config.pop('hdr_tonemap')
            else:
                config = control.save(self.directory, config)
        except (ValueError, OSError) as error:
            self.tell(str(error)); return
        self.config = dict(config)
        if SANDBOX:
            self.tell(_('Applying settings and restarting the service…'))
            host_task('apply', lambda code, out: self.applied_done(config, code, out), config)
        elif Path(HELPER).exists():
            self.tell(_('Applying settings and restarting the service…'))
            verb = 'apply-if-running' if self.on_demand else 'apply'
            background(['pkexec', HELPER, verb], lambda code, out: self.applied_done(config, code, out), PASSWORD_WAIT)
        else:
            self.tell(_('Needs the one-time install (Settings page).'))

    def applied_done(self, submitted, code, output):
        if code == 0:
            previous = self.applied
            self.applied = submitted
            if previous.get('hdr_tonemap') != submitted.get('hdr_tonemap'):
                self.fill_screens()
            self.tell(_('Settings applied.'))
            self.hostname.set_text(submitted['name'])
            if previous['audio_device'] == audio.MONITOR and submitted['audio_device'] != audio.MONITOR:
                self.release_audio()
            self.refresh_audio()
        else:
            self.tell(_('Could not apply: {}').format(last_line(output)))
        self.refresh_dirty(); self.update_dashboard_screens(); self.render(self.online, self.state)

    def service(self, verb, quitting=False):
        if self.host_transaction:
            return
        if verb != 'stop':
            if self.applied['audio_device'] == audio.MONITOR and not self.prepare_audio():
                return
            if self.on_demand and not SANDBOX:
                code, output = run(['systemctl', '--user', 'start', 'open-parsec-session.service'])
                if code:
                    self.tell(last_line(output))
                    return

        def done(code, output):
            if code != 0 and helper:
                self.tell(_('Service not changed: {}').format(last_line(output))); return
            if code != 0:
                self.terminal(['sudo', 'systemctl', verb, UNIT]); return
            if self.on_demand and verb == 'stop':
                if not SANDBOX: run(['systemctl', '--user', 'stop', 'open-parsec-session.service'])
                self.release_audio()
                if quitting:
                    self.quit()
                    return
            self.tell({'start': _('Service started.'), 'stop': _('Service stopped.'), 'restart': _('Service restarted.')}[verb])
        helper = SANDBOX or Path(HELPER).exists()
        if SANDBOX:
            host_task('service', done, verb)
            return
        argv = ['pkexec', HELPER, verb] if helper else ['systemctl', '--no-ask-password', verb, UNIT]
        background(argv, done, PASSWORD_WAIT)

    def close_window(self, window, _event):
        if self.host_transaction:
            self.tell(_('Wait for host setup to finish.'))
            return True
        if self.indicator:
            window.hide()
        else:
            self.quit_panel()
        return True

    def quit_panel(self):
        if self.on_demand and not self.setup_error:
            try:
                stopped = not host('active')
            except (OSError, subprocess.TimeoutExpired):
                stopped = True
            if stopped:
                self.release_audio()
                self.quit()
                return
            self.service('stop', quitting=True)
        else:
            self.quit()

    def toggle_service(self): self.service('stop' if self.online else 'start')

    def terminal(self, argv):
        terminal = next((t for t in TERMINALS if GLib.find_program_in_path(t[0])), None)
        if not terminal: self.tell(_('No terminal available for sudo.')); return
        subprocess.Popen([*terminal, *argv])
        self.tell(_('Opened in a terminal: enter your password there.'))

    def request(self, message):
        try: self.channel.request(message); self.tell(_('Request sent to the host.'))
        except (OSError, ValueError) as error: self.tell(str(error))

    # ---------- dashboard ----------
    def dashboard_page(self):
        box = self.page(_('Dashboard'), 'home')
        hero = self.card(box); top = Gtk.Box(spacing=16); hero.pack_start(top, False, False, 0)
        top.pack_start(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(LOGO), 56, 56, True)), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4); top.pack_start(names, True, True, 0)
        name = self.config['name']
        self.hostname = Gtk.Label(label=name if name != 'Open Parsec' else socket.gethostname(), xalign=0)
        self.hostname.get_style_context().add_class('title'); names.pack_start(self.hostname, False, False, 0)
        self.status = self.text(names, _('Connecting to the service…'), 'dim')
        self.clip_status = self.text(names, '', 'dim')
        self.button(top, _('Parsec client'), self.open_parsec).set_valign(Gtk.Align.CENTER)

        screens = Gtk.Box(spacing=16, homogeneous=True); box.pack_start(screens, False, False, 0)
        self.screen_cards = []
        for _screen in SCREENS:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6); card.get_style_context().add_class('card')
            screens.pack_start(card, True, True, 0)
            title = Gtk.Label(xalign=0); title.get_style_context().add_class('heading'); card.pack_start(title, False, False, 0)
            labels = {'title': title, 'mode': self.text(card, '', 'dim'), 'live': Gtk.Label(xalign=0),
                      'target': self.text(card, '', 'dim'), 'sent': self.text(card, '', 'dim')}
            labels['live'].get_style_context().add_class('value'); card.pack_start(labels['live'], False, False, 4)
            card.reorder_child(labels['live'], 2)
            self.screen_cards.append(labels)

        stats = self.card(box, _('Live performance'), _('Refreshed every 2 seconds while the window is open.'))
        grid = Gtk.Grid(column_spacing=24, row_spacing=4, column_homogeneous=True); stats.pack_start(grid, False, False, 0)
        self.stat_values = {}
        for i, (key, title) in enumerate((('nvenc', 'NVENC load'), ('encode_ms', 'Encoding'), ('rtt', 'Network latency'),
                                          ('nvenc_ms', 'Encoder latency'), ('sessions', 'Encoded streams'))):
            value = Gtk.Label(label='—', xalign=0); value.get_style_context().add_class('value')
            caption = Gtk.Label(label=_(title), xalign=0); caption.get_style_context().add_class('dim')
            grid.attach(value, i, 0, 1, 1); grid.attach(caption, i, 1, 1, 1); self.stat_values[key] = value
        # Last on the page: it is filled in late and must not move anything.
        self.wifi_notice = self.card(box, _('Wi-Fi power saving detected'))
        self.text(self.wifi_notice, _('It can freeze the stream for a moment, again and again.'), 'warn')
        self.button(self.wifi_notice, _('Turn off Wi-Fi power saving'), lambda: self.set_wifi_saving(False), 'primary').set_halign(Gtk.Align.START)
        self.wifi_notice.show_all(); self.wifi_notice.set_no_show_all(True); self.wifi_notice.hide()
        self.update_dashboard_screens()

    def scan_outputs(self):
        try:
            self.outputs = host('displays')
        except displays.ERRORS as error:
            self.tell(_('Screens unreadable: {}').format(error))

    def watch_connectors(self):
        # GDK only emits changes for active outputs. A cabled but disabled
        # monitor can still appear in DRM without a GDK event.
        if self.window.get_visible() and not self.rescan_timer:
            cached = [(m['card'], m['drm'], m['enabled']) for m in self.outputs if m['card']]
            def checked(ports, error):
                if not error and cached != [tuple(p) for p in ports]:
                    self.monitors_changed()
            later(lambda: host('ports'), checked)
        return True

    def monitors_changed(self, *_args):
        # A single hotplug can emit several signals while the layout settles.
        if self.rescan_timer:
            GLib.source_remove(self.rescan_timer)
        def refresh():
            self.rescan_timer = None
            self.reload_screens()
            return False
        self.rescan_timer = GLib.timeout_add(650, refresh)

    def lit(self):
        return [(m['card'], m['drm']) for m in self.outputs if m['enabled'] and m['card']]

    def read_monitors(self):
        return {m['connector']: m for m in self.outputs if m['enabled'] and m['card']}

    def connectors(self, found=None):
        found = self.read_monitors() if found is None else found
        return displays.choose(self.config, self.lit(), displays.main_screen(found.values()))

    def screens(self, found):
        for keys, drm in zip(SCREENS, self.connectors(found)):
            connector = next((m['connector'] for m in self.outputs if m['drm'] == drm), drm or '—')
            yield (*keys[:3], connector, drm, keys[3])

    def inventory_card(self):
        card = self.card(self.screens_box, _('Connected displays'))
        if not self.outputs:
            self.text(card, _('No connected displays.'), 'dim')
        for output in self.outputs:
            line = Gtk.Box(spacing=10)
            card.pack_start(line, False, False, 0)
            if not output['card']:
                status = _('Desktop only')
            elif not output['enabled']:
                status = _('Disabled')
            else:
                status = mode_text(output['current']) if output['current'] else _('Active')
            if output.get('hdr') and output['enabled'] and output['card']:
                status += '  ·  ' + (_('HDR → SDR · Tone mapped') if self.applied.get('hdr_tonemap')
                                     else _('HDR → SDR stream'))
            if output.get('primary') or output.get('desktop_primary'):
                status = _('Primary') + '  ·  ' + status
            ident = f"{output['card']}:{output['drm']}" if output['card'] else output['connector']
            name = output['name']
            self.text(line, f"{name}  ·  {ident}" if name != output['connector'] else ident)
            detail = self.text(line, status, 'dim')
            detail.set_hexpand(True)
            detail.set_xalign(1)

    def update_dashboard_screens(self):
        found = self.read_monitors()
        for labels, (fps_key, rate_key, codec_key, connector, _drm, role) in zip(self.screen_cards, self.screens(found)):
            labels['title'].get_parent().set_no_show_all(not _drm)
            labels['title'].get_parent().set_visible(bool(_drm))
            monitor = found.get(connector)
            labels['title'].set_text(f"{_(role)}  ·  {connector}" + (f"  ·  {monitor['name']}" if monitor else ''))
            labels['mode'].set_text(_('Screen mode: {}').format(mode_text(monitor and monitor['current'])))
            off = fps_key == 'fps2' and not self.applied['dual']
            labels['target'].set_text(_('Streaming off') if off else _('Target: {}  ·  {} Mbit/s max.  ·  {}').format(
                fps_text(self.applied[fps_key]), self.applied[rate_key], codec_text(self.applied[codec_key])))

    def render_stats(self, stats):
        self.stats = stats
        for key, label in self.stat_values.items():
            value = stats.get(key)
            label.set_text('—' if value is None else {'nvenc': f'{value} %', 'sessions': str(value)}.get(key, f'{value:.1f} ms'))
        for labels, key in zip(self.screen_cards, ('mbps', 'mbps2')):
            value = stats.get(key)
            labels['sent'].set_text(_('Sent: {}').format('—' if value is None else f'{value:.1f} Mbit/s'))

    def watch_stats(self):
        if hasattr(self, 'stats_reader'):
            (self.stats_reader.active.set if self.window.get_visible() else self.stats_reader.active.clear)()
        if self.window.get_visible() and not SANDBOX: self.read_wifi()

    # ---------- screens ----------
    def screens_page(self):
        box = self.page(_('Screens'), 'screens')
        intro = Gtk.Box(spacing=12); box.pack_start(intro, False, False, 0)
        label = self.text(intro, _('Mode of each screen, and the FPS, bitrate and codec of each stream. A stream never goes above its screen’s refresh rate.'), 'dim')
        label.set_hexpand(True); label.set_halign(Gtk.Align.START)
        self.button(intro, _('Reload screens'), self.reload_screens).set_valign(Gtk.Align.CENTER)
        self.screens_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16); box.pack_start(self.screens_box, False, False, 0)
        self.fill_screens()

    def fill_screens(self):
        self.loading = True; self.clear(self.screens_box)
        self.inventory_card()
        found = self.read_monitors()
        customs = self.custom_modes()
        for fps_key, rate_key, codec_key, connector, drm, role in self.screens(found):
            if not drm: continue
            monitor = found.get(connector)
            card = self.card(self.screens_box)
            head = Gtk.Box(spacing=12); card.pack_start(head, False, False, 0)
            title = Gtk.Label(label=f"{_(role)}  ·  {connector}  ·  " + (monitor['name'] if monitor else _('Saved display offline')), xalign=0)
            title.get_style_context().add_class('heading'); head.pack_start(title, True, True, 0)
            if fps_key == 'fps2':
                switch = Gtk.Switch(active=self.config['dual'], valign=Gtk.Align.CENTER)
                switch.connect('notify::active', lambda s, _p: self.change('dual', s.get_active()))
                head.pack_end(switch, False, False, 0); head.pack_end(Gtk.Label(label=_('Stream this screen')), False, False, 0)
            grid = Gtk.Grid(column_spacing=16, row_spacing=10); card.pack_start(grid, False, False, 0)
            line = 0
            self.row(grid, line, _('Screen'), self.output_choice(fps_key == 'fps2', drm)); line += 1
            if monitor and monitor['configurable']:
                modes = Gtk.Box(spacing=8)
                combo = Gtk.ComboBoxText(); combo.set_hexpand(True)
                ordered = sorted(monitor['modes'], key=lambda m: (-m['width'] * m['height'], -m['refresh'], m['vrr']))
                for mode in ordered:
                    combo.append(mode['id'], mode_text(mode) + (_('   (current)') if mode['current'] else '') + ('   ★' if mode['preferred'] else ''))
                if monitor['current']: combo.set_active_id(monitor['current']['id'])
                modes.pack_start(combo, True, True, 0)
                change = Gtk.Button(label=_('Switch mode'))
                change.connect('clicked', lambda _b, c=combo, n=connector: self.change_mode(n, c.get_active_id()))
                modes.pack_start(change, False, False, 0)
                self.row(grid, line, _('Screen mode'), modes, _('Applied right away on this PC, with 15 s to confirm. ★ = recommended mode.')); line += 2
            native = round(monitor['current']['refresh']) if monitor and monitor['current'] else 0
            fps_box = Gtk.Box(spacing=10)
            natif = Gtk.CheckButton(label=_('Native ({} Hz)').format(native) if native else _('Native'))
            spin = Gtk.SpinButton.new_with_range(15, 240, 1)
            spin.set_value(self.config[fps_key] or native or 60); natif.set_active(self.config[fps_key] == 0)
            spin.set_sensitive(self.config[fps_key] != 0)
            def fps_changed(*_a, key=fps_key, n=natif, s=spin):
                s.set_sensitive(not n.get_active()); self.change(key, 0 if n.get_active() else s.get_value_as_int())
            natif.connect('toggled', fps_changed); spin.connect('value-changed', fps_changed)
            fps_box.pack_start(natif, False, False, 0); fps_box.pack_start(spin, True, True, 0)
            self.row(grid, line, _('Stream FPS'), fps_box, _('Above {} Hz the stream stays capped at {} FPS.').format(native, native) if native else None); line += 2
            line = self.bitrate_row(grid, line, rate_key)
            codec = Gtk.ComboBoxText()
            codec.append('h264', _('H.264  (most compatible)')); codec.append('hevc', _('HEVC / H.265  (better picture at the same bitrate)'))
            codec.set_active_id(self.config[codec_key]); codec.connect('changed', lambda c, key=codec_key: self.change(key, c.get_active_id()))
            hint = _('Falls back to H.264 if the Parsec client cannot decode HEVC.') if codec_key == 'codec' else \
                _('Falls back to H.264 if the Parsec client does not offer HEVC for this screen. Experimental.')
            self.row(grid, line, _('Codec'), codec, hint); line += 2
            if monitor and monitor['configurable'] and not SANDBOX: self.custom_section(card, connector, drm, monitor, customs.get(connector, []))
        self.screens_box.show_all(); self.loading = False
        if hasattr(self, 'screen_cards'): self.update_dashboard_screens()

    def bitrate_row(self, grid, line, key):
        box = Gtk.Box(spacing=8)
        rate = Gtk.SpinButton.new_with_range(*control.BITRATE, 1); rate.set_numeric(True); rate.set_value(self.config[key]); box.pack_start(rate, True, True, 0)
        for value in SUGGESTED: self.button(box, str(value), lambda v=value: rate.set_value(v))
        note = self.row(grid, line, _('Max bitrate (Mbit/s)'), box, ' ')
        def show():
            high = rate.get_value_as_int() > SUGGESTED[-1]
            note.set_text(_('Very high: the stream can stutter, freeze or become unusable, even on a fast network. Lower it if that happens.') if high else
                          _('Suggested: 10 over the internet, 20 for desktop work, 50 for games, 100 on a cable. Any value works.'))
            style = note.get_style_context(); style.remove_class('dim' if high else 'warn'); style.add_class('warn' if high else 'dim')
        rate.connect('value-changed', lambda s: (self.change(key, s.get_value_as_int()), show())); show()
        return line + 2

    def output_choice(self, second, drm):
        """Which connector a stream takes. The host knows the main one by card and name."""
        combo = Gtk.ComboBoxText(); lit = self.lit()
        main = self.connectors()[0]
        if second:
            names = [name for _card, name in lit if name != main]
            if drm and drm not in names: names.append(drm)
            for name in names: combo.append(name, name)
            combo.set_active_id(drm or ''); combo.set_sensitive(bool(names))
        else:
            automatic = _('Automatic') + (f'  ·  {drm}' if drm and not self.config['output'] else '')
            combo.append('', automatic)
            idents = [f'{card}:{name}' for card, name in lit]
            if self.config['output'] and self.config['output'] not in idents: idents.append(self.config['output'])
            for ident in idents: combo.append(ident, ident)
            combo.set_active_id(self.config['output'])
        combo.connect('changed', lambda c: self.choose_output('output2' if second else 'output', c.get_active_id()))
        return combo

    def adopt_second(self):
        """Name a second screen the host was not told about, so Apply is offered."""
        if self.config['dual']:
            self.config['output2'] = self.connectors()[1] or ''

    def reload_screens(self):
        self.scan_outputs(); self.adopt_second(); self.fill_screens(); self.refresh_dirty()

    def choose_output(self, key, value):
        if self.loading or value is None: return
        self.change(key, value)
        # Not from inside the signal: filling destroys the list that sent it.
        GLib.idle_add(lambda: self.reload_screens() or False)

    # ---------- custom resolutions ----------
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

    def custom_section(self, card, connector, drm, monitor, saved):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8); box.get_style_context().add_class('inset')
        card.pack_start(box, False, False, 4)
        title = Gtk.Label(label=_('Custom resolutions'), xalign=0); title.get_style_context().add_class('heading'); box.pack_start(title, False, False, 0)
        self.text(box, _('Added to the screen’s EDID (reduced blanking timings). They disappear when the PC restarts; one click brings them back. A screen may refuse a mode: you have 15 s to confirm.'), 'dim')
        if not saved:
            self.text(box, _('None yet.'), 'dim')
        missing = False
        for spec in saved:
            line = Gtk.Box(spacing=10); box.pack_start(line, False, False, 0)
            line.pack_start(Gtk.Label(label=spec.replace('x', ' × ').replace('@', '  ·  ') + ' Hz', xalign=0), False, False, 0)
            if not self.listed(monitor, spec):
                missing = True
                state = Gtk.Label(label=_('Not active since the last restart')); state.get_style_context().add_class('warn')
                line.pack_start(state, False, False, 0)
            remove = Gtk.Button(label=_('Remove')); remove.get_style_context().add_class('danger')
            remove.connect('clicked', lambda _b, s=spec: self.remove_custom(connector, drm, s))
            line.pack_end(remove, False, False, 0)
        if missing:
            self.button(box, _('Restore my custom resolutions'), lambda: self.push_custom(connector, drm, saved, None), 'primary').set_halign(Gtk.Align.START)
        add = Gtk.Box(spacing=8); box.pack_start(add, False, False, 0)
        current = monitor['current'] if monitor and monitor['current'] else {'width': 1920, 'height': 1080, 'refresh': 60}
        spins = []
        for label, low, high, value in ((_('Width'), 640, 4095, current['width']), (_('Height'), 480, 4095, current['height']),
                                        (_('Hz'), 24, 240, round(current['refresh']))):
            add.pack_start(Gtk.Label(label=label), False, False, 0)
            spin = Gtk.SpinButton.new_with_range(low, high, 1); spin.set_value(value); add.pack_start(spin, True, True, 0); spins.append(spin)
        self.button(add, _('Add and try'), lambda: self.add_custom(connector, drm, *(s.get_value_as_int() for s in spins)), 'primary')

    def add_custom(self, connector, drm, width, height, hz):
        spec = f'{width - width % 8}x{height}@{hz}'
        saved = self.custom_modes().get(connector, [])
        if spec not in saved:
            if len(saved) >= 6: self.tell(_('At most 6 custom resolutions per screen.')); return
            saved = saved + [spec]
        self.push_custom(connector, drm, saved, spec)

    def remove_custom(self, connector, drm, spec):
        saved = [s for s in self.custom_modes().get(connector, []) if s != spec]
        self.push_custom(connector, drm, saved, None)

    def push_custom(self, connector, drm, saved, trying):
        if not Path(HELPER).exists():
            self.tell(_('Needs the one-time install (Settings page).')); return
        self.tell(_('Updating the screen’s modes…'))
        def done(code, output):
            if code != 0:
                self.tell(_('The screen refused: {}').format(last_line(output))); return
            data = self.custom_modes(); data[connector] = saved; self.save_custom_modes(data)
            GLib.timeout_add(2000, lambda: self.after_custom(connector, trying) or False)
        background(['pkexec', HELPER, 'modes', drm, *saved], done, PASSWORD_WAIT)

    def after_custom(self, connector, trying):
        self.reload_screens()
        if not trying: return
        monitor = self.read_monitors().get(connector)
        width, height, hz = (int(v) for v in re.split('[x@]', trying))
        match = monitor and next((m for m in monitor['modes'] if m['width'] == width and m['height'] == height
                                  and abs(m['refresh'] - hz) < 0.6 and not m['vrr']), None)
        if not match:
            self.tell(_('Mode {} was added but the desktop does not list it: the screen or the link refused it.').format(trying)); return
        self.tell(_('Mode {} added.').format(trying))
        self.change_mode(connector, match['id'])

    def change_mode(self, connector, mode_id):
        if not mode_id: return
        try:
            before = host('try-modes', {connector: mode_id})
        except displays.ERRORS as error:
            self.tell(_('Mode refused: {}').format(getattr(error, 'message', error))); return
        self.confirm_layout(before, _('{} switches to {}.').format(connector, mode_id))

    def confirm_layout(self, before, what):
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text=_('Keep this display mode?'))
        dialog.add_buttons(_('Revert'), Gtk.ResponseType.CANCEL, _('Keep'), Gtk.ResponseType.OK)
        remaining = [15]
        def tick():
            remaining[0] -= 1
            dialog.format_secondary_text(what + '\n' + _('Reverting automatically in {} s.').format(remaining[0]))
            if remaining[0] <= 0: dialog.response(Gtk.ResponseType.CANCEL); return False
            return True
        dialog.format_secondary_text(what + '\n' + _('Reverting automatically in {} s.').format(15))
        timer = GLib.timeout_add_seconds(1, tick)
        answer = dialog.run(); dialog.destroy()
        if remaining[0] > 0: GLib.source_remove(timer)
        try:
            keep = answer == Gtk.ResponseType.OK
            host('finish-modes', before, keep)
            self.tell(_('Display mode saved.') if keep else _('Previous mode restored.'))
        except displays.ERRORS as error:
            self.tell(_('Display error: {}').format(getattr(error, 'message', error)))
        GLib.timeout_add(800, lambda: self.reload_screens() or False)

    # ---------- profiles ----------
    def profiles_file(self): return self.directory / 'profiles.json'

    def custom_profiles(self):
        try:
            data = json.loads(self.profiles_file().read_text())
            return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def profiles(self): return BUILTIN | self.custom_profiles()

    def profile_label(self, name): return _(name) if name in BUILTIN else name

    def profiles_page(self):
        box = self.page(_('Profiles'), 'profiles')
        self.text(box, _('A profile changes FPS, bitrate, codecs and dual screen in one click, then restarts the service. A personal profile can also remember the screen modes.'), 'dim')
        self.profiles_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); box.pack_start(self.profiles_box, False, False, 0)
        save = self.card(box, _('Save the current settings as a profile'))
        line = Gtk.Box(spacing=10); save.pack_start(line, False, False, 0)
        self.profile_name = Gtk.Entry(placeholder_text=_('Profile name')); line.pack_start(self.profile_name, True, True, 0)
        self.profile_modes = Gtk.CheckButton(label=_('Include the screen modes')); line.pack_start(self.profile_modes, False, False, 0)
        self.button(line, _('Save'), self.save_profile, 'primary')
        self.fill_profiles()

    def describe(self, profile):
        parts = [_('Main {} · {} Mbit/s').format(fps_text(profile.get('fps', 0)), profile.get('bitrate', 15)) + ' · ' + codec_text(profile.get('codec', 'h264'))]
        parts.append(_('Second {} · {} Mbit/s').format(fps_text(profile.get('fps2', 60)), profile.get('bitrate2', 15)) + ' · ' + codec_text(profile.get('codec2', 'h264'))
                     if profile.get('dual', True) else _('Second screen off'))
        if profile.get('modes'): parts.append(_('Modes: {}').format(', '.join(f'{k} {v}' for k, v in profile['modes'].items())))
        return '   ·   '.join(parts)

    def fill_profiles(self):
        self.clear(self.profiles_box)
        custom = self.custom_profiles()
        for name, profile in self.profiles().items():
            card = Gtk.Box(spacing=12); card.get_style_context().add_class('card'); self.profiles_box.pack_start(card, False, False, 0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4); card.pack_start(texts, True, True, 0)
            title = Gtk.Label(label=self.profile_label(name) + ('' if name in custom else _('   (built-in)')), xalign=0); title.get_style_context().add_class('heading')
            texts.pack_start(title, False, False, 0); self.text(texts, self.describe(profile), 'dim')
            if name in custom: self.button(card, _('Delete'), lambda n=name: self.delete_profile(n), 'danger').set_valign(Gtk.Align.CENTER)
            self.button(card, _('Apply'), lambda n=name: self.apply_profile(n), 'primary').set_valign(Gtk.Align.CENTER)
        self.profiles_box.show_all()
        if hasattr(self, 'profile_menu'): self.fill_profile_menu()

    def save_profile(self):
        name = self.profile_name.get_text().strip()
        if not re.fullmatch(r'[\w .-]{1,40}', name) or name in BUILTIN or name in {_(b) for b in BUILTIN}:
            self.tell(_('Invalid or reserved profile name.')); return
        profile = {k: self.config[k] for k in PROFILE_KEYS}
        if self.profile_modes.get_active():
            try: profile['modes'] = {m['connector']: m['current']['id'] for m in host('displays') if m['current'] and m['configurable']}
            except displays.ERRORS: pass
        data = self.custom_profiles(); data[name] = profile
        control.atomic(self.profiles_file(), json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        self.profile_name.set_text(''); self.fill_profiles(); self.tell(_('Profile “{}” saved.').format(name))

    def delete_profile(self, name):
        data = self.custom_profiles(); data.pop(name, None)
        control.atomic(self.profiles_file(), json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        self.fill_profiles(); self.tell(_('Profile “{}” deleted.').format(name))

    def apply_profile(self, name):
        profile = self.profiles().get(name)
        if not profile: return
        config = dict(self.config); config.update({k: profile[k] for k in PROFILE_KEYS if k in profile})
        modes = profile.get('modes') or {}
        if modes:
            try:
                before = host('try-modes', modes)
                self.confirm_layout(before, _('Profile “{}”: screen modes changed.').format(self.profile_label(name)))
            except displays.ERRORS as error:
                self.tell(_('Profile modes refused: {}').format(getattr(error, 'message', error)))
        self.config = config; self.fill_screens(); self.apply()

    # ---------- sessions ----------
    def sessions_page(self):
        box = self.page(_('Sessions'), 'sessions')
        self.guests = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); box.pack_start(self.guests, False, False, 0)

    def fill_sessions(self, guests):
        signature = json.dumps(guests, sort_keys=True)
        if signature == self.guest_signature: return
        self.guest_signature = signature; self.clear(self.guests)
        if not guests: self.text(self.guests, _('No client connected.'), 'dim').set_halign(Gtk.Align.CENTER)
        for guest in guests:
            card = Gtk.Box(spacing=12); card.get_style_context().add_class('card')
            name = str(guest.get('name') or _('Remote client'))
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4); card.pack_start(texts, True, True, 0)
            title = Gtk.Label(label=name, xalign=0); title.get_style_context().add_class('heading'); texts.pack_start(title, False, False, 0)
            self.text(texts, (_('Owner') if guest.get('owner') else _('Guest')) + '   ·   ' + (_('connected') if guest.get('connected') else _('connecting…')),
                      'ok' if guest.get('connected') else 'warn')
            if 'perms' in guest:
                self.guest_input(card, guest)
            self.button(card, _('Disconnect'), lambda ident=guest.get('id'): self.request({'kick': ident}), 'danger').set_valign(Gtk.Align.CENTER)
            self.guests.pack_start(card, False, False, 0)
        self.guests.show_all()

    def guest_input(self, row, guest):
        switches = {}

        def send_permissions(_widget):
            self.request({'permissions': {
                'guest': guest['id'],
                'keyboard': switches['keyboard'].get_active(),
                'pointer': switches['mouse'].get_active(),
                'gamepad': switches['gamepad'].get_active(),
            }})

        for label, key in ((_('Keyboard'), 'keyboard'), (_('Mouse'), 'mouse'), (_('Gamepad'), 'gamepad')):
            toggle = Gtk.CheckButton(label=label)
            toggle.set_active(bool(guest['perms'].get(key)))
            switches[key] = toggle
            toggle.connect('toggled', send_permissions)
            row.pack_start(toggle, False, False, 0)

    def prepare_audio(self):
        try:
            host('audio-start')
        except (OSError, RuntimeError) as error:
            self.tell(_('Audio unavailable: {}').format(error))
            return False
        return True

    def release_audio(self):
        if SANDBOX or audio.RUNTIME.exists():
            try:
                host('audio-stop')
            except (OSError, RuntimeError) as error:
                self.tell(_('Audio unavailable: {}').format(error))

    def audio_page(self):
        box = self.page(_('Audio'), 'audio')
        self.audio_enable = Gtk.CheckButton(label=_('Stream only selected applications'))
        self.audio_enable.set_active(self.config['audio_device'] == audio.MONITOR)
        self.audio_enable.connect('toggled', self.set_audio_mode)
        box.pack_start(self.audio_enable, False, False, 0)
        self.text(box, _('Select apps while they are playing audio. You still hear them locally.'), 'dim')
        self.button(box, _('Refresh app list'), self.refresh_audio).set_halign(Gtk.Align.START)
        self.audio_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.pack_start(self.audio_list, False, False, 0)
        self.refresh_audio()

    def set_audio_mode(self, toggle):
        self.change('audio_device', audio.MONITOR if toggle.get_active() else '')
        self.refresh_audio()

    def refresh_audio(self):
        self.clear(self.audio_list)
        if not self.audio_enable.get_active():
            return
        try:
            names, selected = host('audio-list', self.applied['audio_device'] == audio.MONITOR)
            names, chosen = set(names), set(selected)
            if not names and not chosen:
                self.text(self.audio_list, _('No applications are playing audio.'), 'dim')
            for name in sorted(names | chosen):
                toggle = Gtk.CheckButton(label=name)
                toggle.set_active(name in chosen)
                toggle.connect('toggled', self.toggle_app, name)
                self.audio_list.pack_start(toggle, False, False, 0)
        except (OSError, RuntimeError) as error:
            self.text(self.audio_list, _('Audio unavailable: {}').format(error), 'warn')
        self.audio_list.show_all()

    def toggle_app(self, widget, name):
        try:
            host('audio-toggle', name, widget.get_active())
        except (OSError, RuntimeError) as error:
            self.tell(_('Audio unavailable: {}').format(error))
            self.refresh_audio()

    def notify_guests(self, guests):
        now = {g.get('id'): str(g.get('name') or _('Remote client')) for g in guests if g.get('connected')}
        for ident, name in now.items():
            if ident not in self.connected:
                note = Gio.Notification.new(_('Parsec client connected'))
                note.set_body(name + (_(' (owner)') if any(g.get('owner') for g in guests if g.get('id') == ident) else ''))
                note.set_default_action('app.show')
                if isinstance(ident, int): note.add_button_with_target(_('Disconnect'), 'app.kick', GLib.Variant('i', ident))
                self.send_notification(f'guest-{ident}', note)
        for ident in self.connected - set(now):
            self.withdraw_notification(f'guest-{ident}')
            note = Gio.Notification.new(_('Parsec client disconnected')); note.set_body(self.guest_names.get(ident, _('Remote client')))
            self.send_notification(f'left-{ident}', note)
        self.connected = set(now); self.guest_names.update(now)

    # ---------- log ----------
    def journal_page(self):
        box = self.page(_('Log'), 'journal')
        bar = Gtk.Box(spacing=10); box.pack_start(bar, False, False, 0)
        self.journal_filter = Gtk.SearchEntry(placeholder_text=_('Filter…')); self.journal_filter.connect('search-changed', lambda *_a: self.load_journal())
        bar.pack_start(self.journal_filter, True, True, 0)
        self.journal_quiet = Gtk.CheckButton(label=_('Hide repetitive lines'), active=True)
        self.journal_quiet.connect('toggled', lambda *_a: self.load_journal()); bar.pack_start(self.journal_quiet, False, False, 0)
        self.journal_follow = Gtk.CheckButton(label=_('Follow')); bar.pack_start(self.journal_follow, False, False, 0)
        self.button(bar, _('Refresh'), self.load_journal)
        scroll = Gtk.ScrolledWindow(); scroll.set_size_request(-1, 520); box.pack_start(scroll, True, True, 0)
        self.journal_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, top_margin=8)
        scroll.add(self.journal_view); self.journal_scroll = scroll
        GLib.timeout_add_seconds(3, self.follow_journal)
        self.stack.connect('notify::visible-child-name', lambda *_a: self.load_journal() if self.stack.get_visible_child_name() == 'journal' else None)

    def follow_journal(self):
        if self.journal_follow.get_active() and self.window.get_visible() and self.stack.get_visible_child_name() == 'journal':
            self.load_journal()
        return True

    def load_journal(self):
        wanted = self.journal_filter.get_text().lower(); quiet = self.journal_quiet.get_active()
        noisy = ('the roster', 'suppressed', 'dual: video 1', 'guest: attempt=', 'stages ms', 'refresh over', 'serving ', 'too_large=', 'convert=')
        def done(code, output):
            lines = [l[:400] for l in output.splitlines()
                     if (not wanted or wanted in l.lower()) and not (quiet and any(n in l for n in noisy))]
            self.journal_view.get_buffer().set_text('\n'.join(lines[-400:]) or _('No lines.'))
            adj = self.journal_scroll.get_vadjustment(); GLib.idle_add(lambda: adj.set_value(adj.get_upper()) or False)
        host_task('journal', done)

    # ---------- settings ----------
    def settings_page(self):
        box = self.page(_('Settings'), 'settings')
        self.settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16); box.pack_start(self.settings_box, False, False, 0)
        self.fill_settings()

    def fill_settings(self):
        self.loading = True; self.clear(self.settings_box)
        language = self.card(self.settings_box, _('Language'), _('The window restarts in the chosen language.'))
        choice = Gtk.ComboBoxText(halign=Gtk.Align.START)
        for code, label in i18n.LANGUAGES.items(): choice.append(code, label)
        choice.set_active_id(i18n.LANGUAGE); choice.connect('changed', lambda c: self.switch_language(c.get_active_id()))
        language.pack_start(choice, False, False, 0)

        colours = self.card(self.settings_box, _('Colours'))
        look = Gtk.ComboBoxText(halign=Gtk.Align.START)
        look.append('system', _('Follow the system')); look.append('purple', _('Open Parsec purple'))
        look.set_active_id(theme.choice()); look.connect('changed', lambda c: self.theme.choose(c.get_active_id()))
        colours.pack_start(look, False, False, 0)

        host = self.card(self.settings_box, _('Host'))
        grid = Gtk.Grid(column_spacing=16, row_spacing=10); host.pack_start(grid, False, False, 0)
        name = Gtk.Entry(text=self.config['name']); name.connect('changed', lambda e: self.change('name', e.get_text()))
        self.row(grid, 0, _('PC name'), name)
        guests = Gtk.Switch(active=self.config['allow_guests'], halign=Gtk.Align.START)
        guests.connect('notify::active', lambda s, _p: self.change('allow_guests', s.get_active()))
        self.row(grid, 1, _('Allow Parsec guests'), guests)
        full = Gtk.Switch(active=self.config['full_range'], halign=Gtk.Align.START)
        full.connect('notify::active', lambda s, _p: self.change('full_range', s.get_active()))
        self.row(grid, 2, _('Full colour range'), full, _('Try this if black looks grey in the Parsec app. If dark areas lose their detail instead, turn it off again.'))

        limit = Gtk.SpinButton.new_with_range(1, 16, 1)
        limit.set_value(self.config['max_guests'])
        limit.connect('value-changed', lambda spin: self.change('max_guests', spin.get_value_as_int()))
        self.row(grid, 4, _('Maximum guests'), limit)

        video_card = self.card(self.settings_box, _('Video hardware'))
        encoder = Gtk.ComboBoxText()
        encoder.append('auto', _('Automatic'))
        encoder.append('nvenc', 'NVIDIA NVENC')
        encoder.append('vaapi', 'VA-API')
        encoder.set_active_id(self.config['encoder'])
        encoder.connect('changed', lambda combo: self.change('encoder', combo.get_active_id()))
        line = Gtk.Box(spacing=10)
        video_card.pack_start(line, False, False, 0)
        self.text(line, _('Encoder'))
        line.pack_start(encoder, True, True, 0)
        button = self.button(line, _('Test hardware'), lambda: self.test_hardware(button, report))
        report = self.text(video_card, _('Test H.264 and H.265 with synthetic frames. NVDEC tests decoding only.'), 'dim')

        if 'hdr_tonemap' in self.config:
            tone = Gtk.CheckButton(label=_('HDR tone mapping'))
            tone.set_active(self.config['hdr_tonemap'])
            tone.connect('toggled', lambda toggle: self.change('hdr_tonemap', toggle.get_active()))
            video_card.pack_start(tone, False, False, 0)
            self.text(video_card, _('Keeps bright details in the SDR stream. Local HDR and SDR displays stay unchanged. Turn off for brighter whites.'), 'dim')
        else:
            self.text(video_card, _('Update the native host to enable HDR tone mapping.'), 'warn')

        account = self.card(self.settings_box, _('Parsec account'), _('The native sign-in helper sends credentials directly to Parsec.'))
        line = Gtk.Box(spacing=10); account.pack_start(line, False, False, 0)
        self.button(line, _('Sign in'), self.sign_in)
        self.button(line, _('Open the Parsec client'), self.open_parsec)

        clip = self.card(self.settings_box, _('Clipboard'), _('Text only, owner only. Takes effect immediately, no restart.'))
        if displays.PLASMA:
            self.text(clip, _('Always on: the session service uses Plasma’s clipboard.'), 'ok')
        else:
            switch = Gtk.Switch(active=self.state.get('clipboard_ready', False) or self.clipboard_enabled(), halign=Gtk.Align.START)
            switch.connect('notify::active', lambda s, _p: self.toggle_clipboard(s.get_active()))
            line = Gtk.Box(spacing=12); line.pack_start(Gtk.Label(label=_('Sync with my client')), False, False, 0); line.pack_start(switch, False, False, 0)
            clip.pack_start(line, False, False, 0)

        if SANDBOX:
            self.settings_box.show_all(); self.loading = False
            return

        self.wifi_card = self.card(self.settings_box, _('Wi-Fi power saving'), _('Power saving can freeze the stream for a moment, again and again. Turning it off covers every Wi-Fi network on this PC and lasts after a restart. A laptop uses a little more battery.'))
        line = Gtk.Box(spacing=12); self.wifi_card.pack_start(line, False, False, 0)
        line.pack_start(Gtk.Label(label=_('Keep Wi-Fi power saving off')), False, False, 0)
        self.wifi_switch = Gtk.Switch(); line.pack_start(self.wifi_switch, False, False, 0)
        self.wifi_state = Gtk.Label(xalign=0); line.pack_start(self.wifi_state, False, False, 0)
        self.wifi_switch.connect('notify::active', lambda s, _p: self.wifi_loading or self.set_wifi_saving(not s.get_active()))
        self.show_wifi(self.wifi_saving, None)

        update = self.card(self.settings_box, _('Updates'), _('From this project’s GitHub releases, test versions included. Installing one asks for your password and disconnects the current session.'))
        line = Gtk.Box(spacing=12); update.pack_start(line, False, False, 0)
        self.update_button = Gtk.Button(); self.update_button.connect('clicked', lambda *_a: self.update_clicked()); line.pack_start(self.update_button, False, False, 0)
        self.update_state = Gtk.Label(xalign=0); line.pack_start(self.update_state, False, False, 0)
        self.show_update(self.update_text, self.update_busy)

        rights = self.card(self.settings_box, _('Password-free actions'))
        if Path(HELPER).exists() and run(['pkcheck', '--action-id', 'org.openparsec.apply', '--process', str(os.getpid())], 4)[0] != 0:
            self.text(rights, _('Off: you are asked for your password when you change settings or the service.'), 'dim')
        elif Path(HELPER).exists():
            self.text(rights, _('Active: settings, service and custom resolutions work without a password.'), 'ok')
        else:
            self.text(rights, _('Inactive: each action opens a terminal for your password. A one-time install fixes that.'), 'warn')
        self.settings_box.show_all(); self.loading = False

    def sign_in(self):
        def done(code, message):
            self.tell(_('Signed in.') if code == 0 else _('Sign-in cancelled or failed.'))
        host_task('login', done)

    def test_hardware(self, button, report):
        button.set_sensitive(False)
        report.set_text(_('Testing hardware…'))
        def done(code, results):
            button.set_sensitive(True)
            if code:
                report.set_text(results)
                return
            report.set_text('\n'.join(f"{backend}  ·  {codec}  ·  " + (_('Unavailable') if error else 'OK')
                                      for backend, codec, error in results))
            report.set_tooltip_text('\n'.join(f'{backend} {codec}  {error.splitlines()[0]}'
                                              for backend, codec, error in results if error))
        host_task('hardware', done)

    def switch_language(self, code):
        if self.loading or not code or code == i18n.LANGUAGE: return
        i18n.save('language', code); self.reopen()

    def reopen(self):
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])

    # ---------- Wi-Fi power saving ----------
    def read_wifi(self): later(system.wifi_power_saving, self.show_wifi)

    def show_wifi(self, saving, _error):
        self.wifi_saving = saving; self.wifi_loading = True
        self.wifi_switch.set_active(saving is False); self.wifi_loading = False
        self.wifi_switch.set_sensitive(saving is not None and system.HELPER.exists() and not self.wifi_busy)
        self.wifi_state.set_text({True: _('Power saving is on'), False: _('Power saving is off'), None: _('Not on Wi-Fi')}[saving])
        style = self.wifi_state.get_style_context()
        for name, wanted in (('warn', saving is True), ('ok', saving is False), ('dim', saving is None)):
            (style.add_class if wanted else style.remove_class)(name)
        self.wifi_notice.set_visible(saving is True and system.HELPER.exists())

    def set_wifi_saving(self, saving):
        if self.wifi_busy: return
        def done(code, output):
            self.wifi_busy = False; self.read_wifi()
            if code != 0: self.tell(_('Wi-Fi power saving not changed: {}').format(last_line(output)))
            else: self.tell(_('Wi-Fi power saving is on again.') if saving else _('Wi-Fi power saving is off, now and after a restart.'))
        self.wifi_busy = True; self.wifi_switch.set_sensitive(False)
        background(['pkexec', str(system.HELPER), 'wifi-power-save', 'on' if saving else 'off'], done, PASSWORD_WAIT)

    # ---------- updates ----------
    def show_update(self, text=None, busy=False):
        """One button in one place: it checks, then installs what was found."""
        self.update_text = text; self.update_busy = busy; version = system.installed()
        self.update_button.set_label(_('Install {}').format(self.update_found) if self.update_found else _('Check for updates'))
        self.update_button.set_sensitive(bool(version) and system.HELPER.exists() and not busy)
        self.update_state.set_text(text or (_('Installed: {}').format(version) if version else _('Only for the Arch package.')))

    def update_clicked(self):
        if self.update_busy: return
        if self.update_found: self.install_update(self.update_found); return
        def done(found, error):
            self.update_found = found
            self.show_update(_('Could not check: {}').format(error) if error else
                             _('Installed: {}').format(system.installed()) + ('' if found else '  ·  ' + _('up to date')))
        self.show_update(_('Checking…'), True); later(system.latest, done)

    def install_update(self, version):
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text=_('Install Open Parsec {}?').format(version))
        dialog.format_secondary_text(_('The service restarts and anyone connected is disconnected. If you are connected through Parsec yourself, reconnect after a moment.'))
        dialog.add_buttons(_('Cancel'), Gtk.ResponseType.CANCEL, _('Install'), Gtk.ResponseType.OK)
        answer = dialog.run(); dialog.destroy()
        if answer != Gtk.ResponseType.OK: return
        def done(code, output):
            # Failed after installing, too, leaves new files under this window.
            if system.installed() != version:
                self.show_update(); self.tell(_('Not updated: {}').format(last_line(output))); return
            run(['systemctl', '--user', 'daemon-reload'], 20)
            run(['systemctl', '--user', 'try-restart', 'open-parsec-session.service', 'openparsec-clipboard.service'], 30)
            if code == 0: self.reopen()
            self.update_found = None; self.show_update(); self.tell(last_line(output))
        self.show_update(_('Downloading and installing…'), True)
        background(['pkexec', str(system.HELPER), 'update', version], done, None)

    def clipboard_enabled(self):
        try:
            return host('clipboard')
        except (OSError, subprocess.TimeoutExpired):
            return False

    def toggle_clipboard(self, active):
        if self.loading: return
        host_task('clipboard', lambda code, _: self.tell(i18n._('Clipboard updated.') if not code
                  else i18n._('Could not change the clipboard.')), active)

    def open_parsec(self):
        try:
            host('client')
        except OSError:
            self.tell(_('The official Parsec client is not installed.'))

    # ---------- live state ----------
    def render(self, online, state):
        changed = self.online != online
        self.online = online; self.state = state
        if changed and self.host_page.visible() and not self.host_page.busy:
            self.host_page.refresh()
        guests = state.get('guests', [])
        owner = any(g.get('owner') and g.get('connected') for g in guests)
        text = (_('Online  ·  {} session(s)').format(len(guests)) if guests else _('Online  ·  waiting for a client')) if online else _('Service stopped or unreachable')
        self.header.set_subtitle(text); self.status.set_text(text)
        self.status.get_style_context().remove_class('ok'); self.status.get_style_context().remove_class('off')
        self.status.get_style_context().add_class('ok' if online else 'off')
        self.service_button.set_label(_('Stop') if online else _('Start'))
        clip = (_('active with the owner') if owner else _('ready')) if state.get('clipboard_ready') and online else _('inactive')
        self.clip_status.set_text(_('Clipboard: {}').format(clip))
        second = state.get('secondary') or {}
        for labels, feed in zip(self.screen_cards, (state, second)):
            w, h = feed.get('width'), feed.get('height')
            if not online: result = _('Offline')
            elif not feed: result = _('Not streamed')
            elif not guests or (feed is second and not owner): result = _('Waiting')
            elif w and h and feed.get('fps') and feed.get('codec'): result = f"{w} × {h}  ·  {feed['fps']} FPS  ·  {feed['codec'].upper()}"
            else: result = _('Connecting…')
            labels['live'].set_text(result)
        self.fill_sessions(guests)
        if online and self.seen_state: self.notify_guests(guests)
        elif online: self.connected = {g.get('id') for g in guests if g.get('connected')}; self.seen_state = True
        if not self.indicator:
            return
        self.tray_status.set_label(text + (_('  ·  dual screen') if second and owner else ''))
        self.tray_service.set_label(_('Stop the service') if online else _('Start the service'))
        self.lib.app_indicator_set_icon_full(self.indicator, os.fsencode(LOGO), text.encode())

    # ---------- tray ----------
    def tray(self):
        self.indicator = None
        if SANDBOX: return
        try:
            self.lib = ctypes.CDLL('libayatana-appindicator3.so.1')
        except OSError:
            self.background = False
            self.tell(_('Tray indicator unavailable.'))
            return
        self.lib.app_indicator_new.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]; self.lib.app_indicator_new.restype = ctypes.c_void_p
        self.lib.app_indicator_set_status.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.lib.app_indicator_set_menu.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.lib.app_indicator_set_icon_full.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        ctypes.pythonapi.PyCapsule_GetPointer.argtypes = [ctypes.py_object, ctypes.c_char_p]; ctypes.pythonapi.PyCapsule_GetPointer.restype = ctypes.c_void_p
        self.indicator = self.lib.app_indicator_new(b'open-parsec', os.fsencode(LOGO), 0); self.lib.app_indicator_set_status(self.indicator, 1)
        self.menu = Gtk.Menu()
        self.tray_status = Gtk.MenuItem(label='Open Parsec'); self.tray_status.set_sensitive(False); self.menu.append(self.tray_status)
        self.menu.append(Gtk.SeparatorMenuItem())
        profiles = Gtk.MenuItem(label=_('Profiles')); self.profile_menu = Gtk.Menu(); profiles.set_submenu(self.profile_menu); self.menu.append(profiles)
        self.fill_profile_menu()
        self.tray_service = Gtk.MenuItem(label=_('Start the service')); self.tray_service.connect('activate', lambda *_a: self.toggle_service()); self.menu.append(self.tray_service)
        self.menu.append(Gtk.SeparatorMenuItem())
        for title, callback in [(_('Show Open Parsec'), lambda: self.activate()), (_('Parsec client'), self.open_parsec), (_('Quit'), self.quit_panel)]:
            item = Gtk.MenuItem(label=title); item.connect('activate', lambda _i, fn=callback: fn()); self.menu.append(item)
        self.menu.show_all()
        self.lib.app_indicator_set_menu(self.indicator, ctypes.pythonapi.PyCapsule_GetPointer(self.menu.__gpointer__, None))

    def fill_profile_menu(self):
        self.clear(self.profile_menu)
        for name in self.profiles():
            item = Gtk.MenuItem(label=self.profile_label(name)); item.connect('activate', lambda _i, n=name: self.apply_profile(n)); self.profile_menu.append(item)
        self.profile_menu.show_all()


if __name__ == '__main__':
    GLib.set_prgname(APP_ID)
    GLib.set_application_name('Open Parsec')
    Gtk.Window.set_default_icon_name(APP_ID)
    if not SANDBOX: replace_old()
    App().run([arg for arg in sys.argv if arg != '--background'])
