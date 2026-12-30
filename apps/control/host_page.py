"""First launch and recurring checks share a single host management page."""
from gi.repository import GLib, Gtk
import bridge
import host_setup
import i18n
from i18n import _


def checks(info, connected, companion):
    """None means idle by choice, distinct from an unhealthy service."""
    installed = info['kind'] != 'missing'
    idle = not info['boot'] and info['service'] == 'inactive'
    version = info['version'] or (_('Older installation') if installed else _('Not installed'))
    yield _('Host files'), info['files'] and info['version'] == host_setup.VERSION, version
    yield _('Desktop companion'), companion, _('Connected') if companion else _('Unavailable')
    for key, title in [('service', _('Hosting service')), ('session', _('Session helper'))]:
        state = info[key]
        if state == 'inactive' and idle:
            yield title, None, _('Stopped on demand')
        else:
            yield title, state == 'active', _(state.capitalize())
    yield _('Host connection'), True if connected else None if idle else False, (
        _('Connected') if connected else _('Waiting for start') if idle else _('Unreachable'))
    yield _('Wayland session'), info['wayland'], _('Active') if info['wayland'] else _('Unavailable')
    yield _('Active displays'), info['outputs'] > 0, str(info['outputs'])
    yield _('Desktop audio'), info['audio'], _('Socket available') if info['audio'] else _('Check PipeWire or PulseAudio')
    yield _('Remote input'), info['input'], _('Device present') if info['input'] else _('Check the uinput module')


