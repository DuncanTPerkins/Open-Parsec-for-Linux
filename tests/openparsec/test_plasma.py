import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import displays
import displays_kde as kde


def mode(ident, width, height, rate):
    return {'id': ident, 'name': f'{width}x{height}', 'refreshRate': rate, 'size': {'width': width, 'height': height}}


def output(ident, name, x, **extra):
    return {'id': ident, 'name': name, 'connected': True, 'enabled': True, 'currentModeId': '1', 'priority': ident,
            'pos': {'x': x, 'y': 0}, 'scale': 1, 'rotation': 1, 'replicationSource': 0, 'preferredModes': ['1'],
            'modes': [mode('1', 2560, 1440, 59.951), mode('2', 1920, 1080, 60.0), mode('3', 1920, 1080, 60.0)]} | extra


class PlasmaTests(unittest.TestCase):
    def test_screens_to_the_right_follow(self):
        config = kde.planned([output(1, 'DP-1', 0), output(2, 'DP-2', 2560)], 'DP-1', '1920x1080@60.000')
        self.assertEqual(config['DP-1'], {'mode': '1920x1080@60.000', 'x': 0, 'y': 0})
        self.assertEqual(config['DP-2'], {'mode': '2560x1440@59.951', 'x': 1920, 'y': 0})

    def test_scale_and_rotation_shift_by_logical_width(self):
        listed = [output(1, 'DP-1', 0, scale=2, rotation=2), output(2, 'DP-2', 720)]
        self.assertEqual(kde.planned(listed, 'DP-1', '1920x1080@60.000')['DP-2']['x'], 540)

    def test_unknown_mode_screen_and_mirror_are_refused(self):
        listed = [output(1, 'DP-1', 0), output(2, 'DP-2', 0, replicationSource=1)]
        for name, ident in (('DP-9', '1920x1080@60.000'), ('DP-1', '800x600@60.000'), ('DP-1', '1920x1080@60.000')):
            with self.subTest(name=name, ident=ident), self.assertRaises(ValueError):
                kde.planned(listed, name, ident)

    def test_only_changes_are_sent(self):
        listed = [output(1, 'DP-1', 0), output(2, 'DP-2', 2560)]
        config = kde.planned(listed, 'DP-1', '1920x1080@60.000')
        self.assertEqual(kde.arguments(config, listed), ['output.DP-1.mode.2', 'output.DP-2.position.1920,0'])

    def test_refused_change_is_reported(self):
        listed = [output(1, 'DP-1', 0)]
        with mock.patch.object(kde, 'run', return_value=json.dumps({'outputs': listed})), self.assertRaises(ValueError):
            kde.apply({'DP-1': {'mode': '1920x1080@60.000', 'x': 0, 'y': 0}}, 1)

    def test_repeated_timings_are_listed_once(self):
        with mock.patch.object(kde, 'outputs', return_value=[output(1, 'DP-1', 0)]):
            screen = kde.monitors()[0]
        self.assertEqual([m['id'] for m in screen['modes']], ['2560x1440@59.951', '1920x1080@60.000'])
        self.assertTrue(screen['current']['preferred'])


class ChoiceTests(unittest.TestCase):
    LIT = [('card1', 'DP-1'), ('card2', 'HDMI-A-3')]

    def choose(self, first='HDMI-A-3', lit=None, **config):
        with mock.patch.object(displays, 'PLASMA', True):
            return displays.choose({'output': '', 'output2': ''} | config, self.LIT if lit is None else lit, first)

    def test_the_corner_screen_is_main(self):
        at = lambda name, x, y: {'connector': name, 'x': x, 'y': y}
        self.assertEqual(displays.main_screen([at('DP-2', 1920, 0), at('DP-1', 0, 0)]), 'DP-1')
        self.assertEqual(displays.main_screen([at('DP-2', 0, 0), at('DP-1', -1920, 0)]), 'DP-1')
        self.assertIsNone(displays.main_screen([at('DP-2', 0, 500), at('DP-1', 1920, 0)]))
        self.assertIsNone(displays.main_screen([]))

    def test_the_main_screen_is_the_one_plasma_names(self):
        listed = [output(1, 'DP-1', 1920, priority=1), output(2, 'DP-2', 3840, priority=2), output(3, 'DP-3', 0, priority=3)]
        with mock.patch.object(kde, 'outputs', return_value=listed):
            self.assertEqual(displays.main_screen(kde.monitors()), 'DP-1')

    def test_the_other_screen_is_second(self):
        self.assertEqual(self.choose(), ('HDMI-A-3', 'DP-1'))
        self.assertEqual(self.choose(output='card1:DP-1'), ('DP-1', 'HDMI-A-3'))

    def test_one_or_no_screen_has_no_second(self):
        self.assertEqual(self.choose(lit=self.LIT[1:]), ('HDMI-A-3', None))
        self.assertEqual(self.choose(lit=[]), (None, None))
        self.assertEqual(self.choose(lit=self.LIT[1:], output2='HDMI-A-3'), ('HDMI-A-3', None))

    def test_second_moves_on_when_its_screen_becomes_main(self):
        self.assertEqual(self.choose(output2='HDMI-A-3'), ('HDMI-A-3', 'DP-1'))
        self.assertEqual(self.choose(output2='DP-7'), ('HDMI-A-3', 'DP-7'))

    def test_mutter_names(self):
        with mock.patch.object(displays, 'PLASMA', False):
            self.assertEqual(displays.choose({'output': '', 'output2': ''}, self.LIT, 'HDMI-3')[0], 'HDMI-A-3')

    def test_mutter_positions_decide_the_main_screen(self):
        def screen(name): return ((name, 'v', 'p', 's'), [('m', 1920, 1080, 60., 1., [1.], {'is-current': True})], {})
        state = (1, [screen('DP-1'), screen('HDMI-3')],
                 [(1920, 0, 1., 0, True, [('DP-1', 'v', 'p', 's')], {}), (0, 0, 1., 0, False, [('HDMI-3', 'v', 'p', 's')], {})], {})
        # Loaded afresh as GNOME, whatever desktop runs the tests.
        spec = importlib.util.spec_from_file_location('displays_gnome', displays.__file__)
        gnome = importlib.util.module_from_spec(spec)
        with mock.patch.dict('os.environ', XDG_CURRENT_DESKTOP='GNOME'): spec.loader.exec_module(gnome)
        with mock.patch.object(gnome, 'call', return_value=state):
            self.assertEqual(gnome.main_screen(gnome.monitors()), 'HDMI-3')

    def test_connected_reads_only_lit_connectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, status, enabled in (('card0-DP-1', 'disconnected', 'disabled'), ('card1-HDMI-A-1', 'connected', 'enabled')):
                folder = Path(tmp) / name; folder.mkdir()
                (folder / 'status').write_text(status + '\n'); (folder / 'enabled').write_text(enabled + '\n')
            self.assertEqual(displays.connected(tmp), [('card1', 'HDMI-A-1')])


if __name__ == '__main__':
    unittest.main()
