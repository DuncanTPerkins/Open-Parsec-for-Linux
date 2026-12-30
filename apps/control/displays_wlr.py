"""Mode switching for compositors exposing wlr-output-management."""
import json
import math
import re
import subprocess


def run(*args):
    try:
        result = subprocess.run(['wlr-randr', *args], capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('The Wayland output manager did not respond.') from exc
    if result.returncode:
        raise ValueError(result.stderr.strip()[:240] or 'Wayland refused the output configuration.')
    return result.stdout


def parse(rows):
    found = []
    for row in rows:
        if not row.get('enabled'):
            continue
        connector = row['name']
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', connector) or connector.startswith('-'):
            continue
        modes = []
        for spec in row['modes']:
            w, h, hz = int(spec['width']), int(spec['height']), float(spec['refresh'])
            if not (w > 0 and h > 0 and hz > 0 and math.isfinite(hz)):
                continue
            modes.append(dict(id=f'{w}x{h}@{hz:.3f}Hz', width=w, height=h, refresh=hz,
                              preferred=bool(spec.get('preferred')), current=bool(spec.get('current')),
                              vrr=bool(row.get('adaptive_sync_enabled'))))
        mode = next((m for m in modes if m['current']), None)
        pos = row['position']
        found.append(dict(connector=connector, name=row.get('description') or row.get('model') or connector,
                          x=int(pos['x']), y=int(pos['y']), modes=modes, current=mode,
                          configurable=bool(mode), hdr=None))
    return found


def monitors():
    try:
        return parse(json.loads(run('--json')))
    except (TypeError, KeyError, AttributeError, OverflowError, json.JSONDecodeError) as exc:
        raise ValueError('Unexpected wlr-randr output.') from exc


def snapshot():
    return {m['connector']: m['current']['id'] for m in monitors() if m['current']}


def with_mode(connector, ident):
    # Validate against a fresh mode list in apply(), including on rollback.
    return {connector: ident}


def apply(config, _method):
    available = {m['connector']: m for m in monitors()}
    args = []
    for name, ident in config.items():
        output = available.get(name)
        if not output or not output['current'] or not any(m['id'] == ident for m in output['modes']):
            raise ValueError('The selected monitor or mode is unavailable.')
        if output['current']['id'] != ident:
            args.extend(['--output', name, '--mode', ident])
    if args:
        run(*args)
        current = snapshot()
        if any(current.get(name) != mode for name, mode in config.items()):
            raise ValueError('The compositor did not apply the requested display mode.')
