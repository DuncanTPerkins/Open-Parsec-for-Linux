import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import theme

OLED = '''[General]
ColorScheme=BreezeDarkOLED
[Colors:Window]
BackgroundNormal=0,0,0
ForegroundNormal=252,252,252
ForegroundPositive=39,174,96
ForegroundNeutral=246,116,0
ForegroundNegative=218,68,83
[Colors:Window][Inactive]
BackgroundNormal=9,9,9
[Colors:View]
BackgroundNormal=0,0,0
[Colors:Button]
BackgroundNormal=10,10,10
ForegroundNormal=252,252,252
[Colors:Selection]
BackgroundNormal=%s
ForegroundNormal=255,255,255
'''


class KdeTests(unittest.TestCase):
    def read(self, scheme, mine):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'color-schemes').mkdir(); config = Path(tmp) / 'kdeglobals'; config.write_text(mine)
            if scheme: (Path(tmp) / 'color-schemes/BreezeDarkOLED.colors').write_text(scheme)
            with mock.patch.object(theme, 'kde_files', lambda: [Path(tmp) / 'missing', config]), \
                 mock.patch.object(theme.GLib, 'get_user_data_dir', lambda: tmp), \
                 mock.patch.object(theme.GLib, 'get_system_data_dirs', lambda: []):
                return theme.kde()

    def test_a_black_scheme_is_black(self):
        found = self.read(None, OLED % '1,2,3')
        self.assertEqual([found[k] for k in ('window', 'side', 'card', 'accent')], ['#000000'] * 3 + ['#010203'])
        self.assertNotEqual(found['line'], found['card'])
        self.assertEqual(set(found), set(theme.PURPLE))

    def test_the_scheme_file_fills_in_and_the_users_accent_wins(self):
        found = self.read(OLED % '1,2,3', '[General]\nColorScheme=BreezeDarkOLED\n[Colors:Selection]\nBackgroundNormal=200,0,0\n')
        self.assertEqual((found['window'], found['accent']), ('#000000', '#c80000'))

    def test_an_unreadable_scheme_is_left_to_the_gtk_theme(self):
        for text in ('', 'nonsense', OLED % 'a,b,c', OLED % '1,2'):
            with self.subTest(text=text[-30:]): self.assertIsNone(self.read(None, text))


if __name__ == '__main__':
    unittest.main()
