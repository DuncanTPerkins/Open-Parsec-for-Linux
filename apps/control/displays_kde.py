"""Plasma display modes through kscreen-doctor, in the user's session.

Same interface as the Mutter code in displays.py. Plasma numbers its modes
per boot, so a mode is named here by what it is ("2560x1440@59.951"), which is
what makes one safe to keep in a profile.
"""
import json
import subprocess
from pathlib import Path

TOOL = 'kscreen-doctor'
QUARTER_TURNS = (2, 8, 32, 128)  # KScreen's left, right, flipped90, flipped270


def run(*args):
    try:
        done = subprocess.run([TOOL, *args], capture_output=True, text=True, timeout=8)
    except FileNotFoundError:
        raise ValueError('kscreen-doctor is missing: install libkscreen') from None
    except subprocess.TimeoutExpired:
        raise ValueError('Plasma did not answer') from None
    if done.returncode != 0:
        raise ValueError((done.stderr or done.stdout).strip() or 'kscreen-doctor failed')
    return done.stdout


def outputs():
    try:
        listed = json.loads(run('-j'))['outputs']
    except (json.JSONDecodeError, KeyError, TypeError):
        raise ValueError('Unexpected answer from kscreen-doctor') from None
    return [o for o in listed if o.get('connected') and o.get('enabled')]


def mode_id(mode):
    return f"{mode['size']['width']}x{mode['size']['height']}@{mode['refreshRate']:.3f}"


def current_mode(output):
    return next((m for m in output['modes'] if m['id'] == output['currentModeId']), None)


def screen_name(connector):
    """The model name in the screen's EDID, or the connector without one."""
    for path in sorted(Path('/sys/class/drm').glob(f'card[0-9]*-{connector}/edid')):
        try:
            edid = path.read_bytes()
        except OSError:
            continue
        for at in (54, 72, 90, 108):
            if edid[at:at + 5] == b'\0\0\0\xfc\0':
                name = edid[at + 5:at + 18].split(b'\n')[0].decode('ascii', 'ignore').strip()
                if name:
                    return name
    return connector


def monitors():
    """Each lit monitor, shaped like displays.monitors()."""
    found = []
    listed_outputs = outputs()
    first = min((o['priority'] for o in listed_outputs if o.get('priority')), default=None)
    for output in listed_outputs:
        now = current_mode(output)
        preferred = {mode_id(m) for m in output['modes'] if m['id'] in output.get('preferredModes', [])}
        listed = {}
        for mode in output['modes']:
            ident = mode_id(mode)
            # Screens repeat a timing under several numbers; one entry is enough.
            listed.setdefault(ident, {
                'id': ident, 'width': mode['size']['width'], 'height': mode['size']['height'],
                'refresh': mode['refreshRate'], 'vrr': False,
                'current': now is not None and ident == mode_id(now),
                'preferred': ident in preferred})
        modes = list(listed.values())
        found.append({'connector': output['name'], 'name': screen_name(output['name']),
                      'vendor': '', 'product': '', 'modes': modes, 'hdr': output.get('hdr'),
                      'current': next((m for m in modes if m['current']), None),
                      'x': output['pos']['x'], 'y': output['pos']['y'],
                      'primary': first is not None and output.get('priority') == first})
    return found


def snapshot():
    return {o['name']: {'mode': mode_id(current_mode(o)), 'x': o['pos']['x'], 'y': o['pos']['y']}
            for o in outputs() if current_mode(o)}


def arguments(config, listed):
    """The kscreen-doctor settings for a layout; refuses what is not there."""
    args = []
    for name, wanted in config.items():
        output = next((o for o in listed if o['name'] == name), None)
        if output is None:
            raise ValueError('Screen not found: ' + name)
        now = current_mode(output)
        if now is None or mode_id(now) != wanted['mode']:
            mode = next((m for m in output['modes'] if mode_id(m) == wanted['mode']), None)
            if mode is None:
                raise ValueError('Mode not available: ' + wanted['mode'])
            args.append(f"output.{name}.mode.{mode['id']}")
        if (output['pos']['x'], output['pos']['y']) != (wanted['x'], wanted['y']):
            args.append(f"output.{name}.position.{wanted['x']},{wanted['y']}")
    return args


def apply(config, _method):
    """Plasma remembers every change, so there is no temporary one to ask for."""
    args = arguments(config, outputs())
    if not args:
        return
    run(*args)
    # The tool can exit cleanly on a change the compositor refused.
    now = snapshot()
    for name, wanted in config.items():
        if now.get(name, {}).get('mode') != wanted['mode']:
            raise ValueError(f"Plasma did not switch {name} to {wanted['mode']}")


def with_mode(connector, ident):
    return planned(outputs(), connector, ident)


def planned(listed, connector, ident):
    """The current layout with one screen switched; those to its right follow."""
    target = next((o for o in listed if o['name'] == connector), None)
    if target is None:
        raise ValueError('Screen not found: ' + connector)
    new = next((m for m in target['modes'] if mode_id(m) == ident), None)
    old = current_mode(target)
    if new is None or old is None:
        raise ValueError('Mode not available: ' + ident)
    if target.get('replicationSource') or any(o.get('replicationSource') == target['id'] for o in listed):
        raise ValueError('Mirrored screens: change them in System Settings')
    side = 'height' if target.get('rotation') in QUARTER_TURNS else 'width'
    delta = round((new['size'][side] - old['size'][side]) / (target.get('scale') or 1))
    config = {o['name']: {'mode': mode_id(current_mode(o)), 'x': o['pos']['x'], 'y': o['pos']['y']}
              for o in listed if current_mode(o)}
    for name, place in config.items():
        if name != connector and place['x'] > target['pos']['x']:
            place['x'] += delta
    config[connector]['mode'] = ident
    return config
