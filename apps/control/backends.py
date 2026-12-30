"""Describe implementations that the running agent can actually use.

Hardware presence is a candidate, not a successful encode. Synthetic frame tests
run separately and never block activation of the agent.
"""
import os
from pathlib import Path
import shutil

import displays


def describe():
    runtime = Path(os.getenv('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    devices = Path('/dev/dri')
    pipewire = (runtime / 'pipewire-0').is_socket()
    pulse = (runtime / 'pulse/native').is_socket()
    native = pipewire and all(shutil.which(tool) for tool in ('pw-cat', 'wpctl', 'timeout'))
    display = displays.BACKEND
    if display == 'KScreen' and not shutil.which('kscreen-doctor'):
        display = 'DRM'
    elif display == 'Mutter' and 'GNOME' not in displays.DESKTOP:
        display = 'DRM'
    drivers = []
    if Path('/dev/nvidiactl').exists():
        drivers.append('nvenc')
    if any(devices.glob('renderD[0-9]*')):
        drivers.append('vaapi')
    drivers.append('software')
    return {
        'display': display, 'capture': 'DRM/KMS' if any(devices.glob('card[0-9]*')) else '',
        'audio': ', '.join(filter(None, ('PipeWire' if native else '',
                                         ('PipeWire Pulse' if pipewire else 'PulseAudio') if pulse else ''))),
        'input': 'uinput' if Path('/dev/uinput').exists() else '',
        'encoders': ','.join(drivers), 'codecs': 'h264,hevc',
        'color': 'SDR, HDR10 → SDR', 'protocol': 'Parsec',
    }


def features(info):
    result = ['login', 'logout', 'approval', 'telemetry-v1', 'connection-history', 'hdr-tonemap']
    # Property lookup alone never opens the desktop picker.
    from portal import capabilities
    result.extend(capabilities())
    if info['display'] != 'DRM':
        result.append('display-modes')
    audio = info['audio'].split(', ')
    if 'PipeWire' in audio:
        result.append('native-audio')
    if ('PipeWire Pulse' in audio or 'PulseAudio' in audio) and shutil.which('pactl'):
        result.append('app-audio')
    if shutil.which('ffmpeg'):
        result.append('hardware-test')
    return result
