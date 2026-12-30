"""Run with dbus-run-session. Simulate the desktop, never launch an installer."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from gi.repository import Gio, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import enhanced_install as installer
import host_setup

# The fake portal receives the Unix FD through D-Bus exactly as the real one
# would. Use a private name so we cannot accidentally invoke a user's desktop.
NAME = 'io.github.DuncanTPerkins.OpenParsec.TestInstaller'
METHODS = ''.join(f'''<method name="{method}">
  <arg type="s" direction="in"/><arg type="h" direction="in"/>
  <arg type="a{{sv}}" direction="in"/><arg type="o" direction="out"/>
</method>''' for method in ('OpenFile', 'OpenDirectory'))
XML = f'<node><interface name="{installer.OPEN_URI}">{METHODS}</interface></node>'


class Installer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = []
        cls.response = 0
        cls.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        cls.loop = GLib.MainLoop()
        cls.registration = cls.bus.register_object(
            installer.OBJECT, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], cls.open_file)
        cls.thread = threading.Thread(target=cls.loop.run, daemon=True)
        cls.thread.start()
        result = cls.bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                                   'org.freedesktop.DBus', 'RequestName', GLib.Variant('(su)', (NAME, 4)),
                                   GLib.VariantType.new('(u)'), Gio.DBusCallFlags.NONE, 3000, None)
        assert result.unpack() == (1,)

    @classmethod
    def tearDownClass(cls):
        cls.bus.unregister_object(cls.registration)
        cls.loop.quit()
        cls.thread.join(2)

    @classmethod
    def open_file(cls, bus, sender, _path, _iface, method, params, invocation):
        parent, index, options = params.unpack()
        descriptor = invocation.get_message().get_unix_fd_list().get(index)
        with os.fdopen(descriptor, 'rb') as file:
            cls.calls.append((method, parent, options.get('ask'), file.read()))
        handle = f"{installer.OBJECT}/request/{sender[1:].replace('.', '_')}/{options['handle_token']}"
        invocation.return_value(GLib.Variant('(o)', (handle,)))
        bus.emit_signal(sender, handle, installer.REQUEST, 'Response', GLib.Variant('(ua{sv})', (cls.response, {})))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.release = root / 'os-release'
        self.calls.clear()
        type(self).response = 0
        for replacement in (patch.object(installer, 'PACKAGES', root),
                            patch.object(installer, 'OS_RELEASE', self.release),
                            patch.object(installer, 'BUS', NAME),
                            patch.object(GLib, 'get_user_cache_dir', return_value=str(root / 'cache'))):
            replacement.start()
            self.addCleanup(replacement.stop)

    def prepare(self, kind):
        filename = installer.FILENAMES[kind].format(version=host_setup.VERSION)
        package = installer.PACKAGES / filename
        package.write_bytes(installer.MAGIC[kind] + b'test package')
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        (installer.PACKAGES / (filename + '.sha256')).write_text(f'{digest}  {filename}\n')
        return package

    def test_handoff(self):
        for release, kind in [('ID=debian\nVERSION_ID="13"', 'deb'), ('ID=ubuntu\nVERSION_ID=24.04', 'deb'),
                              ('ID=fedora\nVERSION_ID=44\nVARIANT_ID=kde', 'rpm'),
                              ('ID=cachyos\nID_LIKE="arch"', 'pacman')]:
            self.release.write_text(release)
            package = self.prepare(kind)
            self.assertEqual(installer.status()['format'], kind)
            result = installer.open_installer('wayland:test')
            self.assertTrue(result['opened'])
            folder = kind == 'pacman'
            self.assertEqual(result['folder'], folder)
            self.assertEqual(self.calls[-1], ('OpenDirectory' if folder else 'OpenFile', 'wayland:test',
                                              None if folder else True, package.read_bytes()))

    def test_unsupported_or_missing(self):
        for release in ['ID=fedora\nVERSION_ID=44\nVARIANT_ID=kinoite', 'ID=ubuntu\nVERSION_ID=22.04',
                        'ID=debian\nVERSION_ID=13', 'ID=unknown']:
            self.release.write_text(release)
            self.assertFalse(installer.status()['available'])
            with self.assertRaises(OSError):
                installer.open_installer()
        self.assertFalse(self.calls)

    def test_mismatch_never_reaches_portal(self):
        self.release.write_text('ID=arch')
        package = self.prepare('pacman')
        with package.open('ab') as file:
            file.write(b'tampered')
        with self.assertRaisesRegex(OSError, 'verification failed'):
            installer.open_installer()
        self.assertFalse(self.calls)

    def test_cancelled_or_refused(self):
        self.release.write_text('ID=fedora\nVERSION_ID=44')
        self.prepare('rpm')
        for code in (1, 2):
            type(self).response = code
            with self.assertRaises(OSError):
                installer.open_installer(show_folder=True)
            self.assertEqual(self.calls[-1][0], 'OpenDirectory')


if __name__ == '__main__':
    unittest.main()
