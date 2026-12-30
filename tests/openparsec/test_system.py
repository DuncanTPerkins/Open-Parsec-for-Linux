import hashlib
import importlib.machinery
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/control'))
import system

loader = importlib.machinery.SourceFileLoader('openparsec_system', str(ROOT / 'packaging/openparsec/openparsec-system'))
helper = importlib.util.module_from_spec(importlib.util.spec_from_loader('openparsec_system', loader))
loader.exec_module(helper)

NAME = 'open-parsec-0.2.0-9-x86_64.pkg.tar.zst'
DATA = b'package'


def release(tag='v0.2.0-9', name=NAME, data=DATA, **extra):
    return {'tag_name': tag, 'assets': [{'name': name, 'digest': 'sha256:' + hashlib.sha256(data).hexdigest()}]} | extra


class UpdateTests(unittest.TestCase):
    def update(self, version='0.2.0-9', installed='open-parsec 0.2.0-6', order='1', given=None, contains='open-parsec 0.2.0-9', code=0):
        """What the helper runs, with pacman and the network stood in for."""
        answers = {'-Q': installed, '-Qp': contains}
        out = lambda *argv: order if 'vercmp' in argv[0] else answers[argv[1]]
        get = lambda url, _limit: json.dumps(given or release()).encode() if 'api.github.com' in url else DATA
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(helper, 'LOG', tmp + '/log'), \
                mock.patch.object(helper, 'output', out), mock.patch.object(helper, 'get', get), mock.patch('sys.stderr'), \
                mock.patch.object(helper.subprocess, 'run', return_value=mock.Mock(returncode=code)) as run:
            try: helper.update(version)
            except SystemExit: return None
            return [call.args[0][:2] for call in run.call_args_list]

    def test_a_checked_newer_package_is_installed_and_the_service_restarted(self):
        self.assertEqual(self.update(), [['/usr/bin/pacman', '-U'], ['/usr/bin/systemctl', 'try-restart']])

    def test_anything_else_installs_nothing(self):
        for case in ({'version': '../x'}, {'version': '0.2.0-9;x'}, {'installed': None}, {'order': '0'}, {'order': '-1'},
                     {'given': release(data=b'other')}, {'given': release(name='other')}, {'given': {'assets': [{'name': NAME}]}},
                     {'contains': 'other 0.2.0-9'}, {'code': 1}):
            with self.subTest(**case): self.assertIsNone(self.update(**case))

    def test_only_published_packages_with_a_checksum_are_offered(self):
        found = system.versions([release(), release(draft=True), release(tag='v1'), release(name='x'),
                                 {'tag_name': 'v0.2.0-9', 'assets': [{'name': NAME}]}, {'tag_name': None}])
        self.assertEqual(list(found), ['0.2.0-9'])

    def test_the_passwordless_rule_never_covers_updates(self):
        rules = (ROOT / 'packaging/openparsec/49-openparsec.rules').read_text()
        policy = (ROOT / 'packaging/openparsec/org.openparsec.apply.policy').read_text()
        action = policy.split('id="org.openparsec.system"')[1]
        self.assertNotIn('org.openparsec.system', rules)
        self.assertEqual(re.findall(r'<allow_active>(\w+)', action), ['auth_admin'])


class WifiTests(unittest.TestCase):
    def test_the_setting_is_written_and_removed_but_a_foreign_file_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('sys.stderr'), \
                mock.patch.object(helper.subprocess, 'run', return_value=mock.Mock(returncode=0)), \
                mock.patch.object(helper, 'NM_FILE', Path(tmp) / 'conf.d/off.conf'), mock.patch.object(helper, 'NET', Path(tmp)):
            file = helper.NM_FILE
            helper.wifi(False); self.assertEqual(file.read_text(), helper.NM_TEXT)
            helper.wifi(False); helper.wifi(True); self.assertFalse(file.exists())
            helper.wifi(True)
            file.write_text('[connection]\nwifi.powersave=2\nipv6.method=disabled\n')
            for saving in (True, False):
                with self.assertRaises(SystemExit): helper.wifi(saving)
            self.assertIn('ipv6', file.read_text())

    def test_only_a_wifi_link_in_use_is_read(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(system, 'NET', Path(tmp)):
            for name, wireless, state in (('eth0', False, 'up'), ('wlan1', True, 'down')):
                (Path(tmp) / name).mkdir(); (Path(tmp) / name / 'operstate').write_text(state + '\n')
                if wireless: (Path(tmp) / name / 'wireless').mkdir()
            with mock.patch.object(system, 'output', return_value='Power save: on'):
                self.assertIsNone(system.wifi_power_saving())
                (Path(tmp) / 'wlan1/operstate').write_text('up\n')
                self.assertTrue(system.wifi_power_saving())
            with mock.patch.object(system, 'output', return_value='Power save: off'): self.assertIs(system.wifi_power_saving(), False)
            with mock.patch.object(system, 'output', return_value=''): self.assertIsNone(system.wifi_power_saving())


if __name__ == '__main__':
    unittest.main()
