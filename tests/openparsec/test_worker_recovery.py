"""Synthetic worker, permissions and sound server. No desktop service or login."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import audio
import companion
import control
import standard


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root), XDG_CONFIG_HOME=str(self.root)))
        self.enterContext(patch.object(audio, 'CONFIG', self.root / 'audio.json'))
        self.enterContext(patch.object(audio, 'RUNTIME'))
        self.enterContext(patch.object(standard, 'portal_input'))
        self.portal = self.enterContext(patch.object(standard, 'portal'))
        self.enterContext(patch.object(companion, 'portal', self.portal))
        self.enterContext(patch.object(companion, 'DIR', self.root))
        self.enterContext(patch.object(standard, 'authenticate', return_value='fixture-new'))
        self.remote = Mock()
        self.enterContext(patch.dict(sys.modules, login=SimpleNamespace(valid_token=str, call=self.remote)))
        self.keyring = self.enterContext(patch.object(standard, 'keyring'))
        self.host = standard.Host(self.root)
        self.path = self.host.directory / 'settings.json'

    def test_offline_logout_with_locked_keyring_remains_signed_out(self):
        self.keyring.return_value = 'fixture-old'
        self.host.restore()
        self.keyring.side_effect = OSError('locked')
        self.assertFalse(self.host.request('login'))
        self.host.restore()
        self.assertEqual(self.host.token, 'fixture-new')
        self.remote.side_effect = ValueError('offline')
        result = self.host.request('logout')
        self.assertEqual(result, dict(local=False, remote=False, blocked=True))
        self.remote.assert_called_once_with('DELETE', '/auth/sessions', token='fixture-new')
        self.assertEqual(self.keyring.call_args, call('clear'))
        self.assertIsNone(self.host.token)
        self.keyring.side_effect = None
        fresh = standard.Host(self.root)
        fresh.restore()
        self.assertFalse(fresh.token)
        self.keyring.return_value = True
        self.assertTrue(fresh.request('login'))
        self.assertFalse(fresh.block_restore.exists())
        self.assertTrue(fresh.saved)

    def test_offline_revocation_does_not_prevent_local_removal(self):
        self.host.token = 'fixture'
        self.keyring.return_value = True
        self.remote.side_effect = OSError('offline')
        self.assertEqual(self.host.request('logout'), dict(local=True, remote=False, blocked=True))
        self.keyring.assert_called_once_with('clear')
        self.portal.forget.assert_called_once()
        self.assertFalse(self.host.token or self.host.saved)

    def test_failed_restart_restores_running_worker_and_strict_policy_once(self):
        self.host.request('apply', {'trusted_users': ['42'], 'require_approval': True,
                                   'audio_device': audio.MONITOR})
        original = self.host.config.copy()
        self.host.process = Mock()
        self.host.process.poll.return_value = None
        attempts = []

        def launch():
            attempts.append(self.host.config)
            if len(attempts) == 1:
                raise OSError('simulated refusal')
            self.host.process = Mock()
            self.host.process.poll.return_value = None

        with patch.object(self.host, 'start', launch), patch.object(audio, 'ensure') as mix:
            with self.assertRaisesRegex(OSError, 'simulated refusal.*restored'):
                self.host.request('apply', {'audio_device': '', 'require_approval': False})
            mix.assert_not_called()
        self.assertEqual(len(attempts), 2)
        self.assertTrue(self.host.active())
        self.assertEqual(self.host.config, original)
        self.assertEqual(control.load(self.host.directory), original)
        self.portal.resume.assert_not_called()

    def test_failure_after_successful_replacement_cannot_leave_new_policy_running(self):
        self.host.process = Mock()
        self.host.process.poll.return_value = None
        attempts = []

        def start():
            self.host.process = Mock()
            self.host.process.poll.return_value = None
            attempts.append(self.host.config['allow_guests'])

        with patch.object(self.host, '_approve', side_effect=[OSError('read-only'), None]), \
                patch.object(self.host, 'start', start), self.assertRaisesRegex(OSError, 'read-only'):
            self.host.request('apply', {'allow_guests': True})
        self.assertEqual(attempts, [True, False])
        self.assertTrue(self.host.active())
        self.assertFalse(control.load(self.host.directory)['allow_guests'])

    def test_failed_settings_write_leaves_working_host_and_route_intact(self):
        self.host.process = Mock()
        self.host.process.poll.return_value = None
        with patch.object(control, 'save', side_effect=OSError('disk full')), \
                patch.object(audio, 'stop') as stop, self.assertRaisesRegex(OSError, 'disk full'):
            self.host.request('apply', {'bitrate': 52})
        self.assertTrue(self.host.active())
        self.portal.stop.assert_not_called()
        stop.assert_not_called()

    def test_recovery_retains_original_and_requires_explicit_access_review(self):
        self.host.request('apply', {'require_approval': True})
        self.host.request('apply', {'bitrate': 81})
        self.assertTrue(standard.has_backup(self.root))
        self.path.write_text('{')
        with self.assertRaises(ValueError):
            standard.Host(self.root)
        standard.recover_settings(self.root, backup=True)
        original, = self.host.directory.glob('settings-original-*')
        self.assertEqual(original.read_text(), '{')
        self.assertEqual(original.stat().st_mode & 0o777, 0o600)
        host = standard.Host(self.root)
        self.assertTrue(host.needs_review)
        self.assertTrue(host.config['require_approval'])
        self.assertEqual(host.config['bitrate'], 40)
        with self.assertRaisesRegex(ValueError, 'Review'):
            host.request('service', 'start')
        host.request('approve-settings')
        self.assertFalse(standard.Host(self.root).needs_review)
        self.keyring.assert_not_called()

    def test_invalid_policy_read_only_folder_and_reset(self):
        self.path.write_text(json.dumps({'allow_guests': 'false'}))
        with self.assertRaises(ValueError):
            standard.Host(self.root)
        with patch.object(os, 'access', return_value=False), self.assertRaises(PermissionError):
            standard.Host(self.root)
        standard.recover_settings(self.root)
        host = standard.Host(self.root)
        self.assertFalse(host.config['allow_guests'])
        host.request('apply', {'require_approval': True})
        self.assertFalse(host.needs_review)
        self.assertTrue(host.config['require_approval'])

    def test_cancelled_enhanced_authorization_preserves_active_portal_and_mixer(self):
        previous = control.save(self.root, dict(require_approval=True, audio_device=audio.MONITOR,
                                                portal_capture=True))
        with patch.object(companion, 'command', side_effect=ValueError('denied')), \
                patch.object(audio, 'stop') as stop, self.assertRaisesRegex(ValueError, 'denied'):
            companion.request('apply', {'audio_device': '', 'require_approval': False})
        self.assertEqual(control.load(self.root), previous)
        self.portal.stop.assert_not_called()
        stop.assert_not_called()

    def test_selected_audio_needs_applied_source_active_worker_and_usable_permission(self):
        with patch.object(audio, 'ensure') as ensure, patch.object(audio, 'stop') as stop, \
                patch.object(audio, 'apps', return_value=[('1', 'Game [44]', '2')]):
            self.host.request('audio-toggle', 'Game', True)
            self.assertEqual(audio.selected(), ['Game'])
            self.host.request('apply', {'audio_device': audio.MONITOR})
            self.host.request('audio-list', True)
            self.host.process = Mock()
            self.host.process.poll.return_value = None
            self.portal.status.return_value = dict(active=True, audio=False)
            with self.assertRaisesRegex(ValueError, 'enable audio'):
                self.host.request('audio-start')
            ensure.assert_not_called()
            self.portal.status.return_value = dict(active=True, audio=True)
            self.host.request('audio-start')
            self.assertEqual(self.host.request('audio-list', True), (['Game'], ['Game']))
            self.assertEqual(ensure.call_count, 2)
            stop.reset_mock()
            self.host.request('portal-stop')
            stop.assert_called_once()


class MixerTests(unittest.TestCase):
    def test_teardown_returns_only_mixed_streams_to_current_physical_output(self):
        with patch.object(audio, '_held', return_value=dict(target='unplugged')), \
                patch.object(audio, '_default_sink', return_value='headphones'), \
                patch.object(audio, '_sink_index', return_value='12'), \
                patch.object(audio, 'apps', return_value=[('1', 'Game', '12'), ('2', 'Other', '8')]), \
                patch.object(audio, '_modules_matching', side_effect=[['21'], ['20']]), \
                patch.object(audio, 'RUNTIME'), patch.object(audio, '_pactl') as pactl:
            audio.teardown()
        self.assertEqual(pactl.call_args_list, [
            call('move-sink-input', '1', 'headphones'),
            call('unload-module', '21'), call('unload-module', '20')])

    def test_audio_server_loss_reports_cleanup_without_undoing_committed_host_settings(self):
        reports = []
        with patch.object(audio, 'RUNTIME'), patch.object(audio, 'teardown', side_effect=OSError('offline')):
            audio.stop(reports.append)
            with self.assertRaisesRegex(OSError, 'offline'):
                audio.stop()
        self.assertIn('offline', reports[0])

    def test_output_change_replaces_loopback_before_old_one_is_removed(self):
        calls = []

        def pactl(*args):
            calls.append(args)
            return '22'

        with patch.object(audio, '_pactl', side_effect=pactl), \
                patch.object(audio, '_modules_matching', side_effect=[['10'], ['11']]), \
                patch.object(audio, '_sink_exists', return_value=True), \
                patch.object(audio, '_held', return_value={'target': 'old'}), \
                patch.object(audio, '_default_sink', return_value='new'), \
                patch.object(audio, '_write') as save, patch.object(audio, 'apply') as apply:
            audio.ensure()
        self.assertEqual(calls[0][:2], ('load-module', 'module-loopback'))
        self.assertIn('sink=new', calls[0])
        self.assertEqual(calls[1], ('unload-module', '11'))
        self.assertEqual(save.call_args.args[1]['target'], 'new')
        apply.assert_called_once()

    def test_failed_loopback_setup_leaves_old_output_intact(self):
        with patch.object(audio, '_pactl', side_effect=RuntimeError('unavailable')) as pactl, \
                patch.object(audio, '_modules_matching', side_effect=[['10'], ['11']]), \
                patch.object(audio, '_sink_exists', return_value=True), \
                patch.object(audio, '_held', return_value={'target': 'old'}), \
                patch.object(audio, '_default_sink', return_value='new'), \
                patch.object(audio, '_write') as save, self.assertRaises(RuntimeError):
            audio.ensure()
        self.assertEqual(pactl.call_count, 1)
        save.assert_not_called()
