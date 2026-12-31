"""Saved recordings of failed or laptop-written dictations, kept encrypted on this PC only."""
import os
import re
import secrets
import time

import numpy as np

from .drive import _windows

NAME = re.compile(r"[0-9a-f]+")
MAX_AGE = 7 * 86400
KEEP_MOST = 20


class Kept:
    def __init__(self, folder):
        self.folder = os.path.join(folder, "again")

    def _path(self, name):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("Invalid recording name")
        return os.path.join(self.folder, name + ".dat")

    def save(self, audio):
        """Seal float32 mono 16 kHz audio as 16-bit PCM with DPAPI and return its name."""
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        sealed = _windows("CryptProtectData", pcm)
        os.makedirs(self.folder, exist_ok=True)
        name = secrets.token_hex(16)
        path = self._path(name)
        tmp = path + ".new"
        try:
            with open(tmp, "wb") as f:
                f.write(sealed)
            os.replace(tmp, path)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        return name

    def load(self, name):
        """Unseal and return float32 mono audio, or None if missing or unreadable."""
        if not isinstance(name, str) or not NAME.fullmatch(name):
            return None
        try:
            with open(self._path(name), "rb") as f:
                raw = _windows("CryptUnprotectData", f.read())
        except (OSError, ValueError):
            return None
        if len(raw) % 2:
            return None
        return np.frombuffer(raw, "<i2").astype(np.float32) / 32767.0

    def there(self, name):
        try:
            return time.time() - os.path.getmtime(self._path(name)) < MAX_AGE
        except (OSError, ValueError):
            return False

    def drop(self, name):
        """Delete a saved recording if the name is valid and the file exists."""
        if not isinstance(name, str) or not NAME.fullmatch(name):
            return
        try:
            os.remove(self._path(name))
        except OSError:
            pass

    def tidy(self, used):
        """Delete unreferenced files, files older than 7 days, and all but the newest 20."""
        if not os.path.isdir(self.folder):
            return
        keep = {u for u in (used or ()) if isinstance(u, str) and NAME.fullmatch(u)}
        now = time.time()
        alive = []
        try:
            entries = list(os.scandir(self.folder))
        except OSError:
            return
        for entry in entries:
            try:
                if not entry.is_file() or not entry.name.endswith(".dat"):
                    continue
                stem = entry.name[:-4]
                if not NAME.fullmatch(stem):
                    continue
                st = entry.stat()
                if stem not in keep or now - st.st_mtime > MAX_AGE:
                    os.remove(entry.path)
                else:
                    alive.append((st.st_mtime_ns, entry.path))
            except OSError:
                continue
        alive.sort(key=lambda item: item[0], reverse=True)
        for _, path in alive[KEEP_MOST:]:
            try:
                os.remove(path)
            except OSError:
                pass
