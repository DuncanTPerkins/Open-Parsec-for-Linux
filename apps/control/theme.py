"""Resolve desktop colours for Qt from the settings portal and native fallbacks."""
import configparser, os
from pathlib import Path
from gi.repository import Gio, GLib
import i18n

CHOICES = ('system', 'light', 'dark', 'purple')
PURPLE = {'window': '#17171a', 'side': '#1f1f23', 'card': '#26262b', 'inset': '#1f1f24', 'line': '#26262b', 'text': '#f2f2f5',
          'dim': '#9a9aa3', 'accent': '#a040ff', 'on_accent': '#ffffff', 'value': '#c99bff', 'button': '#30303a',
          'on_button': '#e6d4ff', 'hover': '#3b3b47', 'field': '#111114', 'notice': '#3a2a55',
          'ok': '#6fdc8c', 'warn': '#ffb454', 'off': '#ff6b6b'}
GNOME = 'org.gnome.desktop.interface'
GNOME_ACCENTS = {'blue': '#3584e4', 'teal': '#2190a4', 'green': '#3a944a', 'yellow': '#c88800', 'orange': '#ed5b00',
                 'red': '#e62d42', 'pink': '#d56199', 'purple': '#9141ac', 'slate': '#6f8396'}


def gnome_settings():
    if 'GNOME' not in os.getenv('XDG_CURRENT_DESKTOP', '').upper().split(':') or Path('/.flatpak-info').exists():
        return None
    source = Gio.SettingsSchemaSource.get_default()
    return Gio.Settings.new(GNOME) if source and source.lookup(GNOME, True) else None


def gnome_fallback(settings, data):
    # Older portals may publish the light/dark preference but omit the accent.
    result = dict(data.get(APPEARANCE, {}))
    schema = settings.props.settings_schema
    if 'color-scheme' not in result and schema.has_key('color-scheme'):
        value = settings.get_string('color-scheme')
        result['color-scheme'] = 1 if value == 'prefer-dark' else 2
    if 'accent-color' not in result and schema.has_key('accent-color'):
        hexcode = GNOME_ACCENTS.get(settings.get_string('accent-color'))
        if hexcode:
            result['accent-color'] = tuple(int(hexcode[i:i+2], 16) / 255 for i in (1, 3, 5))
    return data | {APPEARANCE: result}


def blend(a, b, part):
    """`part` of the way from one colour to the other, as #rrggbb."""
    a, b = ([int(c[at:at + 2], 16) for at in (1, 3, 5)] for c in (a, b))
    return '#' + ''.join(f'{round(x + (y - x) * part):02x}' for x, y in zip(a, b))


def shaded(p):
    """Derive borders and secondary text after applying the desktop colours."""
    return p | {
        'inset': p['window'], 'line': blend(p['card'], p['text'], 0.18), 'value': p['text'],
        'dim': blend(p['window'], p['text'], 0.68), 'hover': blend(p['button'], p['text'], 0.14),
        'notice': blend(p['window'], p['accent'], 0.25),
    }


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
        return rgb(found.get(f'Colors:{group}', name, fallback=''))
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


def choice():
    value = i18n.saved('colours'); return value if value in CHOICES else CHOICES[0]


APPEARANCE = 'org.freedesktop.appearance'
KDE = 'org.kde.kdeglobals.Colors:'
PORTAL = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
INTERFACE = 'org.freedesktop.portal.Settings'


def rgb(parts):
    if isinstance(parts, str):
        parts = parts.split(',')[:3]
    try:
        channels = [int(n) for n in parts]
        if len(channels) == 3 and all(0 <= n <= 255 for n in channels):
            return '#' + ''.join(f'{n:02x}' for n in channels)
    except (TypeError, ValueError, OverflowError):
        return None


def ink(background):
    def linear(n):
        return n / 12.92 if n <= .04045 else ((n + .055) / 1.055) ** 2.4
    r, g, b = (linear(int(background[i:i+2], 16) / 255) for i in (1, 3, 5))
    return '#101114' if .2126 * r + .7152 * g + .0722 * b > .19 else '#ffffff'


def colours(data, mode='system', fallback_dark=False, native=None):
    if mode == 'purple':
        return dict(PURPLE)
    appearance = data.get(APPEARANCE, {})
    scheme = appearance.get('color-scheme', 0)
    bg = rgb(data.get(KDE+'Window', {}).get('BackgroundNormal'))
    if not bg and native:
        bg = native['window']
    follows = mode == 'system'
    if follows and scheme not in (1, 2):
        dark = ink(bg) == '#ffffff' if bg else fallback_dark
    else:
        dark = scheme == 1 if follows else mode == 'dark'
    p = (dict(window='#222226', card='#303035', text='#f7f7fa', button='#424249',
              field='#19191c', side='#29292e', ok='#8ae6a0', warn='#ffbe6f', off='#ff8b86')
         if dark else
         dict(window='#f6f5f4', card='#ffffff', text='#252529', button='#e7e6e5',
              field='#ffffff', side='#eeedeb', ok='#167747', warn='#934c00', off='#bb2539'))
    p.update(accent='#3584e4', on_button=p['text'])
    if follows and bg and (ink(bg) == '#ffffff') == dark:
        if native and (ink(native['window']) == '#ffffff') == dark:
            p.update(native)
        for role, group, key in (
                ('window','Window','BackgroundNormal'), ('side','Header','BackgroundNormal'),
                ('field','View','BackgroundNormal'), ('card','View','BackgroundNormal'),
                ('text','Window','ForegroundNormal'), ('accent','Selection','BackgroundNormal'),
                ('button','Button','BackgroundNormal'), ('on_button','Button','ForegroundNormal'),
                ('ok','Window','ForegroundPositive'), ('warn','Window','ForegroundNeutral'),
                ('off','Window','ForegroundNegative')):
            p[role] = rgb(data.get(KDE+group, {}).get(key)) or p[role]
    accent = appearance.get('accent-color')
    if isinstance(accent, (tuple, list)) and len(accent) == 3 and all(
            isinstance(c, (float, int)) and 0 <= c <= 1 for c in accent):
        p['accent'] = rgb([round(c * 255) for c in accent])
    p['on_accent'] = ink(p['accent'])
    result = shaded(p)
    if appearance.get('contrast') == 1:
        result.update(line=p['text'], dim=p['text'])
    return result


def read_portal(bus):
    reply = bus.call_sync(PORTAL, PATH, INTERFACE, 'ReadAll',
                          GLib.Variant('(as)', ([APPEARANCE, KDE+'*'],)),
                          GLib.VariantType.new('(a{sa{sv}})'), Gio.DBusCallFlags.NONE, 1200, None)
    return reply.unpack()[0]
