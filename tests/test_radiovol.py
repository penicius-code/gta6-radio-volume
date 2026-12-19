# py -3 -I tests\test_radiovol.py        (no game needed: the radio is a fake memory)
import importlib.util
import json
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("radiovol", os.path.join(HERE, "..", "radiovol.py"))
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)

BASE, MANAGER, OTHER_TYPE = 0x7FFB_0000_0000, 0x1_0000_0000, 0x061D_A2D0


class Memory:
    """A game with a radio: stations with music decks and other parts."""

    def __init__(self):
        self.bytes, self.written, self.fail_writes = {}, [], False
        self.stations = []
        for at, code in rv.CODE.items():
            self.put(BASE + at, bytes.fromhex(code))
        self.put(BASE + rv.MANAGER, struct.pack("<Q", MANAGER))
        self.put(MANAGER + rv.CURRENT, struct.pack("<Q", 0))
        self.list()

    def put(self, at, data):
        for i, byte in enumerate(data):
            self.bytes[at + i] = byte

    def read(self, at, size):
        if any(at + i not in self.bytes for i in range(size)):
            return None
        return bytes(self.bytes[at + i] for i in range(size))

    def write(self, at, data):
        if self.fail_writes:
            return False
        self.written.append((at, data))
        self.put(at, data)
        return True

    def list(self):
        self.put(MANAGER + rv.COUNT, struct.pack("<I", len(self.stations)))
        self.put(MANAGER + rv.LIST, b"".join(struct.pack("<Q", s) for s in self.stations) + bytes(8))

    def station(self, volumes, heard=False, others=1):
        """A station with one music deck per volume, then `others` parts of another type. Returns the decks."""
        station = 0x2_0000_0000 + len(self.stations) * 0x1000
        decks = [station + 0x10_0000 + i * 0x400 for i in range(len(volumes) + others)]
        self.put(station, bytes(rv.STATION_SIZE))
        self.put(station + rv.STATION_DECK_COUNT, struct.pack("<I", len(decks)))
        self.put(station + rv.STATION_DECKS, b"".join(struct.pack("<Q", d) for d in decks))
        self.put(station + rv.STATION_BUS, struct.pack("<I", 3 if heard else rv.NO_BUS))
        for i, deck in enumerate(decks):
            music = i < len(volumes)
            self.put(deck, bytes(0x3B0))
            self.put(deck, struct.pack("<Q", BASE + (rv.DECK_VTABLE if music else OTHER_TYPE)))
            self.put(deck + rv.DECK_VOLUME, struct.pack("<f", volumes[i] if music else 0.0))
        self.stations.append(station)
        self.list()
        return decks

    def volume(self, deck):
        return struct.unpack("<f", self.read(deck + rv.DECK_VOLUME, 4))[0]

    def game_sets(self, deck, volume):
        self.put(deck + rv.DECK_VOLUME, struct.pack("<f", volume))


