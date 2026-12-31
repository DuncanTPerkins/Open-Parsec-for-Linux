"""Qt status notifier shared by the native panel and the Flatpak."""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QWindow
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from gi.repository import Gio, GLib

from i18n import _

WATCHER = 'org.kde.StatusNotifierWatcher'
BADGES = {'offline': '#959ca5', 'idle': '#48aff4', 'connecting': '#ffc24c', 'active': '#46dd89'}


def stream_details(state, metrics):
    """Use measured FPS if available and label configured rates separately."""
    feeds = [state]
    if state.get('secondary') and any(g.get('owner') and g.get('connected') for g in state.get('guests', [])):
        feeds.append(state['secondary'])

    lines = []
    for feed, suffix in zip(feeds, ('', '2')):
        key, fps = 'mbps' + suffix, 'fps' + suffix
        parts = []
        if feed.get('width') and feed.get('height'):
            parts.append(f"{feed['width']} × {feed['height']}")
        if feed.get('active_encoder'):
            parts.append(feed['active_encoder'].upper())
        if metrics.get(fps) is not None:
            parts.append(str(metrics[fps]) + ' FPS')
        elif feed.get('fps'):
            parts.append(f"{_('Target')} {feed['fps']} FPS")
        if feed.get('codec'):
            codec = feed['codec'].lower()
            parts.append({'h264': 'H.264', 'h265': 'HEVC'}.get(codec, codec.upper()))
        if key in metrics:
            parts.append(f"{metrics[key]:.1f} Mbit/s")
        if parts:
            lines.append('  ·  '.join(parts))

    details = []
    if 'nvenc' in metrics:
        details.append(f"{_('GPU-wide NVENC')} {metrics['nvenc']}%")
    if 'encode_ms' in metrics:
        details.append(f"{_('Encoding')} {metrics['encode_ms']:.1f} ms")
    if 'rtt' in metrics:
        details.append(f"RTT {metrics['rtt']:.1f} ms")
    if details:
        lines.append('  ·  '.join(details))
    return lines


def status_icon(logo, status):
    """Render each tray size from the vector, keeping the badge outside the pointer."""
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64, 96):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        with QPainter(pixmap) as painter:
            logo.paint(painter, pixmap.rect())
            painter.setRenderHint(QPainter.Antialiasing)
            painter.scale(size / 32, size / 32)
            painter.setPen(QPen(QColor('#19191c'), 2))
            painter.setBrush(QColor(BADGES[status]))
            painter.drawEllipse(QRectF(20, 20, 10, 10))
        icon.addPixmap(pixmap)
    return icon


class Tray:
    def __init__(self, panel, window, logo):
        self.window, self.panel = window, panel
        self.was_maximized = window.visibility() == QWindow.Maximized
        self.logo = logo
        self.badge = None
        self.icon = QSystemTrayIcon(panel)
        self.menu = QMenu()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.activate)
        self.status = self.menu.addAction('Parallax')
        self.status.setEnabled(False)
        self.details = self.menu.addAction('')
        self.details.setEnabled(False)
        self.menu.addSeparator()
        self.open = self.menu.addAction(_('Open app'), self.show)
        self.restart = self.menu.addAction(_('Restart host'), self.request_restart)
        self.service = self.menu.addAction('', self.toggle_host)
        self.presets = self.menu.addMenu(_('Profiles'))
        self.client = self.menu.addAction(_('Parsec client'), panel.openClient)
        self.menu.addSeparator()
        self.quit = self.menu.addAction(_('Quit'), lambda: panel.close(True))
        self.fill_profiles()
        panel.profilesChanged.connect(self.fill_profiles)
        panel.readinessChanged.connect(self.update_status)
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
        if self.was_maximized:
            self.window.showMaximized()
        elif self.window.windowState() == Qt.WindowMinimized:
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def visibility_changed(self, visibility):
        if visibility in (QWindow.Windowed, QWindow.Maximized):
            self.was_maximized = visibility == QWindow.Maximized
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

    def toggle_host(self):
        if self.panel.online and self.panel.access['count']:
            self.show()
            self.panel.stopRequested.emit()
        else:
            self.panel.service('stop' if self.panel.online else 'start')

    def request_restart(self):
        if self.panel.access['count']:
            self.show()
        self.panel.restartRequested.emit()

    def update_actions(self):
        panel = self.panel
        busy = bool(panel.ui['busy'] or panel.mode_trial)
        ready = panel.ui['available'] and not busy
        self.restart.setEnabled(ready and panel.online and not panel.setup_required)
        self.service.setEnabled(ready and (panel.online or not panel.setup_required))
        self.client.setVisible(panel.clientAvailable)
        self.client.setEnabled(ready)
        self.presets.setEnabled(ready and not panel.dirty and not panel.setup_required)
        self.quit.setEnabled(not busy)

    def update_status(self):
        panel = self.panel
        access = panel.access
        badge, title = access['badge'], access['headline']
        lines = stream_details(panel.state, panel.metrics) if access['count'] else []
        if badge != self.badge:
            self.icon.setIcon(status_icon(self.logo, badge))
            self.badge = badge
        tip = '\n'.join(['Parallax  ·  ' + title, *lines])
        if tip != self.icon.toolTip():
            self.icon.setToolTip(tip)
            self.status.setText(title)
            self.details.setVisible(bool(lines))
            self.details.setText(lines[-1] if lines else '')
        self.service.setText(_('Stop the service') if panel.online else _('Start the service'))
        self.update_actions()
