import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/control'))
import bridge
import host_page
import host_setup as setup


class StreamingAccessTests(unittest.TestCase):
    def setUp(self):
        self.ui = dict(loaded=True, available=True, step='', health={}, features=['portal-capture'],
                       standard=True, requested=dict(input=True, audio=True, clipboard=True, remember=True),
                       choices=[], sharing=False, background=True, remembered=False)
        self.live = dict(online=True, policyMismatch=False, signaling='online')

    def access(self, **options):
        return host_page.streaming_access(self.ui, self.live, dict(portal_capture=True), **options)

    def test_only_offer_the_current_permission_step(self):
        self.live['online'] = False
        self.ui['health']['signed_in'] = False
        self.assertEqual(self.access()['phase'], 'login')
        self.ui['health']['signed_in'] = True
        self.assertEqual(self.access()['phase'], 'request')
        self.live['online'] = True
        self.assertEqual(len(self.access()['issues']), 1)
        self.ui['choices'] = [dict(id='left'), dict(id='right')]
        self.assertEqual(self.access()['phase'], 'confirm')
        self.assertEqual(len(self.access()['issues']), 1)
        self.ui.update(choices=[], sharing=True, remoteInput=True, sharedAudio=True, sharedClipboard=True)
        self.assertEqual(len(self.access()['issues']), 1)
        self.ui['remembered'] = True
        self.assertEqual(self.access()['issues'], [])
        self.ui['sharedClipboard'] = False
        self.assertEqual(len(self.access()['issues']), 1)

    def test_common_status_preserves_live_sessions_and_permissions(self):
        def check(title, action, warning=False, count=0):
            result = host_page.readiness(self.ui, self.live, dict(portal_capture=True))
            self.assertEqual((result['headline'], result['action'], result['permission'], result['count']),
                             (title, action, warning, count))

        self.live.update(online=False)
        check('Hosting stopped', 'start')
        self.live.update(online=True)
        check('Choose a screen to share', 'share', True)
        self.ui.update(remembered=True, paused=True)
        check('Sharing paused', 'share')
        self.ui.update(paused=False, sharing=True, remoteInput=True, sharedAudio=True, sharedClipboard=True)
        check('Ready to stream', 'share')
        self.live.update(signaling='offline')
        check('Parsec offline', 'diagnostics')
        self.live.update(guests=[dict(name='Laptop', connected=True), dict(name='Waiting', connected=False)])
        check('Streaming · reconnecting to Parsec', 'sessions', count=1)
        self.live.update(signaling='online')
        check('Connected · Laptop', 'sessions', count=1)
        self.live.update(pending=[dict(id='next')])
        check('Connection request', 'home', count=1)
        self.live.update(guests=[], pending=[])
        self.ui.update(sharedAudio=False)
        check('Check access', 'share', True)

    def test_restoring_access_does_not_warn_or_request_new_permissions(self):
        self.ui.update(remembered=True, restoring=True)
        self.assertEqual(self.access(), dict(phase='restoring', issues=[]))
        self.ui.update(restoring=False)
        self.assertEqual(self.access()['issues'], ['Resume screen sharing.'])

    def test_block_start_for_unavailable_or_inconsistent_configuration(self):
        self.assertEqual(self.access(dirty=True)['phase'], 'pending')
        self.live['policyMismatch'] = True
        self.assertEqual(self.access()['phase'], 'restart')
        self.live['policyMismatch'] = False
        self.ui['health']['portal'] = False
        self.assertEqual(self.access()['phase'], 'unavailable')
        direct = host_page.streaming_access(self.ui, self.live, dict(portal_capture=False))
        self.assertEqual(direct, dict(phase='direct', issues=[]))


