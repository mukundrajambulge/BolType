"""Microphone capture and device selection, without any window code."""
import threading
import time

import numpy as np

from .core import RATE, cut_point

NO_MIC = "No working microphone"
VIRTUAL = ("stereo mix", "sound mapper", "primary sound capture driver")
BLOCK = 800


class Recorder:
    def __init__(self, on_level, clock=time.monotonic):
        self.parts, self.lock, self.on_level = [], threading.Lock(), on_level
        self.clock, self.noise, self.name, self.stream = clock, -50.0, "", None
        self.started = self.last_block = clock()
        self.signal = self.speech = self.inactive = False
        self.warm, self.failed = False, set()
        self.quiet_frames, self.cut = 0, cut_point
        self.fresh, self.heard, self.taken, self.place = None, 0, 0, (0, 0)  # for sending it while it is spoken, see remote.Upload

    def block(self, data, frames, when, status):
        x = data[:, 0].copy()
        power = float(np.square(x, dtype=np.float64).mean())
        db = 20 * float(np.log10(max(np.sqrt(power), 1e-6)))
        self.last_block = self.clock()
        self.signal |= power > 0
        self.speech |= db >= -55
        self.quiet_frames = self.quiet_frames + frames if power and db < -55 else 0
        with self.lock:
            self.parts.append(x)
            self.heard += len(x)
            if self.fresh is not None:
                self.fresh.append(x)
        if db > -90:
            self.noise = max(-75, min(-38, db if db < self.noise else self.noise + 0.05))
            self.on_level(max(0.0, min(1.0, (db - self.noise - 6) / 24)))

    def warning(self, started=None):
        if not self.speech:
            if not self.signal and self.clock() - (self.started if started is None else started) >= 1.5:
                return "Your microphone sends no sound"
            if self.quiet_frames >= 4 * RATE and self.clock() - self.last_block < 0.5:
                return "I can hardly hear you"
        return ""

    def lost(self):
        return self.inactive or self.clock() - self.last_block >= 3

    def ended(self):
        self.inactive = True

    def take(self, everything=False):
        with self.lock:
            if not everything and sum(map(len, self.parts)) < 6 * RATE:
                return None
            parts, self.parts = self.parts, []
        x = np.concatenate(parts) if parts else np.zeros(0, np.float32)
        n = len(x) if everything else self.cut(x)
        if n is None or n < len(x):
            with self.lock:
                self.parts.insert(0, x if n is None else x[n:])
        if n is None:
            return None
        self.place = self.taken, self.taken + n  # where this piece is in the whole recording
        self.taken += n
        return x[:n]

    def unsent(self):
        """-> (where it begins in the whole recording, sound)"""
        with self.lock:
            fresh, self.fresh = self.fresh, []
            x = np.concatenate(fresh) if fresh else np.zeros(0, np.float32)
            return self.heard - len(x), x

    def peek(self):
        with self.lock:
            parts = self.parts[:]
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)


class Microphones:
    """Keep PortAudio's device list fresh without closing someone else's stream."""
    def __init__(self, audio, log):
        self.audio, self.log = audio, log
        self.lock, self.opened, self.names = threading.Lock(), set(), ()

    def _devices(self):
        apis = self.audio.query_hostapis()
        preferred = self.audio.default.hostapi
        # Keep saved names on the same host API.
        order = sorted(range(len(apis)), key=lambda i: (i != preferred, i))
        # WDM-KS offers the bare sockets and chips, without the noise reduction and volume control of Windows, and empty sockets too.
        order = [i for i in order if apis[i]["name"] != "Windows WDM-KS"] or order
        all_devices = self.audio.query_devices()
        inputs = {i: d["name"] for i, d in enumerate(all_devices) if d["max_input_channels"] and any(i in apis[a]["devices"] for a in order)}
        self.wasapi = {i for a in order if apis[a]["name"] == "Windows WASAPI" for i in apis[a]["devices"]}
        devices = {}
        for api in order:
            for i in apis[api]["devices"]:
                if i in inputs:
                    devices.setdefault(inputs[i], i)
        self.names = tuple(devices)
        # The preferred host API first: it converts to 16 kHz, which WASAPI refuses on many laptops.
        defaults = [apis[i]["default_input_device"] for i in order]
        return devices, inputs, defaults

    def open(self, r, chosen="", failed="", *, start=True, refresh=False):
        with self.lock:
            if refresh:
                for warm in tuple(self.opened):
                    if warm.warm:
                        self._close(warm)
            if refresh and not self.opened:
                self.audio._terminate()
                self.audio._initialize()
            devices, inputs, defaults = self._devices()
            automatic = [i for i in (*defaults, *devices.values(), *inputs) if i in inputs and
                         not any(word in inputs[i].lower() for word in VIRTUAL)]
            # One that stopped comes last, but does come: after a hiccup it is often the only good microphone.
            for i in sorted(dict.fromkeys([devices[chosen]] + automatic if chosen in devices else automatic), key=lambda i: inputs[i] == failed or inputs[i] in r.failed):
                try:
                    convert = getattr(self.audio, "WasapiSettings", None) if i in self.wasapi else None
                    r.stream = self.audio.InputStream(device=i, samplerate=RATE, channels=1, dtype="float32",
                                                      blocksize=BLOCK, latency="low", callback=r.block,
                                                      finished_callback=r.ended, **({"extra_settings": convert(auto_convert=True)} if convert else {}))
                    r.name = inputs[i]
                    r.warm = not start
                    self.opened.add(r)
                    if start:
                        self._start(r)
                    return r
                except Exception as e:
                    self.log(e)
                    self._close(r)
        raise OSError(NO_MIC)

    def _start(self, r):
        r.started = r.last_block = r.clock()
        r.warm, r.inactive, r.quiet_frames = False, False, 0
        r.stream.start()

    def start(self, r):
        with self.lock:
            if r.stream is None:
                return False
            self._start(r)
            return True

    def _close(self, r):
        if r.stream is not None:
            try:
                r.stream.close()
            except Exception as e:
                self.log(e)
            r.stream = None
            self.opened.discard(r)

    def close(self, r):
        with self.lock:
            self._close(r)

    def recover(self, r):
        r.failed.add(r.name)
        self.close(r)
        return self.open(r, refresh=True)
