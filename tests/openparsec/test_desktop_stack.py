import importlib.util
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/control'))
import bridge
import companion
import control
import displays
import gnome_mode
import video

spec = importlib.util.spec_from_file_location('login', ROOT / 'scripts/open-parsec-login.py')
login = importlib.util.module_from_spec(spec)
spec.loader.exec_module(login)


class AccountTests(unittest.TestCase):
    def test_auth_uses_fixed_https_endpoint_and_no_redirects(self):
        with mock.patch.dict(os.environ, KESSEL_API_SERVER='http://localhost'), \
                mock.patch.object(login.urllib.request, 'build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b'{"session_id":"mock=="}'
            self.assertEqual(login.authenticate('me@example.org', 'example', '1234'), 'mock==')
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, 'https://kessel-api.parsec.app/v2/auth')
            self.assertEqual(json.loads(request.data)['tfa'], '1234')
            self.assertIsNone(opener.call_args.args[0].redirect_request(None))

    def test_invalid_tokens_are_never_installed(self):
        for token in (None, '', 'foo\nX=Y', 'too long', 'x' * 8193):
            with self.subTest(token_length=len(token or '')), self.assertRaises(ValueError):
                login.valid_token(token)

    def test_private_atomic_replacement_and_on_demand(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(login.subprocess, 'run') as run:
            path = Path(tmp) / 'session.env'
            path.write_text('OTHER=ok\nKESSEL_SESSION=old\nKESSEL_SESSION=older\n')
            drop = Path(tmp) / 'test.d/credential.conf'
            seal = path.with_suffix('.cred')
            with mock.patch.object(login, 'ENV_FILE', path), mock.patch.object(login, 'DROP_IN', drop), \
                    mock.patch.object(login, 'credential') as creds:
                creds.side_effect = [b'sealed', b'broken']
                with self.assertRaises(ValueError):
                    login.install('mock==', False)
                self.assertEqual(login.read_session(), 'older')
                self.assertFalse(seal.exists())
                creds.side_effect = [b'sealed', b'KESSEL_SESSION=mock==\n', b'KESSEL_SESSION=mock==\n']
                login.install('mock==', False)
                self.assertEqual(login.read_session(), 'mock==')
                self.assertIn(f'LoadCredentialEncrypted=session.env:{seal}', drop.read_text())
                self.assertEqual(path.read_text(), 'OTHER=ok\nKESSEL_SESSION=\n')
                self.assertEqual(seal.read_bytes(), b'sealed')
                for item in (path, seal, drop):
                    self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o600)
                run.assert_called_once_with(['/usr/bin/systemctl', 'daemon-reload'], check=True)
                login.install('', False)
                self.assertFalse(drop.exists())
                self.assertFalse(seal.exists())
                self.assertFalse(login.read_session())

    def test_service_uses_systemd_credential(self):
        unit = (ROOT / 'packaging/openparsec/open-parsecd.service').read_text()
        self.assertIn('LoadCredential=session.env:/etc/openparsec/session.env', unit)
        self.assertNotIn('EnvironmentFile=/etc/openparsec/session.env', unit)


