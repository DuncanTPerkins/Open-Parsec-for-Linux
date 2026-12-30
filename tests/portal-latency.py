"""Synthetic local socket benchmark, no desktop, input or GPU access.

Measure the main monitor once while the second has a full write buffer
or an intentionally delayed source. Report deadline misses, not frame drops.
"""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import statistics
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/control'))
import portal


def trial(width, height, delay, descriptor):
    with ExitStack() as handles:
        def pair(kind=socket.SOCK_STREAM):
            sockets = socket.socketpair(type=kind)
            for sock in sockets:
                handles.enter_context(sock)
                sock.settimeout(2)
            return sockets

        def read(peer, length):
            remaining = length
            while remaining:
                chunk = peer.recv(remaining)
                if not chunk:
                    raise EOFError('Missing synthetic frame')
                remaining -= len(chunk)

        main, worker = pair()
        secondary, other = pair()
        secondary.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
        picture = bytes(width * height * 3 // 2)
        if descriptor:
            dummy = handles.enter_context(open(os.devnull, 'rb'))
            picture = portal.DmaFrame(object(), dummy.fileno(), bytes(20))
        started = threading.Event()

        def slow(force):
            started.set()
            if descriptor:
                time.sleep(delay)
            return picture

        share = portal.Share(False)
        share._valid = lambda: True
        share.video = SimpleNamespace(check=lambda: None, last=picture, pull=lambda force: picture)
        share.other = SimpleNamespace(check=lambda: None, last=picture, pull=slow)
        pipes, channels = {main: share.video}, {}
        if delay:
            pipes[secondary] = share.other
        if descriptor:
            channels[main], incoming = pair(socket.SOCK_SEQPACKET)
            if delay:
                channels[secondary], _ = pair(socket.SOCK_SEQPACKET)

        def drain():
            time.sleep(delay)
            if not descriptor:
                read(other, len(picture) + 1)

        command = b'D' if descriptor else b'K'
        writer = threading.Thread(target=share._pump, args=(pipes, channels), daemon=True)
        writer.start()
        try:
            if delay:
                other.sendall(command)
                if not started.wait(1):
                    raise TimeoutError('Secondary writer did not start')
                reader = threading.Thread(target=drain, daemon=True)
                reader.start()
            start = time.perf_counter()
            worker.sendall(command)
            if descriptor:
                # Ordinary recv discards the dummy ancillary file descriptor.
                read(incoming, len(picture.layout) + 1)
            else:
                read(worker, len(picture) + 1)
            elapsed = (time.perf_counter() - start) * 1000
            if delay:
                reader.join()
            return elapsed
        finally:
            worker.close()
            writer.join(3)
            if writer.is_alive():
                raise TimeoutError('Portal writer did not stop')


if __name__ == '__main__':
    for width, height in ((1920, 1080), (3440, 1440)):
        for delay in (0, .08):
            for descriptor in (False, True):
                samples = sorted(trial(width, height, delay, descriptor) for _ in range(20))
                path = 'descriptor' if descriptor else 'packed'
                missed = sum(t > 1000 / 120 for t in samples)
                print(f'{width}×{height} {path} secondary delay {delay * 1000:.0f} ms, '
                      f'median {statistics.median(samples):.3f} ms, p95 {samples[18]:.3f} ms, '
                      f'over 8.33 ms {missed}/{len(samples)}')
