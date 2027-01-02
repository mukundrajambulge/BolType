"""Shows our own page with the browser engine that is part of Windows (WebView2). Nothing is downloaded, and no other page can be opened."""
import ctypes
import glob
import json
import os
from ctypes import wintypes as w

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QWidget

from .loopback import GUID, _call, _release

P = ctypes.c_void_p
HOST = "lekhani.local"
ole32 = ctypes.WinDLL("ole32")
ole32.CoTaskMemFree.argtypes = [P]


def engine():
    """The path of the newest engine, or None."""
    found = []
    for root in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if root:
            found += glob.glob(os.path.join(root, r"Microsoft\EdgeWebView\Application\*\EBWebView\x64\EmbeddedBrowserWebView.dll"))

    def version(path):
        name = path.split(os.sep)[-4]
        return [int(x) if x.isdigit() else 0 for x in name.split(".")]
    return max(found, key=version, default=None)


class _Handler:
    """A COM object with one method, Invoke, which calls a Python function."""
    alive = set()  # the engine may call long after we have forgotten about it

    def __init__(self, function, first=P):
        self.function = function
        query = ctypes.WINFUNCTYPE(ctypes.c_long, P, P, ctypes.POINTER(P))
        count = ctypes.WINFUNCTYPE(ctypes.c_ulong, P)
        invoke = ctypes.WINFUNCTYPE(ctypes.c_long, P, first, P)

        def ask(this, _, out):
            out[0] = this
            return 0

        def run(_, a, b):
            try:
                self.function(a, b)
            except Exception as e:
                View.log(e)
            return 0
        self.methods = query(ask), count(lambda _: 1), count(lambda _: 1), invoke(run)
        self.table = (P * 4)(*(ctypes.cast(m, P) for m in self.methods))
        self.object = ctypes.pointer(P(ctypes.addressof(self.table)))
        self.pointer = ctypes.cast(self.object, P)
        _Handler.alive.add(self)


def _string(obj, index):
    s = P()
    _call(obj, index, [P], ctypes.byref(s))
    try:
        return ctypes.wstring_at(s) if s else ""
    finally:
        ole32.CoTaskMemFree(s)