def near(test, got, want):
    test.assertAlmostEqual(got, want, places=4)


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.m = Memory()
        self.playing, self.waiting, self.part = self.m.station([0.0, rv.SILENT], heard=True)
        self.far, self.far2, _ = self.m.station([0.0, 0.0])
        self.radio = rv.Radio(self.m, BASE)

    def test_knows_the_game_by_its_code(self):
        self.assertTrue(self.radio.known_game())
        self.m.put(BASE + 0x0242ECB0, b"\x90")
        self.assertFalse(self.radio.known_game())

    def test_level_0_writes_nothing(self):
        self.assertTrue(self.radio.all(0.0))
        self.assertEqual(self.m.written, [])
        self.assertTrue(self.radio.idle(0.0))

    def test_a_level_lowers_every_music_deck_and_nothing_else(self):
        self.radio.all(-12.0)
        for deck in (self.playing, self.far, self.far2):
            near(self, self.m.volume(deck), -12.0)
        self.assertEqual(self.m.volume(self.waiting), rv.SILENT)   # a silent, waiting deck stays as it is
        self.assertEqual(self.m.volume(self.part), 0.0)            # not a music deck
        self.assertEqual(len(self.m.written), 3)
        self.assertTrue(all(at % 0x400 == rv.DECK_VOLUME and len(data) == 4 for at, data in self.m.written))

    def test_a_second_pass_writes_nothing_more(self):
        self.radio.all(-12.0)
        self.radio.all(-12.0)
        self.radio.heard(-12.0)
        self.assertEqual(len(self.m.written), 3)

    def test_the_games_fade_is_lowered_too(self):
        self.radio.all(-12.0)
        for fade in (-0.062, -2.613, -9.53):   # what the game wrote at a song's end on 2026-12-16
            self.m.game_sets(self.playing, fade)
            self.radio.heard(-12.0)
            near(self, self.m.volume(self.playing), fade - 12.0)

    def test_only_heard_stations_are_in_the_quick_pass(self):
        self.radio.all(-12.0)
        self.m.game_sets(self.far, 0.0)
        self.radio.heard(-12.0)
        self.assertEqual(self.m.volume(self.far), 0.0)
        self.radio.all(-12.0)
        near(self, self.m.volume(self.far), -12.0)

    def test_the_current_station_counts_as_heard(self):
        self.m.put(MANAGER + rv.CURRENT, struct.pack("<Q", self.m.stations[1]))
        self.radio.all(-12.0)
        self.assertIn(self.far, self.radio.hot)

    def test_a_deck_that_starts_playing_is_lowered(self):
        self.radio.all(-12.0)
        self.m.game_sets(self.waiting, 0.0)   # the next song starts
        self.radio.heard(-12.0)
        near(self, self.m.volume(self.waiting), -12.0)

    def test_another_level_starts_from_the_games_volume(self):
        self.radio.all(-12.0)
        self.radio.all(-6.0)
        near(self, self.m.volume(self.playing), -6.0)
        self.radio.all(-30.0)
        near(self, self.m.volume(self.playing), -30.0)

    def test_level_0_puts_everything_back_and_then_idles(self):
        self.radio.all(-12.0)
        self.radio.all(0.0)
        for deck in (self.playing, self.far, self.far2):
            self.assertEqual(self.m.volume(deck), 0.0)
        self.assertTrue(self.radio.idle(0.0))
        self.assertEqual(self.radio.held, {})

    def test_a_fade_is_put_back_to_the_games_value(self):
        self.radio.all(-12.0)
        self.m.game_sets(self.playing, -4.76)
        self.radio.heard(-12.0)
        self.radio.all(0.0)
        near(self, self.m.volume(self.playing), -4.76)

    def test_off_is_the_games_silence_and_never_below(self):
        self.radio.all(rv.SILENT)
        self.assertEqual(self.m.volume(self.playing), rv.SILENT)
        self.m.game_sets(self.playing, -15.0)
        self.radio.heard(rv.SILENT)
        self.assertEqual(self.m.volume(self.playing), rv.SILENT)
        self.radio.all(0.0)
        near(self, self.m.volume(self.playing), -15.0)

    def test_never_louder_than_the_game(self):
        for level in rv.LEVELS:
            self.assertLessEqual(rv.wanted(0.0, level), 0.0)
            self.assertGreaterEqual(rv.wanted(0.0, level), rv.SILENT)

    def test_a_value_that_is_no_volume_is_left(self):
        for junk in (1.0e12, float("nan"), -1.2e28, 30.0):
            self.m.game_sets(self.far, junk)
            self.radio.all(-12.0)
            got = self.m.volume(self.far)
            self.assertTrue(got != got if junk != junk else got == struct.unpack("<f", struct.pack("<f", junk))[0])

    def test_a_deck_that_became_something_else_is_not_written(self):
        self.radio.all(-12.0)
        self.m.put(self.playing, struct.pack("<Q", BASE + OTHER_TYPE))
        self.m.game_sets(self.playing, 0.0)
        self.radio.heard(-12.0)
        self.radio.all(-12.0)
        self.assertEqual(self.m.volume(self.playing), 0.0)

    def test_no_radio_yet_or_a_broken_list_changes_nothing(self):
        for count in (0, 100000):
            self.m.put(MANAGER + rv.COUNT, struct.pack("<I", count))
            self.assertFalse(self.radio.all(-12.0))
        self.m.put(BASE + rv.MANAGER, struct.pack("<Q", 0))
        self.assertFalse(self.radio.all(-12.0))
        self.assertEqual(self.m.written, [])

    def test_an_unreadable_station_is_skipped(self):
        self.m.stations.insert(0, 0xDEAD_0000)
        self.m.list()
        self.assertTrue(self.radio.all(-12.0))
        near(self, self.m.volume(self.playing), -12.0)

    def test_a_refused_write_is_tried_again(self):
        self.m.fail_writes = True
        self.radio.all(-12.0)
        self.assertEqual(self.m.volume(self.playing), 0.0)
        self.m.fail_writes = False
        self.radio.all(-12.0)
        near(self, self.m.volume(self.playing), -12.0)
        self.radio.all(0.0)
        self.assertEqual(self.m.volume(self.playing), 0.0)

    def test_dry_run_writes_nothing_and_counts_each_change_once(self):
        radio = rv.Radio(self.m, BASE, dry=True)
        radio.all(-12.0)
        radio.all(-12.0)
        radio.heard(-12.0)
        self.assertEqual(self.m.written, [])
        self.assertEqual(radio.writes, 3)

    def test_a_helper_that_ended_without_putting_back_is_taken_over(self):
        self.radio.all(-12.0)
        again = rv.Radio(self.m, BASE)   # the first one was killed
        again.adopt(-12.0)
        again.all(-12.0)
        near(self, self.m.volume(self.playing), -12.0)   # not -24
        again.all(0.0)
        self.assertEqual(self.m.volume(self.playing), 0.0)

    def test_forgets_decks_that_are_gone(self):
        self.radio.all(-12.0)
        self.m.stations.pop()
        self.m.list()
        self.radio.all(-12.0)
        self.assertEqual(set(self.radio.held), {self.playing})


class LevelTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "level.json")

    def tearDown(self):
        self.folder.cleanup()

    def test_steps_down_to_off_and_back_up_to_the_games_level(self):
        level = rv.Level(self.path)
        seen = [level.level]
        while level.key(rv.KEY_QUIETER):
            seen.append(level.level)
        self.assertEqual(seen, [float(x) for x in rv.LEVELS])
        while level.key(rv.KEY_LOUDER):
            pass
        self.assertEqual(level.level, 0.0)

    def test_the_off_key_goes_back_to_the_level_before(self):
        level = rv.Level(self.path)
        for _ in range(3):
            level.key(rv.KEY_QUIETER)
        self.assertTrue(level.key(rv.KEY_OFF))
        self.assertEqual(level.level, rv.SILENT)
        self.assertTrue(level.key(rv.KEY_OFF))
        self.assertEqual(level.level, -9.0)

    def test_louder_from_off_is_the_quietest_step(self):
        level = rv.Level(self.path)
        level.key(rv.KEY_OFF)
        level.key(rv.KEY_LOUDER)
        self.assertEqual(level.level, -50.0)

    def test_is_remembered(self):
        level = rv.Level(self.path)
        level.key(rv.KEY_QUIETER)
        level.key(rv.KEY_QUIETER)
        level.save(clean=False)
        again = rv.Level(self.path)
        self.assertEqual((again.level, again.clean), (-6.0, False))

    def test_a_bad_file_is_the_games_level(self):
        for text in ("", "{", "[1]", '{"level": 5}', '{"level": "x"}', '{"level": true}', '{"level": -500}'):
            with open(self.path, "w", encoding="utf-8") as file:
                file.write(text)
            self.assertEqual(rv.Level(self.path).level, 0.0, text)

    def test_a_saved_off_without_a_level_before_comes_back_at_minus_12(self):
        with open(self.path, "w", encoding="utf-8") as file:
            json.dump({"level": -100, "before": -100}, file)
        level = rv.Level(self.path)
        level.key(rv.KEY_OFF)
        self.assertEqual(level.level, -12.0)


class KeyTests(unittest.TestCase):
    def test_one_press_is_one_step_and_a_held_key_repeats(self):
        keys = rv.Keys()
        self.assertTrue(keys.pressed(1, True, 10.0))
        self.assertFalse(keys.pressed(1, True, 10.1))
        self.assertTrue(keys.pressed(1, True, 10.0 + rv.HOLD_FIRST))
        self.assertFalse(keys.pressed(1, True, 10.0 + rv.HOLD_FIRST + 0.01))
        self.assertTrue(keys.pressed(1, True, 10.0 + rv.HOLD_FIRST + rv.HOLD_NEXT))
        self.assertFalse(keys.pressed(1, False, 11.0))
        self.assertTrue(keys.pressed(1, True, 11.1))


if __name__ == "__main__":
    unittest.main(verbosity=1)
