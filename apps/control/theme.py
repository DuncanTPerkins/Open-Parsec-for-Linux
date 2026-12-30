"""The panel's colours: the system's own, or Open Parsec's purple."""
import configparser, os
from pathlib import Path
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gio, GLib, Gtk
import i18n

CHOICES = ('system', 'purple')
PURPLE = {'window': '#17171a', 'side': '#1f1f23', 'card': '#26262b', 'inset': '#1f1f24', 'line': '#26262b', 'text': '#f2f2f5',
          'dim': '#9a9aa3', 'accent': '#a040ff', 'on_accent': '#ffffff', 'value': '#c99bff', 'button': '#30303a',
          'on_button': '#e6d4ff', 'hover': '#3b3b47', 'field': '#111114', 'notice': '#3a2a55',
          'ok': '#6fdc8c', 'warn': '#ffb454', 'off': '#ff6b6b'}
GNOME = 'org.gnome.desktop.interface'
GNOME_ACCENTS = {'blue': '#3584e4', 'teal': '#2190a4', 'green': '#3a944a', 'yellow': '#c88800', 'orange': '#ed5b00',
                 'red': '#e62d42', 'pink': '#d56199', 'purple': '#9141ac', 'slate': '#6f8396'}
CSS = '''
window, dialog, .main { background: @op_window; color: @op_text; }
headerbar { background: @op_side; color: @op_text; border: none; box-shadow: none; }
headerbar .title, headerbar .subtitle { color: @op_text; }
stacksidebar, stacksidebar list { background: @op_side; border: none; }
stacksidebar row { background: transparent; padding: 12px 18px; color: @op_dim; border-radius: 8px; margin: 2px 8px; }
stacksidebar row:hover { background: @op_hover; }
stacksidebar row:selected { background: @op_accent; color: @op_on_accent; }
stacksidebar row label { color: inherit; }
.card { background: @op_card; border: 1px solid @op_line; border-radius: 12px; padding: 17px; }
.inset { background: @op_inset; border: 1px solid @op_line; border-radius: 8px; padding: 11px; }
.title { font-size: 20px; font-weight: 600; }
.heading { font-size: 15px; font-weight: 600; }
.dim { color: @op_dim; }
.value { font-size: 22px; font-weight: 600; color: @op_value; }
.ok { color: @op_ok; } .warn { color: @op_warn; } .off { color: @op_off; }
button:not(.titlebutton) { background: @op_button; color: @op_on_button; border: 1px solid @op_line; box-shadow: none; text-shadow: none; padding: 6px 13px; border-radius: 8px; }
button:not(.titlebutton):hover { background: @op_hover; }
button:not(.titlebutton):disabled { color: @op_dim; }
button.primary:not(.titlebutton) { background: @op_accent; color: @op_on_accent; }
button.danger:not(.titlebutton) { color: @op_off; }
entry, spinbutton { background: @op_field; color: @op_text; border: 1px solid @op_line; box-shadow: none; border-radius: 8px; }
entry:focus, spinbutton:focus { border-color: @op_accent; }
spinbutton entry { border: none; }
menu, .menu { background: @op_card; color: @op_text; }
menuitem:hover { background: @op_accent; color: @op_on_accent; }
switch { background: @op_button; border: 1px solid @op_line; }
switch:checked { background: @op_accent; }
textview, textview text { background: @op_field; color: @op_text; font-family: monospace; font-size: 11px; }
infobar revealer > box { background: @op_notice; }
infobar revealer > box label { color: @op_text; }
infobar button.primary label { color: @op_on_accent; }
'''


def blend(a, b, part):
    """`part` of the way from one colour to the other, as #rrggbb."""
    a, b = ([int(c[at:at + 2], 16) for at in (1, 3, 5)] for c in (a, b))
    return '#' + ''.join(f'{round(x + (y - x) * part):02x}' for x, y in zip(a, b))


def shaded(p):
    """The colours no system names, made from the ones it does."""
    return {'inset': p['window'], 'line': blend(p['card'], p['text'], 0.18), 'value': p['text'],
            'dim': blend(p['window'], p['text'], 0.68), 'hover': blend(p['button'], p['text'], 0.14),
            'notice': blend(p['window'], p['accent'], 0.25)} | p


def kde_files():
    config = Path(GLib.get_user_config_dir())
    return [Path('/etc/xdg/kdeglobals'), config / 'kdedefaults/kdeglobals', config / 'kdeglobals']


