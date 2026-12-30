import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import control

HELPER = str(Path(__file__).resolve().parents[2] / 'packaging/openparsec/openparsec-apply')
loader = importlib.machinery.SourceFileLoader('openparsec_apply', HELPER)
helper = importlib.util.module_from_spec(importlib.util.spec_from_loader('openparsec_apply', loader))
loader.exec_module(helper)


class CombinedSettingsTests(unittest.TestCase):
    def test_panel_and_service_agree_on_audio_and_dual_display_settings(self):
        config = control.checked({'max_guests': 4, 'audio_device': 'openparsec_mix.monitor',
                                  'dual': True, 'output': 'card1:HDMI-A-1', 'output2': 'DP-3',
                                  'full_range': True, 'bitrate': 150, 'fps': 0})
        actual = helper.environment(helper.checked(config, config['owner_uid']))
        self.assertEqual(control.environment(config).splitlines()[1:], actual.splitlines()[1:])
        self.assertIn('--max-guests 4', actual)
        self.assertIn('--audio-device openparsec_mix.monitor', actual)
        self.assertIn('LOWLAT_SECOND_OUTPUT=DP-3', actual)
        self.assertNotIn('--allow-guests', actual)

    def test_approval_policy_parity_and_reject_invalid_trust(self):
        config = control.checked({'require_approval': True, 'trusted_users': ['123', '456']})
        env = helper.environment(helper.checked(config, config['owner_uid']))
        self.assertIn('OPEN_PARSEC_REQUIRE_APPROVAL=1', env)
        self.assertIn('OPEN_PARSEC_TRUSTED_USERS=123,456', env)
        for value in ('123', [0], ['-1'], ['0'], ['01'], ['1,2'], ['1', '1'], [str(2**64)], ['1\nBAD=x']):
            with self.subTest(value=value), self.assertRaises(ValueError):
                control.checked({'trusted_users': value})
            with mock.patch('sys.stderr'), self.assertRaises(SystemExit):
                helper.checked({'trusted_users': value}, 1000)

    def test_portal_limits_do_not_erase_direct_mode_preferences(self):
        saved = control.checked(dict(portal_capture=True, encoder='nvenc', codec='hevc', fps=144,
                                     audio_backend='pipewire', max_guests=4, output='card0:DP-1',
                                     dual=True, output2='DP-2', full_range=True))
        text = helper.environment(helper.checked(saved, saved['owner_uid']))
        self.assertEqual(control.environment(saved).splitlines()[1:], text.splitlines()[1:])
        for item in ['--encoder nvenc', '--codec hevc', '--fps 144', '--max-guests 1',
                     'OPEN_PARSEC_PORTAL_CAPTURE=1', 'LOWLAT_SECOND_OUTPUT=\n',
                     'LOWLAT_FULL_RANGE=0', 'OPEN_PARSEC_AUDIO_BACKEND=pipewire']:
            self.assertIn(item, text)
        self.assertNotIn('--output ', text)
        self.assertEqual(saved['fps'], 144)
        self.assertTrue(saved['dual'])

    def test_settings_from_old_panels(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / 'settings.json').write_text('{"second_output":"DP-3","dual":true}')
            loaded = control.load(directory)
            self.assertEqual(loaded['output2'], 'DP-3')
            self.assertEqual(loaded['max_guests'], 1)
            self.assertTrue(loaded['hdr_tonemap'])
            self.assertEqual(loaded['audio_device'], '')
            self.assertEqual(helper.checked(loaded, loaded['owner_uid']), loaded)

    def test_tone_mapping_defaults_on_and_can_be_disabled(self):
        for settings, expected in [({}, 1), ({'hdr_tonemap': False}, 0)]:
            config = control.checked(settings)
            line = f'LOWLAT_HDR_TONEMAP={expected}'
            self.assertIn(line, control.environment(config).splitlines())
            installed = helper.checked(settings, config['owner_uid'])
            self.assertIn(line, helper.environment(installed).splitlines())
        for value in [1, '0', None]:
            with self.assertRaises(ValueError):
                control.checked({'hdr_tonemap': value})
            with mock.patch('sys.stderr'), self.assertRaises(SystemExit):
                helper.checked({'hdr_tonemap': value}, 1000)

    def test_reject_invalid_guest_limits_and_audio_devices(self):
        for settings in ({'max_guests': True}, {'max_guests': 0}, {'max_guests': 17},
                         {'audio_device': '--allow-guests'}, {'audio_device': 'sink\nX=1'}):
            with self.subTest(settings=settings):
                with self.assertRaises(ValueError):
                    control.checked(settings)
                with mock.patch('sys.stderr'), self.assertRaises(SystemExit):
                    helper.checked(settings, 1000)

    def test_on_demand_apply_cannot_start_a_stopped_service(self):
        with mock.patch.object(helper, 'caller', return_value=1000), \
                mock.patch.object(helper, 'read_settings', return_value={}), \
                mock.patch.object(helper, 'write') as write, \
                mock.patch('builtins.open', mock.mock_open(read_data='prior')), \
                mock.patch.object(helper, 'systemctl', side_effect=[3, 0]) as service, \
                mock.patch.object(sys, 'argv', [HELPER, 'apply-if-running']):
            helper.main()
            write.assert_called_once()
            self.assertEqual(service.call_args_list, [mock.call('is-active'), mock.call('try-restart')])

    def test_failed_restart_restores_installed_policy_and_prior_service_state(self):
        for status, action in [(0, 'restart'), (3, 'stop')]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(helper, 'TARGET', str(Path(tmp) / 'settings.env')), \
                    mock.patch.object(helper, 'systemctl', side_effect=[status, 1, 0]) as service, \
                    mock.patch('sys.stderr'):
                helper.write('OPEN_PARSEC_REQUIRE_APPROVAL=1')
                with self.assertRaises(SystemExit):
                    helper.apply_settings('OPEN_PARSEC_REQUIRE_APPROVAL=0', False)
                self.assertEqual(Path(helper.TARGET).read_text(), 'OPEN_PARSEC_REQUIRE_APPROVAL=1')
                self.assertEqual(service.call_args_list,
                                 [mock.call('is-active'), mock.call('restart'), mock.call(action)])


