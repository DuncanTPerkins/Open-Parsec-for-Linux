"""Qt status notifier shared by the native panel and the Flatpak."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QWindow
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from gi.repository import Gio, GLib

from i18n import _

WATCHER = 'org.kde.StatusNotifierWatcher'
BADGES = {'offline': '#959ca5', 'idle': '#48aff4', 'connecting': '#ffc24c', 'active': '#46dd89'}


def summary(online, state, metrics, encoder):
    """Report established sessions separately from connection attempts."""
    if not online:
        return 'offline', _('Offline'), []
    guests = state.get('guests', [])
    clients = [g for g in guests if g.get('connected')]
    if not clients:
        if state.get('pending'):
            return 'connecting', _('Connection request'), []
        if state.get('signaling') == 'offline':
            return 'offline', _('Host running · Parsec offline'), []
        if state.get('signaling') == 'connecting':
            return 'connecting', _('Connecting to Parsec…'), []
        if guests:
            return 'connecting', _('Connecting…'), []
        return 'idle', _('Online  ·  waiting for a client'), []

    if len(clients) == 1:
        # A peer name must not add lines, rich text or menu accelerators.
        name = ' '.join(str(clients[0].get('name') or '').split())[:36]
        name = name.translate(str.maketrans('<>&', '‹›＆'))
        title = _('Connected') + ('  ·  ' + name if name else '')
    else:
        title = _('Online  ·  {} session(s)').format(len(clients))
    feeds = [state]
    if state.get('secondary') and any(g.get('owner') for g in clients):
        feeds.append(state['secondary'])
        title += _('  ·  dual screen')

    lines = []
    for feed, key in zip(feeds, ('mbps', 'mbps2')):
        parts = []
        if feed.get('width') and feed.get('height'):
            parts.append(f"{feed['width']} × {feed['height']}")
        if feed.get('fps'):
            parts.append(f"{feed['fps']} FPS")
        if feed.get('codec'):
            codec = feed['codec'].lower()
            parts.append({'h264': 'H.264', 'h265': 'HEVC'}.get(codec, codec.upper()))
        if key in metrics:
            parts.append(f"{metrics[key]:.1f} Mbit/s")
        if parts:
            lines.append('  ·  '.join(parts))

    details = []
    if 'nvenc' in metrics and encoder not in ('vaapi', 'software'):
        details.append(f"NVENC {metrics['nvenc']}%")
    if 'encode_ms' in metrics:
        details.append(f"{_('Encoding')} {metrics['encode_ms']:.1f} ms")
    if 'rtt' in metrics:
        details.append(f"RTT {metrics['rtt']:.1f} ms")
    if details:
        lines.append('  ·  '.join(details))
    return 'active', title, lines


def status_icon(logo, status):
    """Keep the existing logo recognisable at panel sizes and add a status dot."""
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(-23, -20, 130, 130, logo.pixmap(192, 192))
        painter.setPen(QPen(QColor('#19191c'), 5))
        painter.setBrush(QColor(BADGES[status]))
        painter.drawEllipse(61, 60, 31, 31)
    return QIcon(pixmap)


class Tray:
    def __init__(self, panel, window, logo):
        self.window, self.panel = window, panel
        self.logo = logo
        self.badge = None
        self.icon = QSystemTrayIcon(panel)
        self.menu = QMenu()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.activate)
        self.status = self.menu.addAction('Open Parsec')
        self.status.setEnabled(False)
        self.details = self.menu.addAction('')
        self.details.setEnabled(False)
        self.menu.addSeparator()
        self.open = self.menu.addAction(_('Open app'), self.show)
        self.restart = self.menu.addAction(_('Restart host'), lambda: panel.service('restart'))
        self.service = self.menu.addAction('', lambda: panel.service('stop' if panel.online else 'start'))
        self.presets = self.menu.addMenu(_('Profiles'))
        self.client = self.menu.addAction(_('Parsec client'), panel.openClient)
        self.menu.addSeparator()
        self.quit = self.menu.addAction(_('Quit'), lambda: panel.close(True))
        self.fill_profiles()
        panel.profilesChanged.connect(self.fill_profiles)
        panel.liveChanged.connect(self.update_status)
        panel.uiChanged.connect(self.update_actions)
        panel.focusRequested.connect(self.show)
        window.visibilityChanged.connect(self.visibility_changed)
        self.update_status()

        # On Wayland a watcher can exist without a panel displaying its items.
        # Restore a hidden window if the shell or its tray extension disappears.
        self.watcher = None
        if QApplication.platformName().startswith('wayland'):
            try:
                self.watcher = Gio.DBusProxy.new_for_bus_sync(
                    Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
                    WATCHER, '/StatusNotifierWatcher', WATCHER, None)
                self.watcher.connect('notify::g-name-owner', lambda *_: self.check_host())
                self.watcher.connect('g-signal', self.host_changed)
            except GLib.Error:
                pass
        self.check_host()

    def check_host(self):
        ready = QSystemTrayIcon.isSystemTrayAvailable()
        if self.watcher:
            prop = self.watcher.get_cached_property('IsStatusNotifierHostRegistered')
            ready = ready and bool(self.watcher.get_name_owner()) and (prop is None or prop.unpack())
        self.set_available(ready)

    def host_changed(self, proxy, sender, name, args):
        if name == 'StatusNotifierHostRegistered':
            self.set_available(QSystemTrayIcon.isSystemTrayAvailable())
        elif name == 'StatusNotifierHostUnregistered':
            self.set_available(False)

    def set_available(self, ready):
        if ready == self.panel.ui['trayAvailable']:
            return
        self.icon.setVisible(ready)
        self.panel.update(trayAvailable=ready)
        if not ready and not self.window.isVisible():
            self.show()

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show()

    def show(self):
        if self.window.windowState() == Qt.WindowMinimized:
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def visibility_changed(self, visibility):
        if visibility == QWindow.Minimized and self.panel.ui['minimizeToTray']:
            # Let Qt finish dispatching the window state change before hiding.
            QTimer.singleShot(0, self.hide_minimized)

    def hide_minimized(self):
        if self.window.visibility() == QWindow.Minimized:
            self.panel.hideToTray()

    def fill_profiles(self):
        self.presets.clear()
        for item in self.panel.savedProfiles:
            self.presets.addAction(item['label'], lambda checked=False, name=item['name']: self.panel.applyProfile(name))

    def update_actions(self):
        panel = self.panel
        busy = bool(panel.ui['busy'] or panel.mode_trial)
        ready = panel.ui['available'] and not busy
        self.restart.setEnabled(ready and panel.online)
        self.service.setEnabled(ready)
        self.client.setEnabled(ready)
        self.presets.setEnabled(ready)
        self.quit.setEnabled(not busy)

    def update_status(self):
        panel = self.panel
        badge, title, lines = summary(panel.online, panel.state, panel.metrics, panel.applied['encoder'])
        if badge != self.badge:
            self.icon.setIcon(status_icon(self.logo, badge))
            self.badge = badge
        tip = '\n'.join(['Open Parsec  ·  ' + title, *lines])
        if tip != self.icon.toolTip():
            self.icon.setToolTip(tip)
            self.status.setText(title)
            self.details.setVisible(bool(lines))
            self.details.setText(lines[-1] if lines else '')
        self.service.setText(_('Stop the service') if panel.online else _('Start the service'))
        self.update_actions()