class BundleTests(unittest.TestCase):
    def test_only_explicit_operations_and_modes_reach_host(self):
        with patch.object(bridge, 'SANDBOX', True), patch.object(subprocess, 'run') as run:
            for operation, mode in [('shell', 'on-demand'), ('install', '/tmp/request'), ('uninstall', '')]:
                with self.assertRaises(ValueError):
                    bridge.manage(operation, mode)
            run.assert_not_called()

    def test_flatpak_management_uses_only_fixed_companion_methods(self):
        with patch.object(bridge, 'SANDBOX', True), patch.object(bridge, 'call') as call:
            bridge.manage('check')
            call.assert_called_once_with('inspect-host')
            bridge.manage('install', 'boot')
            call.assert_called_with('configure-host', 'install', 'boot', timeout=600)
            with self.assertRaises(ValueError):
                bridge.manage('exec', 'boot')

    def test_unpinned_corrupt_or_traversing_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                setup.unpack(b'x', root)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as bundle:
                bundle.writestr('../test-file', 'bad')
            data = buf.getvalue()
            with patch.object(setup, 'DIGEST', hashlib.sha256(data).hexdigest()):
                for payload in [data + b'!', data]:
                    with self.assertRaises(ValueError):
                        setup.unpack(payload, root)
            self.assertEqual(list(root.iterdir()), [])

    def test_requires_approved_caller_and_known_action(self):
        with patch.dict(os.environ, {'PKEXEC_UID': '0'}), patch.object(setup, 'installation') as detect:
            with self.assertRaises(ValueError):
                setup.system_action('install', 'boot')
            with self.assertRaises(ValueError):
                setup.system_action('exec', 'boot')
            detect.assert_not_called()

    def test_never_treat_an_unrelated_directory_as_an_installation(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(setup, 'OPT', Path(temp)):
            self.assertEqual(setup.installation(), 'unknown')

    def test_pacman_only_installs_missing_dependencies(self):
        with patch.object(setup, 'run', return_value=subprocess.CompletedProcess([], 127, 'libkscreen\n')) as run:
            setup.dependencies('arch')
            run.assert_called_with('pacman', '-S', '--needed', '--noconfirm', 'libkscreen', timeout=900)

    def test_supported_distributions(self):
        for fields, result in [({'ID':'cachyos', 'ID_LIKE':'arch'}, 'arch'),
                               ({'ID':'ubuntu', 'VERSION_ID':'24.04'}, 'ubuntu'),
                               ({'ID':'ubuntu', 'VERSION_ID':'22.04'}, ''),
                               ({'ID':'other'}, '')]:
            with patch.object(setup.platform, 'freedesktop_os_release', return_value=fields):
                self.assertEqual(setup.distro(), result)

    def test_refuse_to_overwrite_other_owners_settings(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(setup, 'ETC', Path(temp)), \
                patch.dict(os.environ, {'PKEXEC_UID':'1001'}), patch.object(setup.os, 'geteuid', return_value=0), \
                patch.object(setup.os, 'umask'), patch.object(setup, 'installation', return_value='native'), \
                patch.object(setup, 'run') as run:
            (Path(temp) / 'settings.env').write_text('OPEN_PARSEC_OWNER_UID=1000\n')
            with self.assertRaisesRegex(ValueError, 'another account'):
                setup.system_action('reinstall', 'boot')
            run.assert_not_called()


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.marker = self.home / '.config/openparsec/on-demand'
        self.autostart = self.home / '.config/autostart/org.openparsec.Desktop.desktop'
        self.autostart.parent.mkdir(parents=True)
        self.autostart.touch()
        (self.home / 'host.zip').touch()
        def mock(obj, name, **kw):
            item = patch.object(obj, name, **kw)
            self.addCleanup(item.stop)
            return item.start()
        mock(Path, 'home', return_value=self.home)
        mock(setup.os, 'getuid', return_value=1000)
        mock(setup, 'DIGEST', new='fixture')
        mock(setup, '__file__', new=str(self.home / 'open-parsec-setup'))
        mock(setup, 'inspect_host', return_value={'blocked':''})
        mock(setup, 'retire_companion')
        self.run = mock(setup, 'run', return_value=subprocess.CompletedProcess([], 0, '{"running":false,"signed_in":false}'))

    def test_cancelled_approval_never_changes_user_state(self):
        for status in [126, 127]:
            self.run.return_value = subprocess.CompletedProcess([], status, '', 'cancelled')
            with self.assertRaisesRegex(ValueError, 'cancelled'):
                setup.desktop_action('install', 'on-demand')
            self.assertTrue(self.autostart.exists())
            self.assertFalse(self.marker.exists())
            self.assertEqual(self.run.call_count, 1)
            self.assertEqual(self.run.call_args.args[:2], ('/usr/bin/pkexec', '--disable-internal-agent'))
            self.run.reset_mock()

    def test_on_demand_does_not_start_host(self):
        result = setup.desktop_action('install', 'on-demand')
        self.assertFalse(result['running'])
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.autostart.exists())
        self.run.assert_any_call('systemctl', '--user', 'disable', setup.SESSION)
        self.run.assert_any_call('systemctl', '--user', 'stop', setup.SESSION)

    def test_boot_and_remove_manage_user_units_without_deleting_profiles(self):
        self.marker.parent.mkdir(parents=True)
        self.marker.touch()
        profiles = self.marker.parent / 'profiles.json'
        profiles.write_text('preserve')
        setup.desktop_action('reinstall', 'boot')
        self.assertFalse(self.marker.exists())
        self.run.assert_any_call('systemctl', '--user', 'enable', setup.SESSION)
        self.run.assert_any_call('systemctl', '--user', 'restart', setup.SESSION)
        setup.desktop_action('uninstall', 'boot')
        for unit in (setup.SESSION, setup.CLIP):
            self.run.assert_any_call('systemctl', '--user', 'disable', '--now', unit, check=False)
        self.assertEqual(profiles.read_text(), 'preserve')
        self.assertFalse(self.autostart.exists())

    def test_inactive_by_choice_differs_from_failure(self):
        info = dict(kind='native', files=True, version=setup.VERSION, boot=False,
                    service='inactive', session='inactive', outputs=1, wayland=True, audio=True, input=True)
        rows = list(host_page.checks(info, False, True))
        self.assertEqual(sum(status is None for _, status, _ in rows), 3)
        self.assertTrue(all(status is not False for _, status, _ in rows))
        info.update(service='failed', files=False)
        rows = list(host_page.checks(info, False, True))
        self.assertGreaterEqual(sum(status is False for _, status, _ in rows), 3)