class DisplayTests(unittest.TestCase):
    def test_multiple_cards_disabled_display_hotplug_and_missing_compositor(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(displays, 'monitors', side_effect=ValueError):
            for port, enabled in [('card3-eDP-1', True), ('card0-DP-2', True), ('card3-DP-2', False)]:
                path = Path(tmp) / port
                path.mkdir()
                (path / 'enabled').write_text('enabled' if enabled else 'disabled')
                (path / 'status').write_text('connected')
            screens = displays.inventory(tmp)
            self.assertEqual(len(screens), 3)
            self.assertFalse(any(m['configurable'] for m in screens))
            self.assertEqual(displays.connected(tmp), [('card0', 'DP-2'), ('card3', 'eDP-1')])
            (Path(tmp) / 'card3-eDP-1/status').write_text('disconnected')
            self.assertEqual(len(displays.inventory(tmp)), 2)

    def test_mutter_preserves_hdr_and_scale_without_mutating_snapshot(self):
        spec = ('eDP-4', 'v', 'p', 's')
        mode = ('m', 1920, 1080, 144., 1., [1.], {'is-current': True})
        state = (7, [(spec, [mode], {'color-mode': 1})],
                 [(0, 0, 1.25, 0, True, [spec], {})], {'layout-mode': 1})
        self.assertEqual(gnome_mode.primary_output(state), 'eDP-4')
        original = displays.current_config(state)
        serial, action, layout, props = displays.mutter_request(state, 1, original).unpack()
        self.assertEqual((serial, action, props), (7, 1, {'layout-mode': 1}))
        self.assertEqual(layout[0][2], 1.25)
        self.assertEqual(layout[0][5][0][2], {'color-mode': 1})
        self.assertEqual(original[0][5][0][2], {})

    def test_timeout_restores_and_wrong_identifier_cannot_confirm(self):
        trial = companion.ModeTrial()
        with mock.patch.object(displays, 'snapshot', return_value='original'), \
                mock.patch.object(displays, 'with_mode', return_value='changed'), \
                mock.patch.object(displays, 'apply') as apply, mock.patch('threading.Timer') as timer:
            key = trial.begin({'eDP-4': 'm'})
            with self.assertRaises(ValueError):
                trial.finish('stale', True)
            timer.call_args.args[1](*timer.call_args.kwargs['args'])
            apply.assert_called_with('original', displays.TEMPORARY)
            with self.assertRaises(ValueError):
                trial.finish(key, True)

    def test_partial_multi_screen_failure_rolls_back(self):
        trial = companion.ModeTrial()
        with mock.patch.object(displays, 'snapshot', return_value='original'), \
                mock.patch.object(displays, 'with_mode', side_effect=['new', ValueError()]), \
                mock.patch.object(displays, 'apply') as apply:
            with self.assertRaises(ValueError):
                trial.begin({'eDP-4': 'm', 'DP-2': 'gone'})
            apply.assert_called_with('original', displays.TEMPORARY)


class CompanionTests(unittest.TestCase):
    def test_no_arbitrary_service_action_or_foreign_settings(self):
        with mock.patch.object(companion, 'command') as command, mock.patch.object(control, 'save') as save:
            for args in [('service', 'enable'), ('run', 'test'), ('apply', {'owner_uid': os.getuid()+1}),
                         ('apply', {'encoder': 'invalid'}), ('clipboard', 'yes')]:
                with self.assertRaises(ValueError):
                    companion.request(*args)
            command.assert_not_called()
            save.assert_not_called()

    def test_peer_check_precedes_tray_hello(self):
        with mock.patch.object(bridge, 'SANDBOX', False), mock.patch.object(bridge.socket, 'socket') as socket:
            sock = socket.return_value
            sock.getsockopt.return_value = struct.pack('3i', 99, 1000, 1000)
            with self.assertRaises(PermissionError):
                bridge.connection()
            sock.sendall.assert_not_called()
            sock.getsockopt.return_value = struct.pack('3i', 99, 0, 0)
            self.assertIs(bridge.connection(), sock)
            self.assertEqual(json.loads(sock.sendall.call_args.args[0][4:])['role'], 'tray')

    def test_sandbox_permissions(self):
        builder = (ROOT / 'scripts/build-flatpak.sh').read_text()
        for permission in ('--socket=wayland',
                           '--talk-name=org.kde.StatusNotifierWatcher', '--talk-name="${id}Host"'):
            self.assertIn(permission, builder)
        for permission in ('--share=network', '--device=dri', '--socket=pulseaudio',
                           '--talk-name=org.freedesktop.Flatpak', '--system-talk-name=', '--filesystem=',
                           '--device=all', '--socket=session-bus', '--socket=system-bus', '--socket=x11'):
            self.assertNotIn(permission, builder)
        self.assertNotIn('scripts/bundle-host.py', builder)
        self.assertIn('scripts/stage-native-packages.py', builder)
        self.assertIn('apps/control/$module.py', builder)
        self.assertNotIn('bin/open-parsecd', builder)
        self.assertNotIn('--standalone-only', builder)
        self.assertNotIn('flatpak-spawn', (ROOT / 'apps/control/bridge.py').read_text())

    def test_configure_host_uses_only_installed_management_api(self):
        with mock.patch.object(bridge, 'SANDBOX', True), \
                mock.patch.object(bridge, 'call') as call:
            bridge.manage('install', 'boot')
            call.assert_called_once_with('configure-host', 'install', 'boot', timeout=600)
            call.reset_mock()
            for action, mode in [('run', 'boot'), ('install', 'unknown')]:
                with self.assertRaises(ValueError):
                    bridge.manage(action, mode)
            call.assert_not_called()

    def test_explicit_hardware_paths_and_decoder(self):
        with mock.patch.object(video.shutil, 'which', return_value='ffmpeg'), \
                mock.patch.object(video.Path, 'glob', return_value=[Path('/dev/dri/renderD130')]), \
                mock.patch.object(video, 'ffmpeg', return_value=(b'sample', '')) as run:
            results = video.probe()
            self.assertEqual(len(results), 6)
            self.assertTrue(all(not message for _, _, message in results))
            for codec in ('h264', 'hevc'):
                for engine in ('nvenc', 'vaapi', 'cuvid'):
                    self.assertTrue(any(codec+'_'+engine in call.args[0] for call in run.call_args_list))
