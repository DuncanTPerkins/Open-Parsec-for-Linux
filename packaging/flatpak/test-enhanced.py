"""Test the first-run host installer without starting a privileged process."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import enhanced_install as installer
import host_setup


class Installer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.release = directory / 'os-release'
        self.metadata = directory / 'flatpak-info'
        commit = 'a' * 64
        self.deployment = Path('/host path/with spaces') / commit / 'files'
        self.metadata.write_text(f'[Instance]\napp-commit={commit}\napp-path={self.deployment}\n')
        files = patch.multiple(installer, PACKAGES=directory, FLATPAK_INFO=self.metadata,
                               OS_RELEASE=self.release)
        files.start()
        self.addCleanup(files.stop)
        spawn = patch.object(subprocess, 'run', side_effect=self.simulate)
        self.run_host = spawn.start()
        self.addCleanup(spawn.stop)
        self.code = 0
        self.refresh_code = 0
        self.installed = ''

    def prepare(self, kind='pacman', release='ID=arch'):
        self.release.write_text(release)
        name = installer.FILENAMES[kind].format(version=host_setup.VERSION)
        self.remote = str(self.deployment / installer.PACKAGE_DIR / name)
        package = installer.PACKAGES / name
        package.write_bytes(installer.MAGIC[kind] + b'fixture')
        self.digest = hashlib.sha256(package.read_bytes()).hexdigest()
        package.with_name(name + '.sha256').write_text(f'{self.digest}  {name}\n')
        return package

    def simulate(self, args, **kwargs):
        self.assertEqual(args[:2], ['/usr/bin/flatpak-spawn', '--host'])
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertFalse(kwargs.get('shell'))
        exe = args[2]
        if exe == '/usr/bin/sha256sum':
            self.assertEqual(args[3:], ['--', self.remote])
            return subprocess.CompletedProcess(args, 0, self.digest + '  ' + self.remote)
        if exe == '/usr/bin/rpm':
            return subprocess.CompletedProcess(args, 0 if self.installed else 1, self.installed)
        if exe == '/usr/bin/pkexec':
            self.assertEqual(args[3], '--disable-internal-agent')
            return subprocess.CompletedProcess(args, self.code, '', 'package database is locked')
        self.assertEqual(args[2:], ['/usr/bin/python3', '-I',
                                    '/usr/lib/open-parsec/apps/control/host_setup.py', 'refresh-agent'])
        return subprocess.CompletedProcess(args, self.refresh_code)

    def test_install_and_reinstall(self):
        apt = ['/usr/bin/apt-get', 'install', '-y', '--no-remove', '--reinstall']
        for kind, release, manager in [
            ('pacman', 'ID=cachyos\nID_LIKE="arch"', ['/usr/bin/pacman', '-U', '--noconfirm']),
            ('deb', 'ID=debian\nVERSION_ID="13"', apt),
            ('deb', 'ID=ubuntu\nVERSION_ID=24.04', apt),
            ('rpm', 'ID=fedora\nVERSION_ID=44\nVARIANT_ID=kde', ['/usr/bin/dnf', 'install', '-y']),
            ('rpm', 'ID=fedora\nVERSION_ID=44', ['/usr/bin/dnf', 'reinstall', '-y']),
        ]:
            with self.subTest(kind=kind, manager=manager):
                self.prepare(kind, release)
                self.installed = host_setup.VERSION if 'reinstall' in manager else ''
                self.run_host.reset_mock()
                installer.install()
                commands = [c.args[0] for c in self.run_host.call_args_list]
                self.assertEqual([c[4:] for c in commands if c[2] == '/usr/bin/pkexec'],
                                 [manager + [self.remote]])
                self.assertEqual(commands[-1][-1], 'refresh-agent')

    def test_unsupported_or_missing(self):
        for release in ['ID=fedora\nVERSION_ID=44\nVARIANT_ID=kinoite', 'ID=ubuntu\nVERSION_ID=22.04',
                        'ID=debian\nVERSION_ID=13', 'ID=unknown']:
            self.release.write_text(release)
            self.assertFalse(installer.status()['available'])
            with self.assertRaises(OSError):
                installer.install()
        self.run_host.assert_not_called()

    def test_invalid_package_and_unpinned_path(self):
        package = self.prepare()
        with package.open('ab') as file:
            file.write(b'tampered')
        with self.assertRaisesRegex(OSError, 'verification failed'):
            installer.install()
        self.prepare()
        self.metadata.write_text('[Instance]\napp-commit=active\napp-path=/tmp/active/files\n')
        with self.assertRaisesRegex(OSError, 'locate'):
            installer.install()
        self.run_host.assert_not_called()

    def test_different_host_bytes_never_request_privileges(self):
        self.prepare()
        self.digest = '0' * 64
        with self.assertRaisesRegex(OSError, 'Cannot verify'):
            installer.install()
        self.assertEqual(self.run_host.call_count, 1)

    def test_failure_does_not_reload_or_prompt_again(self):
        self.prepare()
        for code, message in [(126, 'cancelled'), (127, 'Polkit'), (1, 'database is locked')]:
            self.code = code
            self.run_host.reset_mock()
            with self.assertRaisesRegex(OSError, message):
                installer.install()
            self.assertEqual(self.run_host.call_count, 2)
            self.assertEqual(self.run_host.call_args.args[0][2], '/usr/bin/pkexec')

    def test_activation_failure_is_distinct(self):
        self.prepare()
        self.refresh_code = 1
        with self.assertRaisesRegex(OSError, 'Host installed'):
            installer.install()


if __name__ == '__main__':
    unittest.main()
