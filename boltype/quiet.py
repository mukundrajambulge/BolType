"""Mutes other programs while dictating and restores only what BolType muted."""
import ctypes
import ctypes.wintypes as w
import json
import os
import queue
import threading
import time

from .loopback import GUID, _call, _release, ole32

CLSID_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
IID_ENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"
IID_SESSION_MGR2 = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
IID_SESSION_CTRL2 = "bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"
IID_SIMPLE_VOLUME = "87CE5498-68D6-44E5-9215-6DA47EF883D8"
E_RENDER, DEVICE_STATE_ACTIVE, CLSCTX_ALL, ACTIVE = 0, 1, 23, 1
MAX_AGE = 7 * 86400
RETRY_EVERY, RETRY_LIMIT = 1, 5


class _Session:
    """One Windows audio session with a releasable ISimpleAudioVolume pointer."""

    def __init__(self, sid, muted, active, pid, vol, app=""):
        self.id, self.muted, self.active, self.pid, self._vol, self.app = sid, muted, active, pid, vol, app

    def mute(self, on):
        _call(self._vol, 5, [w.BOOL, ctypes.c_void_p], bool(on), None)

    def close(self):
        _release(self._vol)
        self._vol = ctypes.c_void_p()


def _windows_sessions():
    """All non-system render sessions across all active output devices."""
    P = ctypes.c_void_p
    maker, devices = P(), P()
    out = []
    try:
        ole32.CoCreateInstance(ctypes.byref(GUID(CLSID_ENUMERATOR)), None, CLSCTX_ALL, ctypes.byref(GUID(IID_ENUMERATOR)), ctypes.byref(maker))
        _call(maker, 3, [ctypes.c_int, w.DWORD, P], E_RENDER, DEVICE_STATE_ACTIVE, ctypes.byref(devices))
        dev_count = ctypes.c_uint()
        _call(devices, 3, [P], ctypes.byref(dev_count))  # IMMDeviceCollection::GetCount
        for d in range(dev_count.value):
            device, mgr, enum = P(), P(), P()
            try:
                _call(devices, 4, [ctypes.c_uint, P], d, ctypes.byref(device))  # IMMDeviceCollection::Item
                _call(device, 3, [P, w.DWORD, P, P], ctypes.byref(GUID(IID_SESSION_MGR2)), CLSCTX_ALL, None, ctypes.byref(mgr))
                _call(mgr, 5, [P], ctypes.byref(enum))  # IAudioSessionManager2::GetSessionEnumerator
                count = ctypes.c_int()
                _call(enum, 3, [P], ctypes.byref(count))  # IAudioSessionEnumerator::GetCount
                for i in range(count.value):
                    ctrl, ctrl2, vol = P(), P(), P()
                    try:
                        _call(enum, 4, [ctypes.c_int, P], i, ctypes.byref(ctrl))  # GetSession
                        _call(ctrl, 0, [P, P], ctypes.byref(GUID(IID_SESSION_CTRL2)), ctypes.byref(ctrl2))
                        if _call(ctrl2, 15, []) == 0:  # IsSystemSoundsSession: S_OK means system sounds
                            continue
                        state, pid, muted, raw_id, raw_app = ctypes.c_int(), w.DWORD(), w.BOOL(), P(), P()
                        _call(ctrl2, 3, [P], ctypes.byref(state))  # GetState
                        _call(ctrl2, 14, [P], ctypes.byref(pid))  # GetProcessId
                        _call(ctrl2, 13, [P], ctypes.byref(raw_id))  # GetSessionInstanceIdentifier
                        try:
                            sid = ctypes.wstring_at(raw_id) if raw_id else ""
                        finally:
                            if raw_id:
                                ole32.CoTaskMemFree(raw_id)
                        if not sid:
                            continue
                        app = ""
                        try:
                            _call(ctrl2, 12, [P], ctypes.byref(raw_app))  # GetSessionIdentifier
                            app = ctypes.wstring_at(raw_app) if raw_app else ""
                        except OSError:
                            pass
                        finally:
                            if raw_app:
                                ole32.CoTaskMemFree(raw_app)
                        _call(ctrl, 0, [P, P], ctypes.byref(GUID(IID_SIMPLE_VOLUME)), ctypes.byref(vol))
                        _call(vol, 6, [P], ctypes.byref(muted))  # ISimpleAudioVolume::GetMute
                        out.append(_Session(sid, bool(muted.value), state.value == ACTIVE, int(pid.value), vol, app))
                        vol = P()  # owned by _Session now
                    except OSError:
                        continue
                    finally:
                        for obj in (vol, ctrl2, ctrl):
                            _release(obj)
            except OSError:
                continue
            finally:
                for obj in (enum, mgr, device):
                    _release(obj)
    finally:
        for obj in (devices, maker):
            _release(obj)
    return out


