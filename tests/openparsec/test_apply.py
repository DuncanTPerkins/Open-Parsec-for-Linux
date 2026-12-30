import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HELPER = str(Path(__file__).resolve().parents[2] / 'packaging/openparsec/openparsec-apply')
loader = importlib.machinery.SourceFileLoader('openparsec_apply', HELPER)
helper = importlib.util.module_from_spec(importlib.util.spec_from_loader('openparsec_apply', loader))
loader.exec_module(helper)


class EdidTests(unittest.TestCase):
    def test_a_swapped_screen_is_read_again_unless_an_override_hides_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(helper, 'EDID_DIR', tmp):
            screen, override = Path(tmp) / 'edid', Path(tmp) / 'edid_override'
            read = lambda: helper.base_edid('DP-3', tmp, tmp)[0]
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
