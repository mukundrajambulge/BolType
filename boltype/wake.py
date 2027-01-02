""""Hey Lekhani": listens without a key, only when the user switched it on. Sound stays in memory for a few seconds at most and is
checked on this PC by the listener for the live words (ear.py); nothing is stored. Only the beginning of each sentence is checked."""
import re
import threading
import time

import numpy as np

from .recorder import Recorder

RATE = 16000
NAME = re.compile(r"(?:\b(?:hey|hay|he|hi|a|ok|okay)\b|(?<![\u0900-\u097F])(?:हेय|हे|ए|है|ऐ|अरे|हाय|ओके)(?![\u0900-\u097F]))[\s,.!-]*"
                  r"(?:l[aeiy]+[\s-]*(?:k|c|q|th|t)+(?:e[\s-]+)?h?[\s-]*[aeiouyh]*n(?!g)[a-z]*|ले?[कख][\u093E-\u094D]*\s*[नण][\u0900-\u097F]*)[\s,.!…।-]*", re.I)
CHECKED = 3.2  # seconds: whoever calls says the name first


def called(text):
    """-> what was said after "Hey Lekhani", or None when it wasn't said near the beginning"""
    m = NAME.search(text)
    return text[m.end():].strip() if m and len(text[:m.start()].split()) <= 2 else None


def loudness(x):
    n = RATE // 20
    x = np.asarray(x[len(x) % n:], np.float64).reshape(-1, n)
    return 10 * np.log10(np.maximum((x * x).mean(1), 1e-10))


def spoken(x):
    """Seconds from the first to the last loud moment; the name alone takes about one."""
    db = loudness(x)
    at = np.flatnonzero(db > max(np.percentile(db, 10) + 8, db.max() - 25)) if len(db) else ()
    return (at[-1] - at[0] + 1) / 20 if len(at) else 0.0


class Wake:
    """may(): may it listen now? heard(recorder, samples, more): the name was said, and more after it (2: yes, 1: perhaps); the recorder goes on and belongs to the caller."""

    def __init__(self, inputs, ear, may, chosen, level, heard, log=lambda e: None):
        self.inputs, self.ear, self.may, self.chosen, self.level, self.heard, self.log = inputs, ear, may, chosen, level, heard, log
        self.r, self.stop, self.retry = None, threading.Event(), 0.0
        self.floor, self.since, self.deaf, self.turn, self.opened = -60.0, None, False, 0, 0.0

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="hey").start()

    def _run(self):
        while not self.stop.wait(0.2):
            try:
                self.step()
            except Exception as e:
                self.log(e)
                self.release()
                self.retry = time.monotonic() + 30

    def release(self):
        r, self.r = self.r, None
        self.since, self.deaf = None, False
        if r:
            self.inputs.close(r)

    def _trim(self, seconds):
        r, keep = self.r, int(seconds * RATE)
        with r.lock:
            x = np.concatenate(r.parts) if r.parts else np.zeros(0, np.float32)
            r.parts = [x[-keep:].copy()]

    def step(self):
        if not self.may():
            return self.release()
        now = time.monotonic()
        if not self.r:
            if now < self.retry:
                return
            self.r, self.opened = self.inputs.open(Recorder(self.level), self.chosen()), now
            return
        if self.r.lost() or now - self.opened > 1800 and self.since is None:  # a fresh one now and then: another headset, or after sleep
            return self.release()
        x = self.r.peek()
        db = loudness(x[-RATE // 2:])
        if len(db) < 6:
            return
        loud = float(np.sort(db[-6:])[-2])
        if self.since is None:
            self.floor = min(loud, self.floor + 0.5) if loud > self.floor else loud
            if loud > max(self.floor + 9, -52):
                self._trim(0.7)
                self.since, self.turn, self.hushed = now, self.turn + 1, None
            elif len(x) > RATE:
                self._trim(0.7)
            return
        quiet = loud < max(self.floor + 6, -55)
        if self.deaf:
            self._trim(0.7)
            self.floor += 0.05  # a fan that was switched on isn't speech for ever
            if quiet or now - self.since > 60:
                self.since, self.deaf = None, False
                self.floor = loud if now - self.opened and not quiet else self.floor
            return
        part = x[:int(CHECKED * RATE)]
        got = self.ear.hear(part, ("hey", self.turn), "auto")
        if got:
            more = called(" ".join([*got[0], *got[1]]))
            if more is not None:
                r, self.r, self.since = self.r, None, None
                return self.heard(r, len(part), 2 if more else int(spoken(part) > 1.4))  # the words after the name may not be written yet
        if len(x) > CHECKED * RATE and self.ear.answer.is_set() and now - self.since > CHECKED + 1:
            self.deaf = True
        elif not quiet:
            self.hushed = None
        else:
            self.hushed = self.hushed or now
            if now - self.hushed > 1.4 and self.ear.answer.is_set():  # the last words are only written after a moment
                self.since = None