class Quiet:
    """Runs mute/unmute on one worker thread so UI and recording start never wait."""

    def __init__(self, path, log=lambda e: None, sessions=None, pid=None, busy=None):
        self.path, self.log = path, log
        self._get_sessions = sessions or _windows_sessions
        self._busy = busy
        self.pid = os.getpid() if pid is None else pid
        self.muted = {}       # {sid: {"app": app, "at": ts}} for current hush
        self._leftovers = {}  # {sid: {"app": app, "at": ts}} from earlier hush/crash
        self._retries = {}    # {sid that failed: (next try, tries left, leftover ids)}
        self._hushed = False
        self._jobs = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True, name="quiet")
        if self._read():  # crashed while something was muted: restore first
            self._jobs.put("back")
        self._thread.start()

    def hush(self):
        self._jobs.put("hush")

    def back(self):
        self._jobs.put("back")

    def close(self, timeout=2):
        self._jobs.put("back")
        self._jobs.put(None)
        self._thread.join(timeout)

    def _run(self):
        com = False
        try:
            ole32.CoInitializeEx(None, 0)
            com = True
        except Exception:
            pass
        try:
            while True:
                try:
                    if self._retries:
                        due = min(entry[0] for entry in self._retries.values())
                        job = self._jobs.get(timeout=max(0, due - time.monotonic()))
                    else:
                        job = self._jobs.get()
                except queue.Empty:
                    try:
                        self._retry_due()
                    except Exception as e:
                        self.log(e)
                    continue
                try:
                    if job is None:
                        break
                    if job == "hush":
                        self._do_hush()
                    elif job == "back":
                        self._do_back()
                except Exception as e:
                    self.log(e)
                finally:
                    self._jobs.task_done()
        finally:
            if com:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass

    def _sessions(self):
        return self._get_sessions()

    @staticmethod
    def _close_sessions(items):
        for s in items:
            close = getattr(s, "close", None)
            if close:
                close()

    def _restore(self, pending, items, only=None):
        now = time.time()
        remaining = {sid: info for sid, info in pending.items() if now - info["at"] <= MAX_AGE}
        present_ids = {s.id for s in items if s.id}
        failed = {}
        for s in items:
            if not remaining:
                break
            if only is not None:
                hits = [eid for eid in only.get(s.id, ()) if eid in remaining]
            elif s.id in remaining:
                hits = [s.id]
            else:
                app = getattr(s, "app", "")
                hits = [eid for eid, info in remaining.items() if app and info["app"] == app and eid not in present_ids]
            if not hits:
                continue
            try:
                s.mute(False)
            except Exception as e:
                self.log(e)
                failed[s.id] = hits
                continue
            for eid in hits:
                remaining.pop(eid, None)
        return remaining, failed

    def _track_retries(self, failed):
        now = time.monotonic()
        self._retries = {sid: (*self._retries.get(sid, (now + RETRY_EVERY, RETRY_LIMIT))[:2], hits)
                         for sid, hits in failed.items() if any(eid in self._leftovers for eid in hits)}

    def _retry_due(self):
        now = time.monotonic()
        due = {sid: hits for sid, (at, _, hits) in self._retries.items() if at <= now}
        if not due:
            return
        for sid, hits in due.items():
            _, left, _ = self._retries.pop(sid)
            if left > 1:
                self._retries[sid] = (now + RETRY_EVERY, left - 1, hits)
        items = self._sessions()
        try:
            remaining, failed = self._restore(self._leftovers, items, only=due)
        finally:
            self._close_sessions(items)
        for sid in due.keys() - failed.keys():
            self._retries.pop(sid, None)
        changed = remaining != self._leftovers
        self._leftovers = remaining
        if changed:
            self._save_or_remove({**remaining, **self.muted})

    def _save_or_remove(self, entries):
        if entries:
            self._write(entries)
        else:
            self._remove()

    def _do_hush(self):
        if self._hushed:
            return
        items = None
        try:
            if self._leftovers:
                items = self._sessions()
                remaining, failed = self._restore(self._leftovers, items)
                changed = remaining != self._leftovers
                self._leftovers = remaining
                self._track_retries(failed)
                if changed:
                    self._save_or_remove(self._leftovers)
            if self._busy is not None:
                try:
                    if self._busy():
                        return
                except Exception as e:
                    self.log(e)
                    return
            if items is None:
                items = self._sessions()
            pick = [s for s in items if s.active and not s.muted and s.pid != self.pid and s.id]
            if not pick:
                return
            now = time.time()
            new = {s.id: {"app": getattr(s, "app", ""), "at": now} for s in pick}
            self._write({**self._leftovers, **new})  # saved before muting, so a crash can restore them
            self.muted = new
            self._hushed = True
            for s in pick:
                try:
                    s.mute(True)
                except Exception as e:
                    self.log(e)
        finally:
            if items is not None:
                self._close_sessions(items)

    def _do_back(self):
        pending = {**self._leftovers, **self.muted}
        if not pending and not os.path.exists(self.path):
            return
        items = self._sessions()
        try:
            remaining, failed = self._restore(pending, items)
        finally:
            self._close_sessions(items)
        self.muted = {}
        self._hushed = False
        self._leftovers = remaining
        self._track_retries(failed)
        self._save_or_remove(remaining)

    def _read(self):
        try:
            if not os.path.exists(self.path):
                return False
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            now = time.time()
            found = {}
            if isinstance(data, list):
                for x in data:
                    if isinstance(x, str) and x:
                        found[x] = {"app": "", "at": now}
            elif isinstance(data, dict):
                for sid, val in data.items():
                    if not isinstance(sid, str) or not sid:
                        continue
                    if isinstance(val, str):
                        found[sid] = {"app": val, "at": now}
                    elif isinstance(val, dict):
                        app = val.get("app", "")
                        at = val.get("at", now)
                        if not isinstance(app, str):
                            app = ""
                        if not isinstance(at, (int, float)):
                            at = now
                        if now - at <= MAX_AGE:
                            found[sid] = {"app": app, "at": float(at)}
            self._leftovers = found
            return bool(self._leftovers) or os.path.exists(self.path)
        except (OSError, ValueError) as e:
            self.log(e)
            return False

    def _write(self, entries):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(self.path + ".new", "w", encoding="utf-8") as f:
            json.dump(entries, f)
        os.replace(self.path + ".new", self.path)

    def _remove(self):
        try:
            if os.path.exists(self.path):
                os.remove(self.path)
        except OSError as e:
            self.log(e)
