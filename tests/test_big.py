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
        for real, which in (("मला हे problem आहे so please check करा", "mr"), ("आई आली का घरी", "hi")):  # real Marathi stays
            answers["hi"] = answers["mr"] = real; e = self.engine(""); e.language.return_value = "hi"; e.big.transcribe = Mock(side_effect=lambda w, language, lost: answers[language])
            self.assertEqual(e.transcribe(wav), (real, which))
        e = self.engine(""); e.big.transcribe = Mock(return_value="आई थिंक देयर इज अ problem")
        self.assertEqual(e.transcribe(wav, "mr")[0], "आई थिंक देयर इज अ problem")  # Marathi was chosen in Settings

    def test_a_wrong_language_is_noticed_in_the_text_and_heard_again(self):
        wav = np.random.default_rng(1).normal(0, .1, 3 * RATE).astype(np.float32)
        def ask(picked, answers, spoken=None, marathi=False):
            e = self.engine(""); e.language.return_value = picked; e.spoken, e.marathi = spoken, marathi
            e.big.transcribe = Mock(side_effect=lambda w, language, lost: answers[language]); return e, e.transcribe(wav), [c[0][1] for c in e.big.transcribe.call_args_list]
        marathi = "मला असं वाटतं की आपण ते करून बघू"
        e, got, asked = ask("hi", {"hi": "मुझे ऐसा वाटते है कि आपन ते मला", "mr": marathi})
        self.assertEqual((got, asked, e.marathi, e.spoken), ((marathi, "mr"), ["hi", "mr"], True, "mr"))
        self.assertEqual(ask("hi", {"mr": marathi}, "mr", True)[2], ["mr"])  # known by now: once is enough
        hindi = "अगर तुम भी चाहते हो तो ये बताओ"
        e, got, asked = ask("hi", {"hi": hindi}); self.assertEqual((got, asked, e.marathi), ((hindi, "hi"), ["hi"], False))
        self.assertEqual(ask("en", {"en": "Agar tum bhi chahte ho to ye batao ki kya hai", "hi": hindi})[1], (hindi, "hi"))
        mixed = "We need a real enemy type like a vampire hunter with the sword ani te je nature solutions aahe na"
        self.assertEqual(ask("en", {"en": mixed, "mr": marathi})[1], (marathi, "mr"))  # the language changes in the middle
        self.assertEqual(ask("en", {"en": "REDACTED", "mr": marathi})[1], (marathi, "mr"))
        english = "I want to talk to the team about the plan and the budget, so let us meet"
        self.assertEqual(ask("en", {"en": english}, "en", True)[1:], ((english, "en"), ["en"]))

    def test_a_few_words_in_a_long_silence(self):
        said = np.zeros(100, bool); said[40:60] = True
        wav = np.random.default_rng(1).normal(0, .05, 10 * RATE).astype(np.float32)
        for loud, speech, words in ((1, said, "We can use"), (.02, said, ""), (1, np.ones(100, bool), "")):
            e = self.engine(""); e.language.return_value = "en"; e.silent = Mock(return_value=False)
            e._voices = Mock(speech=Mock(return_value=speech)); e._here = Mock(return_value=("", "en"))
            e.big.transcribe = Mock(side_effect=lambda w, *a: "We can use" if len(w) < 4 * RATE else "REDACTED")
            self.assertEqual(e.transcribe(wav * loud)[0], words)

    def test_the_languages_of_earlier_dictations_are_expected(self):
        marathi, english, hindi = "मला असं वाटतं की आपण ते करून बघू", "Let us meet tomorrow at the office", "अगर तुम भी चाहते हो तो ये बताओ"
        for texts, expected in (([english, marathi], ("en", True)), (["ok", marathi], ("mr", True)), ([hindi], ("hi", False)), ([], (None, False))):
            e = Engine(); e.remember(texts); self.assertEqual((e.spoken, e.marathi), expected)
        e = self.engine(""); e.language.return_value = "mr"; e.remember([marathi]); e.big.transcribe = Mock(return_value=marathi)
        self.assertEqual(e.transcribe(np.random.default_rng(1).normal(0, .1, 3 * RATE).astype(np.float32)), (marathi, "mr")); e.big.transcribe.assert_called_once()
        e = Engine(); e.marathi = True; e.spoken = "mr"; e._here = Mock(return_value=("x", "hi"))
        self.assertEqual(e.language(np.ones(3 * RATE)), "mr"); e._here.assert_called_once()  # no second check needed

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
