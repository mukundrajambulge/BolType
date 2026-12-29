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
    PATIENCE = 1.5  # seconds
    FEW = 5  # letters or backspaces at a time, so that little goes wrong if a key is pressed meanwhile

    def __init__(self, window, front, typed, clicked, around, send, reset, log, note=lambda what: None, back=None):
        self.window, self.front, self.typed, self.clicked = window, front, typed, clicked
        self.around, self.send, self.reset, self.log = around, send, reset, log
        self.shown, self.started, self.broken, self.note = "", False, False, note
        self.back = back  # puts the caret behind the text again after a click elsewhere
        self.unsure = ""  # why the caret may be elsewhere; live words pause until it is seen behind the text again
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
        return ("mr" if last[0] == "mr" else "hi") if mode in ("auto", "en") and len(last) == 2 and last[0] == last[1] else mode

    def cut(self):
        self.pieces.append(" ".join(self.current))
        self.current, self.previous, self.languages = [], [], []

    def target(self, texts, d):
        return join(provisional(t, d) for t in [*texts, *self.pieces[len(texts):], " ".join(self.current)])

    def stopped(self, why):
        if not self.broken:
            self.broken = True
            self.note("live text stopped: " + why)
        return False

    def before(self):
        edges = self.around() if self.shown else None
        return None if edges is None or None in edges[:2] else (_normal(edges[0]), _normal(edges[0] + "|" + edges[1]))

    def safe(self):
        """May the text be changed now? After a click or a key only once the app shows that the caret is still, or again, behind it."""
        if self.broken:
            return False
        clicked = self.clicked()
        if self.started and (clicked or self.typed()):
            self.unsure = "click" if clicked else "key"
            self.reset(False)
        if self.front() != self.window:
            return False
        if self.started and self.unsure:
            got = self.before()
            if not (self.shown and got and got[0].endswith(_normal(self.shown[-100:]))):
                return False
            self.unsure = ""
        return True

    def ready(self, preview):
        """Live words just skip a round; the final text gives a slow app, or somebody who comes back, a moment."""
        until, tried = time.monotonic() + self.PATIENCE, 0
        while not self.safe():
            if self.broken or preview:
                return False
            if self.back and self.unsure == "click" and tried < 2 and self.shown and self.front() == self.window:
                tried += 1
                self.back(self.shown.rstrip().split("\n")[-1][-40:])
            if time.monotonic() >= until:
                return self.stopped("another window" if self.front() != self.window else self.unsure)
            time.sleep(0.05)
        return True

    def left(self):
        """Is the caret now in front of or inside the text? Only a clear yes counts: many apps are slow or report something else."""
        tail = _normal(self.shown[-100:])
        for wait in (0.05, 0.1, 0.2, 0.3, 0):
            got = self.before()
            if len(tail) < 4 or not got or got[0].endswith(tail) or tail in got[0] or "|" in tail:
                return False
            at = got[1].find("|")
            around = got[1][:at] + got[1][at + 1:]
            if around.find(tail) < 0:
                return False
            time.sleep(wait)
        return True

    def swallowed(self):
        """How many letters more than asked for were deleted: some apps take a whole syllable, and Ctrl a whole word."""
        got, tail = self.before(), _normal(self.shown[-60:])
        if not got or len(tail) < 4 or tail in got[0]:
            return 0
        return next((k for k in range(1, min(len(tail) - 3, 30)) if got[0].endswith(tail[:-k])), 0)

    def show(self, target, *, preview=False):
        with self.lock:
            try:
                if not self.ready(preview):
                    return target == self.shown
                n = len(commonprefix([self.shown, target]))
                if n and any(re.match(r"[\u0900-\u097f\u200c\u200d]", s[n:n + 1])
                             for s in (self.shown, target)) and not self.shown[n - 1].isspace():
                    while n and not self.shown[n - 1].isspace():
                        n -= 1
                if len(self.shown) > n:
                    if self.left():
                        return self.stopped("caret moved")
                    first = True
                    while len(self.shown) > n:  # once begun it goes on to the end: half a text helps nobody
                        count = min(self.FEW, len(self.shown) - n)
                        if not self.ready(preview and first) or not self._send("", count, preview and first):
                            return False
                        self.shown = self.shown[:-count]
                        if self.shown and (first or len(self.shown) < 60):
                            more = self.swallowed()
                            if more:
                                self.shown = self.shown.rstrip()[:-more]
                        first = False
                    n = len(self.shown)
                    if not target.startswith(self.shown):
                        return self.show(target)
                    preview = False
                for i in range(n, len(target), self.FEW):
                    batch = target[i:i + self.FEW]
                    if not self.ready(preview) or preview and self.stop.is_set() or not self._send(batch, 0, preview):
                        return False
                    self.shown += batch
                return True
            except Exception as e:
                self.log(e)
                return self.stopped("error")

    def _send(self, text, count, preview):
        first, typed = not self.started, self.typed()
        if first:
            self.reset(False)
            self.started = True
        sent, until = self.send(text, count), time.monotonic() + 30
        while sent is None and not preview and time.monotonic() < until:  # the final text waits until the key is let go
            time.sleep(0.02)
            if not self.ready(False):
                return False
            sent = self.send(text, count)
        if sent is None:
            if first:  # nothing was typed
                self.started = False
                self.reset(typed)
            return False
        if not sent:
            self.stopped("Windows refused")
        return sent
