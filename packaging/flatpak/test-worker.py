"""Exercise the production worker offline inside an isolated test Flatpak."""
import os
from pathlib import Path
import tempfile
import socket
from unittest.mock import patch

# Only run this with the network namespace disabled.
assert Path('/.flatpak-info').exists() and not any(
    name != 'lo' for _, name in socket.if_nameindex())
with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
    os.environ.update(XDG_CONFIG_HOME=tmp, XDG_RUNTIME_DIR=tmp)
    import bridge
    import host_channel
    import standard
    bridge.standard = worker = standard.Host(Path(tmp))
    worker.token = 'offline-fixture'
    try:
        with patch.object(bridge, 'native', return_value=False):
            worker.start()
        assert worker.active()
        process = worker.process
        assert (worker.runtime / 'session').stat().st_mode & 0o777 == 0o600
        with bridge.connection() as channel:
            channel.settimeout(10)
            state = host_channel.receive(channel)['state']
            assert state['capture_backend'] == 'portal' and not state['guests'], state
            assert state['frame_transport'] is None, state
        assert worker.token not in worker.request('journal')
        process.stdin.close()
        assert process.wait(timeout=5) == 0
    except Exception:
        print(worker.request('journal')[-1600:])
        raise
    finally:
        worker.stop()
print('Standard worker, private socket, portal-only policy and panel lifetime passed.')
