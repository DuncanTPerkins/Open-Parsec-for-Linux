"""Temporary modes for monitors in an active Plasma screencast."""
import json
import os
from pathlib import Path
import subprocess

from portal_media import geometry

PROBE = Path(__file__).resolve().parent.parent.parent / 'bin/open-parsec-probe'


def _probe(*args):
    try:
        reply = subprocess.run([PROBE, *args], check=True, timeout=4, capture_output=True,
                               env=dict(os.environ, MANGOHUD='0'))
        return json.loads(reply.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def outputs():
    if 'KDE' not in os.environ.get('XDG_CURRENT_DESKTOP', '').upper().split(':'):
        return []
    return _probe('kde-outputs') or []


def bind(streams, videos):
    """Bind once by desktop position and captured pixels. Reject ambiguous clones."""
    active = outputs()
    result = {}
    for index, ((_, props), video) in enumerate(zip(streams, videos)):
        matches = []
        for out in active:
            width, height, _ = out['current']
            if out['transform'] % 2:
                width, height = height, width
            if (width, height) != (video.width, video.height) or not out['uuid']:
                continue
            if 'position' in props:
                if tuple(props['position']) != tuple(out['position']):
                    continue
            elif len(active) != 1 and props.get('mapping_id') not in (out['name'], out['uuid']):
                continue
            matches.append(out)
        if len(matches) == 1:
            result[index] = Monitor(matches[0])
    if len({screen.uuid for screen in result.values()}) != len(result):
        return {}
    return result


class Monitor:
    def __init__(self, output):
        self.uuid, self.name = output['uuid'], output['name']
        self.original = self.current = self.observed = output['current']
        self.transform = output['transform']
        self.modes = output['modes']
        self.scale = output['scale']

    def pixels(self, mode):
        width, height, _ = mode
        return (height, width) if self.transform % 2 else (width, height)

    def select(self, size):
        if self.pixels(self.original) == size:
            return self.original
        candidates = [m for m in self.modes if self.pixels(m) == size]
        return max(candidates, key=lambda m: (m[2] == self.original[2], m[2]), default=None)

    def apply(self, mode):
        if mode is None or mode == self.current:
            return False
        reply = _probe('kde-mode', self.name, self.uuid, json.dumps(self.current), json.dumps(mode))
        if reply and reply.get('ok'):
            self.current = self.observed = mode
            return True
        # A timeout can race a successful compositor change. Never adopt
        # a user-selected mode as the expected state for a later restore.
        self.observed = next((o['current'] for o in outputs()
                              if o['uuid'] == self.uuid and o['name'] == self.name), None)
        if self.observed == mode:
            self.current = mode
            return True
        return False

    def restore(self):
        return self.apply(self.original)


def describe(monitor, mode):
    """KWin's refresh unit is millihertz. Sizes follow the rotated stream."""
    if mode is None:
        return None
    width, height = monitor.pixels(mode)
    return dict(width=width, height=height, refresh=mode[2] / 1000)


def fits(size, encoder):
    """A switched output must be capturable at precisely the requested size."""
    try:
        return geometry(*size, software=encoder == 'software') == size
    except ValueError:
        return False


def unavailable(interactive, monitor, encoder='auto'):
    if not interactive:
        return 'View-only sharing cannot change the monitor mode.'
    if monitor is None:
        if 'KDE' not in os.environ.get('XDG_CURRENT_DESKTOP', '').upper().split(':'):
            return 'Client mode changes require KDE Plasma.'
        return 'Plasma did not identify a unique monitor for this stream.'
    if not any(monitor.pixels(mode) != monitor.pixels(monitor.original)
               and fits(monitor.pixels(mode), encoder) for mode in monitor.modes):
        return 'The monitor offers no other resolution for this encoder.'
    return ''
