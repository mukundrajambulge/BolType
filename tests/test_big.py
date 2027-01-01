import os, struct, sys, tempfile, unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
import numpy as np
from boltype import big
from boltype.engine import Engine, _lost

RATE = 16000


def model_file(folder, codes=(1, 2, 3)):
    head = bytearray(3000); head[:4] = b"GGUF"
    for at, key, code in zip(big.SLOTS, big.KEYS, codes):
        head[at - 4 - len(key):at - 4] = key; struct.pack_into("<I", head, at, code)
    path = os.path.join(folder, big.FILE)
    with open(path, "wb") as f:
        f.write(head)
    return path


class BigTests(unittest.TestCase):
    def test_style_is_written_once_and_only_into_the_right_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = model_file(d); self.assertTrue(big.style(path))
            with open(path, "rb") as f:
                data = f.read()
            self.assertEqual(tuple(struct.unpack_from("<I", data, at)[0] for at in big.SLOTS), big.MIXED)
            stamp = os.stat(path).st_mtime_ns; self.assertTrue(big.style(path)); self.assertEqual(os.stat(path).st_mtime_ns, stamp)
            with open(path, "wb") as f:
                f.write(b"something else" * 300)
            self.assertFalse(big.style(path))

    def test_not_here_without_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(big.Big.here(d))

    def ready(self, *answers):
        b = big.Big("x"); b.session = NS(run=Mock(side_effect=[a if isinstance(a, Exception) else NS(text=a) for a in answers])); return b

    def test_lost_text_is_asked_again_without_the_first_moment(self):
        b = self.ready("REDACTED", " hello there ")
        self.assertEqual(b.transcribe(np.zeros(2 * RATE), "en", _lost), "hello there")
        self.assertEqual(len(b.session.run.call_args[0][0]), 2 * RATE - 4800)
        again = type("OutputRepetition", (Exception,), {})
        self.assertEqual(self.ready(again(), "fine now").transcribe(np.zeros(2 * RATE), "en", _lost), "fine now")
        with self.assertRaises(RuntimeError):
            self.ready(RuntimeError("no")).transcribe(np.zeros(2 * RATE), "en", _lost)

    def test_english_in_indian_letters_is_heard_again_as_english(self):
        wav = np.random.default_rng(1).normal(0, .1, 3 * RATE).astype(np.float32)
        answers = {"hi": "आई थिंक देयर इज अ problem", "en": "I think there is a problem"}
        for spoken in (None, "en", "mr"):
            e = self.engine(""); e.language.return_value = "hi"; e.spoken = spoken; e.big.transcribe = Mock(side_effect=lambda w, language, lost: answers.get(language, "x"))
            self.assertEqual(e.transcribe(wav), ("I think there is a problem", "en")); self.assertEqual(e.spoken, "en")
            self.assertEqual(e.big.transcribe.call_count, {None: 2, "en": 2, "mr": 3}[spoken])
        for real in ("मला हे problem आहे so please check करा", "आई आली का घरी"):  # real Marathi stays
            answers["hi"] = real; e = self.engine(""); e.language.return_value = "hi"; e.big.transcribe = Mock(side_effect=lambda w, language, lost: answers[language])
            self.assertEqual(e.transcribe(wav), (real, "hi"))
        e = self.engine(""); e.big.transcribe = Mock(return_value="आई थिंक देयर इज अ problem")
        self.assertEqual(e.transcribe(wav, "mr")[0], "आई थिंक देयर इज अ problem")  # Marathi was chosen in Settings

    def test_a_long_piece_that_fails_is_heard_in_shorter_ones(self):
        again = type("OutputRepetition", (Exception,), {})
        b = self.ready(again(), again(), "the first half", "and the second")
        self.assertEqual(b.transcribe(np.random.default_rng(1).normal(0, .1, 20 * RATE).astype(np.float32), "en", _lost), "the first half and the second")
        self.assertEqual(sum(len(c[0][0]) for c in b.session.run.call_args_list[2:]), 20 * RATE)

    def engine(self, answer):
        e = Engine(); e.remote = e.editor = None; e._voices = NS(speech=lambda w: np.ones(30, bool))
        e.language = Mock(return_value="mr"); e._here = Mock(return_value=("small words", "mr")); e.trouble = Mock()
        e.big = NS(broken=False, transcribe=Mock(side_effect=answer if isinstance(answer, Exception) else [answer])); return e

    def test_engine_uses_it_and_falls_back(self):
        wav = np.random.default_rng(1).normal(0, .1, 3 * RATE).astype(np.float32)
        e = self.engine("big words"); self.assertTrue(e.strong)
        self.assertEqual((e.transcribe(wav), e.where), (("big words", "mr"), "big")); e._here.assert_not_called()
        e.big.transcribe.side_effect = lambda w, language, lost: language + " words"
        e.spoken = "en"  # last time English, now Marathi: the early answer is thrown away
        self.assertEqual(e.transcribe(wav), ("mr words", "mr"))
        self.assertEqual([c[0][1] for c in e.big.transcribe.call_args_list][-2:], ["en", "mr"])
        self.assertEqual(e.transcribe(wav), ("mr words", "mr")); self.assertEqual(e.big.transcribe.call_count, 4)
        for bad in (RuntimeError("no memory"), "REDACTED"):
            e = self.engine(bad); self.assertEqual((e.transcribe(wav), e.where), (("small words", "mr"), "laptop"))


if __name__ == "__main__":
    unittest.main()
