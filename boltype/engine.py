"""Speech to text with the Shruti models (Udgam Labs, Apache-2.0): one for Hindi+English, one for Marathi+English."""
import gc
import os
import queue
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from shruti_onnx import Shruti

from .big import Big
from .core import RATE, boost, gain, is_silent, slower, too_fast
from .remote import Editor, Remote, Telegram
from .voices import Voices


def models_folder():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "models")


def decode(m, wav, language=None, beams=5):
    """Beam search that also says how sure the model is, which Shruti's own transcribe() doesn't.
    -> (text, language, average log probability per piece)"""
    cross = m.encode(wav)
    limit = int(min(m.cfg["max_tokens"] - 2, len(wav) / RATE * 12 + 8))
    logits, st = m.step(np.array([[m.bos]], np.int64), cross, m.init_state(1))
    if language is None:
        language = max(m.languages, key=lambda code: logits[0, m.tags[code]])
    logits, st = m.step(np.array([[m.tags[language]]], np.int64), cross, st)
    seqs, scores, done = [[]], np.zeros(1), []
    for _ in range(limit):
        logits[:, m.text:] = -np.inf
        total = scores[:, None] + m.logsoftmax(logits)
        flat = total.ravel()
        top = np.argpartition(-flat, 2 * beams)[:2 * beams]
        nseqs, nscores, src = [], [], []
        for f in top[np.argsort(-flat[top])]:
            b, k = divmod(int(f), total.shape[1])
            if k == m.eos:
                done.append((flat[f] / (len(seqs[b]) + 1), seqs[b]))
            elif len(nseqs) < beams:
                nseqs.append(seqs[b] + [k]); nscores.append(flat[f]); src.append(b)
        best = max((d[0] for d in done), default=-np.inf)
        if len(done) >= beams and max(s / (len(q) + 1) for s, q in zip(nscores, nseqs)) < best:
            break
        seqs, scores = nseqs, np.array(nscores)
        st = {n: (v if n == "pos" else v[src]) for n, v in st.items()}
        logits, st = m.step(np.array([[s[-1]] for s in seqs], np.int64), cross, st)
    if not done:
        done = [(s / (len(q) + 1), q) for s, q in zip(scores, seqs)]
    score, ids = max(done, key=lambda d: d[0])
    return m.detok(m.cut_loops(ids)), language, float(score)


def _lost(text):
    return "REDACTED" in text or not re.search(r"\w", text) or _runaway(text)


_ENGLISH = set("आई थिंक देयर इज इज़ द वी यू टू अ दैट दिस व्हाट हैव हैज़ नॉट नीड ओके एंड ऑफ फॉर इट इट्स सो बट डू कैन विल विद योर शी वॉज़ आर".split())


def english(text):
    """English with an Indian accent is often taken for Hindi or Marathi; the big model then writes "आई थिंक देयर इज".
    -> (how much of it is English, from 0 to 1; is some of that in Devanagari)"""
    words = re.findall(r"[A-Za-z]+|[\u0900-\u097f]+", text)
    wrong = sum(w in _ENGLISH for w in words)
    return (wrong + sum(w.isascii() for w in words)) / max(1, len(words)), wrong > 0


def _runaway(text):
    """Now and then the big model says the same few words again and again."""
    words = text.lower().split()
    three = Counter(zip(words, words[1:], words[2:]))
    return max(three.values(), default=0) >= 8


