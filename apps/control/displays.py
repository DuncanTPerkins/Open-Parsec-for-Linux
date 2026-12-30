"""Display modes of the user's session: Mutter's DisplayConfig here, Plasma in displays_kde."""
import os
from pathlib import Path

from gi.repository import Gio, GLib

FACE = 'org.gnome.Mutter.DisplayConfig'
PATH = '/org/gnome/Mutter/DisplayConfig'
SIGNATURE = '(uua(iiduba(ssa{sv}))a{sv})'
TEMPORARY, PERSISTENT = 1, 2
ERRORS = (GLib.Error, ValueError, OSError, StopIteration)
PLASMA = 'KDE' in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':')


def connected(root='/sys/class/drm'):
    """Lit connectors as the host names them: [('card1', 'DP-1'), ...]."""
    found = []
    for path in sorted(Path(root).glob('card[0-9]*-*')):
        try:
            lit = (path / 'status').read_text().strip() == 'connected' and (path / 'enabled').read_text().strip() == 'enabled'
        except OSError:
            continue
        if lit:
            found.append(tuple(path.name.split('-', 1)))
    return found


def session_name(connector):
    """Mutter calls the kernel's HDMI-A-1 HDMI-1; Plasma keeps its name."""
    return connector if PLASMA else connector.replace('HDMI-A-', 'HDMI-', 1)


def main_screen(found):
    """The monitor the host takes as main: the one chosen in Plasma, else the top left."""
    chosen = next((m['connector'] for m in found if m.get('primary')), None)
    if chosen:
        return chosen
    left, top = min((m['x'] for m in found), default=0), min((m['y'] for m in found), default=0)
    return next((m['connector'] for m in found if (m['x'], m['y']) == (left, top)), None)


def choose(config, lit, first):
    """The (main, second) connectors for these settings; None where there is none.

    `first` is the session's name for the screen the host picks by itself.
    """
    names = [name for _card, name in lit]
    main = config['output'].split(':', 1)[-1] or next((n for n in names if session_name(n) == first), None)
    main = main or (names[0] if names else None)
    saved = config['output2'] if config['output2'] != main else ''
    return main, saved or next((n for n in names if n != main), None)


def call(method, value=None):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return bus.call_sync(FACE, PATH, FACE, method, value, None,
                         Gio.DBusCallFlags.NONE, 3000, None).unpack()


def current_config(state):
    active = {spec[0]: next(m[0] for m in modes if m[6].get('is-current', False))
              for spec, modes, props in state[1]
              if any(m[6].get('is-current', False) for m in modes)}
    return [[x, y, scale, turn, primary, [[s[0], active[s[0]], {}] for s in specs]]
            for x, y, scale, turn, primary, specs, props in state[2]]


def monitors():
    """Each lit monitor: connector, display name, position and modes."""
    state = call('GetCurrentState')
    places = {spec[0]: logical[:2] for logical in state[2] for spec in logical[5]}
    found = []
    for spec, modes, props in state[1]:
        listed = []
        for ident, width, height, refresh, _scale, _scales, extra in modes:
            listed.append({'id': ident, 'width': width, 'height': height,
                           'refresh': refresh, 'vrr': ident.endswith('+vrr'),
                           'current': bool(extra.get('is-current', False)),
                           'preferred': bool(extra.get('is-preferred', False))})
        current = next((m for m in listed if m['current']), None)
        if spec[0] not in places:
            continue
        x, y = places[spec[0]]
        found.append({'connector': spec[0], 'name': props.get('display-name', spec[0]),
                      'vendor': spec[1], 'product': spec[2], 'modes': listed, 'current': current,
                      'x': x, 'y': y})
    return found


def snapshot():
    return current_config(call('GetCurrentState'))


def apply(config, method):
    state = call('GetCurrentState')
    props = {'layout-mode': GLib.Variant('u', state[3]['layout-mode'])} if 'layout-mode' in state[3] else {}
    call('ApplyMonitorsConfig', GLib.Variant(SIGNATURE, (state[0], method, config, props)))


def with_mode(connector, mode_id):
    """The current layout with one monitor switched to another mode.

    Screens to its right move by the change in width so nothing overlaps.
    """
    state = call('GetCurrentState')
    monitor = next((m for m in state[1] if m[0][0] == connector), None)
    if monitor is None:
        raise ValueError('Écran introuvable : ' + connector)
    old = next(m for m in monitor[1] if m[6].get('is-current', False))
    new = next((m for m in monitor[1] if m[0] == mode_id), None)
    if new is None:
        raise ValueError('Mode indisponible : ' + mode_id)
    config = current_config(state)
    logical = next(c for c in config if any(o[0] == connector for o in c[5]))
    if len(logical[5]) != 1:
        raise ValueError('Écrans en miroir : à régler dans GNOME')
    turned = logical[3] % 2
    delta = round(((new[2] if turned else new[1]) - (old[2] if turned else old[1])) / logical[2])
    for c in config:
        if c is not logical and c[0] > logical[0]:
            c[0] += delta
    logical[5][0][1] = mode_id
    return config


if PLASMA:
    from displays_kde import apply, monitors, snapshot, with_mode  # noqa: F401,E402