def kde():
    """The Plasma colour scheme in use, or None when it cannot be told."""
    def reader(files):
        found = configparser.ConfigParser(strict=False, interpolation=None); found.optionxform = str
        for path in files:
            try: found.read_string(path.read_text(errors='replace'))
            except (OSError, configparser.Error): continue
        return found
    scheme = os.path.basename(reader(kde_files()).get('General', 'ColorScheme', fallback='') or 'BreezeLight')
    folders = [GLib.get_user_data_dir(), *GLib.get_system_data_dirs()]
    base = next((path for path in (Path(f) / 'color-schemes' / f'{scheme}.colors' for f in folders) if path.exists()), None)
    # What Plasma wrote for this user wins: it has their accent colour in it.
    found = reader(([base] if base else []) + kde_files())

    def colour(group, name):
        parts = found.get(f'Colors:{group}', name, fallback='').split(',')[:3]
        return '#' + ''.join(f'{min(int(part), 255):02x}' for part in parts) if len(parts) == 3 else None
    try:
        window = colour('Window', 'BackgroundNormal')
        p = {'window': window, 'side': colour('Header', 'BackgroundNormal') or window, 'card': colour('View', 'BackgroundNormal'),
             'field': colour('View', 'BackgroundNormal'), 'text': colour('Window', 'ForegroundNormal'),
             'accent': colour('Selection', 'BackgroundNormal'), 'on_accent': colour('Selection', 'ForegroundNormal'),
             'button': colour('Button', 'BackgroundNormal'), 'on_button': colour('Button', 'ForegroundNormal'),
             'ok': colour('Window', 'ForegroundPositive'), 'warn': colour('Window', 'ForegroundNeutral'),
             'off': colour('Window', 'ForegroundNegative')}
    except ValueError: return None
    return shaded(p) if all(p.values()) else None


def gnome_settings():
    source = Gio.SettingsSchemaSource.get_default()
    return Gio.Settings.new(GNOME) if source and source.lookup(GNOME, True) else None


def gtk():
    """The GTK theme's colours, for every other desktop."""
    settings = gnome_settings(); keys = settings.list_keys() if settings else ()
    if 'color-scheme' in keys and settings.get_string('color-scheme') == 'prefer-dark':
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
    elif 'color-scheme' in keys:
        Gtk.Settings.get_default().reset_property('gtk-application-prefer-dark-theme')
    context = Gtk.Window().get_style_context()

    def colour(name, fallback):
        known, value = context.lookup_color(name)
        return '#' + ''.join(f'{round(v * 255):02x}' for v in (value.red, value.green, value.blue)) if known else fallback
    window, text = colour('theme_bg_color', '#f6f5f4'), colour('theme_fg_color', '#2e3436')
    card = colour('theme_base_color', window)
    accent = GNOME_ACCENTS.get(settings.get_string('accent-color')) if 'accent-color' in keys else None
    return shaded({'window': window, 'side': window, 'card': card, 'field': card, 'text': text,
                   'accent': accent or colour('theme_selected_bg_color', '#3584e4'),
                   'on_accent': '#ffffff' if accent else colour('theme_selected_fg_color', '#ffffff'),
                   'button': blend(window, text, 0.08), 'on_button': text, 'ok': colour('success_color', '#26a269'),
                   'warn': colour('warning_color', '#cd9309'), 'off': colour('error_color', '#e01b24')})


def choice():
    value = i18n.saved('colours'); return value if value in CHOICES else CHOICES[0]


class Theme:
    """Keeps the panel in the chosen colours, and follows the system while it changes."""
    def __init__(self, screen, plasma):
        self.plasma = plasma; self.waiting = False; self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply()
        # Kept, or they stop watching.
        self.watched = [Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES) for path in kde_files()] if plasma else []
        for monitor in self.watched: monitor.connect('changed', self.changed)
        Gtk.Settings.get_default().connect('notify::gtk-theme-name', self.changed)
        self.gnome = gnome_settings()
        if self.gnome: self.gnome.connect('changed', self.changed)

    def changed(self, *_args):
        # Plasma writes the file several times for one change.
        if self.waiting: return
        self.waiting = True; GLib.timeout_add(400, self.settled)

    def settled(self): self.waiting = False; self.apply(); return False

    def choose(self, value): i18n.save('colours', value); self.apply()

    def apply(self):
        p = PURPLE if choice() == 'purple' else (kde() if self.plasma else None) or gtk()
        names = ''.join(f'@define-color op_{name} {value};\n' for name, value in p.items())
        self.provider.load_from_data((names + CSS).encode())
