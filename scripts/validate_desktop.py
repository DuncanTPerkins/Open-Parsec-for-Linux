#!/usr/bin/env python3
"""Read-only desktop and optional live host checks. See docs/HARDWARE-MATRIX.md."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/control'))
import host_channel
import telemetry
import video

VENDORS = {'0x1002': 'amd', '0x10de': 'nvidia', '0x8086': 'intel'}
DESKTOPS = {'kde': 'KScreen', 'gnome': 'Mutter', 'wlroots': 'wlr-randr'}


def gpu_nodes(root=Path('/sys/class/drm')):
    nodes = {}
    for node in root.glob('renderD[0-9]*'):
        try:
            vendor = (node / 'device/vendor').read_text().strip()
        except OSError:
            continue
        nodes[node.name] = VENDORS.get(vendor, 'other')
    return nodes


def desktop_checks(options, info, inventory, nodes, wayland):
    outputs = []
    for item in inventory:
        mode = item.get('current') or {}
        outputs.append(dict(enabled=item['enabled'], width=mode.get('width'),
                            height=mode.get('height'), hz=mode.get('refresh'),
                            hdr=item.get('hdr'), configurable=item['configurable']))
    active = [screen for screen in outputs if screen['enabled']]
    checks = dict(wayland=wayland, audio=bool(info['audio']), capture=bool(info['capture']),
                  input=bool(info['input']), active_outputs=len(active) >= options.outputs)
    if options.desktop:
        checks['desktop'] = info['display'] == DESKTOPS[options.desktop]
        checks['modes'] = sum(bool(screen['hz']) for screen in active) >= options.outputs
    if options.hdr or options.min_hz:
        checks['display_mode'] = any(
            (not options.hdr or screen['hdr'] is True) and
            (screen['hz'] or 0) >= options.min_hz for screen in active)
    if options.gpu:
        checks['gpu'] = options.gpu in nodes.values()
    return outputs, checks


def probe_checks(options, nodes, rows):
    attempts = []
    for engine, codec, error in rows:
        name, _, node = engine.partition(' ')
        vendor = nodes.get(node, 'other') if node else 'nvidia'
        attempts.append(dict(engine=name.lower().replace('-', ''), gpu=vendor,
                             codec=codec, ok=not error))
    passed = any(row['ok'] and row['engine'] != 'nvdec'
                 and (not options.encoder or row['engine'] == options.encoder)
                 and (not options.gpu or row['gpu'] == options.gpu)
                 and row['codec'] == video.CODECS[options.codec] for row in attempts)
    return attempts, passed


def read_states(sock, seconds):
    deadline = time.monotonic() + seconds
    while (remaining := deadline - time.monotonic()) > 0:
        sock.settimeout(remaining)
        try:
            message = host_channel.receive(sock)
        except TimeoutError:
            return
        if isinstance(message, dict) and isinstance(message.get('state'), dict):
            yield message['state']


def stream_checks(options, states):
    """Require one connected client, distinct fresh samples and sustained video."""
    rates = []
    start = last = None
    client_id = None
    codec = None
    for state in states:
        clients = [g['id'] for g in state.get('guests', []) if g.get('connected')]
        if len(clients) != 1 or (client_id is not None and clients[0] != client_id):
            return {'error': 'Expected one continuous client connection'}, False
        client_id = clients[0]
        feed = telemetry.aggregate(state, clients)
        if not feed:
            continue
        stamp = state['telemetry']['timestamp_ms']
        if last is not None and stamp <= last:
            continue
        if last is not None and stamp - last > 3500:
            return {'error': 'Gap in host telemetry'}, False
        current = str(state.get('codec', '')).lower()
        codec = {'h264': 'h264', 'h265': 'hevc', 'hevc': 'hevc'}.get(current)
        if codec != options.codec:
            return {'error': 'Unexpected negotiated codec', 'codec': codec}, False
        last = stamp
        if 'fps' in feed:
            if start is None:
                start = stamp
            rates.append(feed['fps'] if feed.get('mbps', 0) > 0 else 0)
    span = (last - start) / 1000 if start is not None else 0
    median = statistics.median(rates) if rates else 0
    return (dict(codec=codec, samples=len(rates), seconds=span, median_sent_fps=median),
            len(rates) >= 3 and span >= options.observe - 3 and min(rates) > 0 and median >= options.min_fps)


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--desktop', choices=DESKTOPS)
    parser.add_argument('--gpu', choices=VENDORS.values())
    parser.add_argument('--outputs', type=int, default=1, help='Minimum number of active displays')
    parser.add_argument('--hdr', action='store_true', help='Require an active HDR display')
    parser.add_argument('--min-hz', type=int, default=0, help='Minimum measured display refresh rate')
    parser.add_argument('--probe', action='store_true', help='Try synthetic FFmpeg frames on local GPUs')
    parser.add_argument('--encoder', choices=('nvenc', 'vaapi'), help='Require this FFmpeg encoder (implies --probe)')
    parser.add_argument('--codec', choices=video.CODECS, default='h264', help='Codec for --probe and --observe')
    parser.add_argument('--observe', type=int, default=0, metavar='SECONDS', help='Sample one active client for 6–600 s')
    parser.add_argument('--min-fps', type=int, default=1, help='Minimum median sent FPS during --observe')
    args = parser.parse_args(argv)
    if args.outputs < 1 or args.min_hz < 0 or args.min_fps < 1:
        parser.error('Display count and FPS must be positive, refresh cannot be negative')
    if args.observe and not 6 <= args.observe <= 600:
        parser.error('Specify an observation interval of 6–600 seconds')
    if not args.observe and args.min_fps != 1:
        parser.error('--min-fps requires --observe')
    return args


def main(argv=None):
    options = arguments(argv)
    import backends
    import displays
    import host_setup
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    wayland = (runtime / os.environ.get('WAYLAND_DISPLAY', '')).is_socket()
    nodes = gpu_nodes()
    info = backends.describe()
    outputs, checks = desktop_checks(options, info, displays.inventory(), nodes, wayland)
    report = dict(version=host_setup.VERSION, os=platform.freedesktop_os_release()['PRETTY_NAME'],
                  kernel=platform.release(), backend=info['display'], audio=info['audio'],
                  gpus=nodes, displays=outputs, checks=checks)
    if options.probe or options.encoder:
        try:
            report['synthetic'], checks['synthetic'] = probe_checks(options, nodes, video.probe())
        except ValueError:
            report['synthetic'] = {'error': 'Unable to run FFmpeg probe'}
            checks['synthetic'] = False
    if options.observe:
        import bridge
        try:
            with bridge.connection() as sock:
                report['live'], checks['live'] = stream_checks(options, read_states(sock, options.observe))
        except (OSError, EOFError, ValueError):
            report['live'] = {'error': 'Host channel unavailable or interrupted'}
            checks['live'] = False
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if all(checks.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
