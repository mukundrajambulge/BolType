"""Which voice is the user's? Learned from their own dictations, only if they switched it on.
Kept: at most 30 lists of numbers that describe the voice (no sound), in voice.dat, encrypted by Windows for this Windows user. Never sent anywhere."""
import os
import threading

import numpy as np

from .drive import _windows
from .voices import SAME, group

ENOUGH, MOST = 5, 30  # dictations


class MyVoice:
    def __init__(self, folder):
        self.path, self.lock, self.prints = os.path.join(folder, "voice.dat"), threading.Lock(), []
        try:
            with open(self.path, "rb") as f:
                got = np.frombuffer(_windows("CryptUnprotectData", f.read()), np.float32).reshape(-1, 512)
            self.prints = [p for p in got if np.isfinite(p).all()]
        except (OSError, ValueError):
            pass  # none yet, or from another PC: it is learned again

    def _mine(self):
        """The biggest group of dictations that sound like one person; somebody else may have dictated something."""
        if len(self.prints) < ENOUGH:
            return []
        ids = group(self.prints, [4.0] * len(self.prints))  # 4 s: long enough to count as a person of its own
        best = max(set(ids), key=ids.count)
        mine = [p for p, i in zip(self.prints, ids) if i == best]
        return mine if len(mine) >= ENOUGH else []

    @property
    def centre(self):
        """The user's voice, or None as long as too little was heard."""
        with self.lock:
            mine = self._mine()
        if not mine:
            return None
        c = np.sum(mine, 0)
        return c / np.linalg.norm(c)

    @property
    def heard(self):
        return len(self.prints)

    def wants_more(self):
        return len(self.prints) < MOST

    def add(self, p, allowed=lambda: True):
        """allowed: asked again right before writing, so nothing comes back after the user deleted their voice."""
        if not np.isfinite(p).all():
            return
        centre = self.centre
        if centre is not None and float(centre @ p) < SAME:
            return  # somebody else
        with self.lock:
            if len(self.prints) >= MOST or not allowed():
                return
            self.prints.append(np.asarray(p, np.float32))
            if len(self.prints) > 12 and not self._mine():
                self.prints = self.prints[-12:]
            with open(self.path + ".new", "wb") as f:
                f.write(_windows("CryptProtectData", np.stack(self.prints).tobytes()))
            os.replace(self.path + ".new", self.path)

    def forget(self):
        with self.lock:
            self.prints = []
            for p in (self.path, self.path + ".new"):
                if os.path.exists(p):
                    os.remove(p)
