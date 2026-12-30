"""Shared Qt palette for the panel and the isolated native sign-in process."""
from PySide6.QtCore import QObject, Property, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from gi.repository import Gio, GLib
import theme


class Appearance(QObject):
    changed = Signal()

    def __init__(self, application, native_plasma=False):
        super().__init__(application)
        self.current = {}
        self.data = {}
        self.native_plasma = native_plasma
        self.preference = theme.choice()
        self.system_title_bar = theme.i18n.saved('system_title_bar') is True
        self.delay = QTimer(self, singleShot=True, interval=125)
        self.delay.timeout.connect(self.reload)
        self.bus = None
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.subscription = self.bus.signal_subscribe(
                theme.PORTAL, theme.INTERFACE, 'SettingChanged', theme.PATH, None,
                Gio.DBusSignalFlags.NONE, self.setting_changed)
            self.watch = Gio.bus_watch_name_on_connection(
                self.bus, theme.PORTAL, Gio.BusNameWatcherFlags.NONE,
                lambda *_: self.delay.start(), lambda *_: self.delay.start())
        except GLib.Error:
            pass
        self.gnome = theme.gnome_settings()
        if self.gnome:
            self.gnome.connect('changed', lambda *_: self.delay.start())
        self.monitors = []
        if native_plasma:
            for path in theme.kde_files():
                try:
                    monitor = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES)
                    monitor.connect('changed', lambda *_: self.delay.start())
                    self.monitors.append(monitor)
                except GLib.Error:
                    pass
        # Linux Qt normally dispatches GLib itself. Also support other dispatchers.
        if 'Glib' not in application.eventDispatcher().metaObject().className():
            self.pump = QTimer(self, interval=100)
            self.pump.timeout.connect(self.dispatch)
            self.pump.start()
        application.styleHints().colorSchemeChanged.connect(lambda *_: self.delay.start())
        self.reload()

    @staticmethod
    def dispatch():
        ctx = GLib.MainContext.default()
        for _ in range(16):
            if not ctx.iteration(False):
                break

    def setting_changed(self, bus, sender, path, interface, member, args):
        namespace = args.unpack()[0]
        if namespace == theme.APPEARANCE or namespace.startswith(theme.KDE):
            self.delay.start()

    def reload(self):
        try:
            self.data = theme.read_portal(self.bus) if self.bus else {}
        except GLib.Error:
            self.data = {}
        if self.gnome:
            self.data = theme.gnome_fallback(self.gnome, self.data)
        self.apply()

    def apply(self):
        hints = QGuiApplication.styleHints()
        self.current = theme.colours(self.data, self.preference, hints.colorScheme() == Qt.ColorScheme.Dark,
                                     theme.kde() if self.native_plasma else None)
        p = QPalette()
        roles = {'Window': 'window', 'WindowText': 'text', 'Base': 'field', 'AlternateBase': 'card',
                 'Text': 'text', 'Button': 'button', 'ButtonText': 'on_button', 'ToolTipBase': 'card',
                 'ToolTipText': 'text', 'Highlight': 'accent', 'HighlightedText': 'on_accent',
                 'PlaceholderText': 'dim', 'Link': 'accent', 'Mid': 'line', 'Accent': 'accent'}
        for name, key in roles.items():
            if hasattr(QPalette.ColorRole, name):
                p.setColor(getattr(QPalette.ColorRole, name), QColor(self.current[key]))
        for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
            p.setColor(QPalette.Disabled, role, QColor(self.current['dim']))
        QGuiApplication.setPalette(p)
        self.changed.emit()

    @Property('QVariantMap', notify=changed)
    def colors(self):
        return self.current

    @Property(str, notify=changed)
    def mode(self):
        return self.preference

    @Property(bool, notify=changed)
    def systemTitleBar(self):
        return self.system_title_bar

    @Slot(bool)
    def useSystemTitleBar(self, enabled):
        theme.i18n.save('system_title_bar', enabled)
        self.system_title_bar = enabled
        self.changed.emit()

    @Slot(str)
    def choose(self, value):
        if value in theme.CHOICES:
            theme.i18n.save('colours', value)
            self.preference = value
            self.apply()
