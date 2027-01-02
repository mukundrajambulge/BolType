import threading
import types
import unittest

import numpy as np

from boltype.wake import Wake, called


class Name(unittest.TestCase):
    def test_called(self):
        for said, more in (("Hey Leicane...", ""), ("Hey Leicane, Open Chrome.", "Open Chrome."), ("Hey Leithane, open drone.", "open drone."), ("Hey Lake Haney playlofy music", "playlofy music"),
                           ("Hey Lekhani scroll down", "scroll down"), ("Hey, Leiconi!", ""), ("Hey Le Cani", ""), ("Hey Lacani. open Word", "open Word"), ("हे लेखनी क्रोम उघड", "क्रोम उघड"),
                           ("ए लेखणी, यूट्यूब उघड", "यूट्यूब उघड"), ("okay so Hey Lekhni open it", "open it")):
            with self.subTest(said):
                self.assertEqual(called(said), more)
        for said in ("Hey, looking nice today", "hey liking it", "He likes open Chrome", "Lekhani is our app", "I am working on the Hey Lekhni that", "हे लेख वाच", "Hello there", "", "hey Lake Garda", "a lake near us"[2:]):
            with self.subTest(said):
                self.assertIsNone(called(said))


class Steps(unittest.TestCase):
    def make(self, words):
        r = types.SimpleNamespace(parts=[np.zeros(0, np.float32)], lock=threading.Lock(), lost=lambda: False)
        r.peek = lambda: np.concatenate(r.parts)
        self.heard, self.closed, self.asked = [], [], []
        inputs = types.SimpleNamespace(open=lambda *a: r, close=self.closed.append)
        done = threading.Event(); done.set()
        ear = types.SimpleNamespace(answer=done, hear=lambda x, key, mode: self.asked.append(len(x)) or words)
        self.may = True
        k = Wake(inputs, ear, lambda: self.may, lambda: "", lambda v: None, lambda *a: self.heard.append(a))
        return k, r

    def feed(self, k, r, loud, seconds):
        rng = np.random.default_rng(1)
        for _ in range(int(seconds * 5)):
            if k.r:
                r.parts.append(rng.normal(0, loud, 3200).astype(np.float32))
            k.step()

    def test_silence_costs_nothing_and_is_dropped(self):
        k, r = self.make((["Hello"], [], "en"))
        self.feed(k, r, .0005, 20)
        self.assertEqual(self.asked, [])
        self.assertLess(len(r.peek()), 1.3 * 16000)

    def test_name(self):
        k, r = self.make((["Hey", "Lekhani,"], ["open"], "en"))
        self.feed(k, r, .0005, 2); self.feed(k, r, .05, .6)
        self.assertEqual([(a[0] is r, a[2]) for a in self.heard[:1]], [(True, 2)])
        self.assertIs(type(self.heard[0][2]), int)  # a Qt signal refuses numpy's own
        self.assertEqual(self.closed, [])  # the recorder goes on

    def test_pauses(self):
        k, r = self.make(None)
        self.feed(k, r, .0005, 1)
        self.may = False; k.step()
        self.assertEqual(self.closed, [r]); self.assertIsNone(k.r)


if __name__ == "__main__":
    unittest.main()
