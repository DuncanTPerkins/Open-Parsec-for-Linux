"""Exercise hardware with synthetic frames. No capture, network or shared files."""
from pathlib import Path
import os
import shutil
import subprocess

CODECS = {'h264': 'H.264', 'hevc': 'H.265'}


def ffmpeg(args, data=None):
    env = os.environ.copy()
    if '-vaapi_device' in args:
        # The service runs outside the desktop. A session-wide driver pin
        # (often nvidia for decoding) cannot describe a hybrid machine.
        env.pop('LIBVA_DRIVER_NAME', None)
    try:
        result = subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-xerror',
                                 '-abort_on', 'empty_output', *args],
                                input=data, env=env, capture_output=True, timeout=12)
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, str(error)
    if result.returncode:
        return None, result.stderr.decode(errors='replace').strip()[:480] or 'Failed'
    return result.stdout, ''


def probe():
    if not shutil.which('ffmpeg'):
        raise ValueError('Install FFmpeg on the host to test video hardware.')
    report = []
    nodes = sorted(Path('/dev/dri').glob('renderD[0-9]*'))
    backends = [('NVENC', 'nvenc', [], [])] + [
        (f'VA-API {node.name}', 'vaapi', ['-vaapi_device', str(node)], ['-vf', 'format=nv12,hwupload'])
        for node in nodes]
    for codec, label in CODECS.items():
        sample = None
        source = ['-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30', '-frames:v', '3']
        for name, engine, device, filters in backends:
            frames, error = ffmpeg([*device, *source, *filters, '-c:v', f'{codec}_{engine}',
                                    '-f', codec, 'pipe:1'])
            report.append((name, label, error))
            sample = sample or frames
        # A decode-only device can still run this test without an encoder.
        if not sample:
            encoder = 'libx264' if codec == 'h264' else 'libx265'
            sample, _ = ffmpeg([*source, '-c:v', encoder, '-f', codec, 'pipe:1'])
        if sample:
            _, error = ffmpeg(['-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda',
                               '-c:v', codec + '_cuvid', '-f', codec, '-i', 'pipe:0', '-f', 'null', '-'], sample)
        else:
            error = 'No sample available'
        report.append(('NVDEC', label, error))
    return report
