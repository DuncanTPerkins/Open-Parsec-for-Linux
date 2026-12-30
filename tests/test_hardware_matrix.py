"""Hardware matrix assertions with simulated data, no desktop or daemon."""
import json
from pathlib import Path
import socket
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import validate_desktop as matrix


class Matrix(unittest.TestCase):
    def test_active_hdr_and_refresh_must_match_one_display(self):
        options = matrix.arguments(['--desktop', 'kde', '--outputs', '2', '--hdr', '--min-hz', '119'])
        info = dict(audio='PipeWire Pulse', capture='DRM/KMS', input='uinput', display='KScreen')
        inventory = [dict(enabled=True, hdr=True, current={'refresh': 60}, configurable=True, name='private'),
                     dict(enabled=False, hdr=True, current={'refresh': 120}, configurable=True)]
        outputs, checks = matrix.desktop_checks(options, info, inventory, {}, True)
        self.assertNotIn('private', json.dumps(outputs))
        self.assertFalse(checks['display_mode'])
        self.assertFalse(checks['active_outputs'])
        inventory[1]['enabled'] = True
        self.assertTrue(all(matrix.desktop_checks(options, info, inventory, {}, True)[1].values()))
        inventory[1]['hdr'] = None
        self.assertFalse(matrix.desktop_checks(options, info, inventory, {}, True)[1]['display_mode'])

    def test_hybrid_must_use_requested_vendor_and_codec(self):
        opts = matrix.arguments(['--encoder', 'vaapi', '--gpu', 'intel', '--codec', 'hevc'])
        nodes = {'renderD128': 'intel', 'renderD129': 'amd'}
        rows = [('VA-API renderD129', 'H.265', ''), ('VA-API renderD128', 'H.264', ''),
                ('NVDEC', 'H.265', ''), ('VA-API renderD128', 'H.265', 'private error')]
        attempts, success = matrix.probe_checks(opts, nodes, rows)
        self.assertFalse(success)
        self.assertNotIn('private', json.dumps(attempts))
        rows.append(('VA-API renderD128', 'H.265', ''))
        self.assertTrue(matrix.probe_checks(opts, nodes, rows)[1])

    def test_live_observer_requires_fresh_connected_video(self):
        opts = matrix.arguments(['--observe', '6', '--min-fps', '50', '--codec', 'hevc'])
        stamp = int(time.time() * 1000)
        states = [dict(guests=[dict(id=17, name='private', connected=True)], codec='h265', fps=120,
                       telemetry=dict(version=1, timestamp_ms=stamp - 1000 * i,
                                      clients=[dict(id=17, fps=58, mbps=12)])) for i in range(4, -1, -1)]
        with self.subTest('wire'):
            source, target = socket.socketpair()
            with source, target:
                for state in states:
                    matrix.host_channel.send(source, dict(state=state))
                report, ok = matrix.stream_checks(opts, matrix.read_states(target, 0.05))
        self.assertTrue(ok)
        self.assertEqual(report['median_sent_fps'], 58)
        self.assertNotIn('private', json.dumps(report))
        self.assertFalse(matrix.stream_checks(opts, [states[0]] * 6)[1])
        self.assertFalse(matrix.stream_checks(opts, [dict(guests=[])])[1])
        states[1]['telemetry']['clients'][0]['mbps'] = 0
        self.assertFalse(matrix.stream_checks(opts, states)[1])
        for state in states:
            state['telemetry']['timestamp_ms'] -= 12000
        self.assertFalse(matrix.stream_checks(opts, states)[1])


if __name__ == '__main__':
    unittest.main()
