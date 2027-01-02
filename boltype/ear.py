"""The listener for the live words: TinyASR by Telegram, on this PC, in a page that is never shown (page/ear.js). The final text comes from elsewhere."""
import base64
import os
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, Signal

from .webview import View, engine

FILES = ("tinyasr-relaxed.wasm", "silero_vad.onnx.gz", "tinypar.tpar.gz", "tinylid.bin.gz", "en-ru-uk.tzf.gz", "hi-mr-ur.tzf.gz")
# The page is never seen, so Windows would slow it down
AWAKE = "--disable-renderer-backgrounding --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion,UseEcoQoSForBackgroundProcess"


class Ear(QObject):
    """wake() and rest() belong to the window's thread, hear() to the one that writes the live words."""
    PATIENCE = 8  # seconds to load; after that the small models listen

    send, tired = Signal(object), Signal()

    def __init__(self, models, data, log=lambda e: None):
        super().__init__()
        self.models, self.data, self.log = os.path.join(models, "telegram"), data, log
        self.view, self.ready, self.broken = None, False, not self.here()
        self.began = self.used = 0.0
        self.key, self.sent, self.last, self.answer = None, 0, None, threading.Event()  # last: what was heard and not yet asked for
        self.answer.set()
        self.took = 0.0  # seconds of work for the last answer
        self.send.connect(lambda d: self.view and self.view.send(d))
        self.tired.connect(self.rest)

    def here(self):
        return bool(engine()) and all(os.path.exists(os.path.join(self.models, name)) for name in FILES)

    def wake(self):
        self.used = time.monotonic()
        if self.view or self.broken:
            return
        self.began, self.key = time.monotonic(), None
        self.answer.set()
        self.view = View(os.path.join(os.path.dirname(os.path.abspath(__file__)), "page"), self.data, "ear.html",
                         more={"models.lekhani.local": self.models}, flags=AWAKE, hidden=True)
        self.view.ready.connect(self._ready)
        self.view.message.connect(self._said)
        self.view.failed.connect(self._fail)
        self.view.winId()

    def _ready(self):
        self.ready = True

    def _fail(self, why):
        self.log(OSError(f"live listener: {why}"))
        self.broken = True
        self.rest()

    def rest(self):
        """Frees its memory."""
        view, self.view, self.ready, self.last = self.view, None, False, None
        self.answer.set()
        if view:
            view.close_engine()
            view.deleteLater()

    def rest_if_idle(self, minutes):
        if self.view and minutes and time.monotonic() - self.used > minutes * 60:
            self.rest()

    def _said(self, d):
        if "problem" in d:
            return self._fail(d["problem"])
        self.took = d["ms"] / 1000
        if d["id"] == self.key:
            self.last = d["final"].split(), d["open"].split(), d["language"]
        self.answer.set()

    @property
    def usable(self):
        """False: somebody else has to listen."""
        return not self.broken and bool(self.view) and (self.ready or time.monotonic() - self.began < self.PATIENCE)

    def hear(self, wav, key, mode="auto", marathi=False):
        """wav: all of this piece so far; key: which piece. -> (words that stay, words that may change, language), or None: nothing new yet."""
        self.used = time.monotonic()
        if not self.ready:
            return None
        key = repr(key)
        if not self.answer.is_set():  # still busy with the last part; the next one gets all that was said meanwhile
            return None
        if key != self.key:
            self.key, self.sent, self.last = key, 0, None
        got, self.last = self.last, None
        new = np.asarray(wav[self.sent:], np.float32)
        if len(new):
            self.sent = len(wav)
            self.answer.clear()
            self.send.emit({"id": key, "language": mode if mode in ("hi", "mr") else "", "marathi": bool(marathi),
                            "sound": base64.b64encode((np.clip(new, -1, 1) * 32767).astype("<i2").tobytes()).decode()})
            self.answer.wait(0.3)
        if self.last and self.answer.is_set():
            got, self.last = self.last, None
        return got
