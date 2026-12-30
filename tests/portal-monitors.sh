#!/bin/sh
# Two generated monitors on a private PipeWire graph, with no host devices.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin \
    --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
    --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$PWD/apps/control" /app \
    --clearenv --setenv HOME /tmp --setenv PATH /usr/bin --setenv PYTHONPATH /app \
    --setenv XDG_RUNTIME_DIR /tmp/session /bin/sh -ec '
        mkdir -m700 /tmp/session
        exec dbus-run-session -- sh -ec "
            pipewire >/tmp/pipewire.log 2>&1 &
            sleep 0.3
            wireplumber >/tmp/wp.log 2>&1 &
            sleep 0.5
            exec python3 -B -
        "
    ' <<'PY'
import json
from pathlib import Path
import socket
import subprocess
import time
from unittest.mock import patch

import portal
import portal_input
import portal_media


def source(name, color, size, fps):
    width, height = size
    return subprocess.Popen([
        'gst-launch-1.0', '-q', 'videotestsrc', 'is-live=true', 'pattern=' + color, '!',
        f'video/x-raw,format=BGRx,width={width},height={height},framerate={fps}/1', '!',
        'pipewiresink', 'mode=provide', f'stream-properties=props,node.name={name},media.class=Video/Source',
    ])


def nodes():
    for _ in range(30):
        found = {}
        for obj in json.loads(subprocess.check_output(['pw-dump'])):
            if obj['type'] == 'PipeWire:Interface:Node':
                props = obj['info']['props']
                name = props.get('node.name', '')
                if name in ('Black', 'White'):
                    found[name] = obj['id'], {'mapping_id': name, 'pipewire-serial': props['object.serial']}
        if len(found) == 2:
            return [found['Black'], found['White']]
        time.sleep(.1)
    raise AssertionError('Missing generated video nodes')


def remote():
    conn = socket.socket(socket.AF_UNIX)
    conn.connect('/tmp/session/pipewire-0')
    return conn.detach()


def listen(name):
    path = Path('/tmp/session') / name
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen(2)
    return server, path


def check(size):
    black = source('Black', 'black', (1920, 1080), 60)
    white = source('White', 'white', size, 30)
    try:
        with patch.object(portal.Share, '_authorize', return_value=nodes()), \
             patch.object(portal, 'capabilities', return_value=['portal-capture']), \
             patch.object(portal, 'dma_formats', return_value=('XR24', 'AR24')), \
             patch.object(portal.Share, '_remote', side_effect=remote), \
             patch.object(portal_input, 'service_peer', return_value=True), \
             patch.object(portal_input, 'listener', side_effect=listen):
            first, second = portal.start(fps2=0)['choices']
            result = portal.choose(second['id'], first['id'])
            assert result['active']
            with socket.socket(socket.AF_UNIX) as main, socket.socket(socket.AF_UNIX) as other, \
                 main.makefile('rb') as left, other.makefile('rb') as right:
                for sock, reader, command, dimensions in (
                    (main, left, b'S', size), (other, right, b'2', (1920, 1080))
                ):
                    sock.settimeout(3)
                    sock.connect(str(portal._share.path))
                    sock.sendall(command)
                    header = portal_media.HEADER.unpack(reader.read(24))
                    assert header[2:4] == dimensions, header
                for _ in range(4):
                    for sock, reader, pixels, light in (
                        (main, left, size[0]*size[1], True), (other, right, 1920*1080, False)
                    ):
                        sock.sendall(b'K')
                        assert reader.read(1) == b'F'
                        frame = reader.read(pixels*3//2)
                        assert len(frame) == pixels*3//2 and (frame[123] > 170) == light
                black.terminate()
                # Losing the target must end the share even when WirePlumber
                # can link another source with the exact same dimensions.
                assert portal._share.released.wait(4), 'Lost output was not revoked'
                assert left.read(1) == right.read(1) == b''
                assert not portal._share.path.exists()
                assert not portal.status()['active']
                print('Verified two independent NV12 streams and hot-unplug with main size', size)
    finally:
        portal.stop()
        for proc in (white, black):
            proc.terminate()
            proc.wait(timeout=3)


check((720, 1280))
check((1920, 1080))
PY
