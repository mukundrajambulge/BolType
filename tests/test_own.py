import unittest

import numpy as np

from boltype.own import RATE, KeyGestures, VoiceMeter, gap_needed, loudness, replace_heard, split_at


class KeyGesturesTests(unittest.TestCase):
    def test_hold_boundary_and_repeats(self):
        key = KeyGestures()
        self.assertEqual(key.press(False, 0), [])
        self.assertEqual(key.press(True, 1), ["start"])
        self.assertTrue(key.running)
        self.assertEqual(key.press(True, 1.2), [])
        self.assertEqual(key.press(False, 1.3), ["stop"])
        self.assertFalse(key.running)

    def test_second_tap_boundary_and_hands_free_stop(self):
        key = KeyGestures()
        self.assertEqual(key.press(True, 0), ["start"])
        self.assertEqual(key.press(False, 0.1), ["discard"])
        self.assertFalse(key.running)
        self.assertEqual(key.press(True, 0.8), ["start", "keep"])
        self.assertEqual(key.press(False, 0.9), [])
        self.assertEqual(key.other_key(ord("A"), True), [])
        self.assertEqual(key.other_key(0x1B, False), [])
        self.assertTrue(key.running)
        self.assertEqual(key.press(True, 1), ["stop"])
        self.assertEqual(key.press(False, 1.1), [])
        self.assertFalse(key.running)

    def test_expired_tap_and_shortcut(self):
        key = KeyGestures()
        key.press(True, 0)
        key.press(False, 0.1)
        self.assertEqual(key.press(True, 0.81), ["start"])
        self.assertEqual(key.other_key(ord("A"), False), [])
        self.assertEqual(key.other_key(ord("A"), True), ["discard"])
        self.assertEqual(key.press(False, 0.9), [])
        self.assertEqual(key.press(True, 1), ["start"])

    def test_button_clear_and_escape(self):
        key = KeyGestures()
        key.press(True, 0)
        key.press(False, 0.1)
        self.assertEqual(key.button(), ["start", "keep"])
        self.assertEqual(key.button(), ["stop"])
        self.assertEqual(key.press(True, 0.2), ["start"])
        self.assertEqual(key.clear(), [])
        self.assertFalse(key.running)
        self.assertEqual(key.press(True, 0.3), [])
        self.assertEqual(key.press(False, 0.4), [])
        key.press(True, 0.5)
        key.press(False, 0.6)
        self.assertEqual(key.clear(), [])
        self.assertEqual(key.press(True, 0.7), ["start"])
        self.assertEqual(key.button(), ["stop"])
        self.assertEqual(key.press(False, 0.8), [])
        key.button()
        self.assertEqual(key.other_key(0x1B, True), ["discard"])
        self.assertFalse(key.running)


