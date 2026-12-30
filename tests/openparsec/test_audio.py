import importlib.util
import unittest
from unittest import mock
from pathlib import Path

AUDIO = Path(__file__).resolve().parents[2] / "apps" / "control" / "audio.py"
spec = importlib.util.spec_from_file_location("audio", AUDIO)
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class Routing(unittest.TestCase):
    def test_only_selected_apps_move_to_the_mix(self):
        streams = [('1', 'Game [88]', '3'), ('2', 'Chat', '3'), ('3', 'Music', '4'), ('4', 'Game', '5')]
        with mock.patch.object(audio, 'selected', return_value=['Game']), \
                mock.patch.object(audio, '_held', return_value={'target': 'desk'}), \
                mock.patch.object(audio, '_sink_index', side_effect=['4', '3']), \
                mock.patch.object(audio, 'apps', return_value=streams), \
                mock.patch.object(audio, '_pactl') as pactl:
            audio.apply()
            self.assertEqual(pactl.call_args_list, [
                mock.call('move-sink-input', '1', audio.MIX),
                mock.call('move-sink-input', '3', 'desk'),
            ])

    def test_teardown_ignores_reused_module_ids(self):
        with mock.patch.object(audio, '_held', return_value={'target': 'desk', 'sink': '9'}), \
                mock.patch.object(audio, '_sink_index', return_value=None), \
                mock.patch.object(audio, 'RUNTIME'), \
                mock.patch.object(audio, '_pactl', return_value='9\tmodule-null-sink\tsink_name=openparsec_mix_other') as pactl:
            audio.teardown()
            self.assertNotIn(mock.call('unload-module', '9'), pactl.call_args_list)


class PlainName(unittest.TestCase):
    def test_a_process_id_is_dropped(self):
        self.assertEqual(audio.plain("TeamSpeak [3521]"), "TeamSpeak")

    def test_a_name_without_an_id_is_kept(self):
        self.assertEqual(audio.plain("fm.exe"), "fm.exe")

    def test_surrounding_space_is_trimmed(self):
        self.assertEqual(audio.plain("  App [12] "), "App")


if __name__ == "__main__":
    unittest.main()
