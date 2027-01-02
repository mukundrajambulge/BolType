"""Key gestures, audio levels, and text helpers for dictation."""

import math
import re
import unicodedata
from collections import deque
from enum import Enum, auto

import numpy as np


RATE = 16_000
HOLD_AT_LEAST = 0.3
SECOND_TAP = 0.7
_MIN_DB = -120.0
_MIN_POWER = 1e-12


class _Mode(Enum):
    IDLE = auto()
    HELD = auto()
    HANDS_FREE = auto()


class KeyGestures:
    ESC = 0x1B

    def __init__(self):
        self._mode = _Mode.IDLE
        self._down = False
        self._pressed_at = 0.0
        self._tap_ended = None

    @property
    def running(self):
        return self._mode is not _Mode.IDLE

    def press(self, down, now):
        if down == self._down:
            return []
        self._down = down

        if down:
            if self.running:
                self.clear()
                return ["stop"]
            tap_ended = self._tap_ended
            self._tap_ended = None
            if tap_ended is not None and now <= math.nextafter(
                tap_ended + SECOND_TAP, math.inf
            ):
                self._mode = _Mode.HANDS_FREE
                return ["start", "keep"]
            self._mode = _Mode.HELD
            self._pressed_at = now
            return ["start"]

        if self._mode is _Mode.HELD:
            self._mode = _Mode.IDLE
            if now >= math.nextafter(self._pressed_at + HOLD_AT_LEAST, -math.inf):
                return ["stop"]
            self._tap_ended = now
            return ["discard"]
        return []

    def other_key(self, code, down):
        if down and (self._mode is _Mode.HELD or self.running and code == self.ESC):
            self.clear()
            return ["discard"]
        return []

    def button(self):
        was_running = self.running
        self.clear()
        if was_running:
            return ["stop"]
        self._mode = _Mode.HANDS_FREE
        return ["start", "keep"]

    def clear(self):
        self._mode = _Mode.IDLE
        self._tap_ended = None
        return []


def _block_power(x, size):
    blocks = x[:len(x) // size * size].reshape(-1, size)
    return np.mean(np.square(blocks), axis=1)


def _decibels(power):
    return np.maximum(10 * np.log10(np.maximum(power, _MIN_POWER)), _MIN_DB)


def loudness(x):
    size = RATE // 10
    if len(x) < size:
        return np.array([_MIN_DB])
    return _decibels(_block_power(x, size))


def split_at(x):
    if len(x) < 6 * RATE:
        return None

    frames_per_second = 100
    step = RATE // frames_per_second
    power = _block_power(x[:10 * RATE], step)
    levels = _decibels(power)
    quiet = levels <= np.percentile(levels, 95) - 18
    edges = np.flatnonzero(np.diff(quiet, prepend=False, append=False))
    stretches = edges.reshape(-1, 2)

    for available, earliest, duration in ((6, 5, 50), (9, 7, 20)):
        if len(x) < available * RATE:
            break
        for start, end in stretches:
            if start >= earliest * frames_per_second and end - start >= duration:
                return int((start + end) * step // 2)

    if len(x) < 10 * RATE:
        return None

    # Average power over 150 ms so a brief closure can't dominate a wider dip.
    window = 15
    first = 6 * frames_per_second - window // 2
    contour = np.convolve(power[first:], np.ones(window), mode="valid")
    return (first + int(contour.argmin())) * step + window * step // 2


class VoiceMeter:
    def __init__(self):
        self._levels = deque(maxlen=120)
        self._count = 0

    def feed(self, x):
        if not len(x):
            return 0.0
        power = float(np.dot(x, x)) / len(x)
        if not math.isfinite(power) or (power == 0 and not np.any(x)):
            return 0.0
        level = 10 * math.log10(max(power, _MIN_POWER))

        if not self._levels:
            self._room = level - 17.0
            self._top = level + 8.0
        self._levels.append(level)
        self._count += 1
        if self._count == 5:
            self._count = 0
            ordered = sorted(self._levels)
            last = len(ordered) - 1
            low = ordered[last // 10]
            high = ordered[95 * last // 100]
            # A steady room can move the floor up quickly. Speech cannot.
            if last >= 39 and high - low < 4.0:
                self._room = low
            else:
                self._room = min(self._room, low)
            self._top += 0.15 * (high + 3.0 - self._top)

        reach = max(24.0, self._top - self._room - 2.0)
        fraction = (level - self._room - 2.0) / reach
        return min(1.0, max(0.0, fraction)) ** 2.4


_WORD = r"[\w\u0900-\u0963\u0966-\u097f]"


def replace_heard(pairs, text):
    entries = []
    for heard, write in pairs:
        words = heard.split()
        if words:
            entries.append((" ".join(words), write.replace(r"\n", "\n")))
    if not entries:
        return text
    entries.sort(key=lambda entry: len(entry[0]), reverse=True)
    choices = []
    for heard, _ in entries:
        phrase = r"\s+".join(map(re.escape, heard.split(" ")))
        choices.append(f"({phrase})")
    pattern = re.compile(rf"(?<!{_WORD})(?:{'|'.join(choices)})(?!{_WORD})", re.I)
    return pattern.sub(lambda match: entries[match.lastindex - 1][1], text)


def gap_needed(left, right):
    if not left or not right or left.isspace() or right.isspace():
        return False
    if left in "\"'-–—/@#" or unicodedata.category(left) in {"Ps", "Pi"}:
        return False
    return right not in ",.?!;:।॥" and unicodedata.category(right) != "Pe"