class AudioTests(unittest.TestCase):
    def test_loudness_whole_blocks_and_floor(self):
        size = RATE // 10
        x = np.repeat(np.array([1, 0.5, 0, 1e-9], dtype=np.float32), size)
        x = np.append(x, np.ones(size - 1, dtype=np.float32))
        np.testing.assert_allclose(loudness(x), [0, -6.0206, -120, -120], atol=1e-5)
        np.testing.assert_array_equal(loudness(x[:size - 1]), [-120])
        np.testing.assert_array_equal(loudness(x[:0]), [-120])
        x[:size:2] = 0
        self.assertAlmostEqual(float(loudness(x)[0]), -3.0103, places=4)

    def test_split_long_pause_takes_priority(self):
        x = np.ones(10 * RATE, dtype=np.float32)
        x[4 * RATE:5 * RATE] = 0
        x[5 * RATE:5 * RATE + RATE // 2] = 0.2
        x[7 * RATE:7 * RATE + RATE // 4] = 0
        x[8 * RATE:8 * RATE + RATE // 2] = 0
        x[9 * RATE:] = 0
        self.assertIsNone(split_at(x[:6 * RATE - 1]))
        self.assertIsNone(split_at(x[:6 * RATE]))
        self.assertEqual(split_at(x), int(8.25 * RATE))

    def test_split_short_pause_waits_for_nine_seconds(self):
        x = np.full(10 * RATE, 0.01, dtype=np.float32)
        x[7 * RATE:int(7.2 * RATE)] = 0.001
        x[8 * RATE:int(8.3 * RATE)] = 0
        self.assertIsNone(split_at(x[:9 * RATE - 1]))
        self.assertEqual(split_at(x[:9 * RATE]), int(7.1 * RATE))

    def test_split_uses_a_fine_smoothed_contour_and_ignores_tail(self):
        x = np.full(12 * RATE, 0.05, dtype=np.float32)
        x[6 * RATE:int(6.08 * RATE)] = 0
        x[int(8.31 * RATE):int(8.45 * RATE)] = 0.003
        x[10 * RATE:] = 1
        self.assertIsNone(split_at(x[:10 * RATE - 1]))
        cut = split_at(x)
        self.assertLessEqual(abs(cut - int(8.38 * RATE)), int(0.02 * RATE))
        self.assertEqual(cut, split_at(x[:10 * RATE]))

    def test_meter_adapts_to_rooms_without_learning_sustained_speech(self):
        rng = np.random.default_rng(12)
        size = RATE // 20
        for room in (-70, -50, -35):
            with self.subTest(room=room):
                meter = VoiceMeter()
                levels = [
                    meter.feed(rng.standard_normal(size, dtype=np.float32) * 10 ** (room / 20))
                    for _ in range(60)
                ]
                self.assertLess(max(levels[-20:]), 0.05)
                silence = np.zeros(size, dtype=np.float32)
                self.assertTrue(all(meter.feed(silence) == 0 for _ in range(100)))
                carrier = np.sign(np.sin(np.arange(1, size + 1) * 0.9)).astype(np.float32)
                speech = 22.5 + 7.5 * np.sin(2 * np.pi * np.arange(600) / 17)
                trace = [meter.feed(carrier * 10 ** ((room + db) / 20)) for db in speech]
                self.assertTrue(all(0 <= value <= 1 for value in trace))
                self.assertGreater(min(trace[-60:]), 0.1)
                self.assertGreater(max(trace[-60:]), 0.75)
                self.assertGreater(np.ptp(trace[-60:]), 0.45)

    def test_meter_tracks_variable_room_and_speech_from_first_block(self):
        rng = np.random.default_rng(42)
        block = np.ones(RATE // 20, dtype=np.float32)
        for span in (30, 38, 45):
            with self.subTest(span=span):
                meter = VoiceMeter()
                # Short gaps vary in level and are interleaved with syllables.
                relative = rng.uniform(9, span * 0.84, 600)
                relative[2::6] = rng.uniform(0, 6, 100)
                relative[17::40] = span
                values = np.array([
                    meter.feed(block * 10 ** ((db - 55) / 20)) for db in relative
                ])
                self.assertGreater(values[0], 0.2)
                self.assertGreater(np.ptp(values[:20]), 0.3)
                quiet, loud, peaks = np.quantile(relative, [0.1, 0.7, 0.95])
                self.assertLess(values[relative <= quiet].max(), 0.15)
                self.assertGreater(values[relative >= loud].mean(), 0.5)
                self.assertLess(values[relative >= loud].mean(), 0.7)
                self.assertTrue(np.all(relative[60:][values[60:] >= 0.9] >= peaks))
                self.assertGreater(np.median(values[relative == span]), 0.9)


class TextTests(unittest.TestCase):
    def test_case_whitespace_longest_match_and_literal_replacement(self):
        pairs = [("new", "old"), ("new york", r"X\n\1"), ("old", "ancient"), ("", "ignored")]
        text = "renew NEW\t\nYork! new old New_York"
        self.assertEqual(replace_heard(pairs, text), "renew X\n\\1! old ancient New_York")
        self.assertEqual(replace_heard([("", "ignored")], text), text)

    def test_devanagari_marks_and_dandas(self):
        text = "क का क् अक िक ।क॥ क\u0901 नमस्ते\u00a0दुनिया"
        pairs = [("क", "X"), ("नमस्ते दुनिया", "Y")]
        self.assertEqual(replace_heard(pairs, text), "X का क् अक िक ।X॥ क\u0901 Y")

    def test_spacing_edges_whitespace_and_punctuation(self):
        for left in "([{〈“‘\"'-–—/@#\t ":
            with self.subTest(left=left):
                self.assertFalse(gap_needed(left, "a"))
        for right in ")]}〉,.?!;:।॥\n ":
            with self.subTest(right=right):
                self.assertFalse(gap_needed("a", right))
        self.assertFalse(gap_needed("", "a"))
        self.assertFalse(gap_needed("a", ""))
        self.assertTrue(gap_needed("a", "ब"))
        self.assertTrue(gap_needed("।", "ब"))
        self.assertTrue(gap_needed(".", "B"))


if __name__ == "__main__":
    unittest.main()