class Engine:
    """mode: auto (Hindi, Marathi or English), hi, mr (each with English mixed in) or en."""

    def __init__(self, folder=None):
        self.folder = folder or models_folder()
        self.models, self.lock, self.used = {}, threading.Lock(), time.time()
        self.pool, self.pool_ask = ThreadPoolExecutor(2, "speech"), ThreadPoolExecutor(1, "ask")
        self.remote = Remote.from_file(os.path.join(os.path.dirname(self.folder), "server.json"))
        self.editor = Editor.from_file(os.path.join(os.path.dirname(self.folder), "server.json"))
        self.telegram = Telegram.from_file(os.path.join(os.path.dirname(self.folder), "server.json"))
        self.links = self.remote, self.editor
        self.big = Big.here(self.folder)
        self._voices, self.voices_lock, self.fast, self.pinged, self.spoken = None, threading.Lock(), False, 0.0, None
        self.where = "laptop"  # where the last text came from
        self.threads = max(2, min(4, (os.cpu_count() or 4) // 3))

    @staticmethod
    def needed(mode):
        return {"hi": ["hi"], "mr": ["mr"]}.get(mode, ["hi", "mr"])

    def _model(self, code):
        if code not in self.models:
            self.models[code] = Shruti(os.path.join(self.folder, code), self.threads)
        return self.models[code]

    def only_here(self, on):
        """on: neither sound nor text goes to the server; this PC does what it can."""
        self.remote, self.editor = (None, None) if on else self.links
        if on:
            self.where = "laptop"
            for link in filter(None, self.links):
                link.rest()

    @staticmethod
    def trouble(e):
        """The app writes it in its log."""

    @property
    def strong(self):
        """This PC has the big model itself: the server wouldn't do better."""
        return bool(self.big and not self.big.broken)

    def borrow(self):
        """Try again: this one recording may go to the server, also when nothing else does. Waits until it is ready."""
        self.remote, self.editor = self.links
        if self.remote.failed:
            self.remote.failed = 0.0
        self.remote.warm(False)
        self.warm_editor()

    def prepare(self, mode, editor=False):
        if editor:
            self.warm_editor()
        if self.remote:
            threading.Thread(target=self.remote.warm, args=(False,), daemon=True).start()
        with self.lock:
            self.used = time.time()
            list(self.pool.map(self._model, self.needed(mode)))
        if self.big and not self.big.broken and not (self.remote and not self.remote.failed):
            self.big.warm()

    def warm_editor(self):
        editor = self.editor
        if editor and not editor.lock.locked() and (not editor.process or editor.process.poll() is not None):
            threading.Thread(target=editor.warm, daemon=True).start()

    @property
    def voices(self):
        with self.voices_lock:
            if self._voices is None:
                self._voices = Voices(os.path.join(self.folder, "voices"))
            return self._voices

    def silent(self, wav):
        """Quiet speech can be as soft as the room itself: loudness alone would throw it away, so then the voice model decides."""
        return is_silent(wav) and (len(wav) < RATE // 4 or float(np.abs(wav).max()) < 1e-4 or int(self.voices.speech(np.asarray(wav, np.float32)).sum()) < 3)

    def turns(self, wav):
        """Who speaks when, see voices.py. Here, which is quicker than sending it; on the server if that doesn't work."""
        wav = boost(np.asarray(wav, np.float32))
        try:
            return self.voices.turns(wav)
        except Exception:
            got = self.remote.turns(wav) if self.remote else None
            return [(a, b, None if p is None else np.asarray(p, np.float32), s) for a, b, p, s in got or []]

    def keep_awake(self, editor):
        """The server lets the models go after 20 minutes without a question, and loading them again takes up to half a minute.
        Asks now and then, and connects again after the PC slept or changed networks."""
        now = time.time()
        remote, ed = self.remote, self.editor
        gone = lambda link: link and (not link.process or link.process.poll() is not None)
        if remote and now - remote.failed > 15 and now - self.pinged > (10 if gone(remote) or editor and gone(ed) else 480):
            self.pinged = now
            threading.Thread(target=self._ping, args=(remote, editor and ed, now), daemon=True).start()

    @staticmethod
    def _ping(remote, editor, since):
        remote.warm(False)
        if editor and not remote.failed > since:
            editor.warm()

    def _here(self, wav, mode, beams=5, wait=True):
        if not self.lock.acquire(blocking=wait):
            return None
        try:
            got = list(self.pool.map(lambda c: decode(self._model(c), wav, None, beams), self.needed(mode)))
            self.used = time.time()
        finally:
            self.lock.release()
        return max(got, key=lambda g: g[2])[:2]

    def quick(self, wav, mode):
        return self._here(boost(np.asarray(wav, np.float32)), mode, 1, wait=False)

    def language(self, wav, mode="auto"):
        """hi, mr or en. The big model has to be told; the small ones are good at hearing it, from a few seconds."""
        if mode == "en" and len(wav) < 2.5 * RATE:
            return mode
        if mode not in ("auto", "en"):
            return mode
        expected = "en" if mode == "en" else self.spoken  # "English" set and Marathi spoken: the big model would write nonsense
        wav = boost(np.asarray(wav[:5 * RATE], np.float32))
        got = self._here(wav, mode, 1)[1]
        if expected and got != expected:  # people seldom change it: make sure
            got = self._here(wav, mode)[1]
        return got

    @staticmethod
    def _until(ask, until):
        """ask(), or None once until() is over. An answer that comes later is thrown away."""
        got = queue.Queue()

        def run():
            try:
                got.put(ask())
            except Exception:
                got.put(None)
        threading.Thread(target=run, daemon=True, name="ask in time").start()
        while True:
            try:
                return got.get(timeout=0.05)
            except queue.Empty:
                if until() is not None and time.monotonic() > until():
                    return None

    def transcribe(self, wav, mode="auto", language=None, sent=None, until=lambda: None):
        """-> (text, language). sent: (upload, from, to), if this sound was already sent while it was spoken
        until: gives the moment from which nobody waits for the server any more, or None; this PC does it then"""
        if self.silent(wav):
            return "", None
        place = sent and (*sent, gain(np.asarray(wav, np.float32)))
        wav = boost(np.asarray(wav, np.float32))
        remote = self.remote
        if remote and remote.failed:  # not reachable a moment ago: this PC does it, without waiting, and looks for the server meanwhile
            if time.time() - remote.failed > remote.PAUSE and not remote.lock.locked():
                threading.Thread(target=remote.warm, args=(False,), daemon=True).start()
        elif remote:
            slowed = self.fast  # somebody who spoke fast a moment ago still does: slow it down at once instead of asking twice
            sound = slower(wav) if slowed else wav
            whole = {} if slowed or not place else {"place": place}
            late = lambda: until() is not None and time.monotonic() > until()
            ask = lambda which: self._until(lambda: remote.transcribe(sound, which, False, **whole), until)  # this style has punctuation; the English letters come later, in tidy()
            guess = "en" if mode == "en" else self.spoken
            if language or mode not in ("auto", "en") or not guess:
                language = language or self.language(wav, mode)
                text = ask(language)
            else:  # the server starts with the language of last time while this PC checks it
                early = self.pool_ask.submit(ask, guess)
                language = self.language(wav, mode)
                text = early.result()
                if language != guess and text is not None:
                    text = ask(language)
            if mode == "auto":
                self.spoken = language
            if text is not None and _lost(text) and not late() and int(self.voices.speech(wav).sum()) >= 5:
                # sound that begins or ends in the middle of a word sometimes makes the big model say "REDACTED" or nothing
                # the server has already tried it without the first moment, see worker.py
                text = remote.transcribe(slower(wav), language, False) or ""
                if _lost(text):
                    text = self._here(wav, mode)[0]
            if text is not None:
                if len(text.split()) >= 4:
                    self.fast = too_fast(wav, text)
                if self.fast and not slowed and not late():
                    text = remote.transcribe(slower(wav), language, False) or text
                self.where, self.used = "server", time.time()
                return text, language
        self.where = "laptop"
        if self.big and not self.big.broken:
            guess, early, text = "en" if mode == "en" else self.spoken, None, None
            if not language and mode in ("auto", "en") and guess:  # begin with the language of last time while it is checked
                early = self.pool_ask.submit(self.big.transcribe, wav, guess, _lost)
            language = language or self.language(wav, mode)
            if mode == "auto":
                self.spoken = language
            try:
                text = early.result() if early else None
                if not early or language != guess:
                    text = self.big.transcribe(wav, language, _lost)
                    share, wrong = english(text or "") if mode == "auto" and language != "en" else (0, False)
                    if share >= 0.7 and wrong:  # it was English after all
                        again = early.result() if early and guess == "en" else self.big.transcribe(wav, "en", _lost)
                        if again and not _lost(again):
                            text, language = again, "en"
                    if share >= 0.9 and len(text.split()) >= 4:
                        language = "en"
                    if mode == "auto":
                        self.spoken = language
            except Exception as e:
                self.trouble(e)
            if text is not None and (not _lost(text) or int(self.voices.speech(wav).sum()) < 5):
                self.used, self.where = time.time(), "big"
                return "" if _lost(text) else text, language
        text, language = self._here(wav, mode)
        if too_fast(wav, text):
            text, language = self._here(slower(wav), mode)
        return text, language

    def unload_if_idle(self, minutes):
        if self.remote and minutes and time.time() - self.used > minutes * 60:
            self.remote.rest()
            if self.editor:
                self.editor.rest()
        if self.big and minutes and time.time() - self.big.used > minutes * 60:
            self.big.rest()
        if minutes and self.models and time.time() - self.used > minutes * 60 and self.lock.acquire(blocking=False):
            try:
                self.models.clear()
                gc.collect()
            finally:
                self.lock.release()
