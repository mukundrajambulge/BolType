"""Learns from your corrections: after a dictation it looks at the same text box again, and remembers names and words you changed.
Only the text around the cursor is read, only in the box BolType just typed into, never in password boxes. It stays in memory on this PC."""
import ctypes
import ctypes.wintypes as w
import difflib
import re
import threading
import time

from . import win
from .core import _distance, name_form, sound_key
from .loopback import GUID, _call, _release, ole32

oleaut32 = ctypes.OleDLL("oleaut32")
oleaut32.SysFreeString.argtypes, oleaut32.SysFreeString.restype = [ctypes.c_void_p], None
oleaut32.SysStringLen.argtypes, oleaut32.SysStringLen.restype = [ctypes.c_void_p], w.UINT
alloc = ctypes.WinDLL("oleaut32").SysAllocString  # OleDLL would take the address for an error
alloc.argtypes, alloc.restype = [w.LPCWSTR], ctypes.c_void_p
P = ctypes.c_void_p
WORD = r"[\w\u0900-\u097F]+(?:['’.-][\w\u0900-\u097F]+)*"


def words(text):
    return re.findall(WORD, text)


def fixes(typed, before, after, guesses=()):
    """What did the user change in the typed words? before, after: the text box right after typing and now.
    -> [(heard, written)]: one to three words that were replaced by similar sounding ones; None: the typed text isn't there any more."""
    t, b, a = words(typed), words(before), words(after)
    at = next((i for i in range(len(b) - len(t), -1, -1) if b[i:i + len(t)] == t), None)
    if at is None or not t:
        return None
    ops = difflib.SequenceMatcher(None, b, a, autojunk=False).get_opcodes()
    kept = sum(max(0, min(i2, at + len(t)) - max(i1, at)) for op, i1, i2, _, _ in ops if op == "equal")
    reversed_guesses = {(name_form(name), name_form(heard)) for heard, name in guesses}
    out = []
    for op, i1, i2, j1, j2 in ops:
        if op != "replace" or i1 < at or i2 > at + len(t) or i2 - i1 > 3 or j2 - j1 > 3:
            continue
        old, new = b[i1:i2], a[j1:j2]
        pair = (" ".join(old), " ".join(new))
        if tuple(map(name_form, pair)) in reversed_guesses:
            out.append(pair)
            continue
        pairs = list(zip(old, new)) if len(old) == len(new) and all(map(alike, old, new)) else [pair]
        for o, n in pairs:
            if (name_form(o), name_form(n)) in reversed_guesses:
                out.append((o, n))
            elif o != n and alike(o, n) and not (o.lower() == n.lower() and (i1 == 0 or n.islower())):
                out.append((o, n))
    return out if out and kept + 3 >= len(t) * 0.4 or kept >= len(t) * 0.4 else None


def alike(a, b):
    """Close enough to be the same word heard wrongly, and not just another form of it (go, goes; गाव, गावात)."""
    if len(b) < 3 or not re.search(r"[^\W\d_]", b) or re.search(r"\d", a + b) and a.lower() != b.lower():
        return False
    x, y = ("".join(map(sound_key, words(s))) for s in (a, b))
    if not x or not y:
        return False
    if b == b.lower() and " " not in a + b and (a.lower().startswith(b) or b.startswith(a.lower())) and abs(len(a) - len(b)) <= 3:
        return False
    return _distance(x, y) <= max(1, 0.5 * max(len(x), len(y)))


def judge(heard, written, real_word, seen):
    """-> "learn": from now on always write it so; "ask": show it as a suggestion.
    real_word(word): True, False or None (can't tell); seen: how often the user made this same fix, this time included."""
    joined = lambda s: re.sub(r"[\s'’.-]", "", s).lower()
    if " " in heard and joined(heard) == joined(written):
        return "learn"  # git hub -> GitHub
    known = [real_word(x) for x in words(heard)]
    if known and all(k is False for k in known):
        return "learn"
    return "learn" if None in known and True not in known and seen >= 2 else "ask"


