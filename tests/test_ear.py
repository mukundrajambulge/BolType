import os, sys, tempfile, threading, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from PySide6.QtWidgets import QApplication
from boltype.ear import Ear
from boltype.live import Live

qt = QApplication.instance() or QApplication([])


def live():
    return Live(0, lambda: 0, lambda: 0, lambda: 0, lambda: 0, 0, 0, 0)


class Listen(unittest.TestCase):
    def test_new_words_come_at_once_and_changes_wait(self):
        x = live()
        x.listen([], ["I", "want"], 3); x.listen([], ["I", "want", "to"], 3)
        self.assertEqual(x.current, ["I", "want", "to"])
        x.listen([], ["Eye", "want", "to", "go"], 3); x.listen([], ["Eye", "want", "to", "go"], 3)
        self.assertEqual(x.current, ["I", "want", "to"])  # not yet
        x.listen([], ["Eye", "want", "to", "go"], 3)
        self.assertEqual(x.current, ["Eye", "want", "to", "go"])

    def test_final_words_count_at_once(self):
        x = live(); x.listen([], ["sent", "two"], 9); x.listen(["send", "to"], ["Ravi"], 9)
        self.assertEqual(x.current, ["send", "to", "Ravi"])

    def test_cut_begins_again(self):
        x = live(); x.listen(["one"], ["two"], 9); x.cut(); x.listen([], ["three"], 9)
        self.assertEqual((x.pieces, x.current), (["one two"], ["three"]))


class Hear(unittest.TestCase):
    def setUp(self):
        self.ear = Ear(tempfile.gettempdir(), tempfile.gettempdir())
        self.sent = []
        self.ear.send.connect(self.sent.append)

    def answer(self, key, final="", maybe=""):
        self.ear._said({"id": repr(key), "final": final, "open": maybe, "language": "mr", "ms": 10})

    def test_without_its_files_the_small_models_listen(self):
        self.assertTrue(self.ear.broken); self.assertFalse(self.ear.usable)
        self.ear.wake(); self.assertIsNone(self.ear.view)
        self.assertIsNone(self.ear.hear(np.zeros(16000), 1))

    def test_sends_only_what_is_new(self):
        import base64
        e = self.ear; e.broken, e.ready = False, True
        size = lambda i: len(base64.b64decode(self.sent[i]["sound"])) // 2
        self.assertIsNone(e.hear(np.zeros(16000, np.float32), 1)); self.assertEqual(size(0), 16000)
        self.assertIsNone(e.hear(np.zeros(20000, np.float32), 1)); self.assertEqual(len(self.sent), 1)  # still busy
        self.answer(1, "one", "two")
        self.assertEqual(e.hear(np.zeros(24000, np.float32), 1), (["one"], ["two"], "mr")); self.assertEqual(size(1), 8000)
        self.answer(1, "one two")
        e.hear(np.zeros(8000, np.float32), 2); self.assertEqual(size(2), 8000)  # a new piece begins from the start
        self.answer(1, "late"); e.ready = True
        self.assertIsNone(e.last)  # an answer about the old piece doesn't count

    def test_a_problem_hands_over(self):
        e = self.ear; e.broken, e.ready, e.view = False, True, None
        e._said({"problem": "no memory"}); self.assertTrue(e.broken); self.assertFalse(e.usable)


if __name__ == "__main__":
    unittest.main()
