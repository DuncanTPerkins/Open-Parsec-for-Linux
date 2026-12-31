import importlib.machinery
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/control'))
import bridge
import companion
import control
import standard

loader = importlib.machinery.SourceFileLoader('configure', str(ROOT / 'packaging/openparsec/openparsec-configure'))
configure = importlib.util.module_from_spec(importlib.util.spec_from_loader('configure', loader))
loader.exec_module(configure)


class StandardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=temp.name, XDG_CONFIG_HOME=temp.name))
        self.enterContext(patch.object(standard.audio, 'RUNTIME'))
        self.host = standard.Host(Path(temp.name))

    def test_private_worker_settings(self):
        with patch.dict(os.environ, KESSEL_SESSION='fake-secret', OPEN_PARSEC_OWNER_UID='0',
                        CREDENTIALS_DIRECTORY='/etc', LIBVA_DRIVER_NAME='nvidia'):
            args, env = standard.worker_command(dict(name='A PC', codec='hevc', encoder='nvenc',
                                                       fps=144, dual=True, max_guests=4))
        self.assertEqual(env['OPEN_PARSEC_OWNER_UID'], str(os.getuid()))
        self.assertEqual(env['OPEN_PARSEC_PORTAL_CAPTURE'], '1')
        self.assertEqual(env['OPEN_PARSEC_STANDARD'], '1')
        self.assertEqual(env['LOWLAT_SECOND_OUTPUT'], '')
        for flag, value in [('--fps', '144'), ('--encoder', 'nvenc'), ('--codec', 'hevc'),
                            ('--max-guests', '1'), ('--name', 'A PC')]:
            self.assertEqual(args[args.index(flag) + 1], value)
        for key in ('KESSEL_SESSION', 'CREDENTIALS_DIRECTORY', 'LIBVA_DRIVER_NAME'):
            self.assertNotIn(key, env)
        self.assertNotIn('fake-secret', args)
        self.assertEqual(self.host.config['fps'], 0)

    def test_unavailable_secret_service_never_persists_a_session(self):
        with patch.object(standard, 'authenticate', return_value='private-fixture'), \
                patch.object(standard, 'keyring', side_effect=OSError), \
                patch.object(standard.portal, 'stop'):
            self.assertFalse(self.host.request('setup-login'))
            self.assertEqual(self.host.token, 'private-fixture')
            self.host.request('apply', dict(fps=120))
            for item in self.host.directory.iterdir():
                self.assertNotIn('private-fixture', item.read_text())

    def test_only_starts_after_sign_in_and_without_parallel_native_service(self):
        with patch.object(bridge, 'native', return_value=True), patch.object(standard.subprocess, 'Popen') as launch:
            with self.assertRaises(ValueError):
                self.host.start()
            self.host.token = 'test'
            with self.assertRaisesRegex(ValueError, 'system service'):
                self.host.start()
            launch.assert_not_called()

    def test_worker_exit_releases_only_its_own_grant(self):
        old, new = MagicMock(), MagicMock()
        self.host.process = new
        with patch.object(standard.portal, 'stop') as stop, patch.object(standard.portal_input, 'standard_worker') as peer:
            self.host._watch(old)
            stop.assert_not_called()
            self.host._watch(new)
            stop.assert_called_once()
            peer.assert_called_once_with(None)
            self.assertIsNone(self.host.process)

    def test_grant_uses_actual_encoder_and_fps(self):
        self.host.config = standard.settings(dict(encoder='software', fps=90, fps2=75))
        with patch.object(self.host, 'active', return_value=True), patch.object(standard.portal, 'start') as start:
            self.host.request('portal-start', True, False, True, True)
            start.assert_called_once_with(True, False, True, True, encoder='software', fps=90, fps2=75,
                                          on_interrupted=None)


class EnhancedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.enterContext(patch.object(configure, 'ETC', self.directory))
        self.enterContext(patch.object(configure, 'LIB', self.directory))
        self.execute = self.enterContext(patch.object(configure, 'execute'))
        self.enterContext(patch.object(configure.subprocess, 'run'))
        self.enterContext(patch.object(configure, 'conflict', return_value=False))

    def test_cannot_claim_existing_credentials_or_another_owner(self):
        (self.directory / 'session.cred').write_bytes(b'private')
        for owner in ('', 'OPEN_PARSEC_OWNER_UID=500\n'):
            if owner:
                (self.directory / 'settings.env').write_text(owner)
            for mode in ('boot', 'on-demand', 'uninstall'):
                with self.assertRaises(ValueError):
                    configure.configure(1000, mode)
        self.execute.assert_not_called()

    def test_fixed_package_removal_and_no_user_commands(self):
        (self.directory / 'settings.env').write_text('OPEN_PARSEC_OWNER_UID=1000\n')
        for manager, command in configure.MANAGERS.items():
            (self.directory / 'PACKAGE_MANAGER').write_text(manager)
            configure.configure(1000, 'uninstall')
            self.execute.assert_called_with(*command)
        for mode in ('--help', 'sudo', '../escape'):
            with self.assertRaises(ValueError):
                configure.configure(1000, mode)

    def test_boot_and_on_demand_require_explicit_start_after_setup(self):
        helper = dict(read_settings=MagicMock(return_value={}), checked=lambda data, uid: dict(owner_uid=uid),
                      environment=control.environment, write=MagicMock())
        with patch.object(configure.runpy, 'run_path', return_value=helper):
            for mode, action in [('boot', 'enable'), ('on-demand', 'disable')]:
                configure.configure(1000, mode)
                self.execute.assert_called_with('/usr/bin/systemctl', action, configure.UNIT)
                self.assertIn('OPEN_PARSEC_OWNER_UID=1000', helper['write'].call_args.args[0])
                self.assertEqual((self.directory / 'session.env').stat().st_mode & 0o777, 0o600)

    def test_graphical_setup_in_session(self):
        with patch.object(companion, 'CONFIGURE', self.directory / 'helper'), \
                patch.object(companion, 'DIR', self.directory), \
                patch.object(companion.host_setup, 'inspect_host', return_value=dict(kind='pacman', blocked='')), \
                patch.object(companion, 'command', return_value='signed-in\n') as command:
            companion.CONFIGURE.touch()
            result = companion.request('configure-host', 'install', 'on-demand')
            self.assertTrue(result['signed_in'])
            self.assertTrue(companion.on_demand())
            command.assert_any_call('/usr/bin/pkexec', '--disable-internal-agent',
                                    str(companion.CONFIGURE), 'on-demand', timeout=550)
            companion.request('configure-host', 'reinstall', 'boot')
            self.assertFalse(companion.on_demand())
            with self.assertRaises(ValueError):
                companion.request('configure-host', 'install', 'arbitrary')


class DirectCaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.enterContext(patch.object(companion, 'DIR', self.directory))
        helper = self.directory / 'configure'
        helper.touch()
        self.enterContext(patch.object(companion, 'CONFIGURE', helper))
        self.info = dict(kind='pacman', blocked='', service='inactive')
        self.enterContext(patch.object(companion.host_setup, 'inspect_host', return_value=self.info))
        self.command = self.enterContext(patch.object(companion, 'command', return_value='login'))

    def setup_host(self, **preferences):
        return companion.request('configure-direct', 'on-demand', preferences)

    def test_no_picker_or_implicit_start(self):
        control.save(self.directory, dict(portal_capture=True))
        for action, args in [('portal-start', ()), ('portal-resume', ()), ('service', ('start',)),
                             ('service', ('restart',)), ('configure-host', ('install', 'boot')),
                             ('apply', ({'portal_capture': False},))]:
            with self.assertRaises(ValueError):
                companion.request(action, *args)
        self.command.assert_not_called()
        self.assertFalse(any(f.startswith('portal-') for f in companion.request('describe')['features']))

    def test_configure_only_imports_stream_preferences(self):
        for value in [dict(trusted_users=['42']), dict(allow_guests=True), dict(owner_uid=0),
                      dict(portal_capture=True), dict(bitrate=-1), dict(token='fixture')]:
            with self.assertRaises(ValueError):
                self.setup_host(**value)
        self.command.assert_not_called()
        self.assertFalse(self.setup_host(bitrate=48, require_approval=True)['running'])
        config = control.load(self.directory)
        self.assertEqual(config['bitrate'], 48)
        self.assertTrue(config['require_approval'])
        self.assertFalse(config['portal_capture'] or config['allow_guests'])
        self.assertTrue(companion.on_demand())
        self.assertFalse(any('start' in call.args for call in self.command.call_args_list))

    def test_existing_service_wins_and_active_service_is_untouched(self):
        existing = control.save(self.directory, dict(bitrate=92, trusted_users=['42']))
        self.info.update(service='active')
        with self.assertRaisesRegex(ValueError, 'Stop hosting'):
            self.setup_host(bitrate=48)
        self.command.assert_not_called()
        self.info.update(service='inactive')
        self.setup_host(bitrate=48)
        self.assertEqual(control.load(self.directory), existing)

    def test_migration_requires_approval_and_does_not_expand_guest_rights(self):
        existing = control.save(self.directory, dict(portal_capture=True, allow_guests=True, trusted_users=['42'],
                                                     require_approval=True, bitrate=57))
        self.command.side_effect = ValueError('cancelled')
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            self.setup_host()
        self.assertEqual(control.load(self.directory), existing)
        self.command.side_effect = None
        self.setup_host()
        config = control.load(self.directory)
        self.assertTrue(config['require_approval'])
        self.assertFalse(config['allow_guests'] or config['portal_capture'] or config['trusted_users'])
        self.assertEqual(config['bitrate'], 57)
        self.assertIn('OPEN_PARSEC_PORTAL_CAPTURE=0', (self.directory / 'settings.env').read_text())
        self.assertTrue((self.directory / 'before-direct.json').is_file())
