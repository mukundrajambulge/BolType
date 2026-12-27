"""Provisional dictation at the caret."""
import re
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from os.path import commonprefix

from .core import enter_said, join, tidy


def _word(text):
    return "".join(c for c in text.casefold() if not unicodedata.category(c).startswith("P"))


def _after(said, heard):
    """Where `heard` goes on after the words of `said`, although the model may have changed its mind about some of them."""
    row = list(range(len(heard) + 1))
    for i, a in enumerate(said, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b and 1.5 - SequenceMatcher(None, a, b, False).ratio()))
    return min(range(len(row)), key=lambda j: (row[j], abs(j - len(said))))


def provisional(raw, d):
    if d["say_enter"]:
        raw, _ = enter_said(raw)
        raw = re.sub(r"(?:^|\s)(?:press|प्रेस)[\s,.!।]*$", "", raw, flags=re.I)
    text = tidy(raw, d["corrections"], d["dictionary"], d["roman"], marks=False, clean=False)
    return re.sub(r"[^\u0000-\u1fff\u200c\u200d\u2010-\u2027\u20b9]", "", text)  # no emoji: apps disagree on how many backspaces one takes


def _normal(text):
    """Chat boxes add invisible characters, and some hide a space at the end."""
    return re.sub(r"[\ufffc\u200b\u2060\ufeff]", "", text.replace("\r\n", "\n").replace("\xa0", " ")).rstrip()


class Live:
    FEW = 5  # letters or backspaces at a time, so that little goes wrong if a key is pressed meanwhile

    def __init__(self, window, front, typed, clicked, around, send, reset, log):
        self.window, self.front, self.typed, self.clicked = window, front, typed, clicked
        self.around, self.send, self.reset, self.log = around, send, reset, log
        self.shown, self.started, self.broken, self.readable = "", False, False, False
        self.lock, self.stop, self.done = threading.RLock(), threading.Event(), threading.Event()
        self.pieces, self.current, self.previous, self.languages = [], [], [], []
        self.clicked()

    def hear(self, raw):
        words = raw.split()[:-1]
        keys = list(map(_word, words))
        said = list(map(_word, self.current))  # these stay as they are; the final text corrects them
        at = _after(said, keys)
        n = 0
        for a, b in zip(self.previous[_after(said, self.previous):], keys[at:]):
            if a != b and SequenceMatcher(None, a, b, False).ratio() < 0.6:  # another spelling of the same word will do
                break
            n += 1
        self.current += words[at:at + n]
        self.previous = keys

    def mode(self, mode):
        """In auto two models listen, which takes twice as long: only until they have agreed on the language twice."""
        last = self.languages[-2:]
        return ("mr" if last[0] == "mr" else "hi") if mode == "auto" and len(last) == 2 and last[0] == last[1] else mode

    def cut(self):
        self.pieces.append(" ".join(self.current))
        self.current, self.previous, self.languages = [], [], []

    def target(self, texts, d):
        return join(provisional(t, d) for t in [*texts, *self.pieces[len(texts):], " ".join(self.current)])

    def safe(self, tail="", patient=True):
        """tail: what should stand before the caret. That only counts in apps where it was right before: some report the caret wrongly."""
        clicked = self.clicked()
        if self.broken or self.front() != self.window or self.started and (self.typed() or clicked):
            self.broken = True
            return False
        if tail:
            for wait in (0.05, 0.1, 0.2, 0.3, 0.4, 0) if patient else (0.05, 0):  # slow apps show the last letters a moment later
                edges = self.around()
                if edges is None or edges[0] is None:
                    return self.safe()
                if _normal(edges[0]).endswith(_normal(tail)):
                    self.readable = True
                    return self.safe()
                time.sleep(wait)
            if not self.readable:
                return self.safe()
            self.broken = patient  # while the user speaks: perhaps the app is only slow, so the next round looks again
            return False
        return True

    def show(self, target, *, preview=False):
        with self.lock:
            try:
                if not self.safe():
                    return target == self.shown
                n, gone = len(commonprefix([self.shown, target])), False
                if n and any(re.match(r"[\u0900-\u097f\u200c\u200d]", s[n:n + 1])
                             for s in (self.shown, target)) and not self.shown[n - 1].isspace():
                    while n and not self.shown[n - 1].isspace():
                        n -= 1
                if self.shown and (len(self.shown) > n or not self.readable) and not self.safe(self.shown[-100:], not preview):
                    return False
                while len(self.shown) > n:
                    count = min(self.FEW, len(self.shown) - n)
                    if not self.safe() or preview and self.stop.is_set() or not self._send("", count, preview):
                        return False
                    self.shown = self.shown[:-count]
                    if self.shown and (not gone or len(self.shown) < 60) and not self.safe(self.shown[-100:]):
                        return False  # this app deletes more than a letter each time, or a key made it a whole word: stop before the user's own text
                    gone = True
                if gone and self.shown and not self.safe(self.shown[-100:]):
                    return False
                for i in range(n, len(target), self.FEW):
                    batch = target[i:i + self.FEW]
                    if not self.safe() or preview and self.stop.is_set() or not self._send(batch, 0, preview):
                        return False
                    self.shown += batch
                return True
            except Exception as e:
                self.log(e)
                self.broken = True
                return False

    def _send(self, text, count, preview):
        first, typed = not self.started, self.typed()
        if first:
            self.reset(False)
            self.started = True
        sent, until = self.send(text, count), time.monotonic() + 30
        while sent is None and not preview and time.monotonic() < until:  # the final text waits until the key is let go
            time.sleep(0.02)
            if not self.safe():
                return False
            sent = self.send(text, count)
        if sent is None:
            if first:  # nothing was typed
                self.started = False
                self.reset(typed)
            return False
        if not sent:
            self.broken = True
            self.log(RuntimeError("Live SendInput failed"))
        return sent
