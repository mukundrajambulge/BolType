"""The big speech model on this PC: the same one as on the user's server, made smaller. Built with Indic-Transcribe-Flex from
Bodhan AI / AI4Bharat (Indic Open Model License v1.0). Base model: Canary-1B-v2 by NVIDIA (CC-BY-4.0)."""
import gc
import importlib.util
import os
import struct
import threading
import time

import numpy as np

from .core import RATE
from .own import split_at

FILE = "flex.gguf"
# see server/worker.py: which style the model writes. Mixed: digits, English words in English letters.
SLOTS, KEYS, MIXED = (2101, 2197, 2289), (b"noitn_id", b"notimestamp_id", b"nodiarize_id"), (8, 11, 13)


def style(path):
    """Writes the style into the model file, once. False: this is not the file it was made for."""
    with open(path, "rb") as f:
        head = f.read(max(SLOTS) + 4)
    if head[:4] != b"GGUF" or any(head[at - 4 - len(k):at - 4] != k for at, k in zip(SLOTS, KEYS)):
        return False
    if any(struct.unpack_from("<I", head, at)[0] != code for at, code in zip(SLOTS, MIXED)):
        with open(path, "r+b") as f:
            for at, code in zip(SLOTS, MIXED):
                f.seek(at)
                f.write(struct.pack("<I", code))
    return True


class Big:
    def __init__(self, path, threads=None):
        self.path, self.lock, self.session, self.model = path, threading.Lock(), None, None
        self.used, self.broken = time.time(), False
        self.threads = threads or min(4, os.cpu_count() or 4)  # more isn't faster

    @classmethod
    def here(cls, folder):
        """None if this PC doesn't have it."""
        path = os.path.join(folder, "big", FILE)
        return cls(path) if os.path.exists(path) and importlib.util.find_spec("transcribe_cpp") else None

    def _load(self):
        if not self.session:
            import transcribe_cpp
            if not style(self.path):
                raise ValueError("not the model file this was written for")
            self.model = transcribe_cpp.Model(self.path)
            self.session = self.model.session(n_threads=self.threads)

    def warm(self):
        """Loads it early, so nobody waits for it."""
        try:
            with self.lock:
                self._load()
                self.used = time.time()
        except Exception:
            self.broken = True
            raise

    def transcribe(self, wav, language, lost):
        """-> text, or None if it doesn't work here. Sound that begins in the middle of a word sometimes gives nothing: then without its first moment."""
        wav, text = np.ascontiguousarray(wav, np.float32), None
        with self.lock:
            try:
                self._load()
            except Exception:
                self.broken = True
                raise
            for start in (0, 4800):
                try:
                    got = self.session.run(wav[start:], language=language).text.strip()
                except Exception as e:
                    if type(e).__name__ != "OutputRepetition":
                        raise
                    continue
                text = got
                if not lost(got) or len(wav) < 9600:
                    break
            self.used = time.time()
        if (text is None or lost(text)) and len(wav) > 12 * RATE:  # a long piece can make it say the same again and again: then in shorter ones
            n = split_at(wav) or len(wav) // 2
            parts = [self.transcribe(part, language, lost) for part in (wav[:n], wav[n:])]
            text = " ".join(t for t in parts if t and not lost(t)) or text
        return text

    def rest(self):
        if self.session and self.lock.acquire(blocking=False):
            try:
                self.session = self.model = None
                gc.collect()
            finally:
                self.lock.release()
