"""What the PC plays (the other people in a call) as 16 kHz mono, in memory only. Windows calls this WASAPI loopback."""
import ctypes
import ctypes.wintypes as w
import threading
import time
import uuid

import numpy as np

RATE = 16000
ole32 = ctypes.OleDLL("ole32")
ole32.CoTaskMemFree.argtypes, ole32.CoTaskMemFree.restype = [ctypes.c_void_p], None


class GUID(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class FORMAT(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", w.WORD), ("channels", w.WORD), ("rate", w.DWORD), ("bytes", w.DWORD), ("align", w.WORD), ("bits", w.WORD), ("extra", w.WORD)]


def _call(obj, index, types, *args):
    """Calls method number `index` of a COM object; raises OSError if it fails."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[index])(obj, *args)


def _release(obj):
    if obj:
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)


class Loopback:
    """on_sound(samples) is called about 20 times a second. Windows sends nothing while the PC is quiet, so silence is filled in
    by the clock and the times stay right. After a change of speakers or headset it connects to the new one."""

    def __init__(self, on_sound):
        self.on_sound, self.stopped, self.problem = on_sound, threading.Event(), None
        self.thread = threading.Thread(target=self._run, daemon=True, name="pc sound")

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.thread.join(2)

    def _run(self):
        ole32.CoInitializeEx(None, 0)
        self.began, self.sent = time.monotonic(), 0
        while not self.stopped.is_set():
            try:
                self._listen()
            except OSError as e:
                self.problem = e
                self._fill()
                self.stopped.wait(1)
        ole32.CoUninitialize()

    def _fill(self, spare=0.25):
        missing = int((time.monotonic() - self.began - spare) * RATE) - self.sent
        if missing > 0:
            self._send(np.zeros(missing, np.float32))

    def _send(self, x):
        self.sent += len(x)
        self.on_sound(x)

    def _listen(self):
        P = ctypes.c_void_p
        maker, device, client, capture = P(), P(), P(), P()
        try:
            ole32.CoCreateInstance(ctypes.byref(GUID("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 23, ctypes.byref(GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")), ctypes.byref(maker))
            _call(maker, 4, [ctypes.c_int, ctypes.c_int, P], 0, 0, ctypes.byref(device))  # default speakers
            _call(device, 3, [P, w.DWORD, P, P], ctypes.byref(GUID("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")), 23, None, ctypes.byref(client))
            fmt = FORMAT(1, 1, RATE, RATE * 2, 2, 16, 0)
            flags = 0x00020000 | 0x80000000 | 0x08000000  # loopback, and Windows converts to our format
            _call(client, 3, [ctypes.c_int, w.DWORD, ctypes.c_longlong, ctypes.c_longlong, P, P], 0, flags, 5_000_000, 0, ctypes.byref(fmt), None)
            _call(client, 14, [P, P], ctypes.byref(GUID("C8ADBD64-E71E-48A0-A4DE-185C395CD317")), ctypes.byref(capture))
            _call(client, 10, [])
            self.problem, checked = None, time.monotonic()
            data, frames, how, size = P(), w.UINT(), w.DWORD(), w.UINT()
            while not self.stopped.wait(0.05):
                _call(capture, 5, [P], ctypes.byref(size))
                while size.value:
                    _call(capture, 3, [P, P, P, P, P], ctypes.byref(data), ctypes.byref(frames), ctypes.byref(how), None, None)
                    n = frames.value
                    x = np.zeros(n, np.float32) if how.value & 2 or not n else np.frombuffer(ctypes.string_at(data, n * 2), np.int16).astype(np.float32) / 32768
                    _call(capture, 4, [w.UINT], n)
                    self._send(x)
                    _call(capture, 5, [P], ctypes.byref(size))
                self._fill()
                if time.monotonic() - checked > 5:  # other speakers chosen meanwhile?
                    checked = time.monotonic()
                    if self._default(maker) != self._name(device):
                        break
            _call(client, 11, [])
        finally:
            for obj in (capture, client, device, maker):
                _release(obj)

    @staticmethod
    def _name(device):
        text = ctypes.c_void_p()
        _call(device, 5, [ctypes.c_void_p], ctypes.byref(text))
        name = ctypes.wstring_at(text)
        ole32.CoTaskMemFree(text)
        return name

    def _default(self, maker):
        device = ctypes.c_void_p()
        _call(maker, 4, [ctypes.c_int, ctypes.c_int, ctypes.c_void_p], 0, 0, ctypes.byref(device))
        try:
            return self._name(device)
        finally:
            _release(device)
