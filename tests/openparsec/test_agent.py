import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import backends
import bridge
import companion
import control
import displays_wlr as wlr
import host_setup
import telemetry


class AgentTests(unittest.TestCase):
    def test_optional_client_is_absent_when_desktop_entry_is_missing(self):
        with patch.object(companion.os, 'access', side_effect=lambda path, _: path == '/usr/bin/flatpak'), \
                patch.object(companion, 'GioUnix') as apps:
            apps.DesktopAppInfo.new.side_effect = TypeError('constructor returned NULL')
            self.assertIsNone(companion.client_command())
            with self.assertRaisesRegex(ValueError, 'not installed'):
                companion.request('client')
            apps.DesktopAppInfo.new.side_effect = None
            self.assertEqual(companion.client_command(), ['/usr/bin/flatpak', 'run', 'com.parsecgaming.parsec'])

    def test_native_client_launch_failure_reaches_the_panel(self):
        with patch.object(companion.os, 'access', return_value=True), \
                patch.object(companion.subprocess, 'Popen', side_effect=OSError('launch failed')):
            self.assertEqual(companion.client_command(), ['/usr/bin/parsecd'])
            with self.assertRaisesRegex(OSError, 'launch failed'):
                companion.request('client')

    def test_agent_describes_optional_dependencies(self):
        info = dict(display='DRM', audio='PipeWire')
        with patch.object(backends.shutil, 'which', return_value=None):
            features = backends.features(info)
            self.assertIn('native-audio', features)
            self.assertNotIn('app-audio', features)
            self.assertNotIn('hardware-test', features)
            self.assertNotIn('display-modes', features)

    def test_legacy_update_preserves_admission(self):
        with tempfile.TemporaryDirectory() as root, patch.object(companion, 'DIR', Path(root)), \
                patch.object(companion, 'command'):
            control.save(Path(root), control.checked({'trusted_users': ['456'], 'require_approval': True}))
            legacy, _, _ = companion.request('setup')
            self.assertNotIn('require_approval', legacy)
            companion.request('apply', dict(legacy, bitrate=41))
            current, _, _ = companion.request('setup', 1)
            self.assertTrue(current['require_approval'])
            self.assertEqual(current['trusted_users'], ['456'])
            self.assertEqual(current['bitrate'], 41)

    def test_cancelled_apply_restores_saved_policy(self):
        with tempfile.TemporaryDirectory() as root, patch.object(companion, 'DIR', Path(root)), \
                patch.object(companion, 'command', side_effect=ValueError('cancelled')):
            control.save(Path(root), control.checked({'require_approval': True}))
            with self.assertRaises(ValueError):
                companion.request('apply', {'require_approval': False})
            self.assertTrue(control.load(Path(root))['require_approval'])

    def test_managed_package_and_compatible_versions(self):
        self.assertTrue(host_setup.newer('0.3.0-1', '0.2.0-15'))
        self.assertFalse(host_setup.newer('0.3.0-1', '0.3.0-11'))
        self.assertFalse(host_setup.newer('unknown', '0.3.0-1'))
        with tempfile.TemporaryDirectory() as root, patch.object(host_setup, 'OPT', Path(root)/'missing'), \
                patch.object(host_setup, 'ARCH', Path(root)), \
                patch.object(host_setup, 'UNIT', 'synthetic-does-not-exist.service'):
            for kind in ('dpkg', 'rpm', 'invalid'):
                (Path(root)/'PACKAGE_MANAGER').write_text(kind + '\n')
                self.assertEqual(host_setup.installation(), kind if kind != 'invalid' else 'unknown')

    def test_version_info_is_typed(self):
        info = companion.request('describe')
        self.assertEqual((info['major'], info['minor']), (bridge.API_MAJOR, bridge.API_MINOR))
        self.assertTrue(all(isinstance(v, str) for v in info['backends'].values()))

    def test_wlr_modes_are_verified_after_switch(self):
        row = dict(name='DP-3', enabled=True, description='Screen', position={'x': -1280, 'y': 0},
                   modes=[dict(width=1280, height=720, refresh=59.94, current=True),
                          dict(width=1280, height=720, refresh=75, current=False)])
        old = json.dumps([row, dict(row, enabled=False, name='DP-5')])
        row['modes'][0]['current'], row['modes'][1]['current'] = False, True
        new = json.dumps([row])
        wanted = wlr.with_mode('DP-3', '1280x720@75.000Hz')
        with patch.object(wlr, 'run', side_effect=[old, '', new]) as run:
            wlr.apply(wanted, 1)
            run.assert_any_call('--output', 'DP-3', '--mode', '1280x720@75.000Hz')
        with patch.object(wlr, 'run', side_effect=[old, '', old]), self.assertRaises(ValueError):
            wlr.apply(wanted, 1)
        with patch.object(wlr, 'run', return_value=old), self.assertRaises(ValueError):
            wlr.apply({'DP-3': '--off'}, 1)


class TelemetryTests(unittest.TestCase):
    def test_active_clients_only_and_stale_snapshots(self):
        state = dict(telemetry=dict(version=1, timestamp_ms=9000, clients=[
            dict(id=3, mbps=2, encode_ms=0.6, fps=59, stale=1, retransmits=8),
            dict(id=4, mbps=10, encode_ms=0.8, fps=30, retransmits=1, rtt=float('nan')),
            dict(id=5, mbps=99, encode_ms=4)]))
        self.assertEqual(telemetry.aggregate(state, {3, 4}, 10),
                         dict(mbps=12, encode_ms=0.8, fps=30, retransmits=9))
        self.assertEqual(telemetry.aggregate(state, {3}, 18), {})
        self.assertEqual(telemetry.aggregate(state, set(), 10), {})
        self.assertIsNone(telemetry.aggregate({}, {3}, 10))

    def test_recent_measurements_distinguish_absent_and_zero(self):
        timings = telemetry.RecentTimings()
        for i in range(61):
            state = dict(telemetry=dict(timestamp_ms=i))
            metrics = dict(encode_ms=i, rtt=0)
            result = timings.observe(state, metrics)
            self.assertEqual(result, timings.observe(state, metrics))
        self.assertEqual(result['encode_ms'], dict(median=30.5, p95=57, count=60))
        self.assertEqual(result['rtt']['median'], 0)
        self.assertNotIn('capture_ms', result)
        self.assertEqual(timings.observe(state, None), {})
        self.assertEqual(timings.observe(state, metrics), {})

    def test_private_history_deduplication_and_clear_survives_restart(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'history.json'
            h = telemetry.History(path)
            events = [dict(timestamp_ms=n, attempt=n, stage='admission', message='Declined', token='hidden')
                      for n in range(1, 75)]
            self.assertTrue(h.add(events))
            self.assertFalse(h.add(events))
            self.assertEqual(len(h.items), 64)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('hidden', path.read_text())
            h.clear()
            self.assertFalse(telemetry.History(path).add(events))
