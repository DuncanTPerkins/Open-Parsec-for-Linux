import importlib.util
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('verify_archive', Path(__file__).resolve().parents[1] / 'scripts/verify_archive.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def member(name, kind=tarfile.REGTYPE):
    entry = tarfile.TarInfo(name)
    entry.type = kind
    return entry


class ArchiveSafetyTests(unittest.TestCase):
    def valid_members(self):
        return [member('release/' + name) for name in module.REQUIRED]

    def test_valid_layout(self):
        self.assertEqual(module.validate_members(self.valid_members()), 'release')

    def test_rejects_traversal_and_absolute_paths(self):
        for path in ['/etc/file', 'release/../../file']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.validate_members(self.valid_members() + [member(path)])

    def test_rejects_links_and_devices(self):
        for kind in [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                module.validate_members(self.valid_members() + [member('release/link', kind)])

    def test_rejects_duplicate_entries(self):
        entries = self.valid_members()
        with self.assertRaises(ValueError):
            module.validate_members(entries + [entries[0]])

    def test_rejects_missing_files(self):
        with self.assertRaises(ValueError):
            module.validate_members([member('release/LICENSE')])

    def test_rejects_multiple_roots(self):
        with self.assertRaises(ValueError):
            module.validate_members(self.valid_members() + [member('other/file')])

    def test_rejects_checksum_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / 'open-parsec-test-linux-x86_64.tar.gz'
            archive.write_bytes(b'changed')
            archive.with_suffix('.gz.sha256').write_text('0' * 64 + '  ' + archive.name + '\n')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                module.verify(archive, 'test', module.REQUIRED)

    def test_rejects_extra_or_missing_entries(self):
        for entries in (self.valid_members(), self.valid_members() + [member('release/private.log')]):
            with self.assertRaisesRegex(ValueError, 'release file list'):
                module.validate_members(entries, module.REQUIRED | {'README.md'})

    def test_release_is_built_from_selected_tree_and_two_regular_binaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, text=True).strip()

            git('init', '-q')
            for name in ('apps/control/host_setup.py', 'apps/control/control.py', 'arch/PKGBUILD', module.METAINFO):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(module.ROOT / name, root / name)
            for name in module.REQUIRED | {'README.md', 'example.env', 'local/config', 'packaging/openparsec/edid/display'}:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('source')
            (root / 'link').symlink_to('README.md')
            (root / '.gitignore').write_text('settings.json\n*.log\nbin/\n')
            git('add', '.')
            revision = git('write-tree')
            version = module.release_version(root)
            files = module.sources(root, version, revision)
            self.assertNotIn('example.env', files)
            self.assertNotIn('local/config', files)
            self.assertNotIn('packaging/openparsec/edid/display', files)
            self.assertNotIn('link', files)
            for name in module.BINARIES:
                (root / name).chmod(0o755)
            archive = root / 'build.tar.gz'
            for dirty in (False, True):
                if dirty:
                    for name in ('README.md', 'settings.json', 'session.log', 'scripts/extra.py'):
                        (root / name).write_text('private')
                    git('add', 'README.md')
                files = module.sources(root, version, revision)
                module.write_archive(root, archive, version, files)
                with tarfile.open(archive) as stream:
                    directory = module.validate_members(stream.getmembers(), files.keys() | module.BINARIES)
                    self.assertEqual(stream.extractfile(directory + '/README.md').read(), b'source')
                    for name in ('settings.json', 'session.log', 'scripts/extra.py'):
                        self.assertNotIn(directory + '/' + name, stream.getnames())
            binary = root / 'bin/open-parsecd'
            binary.unlink()
            binary.symlink_to('open-parsec-probe')
            with self.assertRaisesRegex(ValueError, 'regular file'):
                module.write_archive(root, archive, version, files)
            metadata = root / module.METAINFO
            metadata.write_text(metadata.read_text().replace(version, '0.0.0-1', 1))
            with self.assertRaisesRegex(ValueError, 'AppStream'):
                module.release_version(root)


if __name__ == '__main__':
    unittest.main()