class EdidTests(unittest.TestCase):
    def test_a_swapped_screen_is_read_again_unless_an_override_hides_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(helper, 'EDID_DIR', tmp):
            screen, override = Path(tmp) / 'edid', Path(tmp) / 'edid_override'
            read = lambda: helper.base_edid('DP-3', tmp, tmp)
            screen.write_bytes(b'A' * 128); override.write_bytes(b'')
            self.assertEqual(read(), b'A' * 128)
            override.write_bytes(b'X' * 256); screen.write_bytes(b'X' * 256)
            self.assertEqual(read(), b'A' * 128)
            override.write_bytes(b''); screen.write_bytes(b'B' * 128)
            self.assertEqual(read(), b'B' * 128)

    def test_connectors_and_second_output_are_checked(self):
        with mock.patch('sys.stderr'):
            for name in ('../x', 'DP-1/..', '', '*'):
                with self.subTest(name=name), self.assertRaises(SystemExit): helper.custom_modes(name, [])
            for value in ('DP-1\nX=1', '../DP-1', 3):
                with self.subTest(value=value), self.assertRaises(SystemExit): helper.checked({'output2': value}, 1000)

    def test_bitrate_is_free_and_the_colour_range_reaches_the_service(self):
        with mock.patch('sys.stderr'):
            for value in ({'bitrate': 0}, {'bitrate': 2001}, {'bitrate2': 1.5}, {'full_range': 1}):
                with self.subTest(value=value), self.assertRaises(SystemExit): helper.checked(value, 1000)
        for full in (False, True):
            text = helper.environment(helper.checked({'bitrate': 400, 'bitrate2': 150, 'full_range': full}, 1000))
            self.assertIn('--bitrate 400', text)
            self.assertIn('LOWLAT_SECOND_BITRATE=150\n', text)
            self.assertIn(f'LOWLAT_FULL_RANGE={int(full)}\n', text)


if __name__ == '__main__':
    unittest.main()
