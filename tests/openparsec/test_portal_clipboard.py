"""Clipboard signals and bounded portal file descriptors, with no desktop access."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import portal_clipboard as clip


def owner(active=True):
    return {'state': dict(clipboard_ready=True, guests=[dict(owner=active, connected=True)])}


class Tests(unittest.TestCase):
    def setUp(self):
        self.bus = Mock()
        with patch.object(clip.threading.Thread, 'start'):
            self.link = clip.Clipboard(self.bus, '/s')
        self.addCleanup(self.link.close)

    def changed(self, **options):
        params = Mock(unpack=lambda: ('/s', dict(mime_types=['text/plain']) | options))
        self.link._changed(None, None, None, None, None, params)

    def test_no_initial_read_and_no_non_owner_or_stale_selection(self):
        self.changed()
        for state in [owner(False), {'state': dict(clipboard_ready=False, guests=[dict(owner=True, connected=True)])},
                      {'state': dict(clipboard_ready=True, guests=[dict(owner=True, connected=False)])}]:
            self.link.message(state)
            self.link.message(dict(clipboard='ignore'))
            self.changed()
        self.link.message(owner())
        self.changed(session_is_owner=True)
        self.changed(mime_types=['image/png'])
        self.changed(mime_types=['text/plain', 'x-kde-passwordManagerHint'])
        self.assertTrue(self.link.jobs.empty())
        self.changed()
        self.link.reset()
        self.link._process(*self.link.jobs.get_nowait())
        self.bus.call_with_unix_fd_list_sync.assert_not_called()

    def test_new_owner_text_transfers_once_and_does_not_echo(self):
        self.link.message(owner())
        reader, writer = os.pipe()
        os.write(writer, 'hello 🌿'.encode())
        os.close(writer)
        self.changed()
        with patch.object(self.link, '_fd', return_value=reader) as get, patch.object(clip.host_channel, 'send') as send:
            self.link._process(*self.link.jobs.get_nowait())
        get.assert_called_once_with('SelectionRead', '(os)', 'text/plain')
        send.assert_called_once_with(None, {'clipboard': 'hello 🌿'})
        self.link.message(dict(clipboard='hello 🌿'))
        self.assertTrue(self.link.jobs.empty())
        with self.assertRaises(OSError):
            os.fstat(reader)

    def test_write_requires_owner_text_and_reports_completion(self):
        self.link.message(owner())
        self.link.message({'clipboard': 'from guest'})
        with patch.object(self.link, '_call') as call:
            self.link._process(*self.link.jobs.get_nowait())
            self.assertEqual(call.call_args.args[0], 'SetSelection')
            reader, writer = os.pipe()
            with patch.object(self.link, '_fd', return_value=writer):
                self.link._process('write', self.link.serial, ('text/plain', 14))
            call.assert_called_with('SelectionWriteDone', '(oub)', 14, True)
            with os.fdopen(reader, 'rb') as pipe:
                self.assertEqual(pipe.read(), b'from guest')
            self.link._process('write', self.link.serial, ('image/png', 15))
            call.assert_called_with('SelectionWriteDone', '(oub)', 15, False)
            self.link.cancel()
            self.link._process('write', self.link.serial, ('text/plain', 16))
            call.assert_called_with('SelectionWriteDone', '(oub)', 16, False)
            self.assertIsNone(self.link.selected)

    def test_bounds_utf8_and_cancellation(self):
        for text in ('', 'x\0', 'a' * (clip.LIMIT + 1), '\ud800', None, 7):
            self.assertFalse(clip.valid(text))
        with tempfile.TemporaryFile() as file:
            file.write(b'x' * (clip.LIMIT + 1))
            file.seek(0)
            self.assertIsNone(clip.transfer(os.dup(file.fileno()), lambda: True))
            file.seek(0)
            self.assertIsNone(clip.transfer(os.dup(file.fileno()), lambda: False))


if __name__ == '__main__':
    unittest.main()