class Reader:
    """Use it from one thread only."""

    def __init__(self):
        ole32.CoInitializeEx(None, 0)
        self.ui, self.spell = P(), P()
        ole32.CoCreateInstance(ctypes.byref(GUID("ff48dba4-60ef-4201-aa87-54103eef594e")), None, 1, ctypes.byref(GUID("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")), ctypes.byref(self.ui))
        factory = P()
        try:
            ole32.CoCreateInstance(ctypes.byref(GUID("7ab36653-1796-484b-bdfa-e74f1db7c1dc")), None, 1, ctypes.byref(GUID("8e018a9d-2415-4677-bf08-794ea61f94bb")), ctypes.byref(factory))
            _call(factory, 5, [w.LPCWSTR, P], "en-US", ctypes.byref(self.spell))
        except OSError:
            self.spell = P()
        finally:
            _release(factory)

    def real_word(self, word):
        if not self.spell or not word.isascii():
            return None
        errors, first = P(), P()
        try:
            for form in {word, word.lower()}:
                _call(self.spell, 4, [w.LPCWSTR, P], form, ctypes.byref(errors))
                _call(errors, 3, [P], ctypes.byref(first))
                wrong = bool(first)
                _release(first); _release(errors)
                errors, first = P(), P()
                if not wrong:
                    return True
            return False
        except OSError:
            return None

    def _text(self, obj, index, *args):
        s = P()
        _call(obj, index, [ctypes.c_int] * len(args) + [P], *args, ctypes.byref(s))
        if not s:
            return ""
        text = ctypes.wstring_at(s, oleaut32.SysStringLen(s))
        oleaut32.SysFreeString(s)
        return text

    def read(self, pid):
        """The text around the cursor in the focused box of that program, or None."""
        box, secret, owner, pattern, ranges, part = P(), w.BOOL(), ctypes.c_int(), P(), P(), P()
        try:
            _call(self.ui, 8, [P], ctypes.byref(box))
            _call(box, 35, [P], ctypes.byref(secret))
            _call(box, 20, [P], ctypes.byref(owner))
            if secret.value or owner.value != pid:
                return None
            _call(box, 14, [ctypes.c_int, P, P], 10014, ctypes.byref(GUID("32eba289-3583-42c9-9c59-3b6d9a1e9b6a")), ctypes.byref(pattern))
            if pattern:
                try:
                    _call(pattern, 5, [P], ctypes.byref(ranges))
                    _call(ranges, 4, [ctypes.c_int, P], 0, ctypes.byref(part))
                    moved = ctypes.c_int()
                    for end, by in ((0, -3000), (1, 1500)):
                        _call(part, 14, [ctypes.c_int, ctypes.c_int, ctypes.c_int, P], end, 0, by, ctypes.byref(moved))
                except OSError:
                    _release(part); part = P()
                    _call(pattern, 7, [P], ctypes.byref(part))
                return self._text(part, 12, 20000)
            _call(box, 14, [ctypes.c_int, P, P], 10002, ctypes.byref(GUID("a94cd8b1-0844-4cd6-9d2d-640537ab39e9")), ctypes.byref(pattern))
            return self._text(pattern, 4)[-20000:] if pattern else None
        except (OSError, ValueError):
            return None
        finally:
            for x in (part, ranges, pattern, box):
                _release(x)

    def keep(self, pid):
        """Remembers the focused text box, for back()."""
        box, secret, owner = P(), w.BOOL(), ctypes.c_int()
        _release(getattr(self, "kept", None))
        self.kept = None
        try:
            _call(self.ui, 8, [P], ctypes.byref(box))
            _call(box, 35, [P], ctypes.byref(secret))
            _call(box, 20, [P], ctypes.byref(owner))
            if not secret.value and owner.value == pid:
                self.kept, box = box, P()
        except (OSError, ValueError):
            pass
        finally:
            _release(box)

    def back(self, pid, tail, select=False):
        """Puts the caret behind `tail` (or selects it) in the remembered box, unless the user went on to another text box. -> whether it was tried"""
        kept, tail = getattr(self, "kept", None), tail if select else tail.strip()
        if not kept or not tail:
            return False
        box, pattern, whole, found, name = P(), P(), P(), P(), None
        same, kind, owner = w.BOOL(), ctypes.c_int(), ctypes.c_int()
        try:
            _call(self.ui, 8, [P], ctypes.byref(box))
            _call(box, 20, [P], ctypes.byref(owner))
            _call(self.ui, 3, [P, P, P], box, kept, ctypes.byref(same))
            _call(box, 21, [P], ctypes.byref(kind))
            if owner.value != pid or not same.value and kind.value == 50004:  # an edit box
                return False
            _call(kept, 14, [ctypes.c_int, P, P], 10014, ctypes.byref(GUID("32eba289-3583-42c9-9c59-3b6d9a1e9b6a")), ctypes.byref(pattern))
            if not pattern:
                return False
            _call(pattern, 7, [P], ctypes.byref(whole))
            name = P(alloc(tail))
            _call(whole, 8, [P, w.BOOL, w.BOOL, P], name, True, False, ctypes.byref(found))
            if not found:
                return False
            if not same.value:
                _call(kept, 3, [])
            if not select:
                _call(found, 15, [ctypes.c_int, P, ctypes.c_int], 0, found, 1)
            _call(found, 16, [])
            return True
        except (OSError, ValueError):
            return False
        finally:
            if name:
                oleaut32.SysFreeString(name)
            for x in (found, whole, pattern, box):
                _release(x)

    def field(self, pid, shown=""):
        """Is the focus in a box of that program that takes text? -> None or {"rect": where it is, "same": it is the remembered box,
        "has": `shown` is still written in it}. Never a password box."""
        box, pattern, whole, found, name = P(), P(), P(), P(), None
        secret, fixed, same, kind, owner, rect = w.BOOL(), w.BOOL(True), w.BOOL(), ctypes.c_int(), ctypes.c_int(), w.RECT()
        try:
            _call(self.ui, 8, [P], ctypes.byref(box))
            _call(box, 35, [P], ctypes.byref(secret))
            _call(box, 20, [P], ctypes.byref(owner))
            _call(box, 21, [P], ctypes.byref(kind))
            if secret.value or owner.value != pid:
                return None
            _call(box, 14, [ctypes.c_int, P, P], 10002, ctypes.byref(GUID("a94cd8b1-0844-4cd6-9d2d-640537ab39e9")), ctypes.byref(pattern))
            if pattern:
                _call(pattern, 5, [P], ctypes.byref(fixed))
                _release(pattern); pattern = P()
                takes = not fixed.value and kind.value in (50004, 50025, 50026, 50030)  # edit box, custom, group, document
            else:
                takes = kind.value == 50004
            _call(box, 14, [ctypes.c_int, P, P], 10014, ctypes.byref(GUID("32eba289-3583-42c9-9c59-3b6d9a1e9b6a")), ctypes.byref(pattern))
            if not takes and not (pattern and kind.value == 50030 and win.has_caret()):  # Word and its like
                return None
            _call(box, 43, [P], ctypes.byref(rect))
            if getattr(self, "kept", None):
                _call(self.ui, 3, [P, P, P], box, self.kept, ctypes.byref(same))
            if same.value and shown and pattern:
                _call(pattern, 7, [P], ctypes.byref(whole))
                name = P(alloc(shown.strip()[-40:]))
                _call(whole, 8, [P, w.BOOL, w.BOOL, P], name, True, False, ctypes.byref(found))
            return {"rect": (rect.left, rect.top, rect.right, rect.bottom), "same": bool(same.value), "has": bool(found)}
        except (OSError, ValueError):
            return None
        finally:
            if name:
                oleaut32.SysFreeString(name)
            for x in (found, whole, pattern, box):
                _release(x)

    def around(self, pid, log=lambda e: None, same=False):
        """Up to 200 characters on either side of one caret or selection."""
        box, pattern, ranges, left, right = P(), P(), P(), P(), P()
        secret, owner, length, compared, moved = w.BOOL(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        try:
            _call(self.ui, 8, [P], ctypes.byref(box))
            _call(box, 35, [P], ctypes.byref(secret))
            _call(box, 20, [P], ctypes.byref(owner))
            if secret.value or owner.value != pid:
                return None
            if same and getattr(self, "kept", None):  # the letters before the caret may belong to another box
                _call(self.ui, 3, [P, P, P], box, self.kept, ctypes.byref(compared))
                if not compared.value:
                    return None
            _call(box, 14, [ctypes.c_int, P, P], 10014, ctypes.byref(GUID("32eba289-3583-42c9-9c59-3b6d9a1e9b6a")), ctypes.byref(pattern))
            if not pattern:
                return None
            _call(pattern, 5, [P], ctypes.byref(ranges))
            if not ranges:
                return None
            _call(ranges, 3, [P], ctypes.byref(length))
            if length.value != 1:
                return None
            _call(ranges, 4, [ctypes.c_int, P], 0, ctypes.byref(left))
            if not left:
                return None
            _call(left, 3, [P], ctypes.byref(right))
            if not right:
                return None
            _call(left, 5, [ctypes.c_int, P, ctypes.c_int, P], 0, right, 1, ctypes.byref(compared))
            if compared.value > 0:
                return None
            if compared.value < 0:
                _call(left, 15, [ctypes.c_int, P, ctypes.c_int], 1, left, 0)
                _call(right, 15, [ctypes.c_int, P, ctypes.c_int], 0, right, 1)
            _call(left, 14, [ctypes.c_int, ctypes.c_int, ctypes.c_int, P], 0, 0, -200, ctypes.byref(moved))
            _call(right, 14, [ctypes.c_int, ctypes.c_int, ctypes.c_int, P], 1, 0, 200, ctypes.byref(moved))
            return self._text(left, 12, -1)[-200:], self._text(right, 12, -1)[:200]
        except (OSError, ValueError) as e:
            log(e)
            return None
        finally:
            for x in (right, left, ranges, pattern, box):
                _release(x)


class Learner:
    """watch() after each dictation; found(heard, written, reader) is called from its thread for each fix."""
    EVERY, LONGEST = 1.2, 90

    def __init__(self, front, touched, found, log, undone=None):
        """front(): (window, process number) in front; touched(): was a key pressed since the dictation."""
        self.front, self.touched, self.found, self.log = front, touched, found, log
        self.undone = undone
        self.lock, self.news, self.job = threading.Condition(), 0, None
        self.readable = None  # for tests: could the last text be read back?
        threading.Thread(target=self._run, daemon=True, name="learner").start()

    def watch(self, text, guesses=()):
        with self.lock:
            self.job, self.news = (text, *self.front(), guesses), self.news + 1
            self.lock.notify()

    def _run(self):
        reader, done = None, 0
        while True:
            with self.lock:
                while self.news == done:
                    self.lock.wait()
                done, job = self.news, self.job
            try:
                reader = reader or Reader()
                self._follow(reader, done, *job)
            except Exception as e:
                self.log(e)

    def _follow(self, reader, mine, typed, window, pid, guesses=()):
        before, began = None, time.time()
        while time.time() - began < 3 and self.news == mine and self.front()[0] == window:
            text = reader.read(pid)
            if text and " ".join(words(typed)) in " ".join(words(text)):
                before = text
                break
            time.sleep(0.3)  # slow apps, and browsers that only now switch this service on
        self.readable = before is not None
        if before is None:
            return
        last = good = None
        while time.time() - began < self.LONGEST and self.news == mine and self.front()[0] == window:
            time.sleep(self.EVERY)
            if not self.touched():
                continue
            text = reader.read(pid)
            if text is not None and text == last:  # not in the middle of a word
                got = fixes(typed, before, text, guesses)
                if got is not None:  # None: sent or deleted; the last fixes still count
                    good = got
            last = text
        reversed_guesses = {(name_form(name), name_form(heard)): [heard, name] for heard, name in guesses}
        for heard, written in good or ():
            undone = reversed_guesses.get((name_form(heard), name_form(written)))
            if undone and self.undone:
                self.undone(undone)
            else:
                self.found(heard, written, reader)
