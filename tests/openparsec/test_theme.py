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

    def test_an_unreadable_scheme_is_left_to_the_portal(self):
        for text in ('', 'nonsense', OLED % 'a,b,c', OLED % '1,2'):
            with self.subTest(text=text[-30:]): self.assertIsNone(self.read(None, text))


class PortalTests(unittest.TestCase):
    def test_gnome_light_dark_contrast_and_accent(self):
        data = {theme.APPEARANCE: {'color-scheme': 1, 'accent-color': (1., 0.5, 0.), 'contrast': 1}}
        dark = theme.colours(data)
        self.assertEqual(dark['accent'], '#ff8000')
        self.assertEqual(dark['text'], dark['dim'])
        self.assertEqual(theme.ink(dark['window']), '#ffffff')
        data[theme.APPEARANCE]['color-scheme'] = 2
        light = theme.colours(data, fallback_dark=True)
        self.assertNotEqual(light['window'], dark['window'])
        self.assertEqual(theme.colours(data, 'dark'), dark)
        self.assertEqual(theme.colours(data, 'purple'), theme.PURPLE)

    def test_plasma_palette_and_invalid_accent(self):
        data = {theme.KDE+'Window': {'BackgroundNormal': '20,21,23'},
                theme.KDE+'Selection': {'BackgroundNormal': '0,22,90'},
                theme.APPEARANCE: {'accent-color': (-1., -1., -1.)}}
        dark = theme.colours(data)
        self.assertEqual(dark['window'], '#141517')
        self.assertEqual(dark['accent'], '#00165a')
        self.assertEqual(dark['on_accent'], '#ffffff')
        self.assertNotEqual(theme.colours(data, 'light')['window'], dark['window'])

    def test_qt_hint_without_portal(self):
        for preference, dark in [('light', False), ('dark', True)]:
            self.assertEqual(theme.colours({}, preference), theme.colours({}, fallback_dark=dark))

    def test_plasma_portal_overrides_stale_native_colours(self):
        for fallback, background in [('light', '20,21,23'), ('dark', '248,246,244')]:
            data = {theme.KDE+'Window': {'BackgroundNormal': background}}
            self.assertEqual(theme.colours(data, native=theme.colours({}, fallback)), theme.colours(data))

        native = theme.colours({}, 'dark')
        data = {theme.KDE+'Window': {'ForegroundNormal': '211,212,213'}}
        updated = theme.colours(data, native=native)
        self.assertEqual(updated['dim'], theme.blend(native['window'], '#d3d4d5', 0.68))
        self.assertEqual(updated['line'], theme.blend(native['card'], '#d3d4d5', 0.18))


if __name__ == '__main__':
    unittest.main()