class View(QWidget):
    message = Signal(object)  # what the page sent with window.chrome.webview.postMessage
    ready = Signal()
    failed = Signal(str)
    log = staticmethod(lambda e: None)

    def __init__(self, folder, data, page="index.html", parent=None, more=None, flags="", hidden=False):
        """folder: with the page; data: where the engine keeps its own files; more: other folders the page may read, {host: folder};
        flags: for the engine, one set for each data folder; hidden: works although nobody sees it"""
        super().__init__(parent)
        from PySide6.QtCore import Qt
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.setFocusPolicy(Qt.StrongFocus)
        self.folder, self.data, self.page = folder, data, page
        self.more, self.flags, self.hidden = more or {}, flags, hidden
        self.environment = self.controller = self.web = None
        self.waiting, self.shown = [], None
        QTimer.singleShot(0, self, self._start)
        QTimer.singleShot(30000, self, self._late)

    def _start(self):
        try:
            path = engine()
            if not path:
                raise OSError("no browser engine")
            os.makedirs(self.data, exist_ok=True)
            create = ctypes.WinDLL(path).CreateWebViewEnvironmentWithOptionsInternal
            create.argtypes, create.restype = [ctypes.c_bool, ctypes.c_int, w.LPCWSTR, P, P], ctypes.HRESULT
            name = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
            before = os.environ.get(name)
            if self.flags:
                os.environ[name] = self.flags
            try:
                create(True, 0, self.data, None, _Handler(self._environment, ctypes.c_long).pointer)
            finally:
                if self.flags:
                    os.environ.pop(name)
                    if before is not None:
                        os.environ[name] = before
        except Exception as e:
            self._fail(e)

    def _fail(self, e):
        View.log(e)
        self.failed.emit(str(e))

    def _use(self, obj, index, types, *args):
        """Calls the engine. If it died without telling us, the page is reported as broken once instead of raising an error."""
        try:
            _call(obj, index, types, *args)
            return True
        except OSError as e:
            if self.controller:
                self.controller = self.web = None
                QTimer.singleShot(0, self, lambda e=e: self._fail(e))
            return False

    def _late(self):
        if self.waiting is not None and self.isVisible():
            self._fail(OSError("the page did not open"))

    def _keep(self, pointer):
        obj = P(pointer)
        _call_add(obj)
        return obj

    def _environment(self, error, pointer):
        if error or not pointer:
            return self._fail(OSError(f"engine: {error & 0xffffffff:#x}"))
        self.environment = self._keep(pointer)
        _call(self.environment, 3, [w.HWND, P], int(self.winId()), _Handler(self._controller, ctypes.c_long).pointer)

    def _controller(self, error, pointer):
        if error or not pointer:
            return self._fail(OSError(f"view: {error & 0xffffffff:#x}"))
        self.controller, web, settings = self._keep(pointer), P(), P()
        _call(self.controller, 25, [P], ctypes.byref(web))
        self.web = web
        _call(web, 3, [P], ctypes.byref(settings))
        for index in (8, 10, 12, 14, 16, 18):  # no dialogs, status bar, developer tools, browser menu, host objects or zoom by keys
            _call(settings, index, [w.BOOL], False)
        _release(settings)
        token = ctypes.c_int64()
        for index, function in ((7, self._going), (34, self._said), (44, self._new_window), (25, self._broke)):
            _call(web, index, [P, P], _Handler(function).pointer, ctypes.byref(token))
        third = P()
        _call(web, 0, [P, P], ctypes.byref(GUID("a0d6df20-3b92-416d-aa0c-437a9c727857")), ctypes.byref(third))
        _call(third, 71, [w.LPCWSTR, w.LPCWSTR, ctypes.c_int], HOST, os.path.abspath(self.folder), 0)
        for host, folder in self.more.items():
            _call(third, 71, [w.LPCWSTR, w.LPCWSTR, ctypes.c_int], host, os.path.abspath(folder), 1)
        _release(third)
        self.fit()
        _call(web, 5, [w.LPCWSTR], f"https://{HOST}/{self.page}")

    def _going(self, _, args):
        if not _string(P(args), 3).startswith(f"https://{HOST}/"):
            _call(P(args), 8, [w.BOOL], True)

    def _new_window(self, _, args):
        _call(P(args), 6, [w.BOOL], True)

    def _broke(self, *_):
        self.failed.emit("the page stopped working")

    def _said(self, _, args):
        if not _string(P(args), 3).startswith(f"https://{HOST}/"):
            return
        data = json.loads(_string(P(args), 4))
        if data == "ready":
            waiting, self.waiting = self.waiting, None
            for d in waiting or ():
                self.send(d)
            self.ready.emit()
        else:
            QTimer.singleShot(0, lambda: self.message.emit(data))  # not inside the engine's own call: a dialog would block it

    def send(self, data):
        if self.waiting is not None:
            self.waiting.append(data)
        elif self.web:
            self._use(self.web, 32, [w.LPCWSTR], json.dumps(data))

    def run(self, script, done=lambda text: None):
        """For tests. done gets the result as JSON."""
        _call(self.web, 29, [w.LPCWSTR, P], script, _Handler(lambda _, text: done(ctypes.wstring_at(text) if text else "null"), ctypes.c_long).pointer)

    def fit(self):
        if self.controller:
            scale = self.devicePixelRatioF()
            if not self._use(self.controller, 6, [w.RECT], w.RECT(0, 0, round(self.width() * scale), round(self.height() * scale))):
                return
            visible = self.hidden or self.isVisible()
            if visible != self.shown:
                self.shown = visible
                self._use(self.controller, 4, [w.BOOL], visible)

    def moved(self):
        if self.controller:
            self._use(self.controller, 23, [])

    def resizeEvent(self, _):
        self.fit()

    def showEvent(self, _):
        self.fit()

    def hideEvent(self, _):
        self.fit()  # a hidden page draws nothing and costs no processor time

    def focusInEvent(self, _):
        if self.controller:
            self._use(self.controller, 12, [ctypes.c_int], 0)

    def close_engine(self):
        """Frees its memory."""
        if self.controller:
            try:
                _call(self.controller, 24, [])
            except OSError:
                pass  # it has died already
            for x in (self.web, self.controller, self.environment):
                _release(x)
        self.web = self.controller = self.environment = None


def _call_add(obj):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(P))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(table[1])(obj)