class HostPage:
    def __init__(self, app, later, host, host_task):
        self.app = app
        self.later, self.host, self.host_task = later, host, host_task
        self.box = app.page(_('Host'), 'host')
        self.busy = False
        self.info = None
        self.error = ''
        self.step = i18n.saved('host_step') if bridge.SANDBOX else None
        self.app.stack.connect('notify::visible-child', self.selected)
        self.app.stack.get_child_by_name('host').show_all()
        if app.setup_error or self.step or app.host_upgrade:
            self.app.stack.set_visible_child_name('host')
        if self.visible() and not self.busy:
            self.refresh()

    def visible(self):
        return self.app.stack.get_visible_child_name() == 'host'

    def selected(self, *_args):
        if self.visible() and not self.busy:
            self.refresh()

    def row(self, parent):
        box = Gtk.Box(spacing=10)
        parent.pack_start(box, False, False, 0)
        return box

    def wait(self, message, changing=False):
        self.busy = True
        self.app.host_transaction = changing
        if changing:
            self.app.service_button.set_sensitive(False)
            self.app.window.get_child().set_sensitive(False)
        self.app.clear(self.box)
        row = self.row(self.box)
        spinner = Gtk.Spinner()
        row.pack_start(spinner, False, False, 0)
        spinner.start()
        self.app.text(row, message, 'heading')
        self.box.show_all()

    def ready(self):
        self.busy = self.app.host_transaction = False
        self.app.window.get_child().set_sensitive(True)
        self.app.service_button.set_sensitive(True)

    def refresh(self, error=''):
        if self.busy:
            return
        self.error = error
        self.wait(_('Checking this computer…'))

        def check():
            info = bridge.manage('check')
            try:
                companion = self.host('version') == host_setup.VERSION
            except (OSError, ValueError):
                companion = False
            return info, companion

        def done(result, failure):
            self.ready()
            self.app.clear(self.box)
            if failure:
                self.app.card(self.box, _('Could not check the host'), str(failure))
                self.app.text(self.box, _('Check that Python 3 is installed on this computer and that the Flatpak has permission to run host commands.'), 'dim')
                self.app.button(self.row(self.box), _('Try again'), self.refresh)
            else:
                self.info, self.companion = result
                self.draw()
            self.box.show_all()
        self.later(check, done)

    def draw(self):
        app, info = self.app, self.info
        missing = info['kind'] == 'missing'
        current = info['files'] and info['version'] == host_setup.VERSION
        if self.error:
            app.text(self.box, self.error, 'warn').set_selectable(True)
        if bridge.SANDBOX and (missing or app.setup_error or not current):
            self.setup(missing, current)
            if missing:
                return
        elif bridge.SANDBOX and self.step in ('login', 'start', 'verify'):
            self.next_step()
        self.health()
        if bridge.SANDBOX and info['kind'] in ('pacman', 'native'):
            self.maintenance(current)

    def setup(self, missing, current):
        app, info = self.app, self.info
        if current and self.companion and app.setup_error:
            app.card(self.box, _('Host found'), app.setup_error)
            app.button(self.row(self.box), _('Reconnect'), app.reopen, 'primary')
            return
        if info['kind'] == 'pacman':
            app.card(self.box, _('Managed by pacman'),
                     _('Update the package in your software manager or uninstall it here before installing the bundled host.'))
            return
        if self.step == 'removed' and missing:
            app.text(self.box, _('Host removed. Your settings and saved sign-in are still on this PC.'), 'ok')
        title = _('Set up this computer') if missing else _('Update the host') if not current else _('Repair the host')
        app.text(self.box, title, 'title')
        if missing:
            app.text(self.box, _('Step 1 of 3 · Install the host, sign in to Parsec, then start hosting.'), 'dim')
        else:
            app.text(self.box, _('Keep your settings and saved sign-in while replacing the host and its helpers.'), 'dim')
        card = app.card(self.box, _('Open Parsec host {}').format(host_setup.VERSION),
                        _('Includes the streaming service, session helper and desktop controls. Your software manager may install missing dependencies.'))
        self.boot = Gtk.CheckButton(label=_('Start hosting at boot'), active=info['boot'])
        card.pack_start(self.boot, False, False, 0)
        app.text(card, _('Leave this off to start manually and stop when you close the panel.'), 'dim')
        app.text(card, _('The Flatpak can run host commands. Administrator approval lets your active local account control this service and apply settings without another password.'), 'dim')
        if info['blocked']:
            app.text(card, _(info['blocked']), 'warn')
        line = self.row(card)
        if not info['blocked']:
            app.button(line, _('Install host') if missing else _('Update host') if not current else _('Reinstall host'),
                       lambda: self.confirm('install' if missing else 'reinstall', self.boot.get_active()), 'primary')
        if missing:
            app.button(line, _('Check again'), self.refresh)
            app.button(line, _('Close'), app.quit)

    def next_step(self):
        app = self.app
        if self.step == 'login':
            card = app.card(self.box, _('Step 2 of 3 · Sign in to Parsec'),
                            _('The native sign-in window sends your details to Parsec. Approve saving the session on this computer.'))
            app.button(self.row(card), _('Sign in'), self.login, 'primary')
        elif app.online:
            card = app.card(self.box, _('Host connected'),
                            _('The local service is responding. Review the checks below before connecting from another computer.'))
            app.button(self.row(card), _('Open dashboard'), self.finish, 'primary')
        else:
            card = app.card(self.box, _('Step 3 of 3 · Start hosting'),
                            _('Start the session helper and the streaming service. You can stop them from the header.'))
            line = self.row(card)
            app.button(line, _('Start host'), self.start, 'primary')
            app.button(line, _('Sign in again'), self.login)

    def health(self):
        app = self.app
        rows = list(checks(self.info, app.online, self.companion))
        card = app.card(self.box)
        line = self.row(card)
        title = Gtk.Label(label=_('System check'), xalign=0)
        title.get_style_context().add_class('heading')
        line.pack_start(title, True, True, 0)
        app.button(line, _('Check again'), self.refresh)
        grid = Gtk.Grid(row_spacing=9, column_spacing=10)
        card.pack_start(grid, False, False, 0)
        for index, (name, ok, value) in enumerate(rows):
            icon = 'emblem-ok-symbolic' if ok else 'media-playback-pause-symbolic' if ok is None else 'dialog-warning-symbolic'
            image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
            image.get_style_context().add_class('ok' if ok else 'dim' if ok is None else 'warn')
            image.get_accessible().set_name(_('Passed') if ok else _('Idle') if ok is None else _('Check required'))
            grid.attach(image, 0, index, 1, 1)
            grid.attach(Gtk.Label(label=name, xalign=0, hexpand=True), 1, index, 1, 1)
            grid.attach(Gtk.Label(label=value, xalign=1, wrap=True), 2, index, 1, 1)
        app.text(card, _('Local checks only. Connect from another device to test remote access.'), 'dim')
        if self.companion and not app.setup_error:
            line = self.row(card)
            report = app.text(card, '', 'dim')
            report.set_no_show_all(True)
            def probe():
                report.show()
                app.test_hardware(button, report)
            button = app.button(line, _('Test video hardware'), probe)
            if not app.online and not self.step:
                app.button(line, _('Sign in'), self.login)

    def maintenance(self, current):
        app, info = self.app, self.info
        card = app.card(self.box, _('Manage installation'),
                        _('Reinstalling or uninstalling disconnects clients. Your settings and saved sign-in are kept.'))
        line = self.row(card)
        if current and not info['blocked'] and not app.setup_error and info['kind'] == 'native':
            app.button(line, _('Reinstall host'), lambda: self.confirm('reinstall', info['boot']))
        app.button(line, _('Uninstall host'), lambda: self.confirm('uninstall', info['boot']), 'danger')

    def confirm(self, action, boot):
        if self.busy:
            return
        if self.app.applied != self.app.config:
            self.app.tell(_('Apply or discard your changes first.'))
            return
        label = {'install': _('Install host'), 'reinstall': _('Reinstall host'),
                 'uninstall': _('Uninstall host')}[action]
        dialog = Gtk.MessageDialog(transient_for=self.app.window, modal=True, text=label + '?',
                                   message_type=Gtk.MessageType.QUESTION)
        if action == 'uninstall':
            message = _('Stop hosting and remove the native service, helpers and permissions. The Flatpak, settings, saved sign-in and system dependencies stay installed.')
            if self.info['kind'] == 'pacman':
                message += ' ' + _('This removes the open-parsec package with pacman.')
        else:
            message = _('Install the bundled host and its dependencies with administrator approval. Your active local account will be allowed to control hosting and apply settings without a password.')
            message += ' ' + (_('Hosting will start at boot.') if boot else _('Hosting will start on demand.'))
        if action != 'install':
            message += ' ' + _('Connected clients will be disconnected.')
        dialog.format_secondary_text(message)
        dialog.add_button(_('Cancel'), Gtk.ResponseType.CANCEL)
        dialog.add_button(label, Gtk.ResponseType.OK).get_style_context().add_class('danger' if action == 'uninstall' else 'primary')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        accepted = dialog.run() == Gtk.ResponseType.OK
        dialog.destroy()
        if accepted:
            self.change(action, boot)

    def save_step(self, step):
        self.step = step
        i18n.save('host_step', step)

    def change(self, action, boot):
        self.wait(_('Waiting for approval and removing the host…') if action == 'uninstall'
                  else _('Waiting for approval and installing the host…'), changing=True)

        def done(result, error):
            self.ready()
            if error:
                self.refresh(str(error))
                return
            self.save_step('removed' if action == 'uninstall' else
                           'login' if not result['signed_in'] else 'verify' if result['running'] else 'start')
            if hasattr(self.app, 'channel'):
                self.app.channel.stop.set()
            self.app.reopen()
        self.later(lambda: bridge.manage(action, 'boot' if boot else 'on-demand'), done)

    def login(self):
        self.wait(_('Waiting for sign-in…'), changing=True)
        def done(code, message):
            self.ready()
            if not code:
                self.save_step('start')
            self.refresh(_('Sign-in cancelled or failed.') if code else '')
        self.host_task('setup-login', done)

    def start(self):
        self.wait(_('Starting the host…'), changing=True)
        def done(code, message):
            if code:
                self.ready()
                self.refresh(message)
                return
            self.save_step('verify')
            self.await_connection(20)
        self.host_task('service', done, 'start')

    def await_connection(self, remaining):
        if remaining and not self.app.online:
            GLib.timeout_add(500, self.await_connection, remaining - 1)
        else:
            self.ready()
            self.refresh('' if self.app.online else _('Still waiting for the host. Check the log or sign in again.'))

    def finish(self):
        self.save_step(None)
        self.app.stack.set_visible_child_name('home')
