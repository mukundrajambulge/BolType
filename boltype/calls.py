"""Notices a call: which programs use a microphone right now (asked from Windows' sound system, no sound is read), and is one of them in a meeting?"""
import ctypes
import os
import re
from ctypes import wintypes as w

from . import win
from .loopback import GUID, _call, _release, ole32

APPS = {"zoom.exe": "Zoom", "ms-teams.exe": "Teams", "teams.exe": "Teams", "webex.exe": "Webex", "ciscocollabhost.exe": "Webex", "whatsapp.exe": "WhatsApp", "whatsapp.root.exe": "WhatsApp",
        "skype.exe": "Skype", "slack.exe": "Slack", "discord.exe": "Discord", "telegram.exe": "Telegram", "signal.exe": "Signal"}
QUICK = {"Google Meet", "Zoom", "Teams", "Webex"}  # the others also record voice messages, so there it waits longer
SITES = ((r"(?:^|\) )Meet\s*[-–—:]|^Google Meet", "Google Meet"), (r"Zoom (?:Meeting|Workplace)|\| Zoom\b", "Zoom"), (r"Microsoft Teams|\| Teams", "Teams"), (r"\bWebex\b", "Webex"), (r"\bWhatsApp\b", "WhatsApp"))


def _program(pid):
    h = win.kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    b, n = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
    ok = win.kernel32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n))
    win.kernel32.CloseHandle(h)
    return os.path.basename(b.value).lower() if ok else ""


def listening():
    """Names of the programs that are recording from any microphone now."""
    out, P = set(), ctypes.c_void_p
    try:
        ole32.CoInitializeEx(None, 0)
    except OSError:
        pass  # already done in another way: works too
    maker, devices = ctypes.c_void_p(), ctypes.c_void_p()
    ole32.CoCreateInstance(ctypes.byref(GUID("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 23, ctypes.byref(GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")), ctypes.byref(maker))
    try:
        _call(maker, 3, [ctypes.c_int, w.DWORD, P], 1, 1, ctypes.byref(devices))  # microphones that are plugged in
        n = ctypes.c_uint()
        _call(devices, 3, [P], ctypes.byref(n))
        for i in range(n.value):
            device, manager, sessions = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            try:
                _call(devices, 4, [ctypes.c_uint, P], i, ctypes.byref(device))
                _call(device, 3, [P, w.DWORD, P, P], ctypes.byref(GUID("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")), 23, None, ctypes.byref(manager))
                _call(manager, 5, [P], ctypes.byref(sessions))
                count = ctypes.c_int()
                _call(sessions, 3, [P], ctypes.byref(count))
                for j in range(count.value):
                    one, two = ctypes.c_void_p(), ctypes.c_void_p()
                    try:
                        _call(sessions, 4, [ctypes.c_int, P], j, ctypes.byref(one))
                        state, pid = ctypes.c_int(), w.DWORD()
                        _call(one, 3, [P], ctypes.byref(state))
                        _call(one, 0, [P, P], ctypes.byref(GUID("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")), ctypes.byref(two))
                        _call(two, 14, [P], ctypes.byref(pid))
                        if state.value == 1 and pid.value not in (0, os.getpid()):
                            out.add(_program(pid.value))
                    except OSError:
                        pass
                    finally:
                        for thing in (two, one):
                            _release(thing)
            except OSError:
                pass
            finally:
                for thing in (sessions, manager, device):
                    _release(thing)
    finally:
        for thing in (devices, maker):
            _release(thing)
    return out - {""}


def titles(programs):
    """Titles of the visible windows of these programs."""
    out = []

    def look(hwnd, _):
        if win.user32.IsWindowVisible(hwnd):
            pid = w.DWORD()
            win.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _program(pid.value) in programs:
                out.append(win.title_of(hwnd))
        return True
    win.user32.EnumWindows(ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)(look), 0)
    return out


def meeting_in(programs, window_titles):
    """-> (name of the meeting service or "", the program)"""
    for p in sorted(programs):
        if p in APPS:
            return APPS[p], p
    for p in sorted(programs & win.BROWSERS):
        for t in window_titles:
            for pattern, name in SITES:
                if re.search(pattern, t):
                    return name, p
    return "", ""
