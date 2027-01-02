"""Reads names and code identifiers from the focused text box and title, in memory only."""
import queue
import re
import threading

from . import win
from .core import apply_names, name_form

_SKIP_SPAN = re.compile(r"https?://\S+|www\.\S+|\S+@\S+")
_WORD = re.compile(r"[A-Za-z]+")
_IDENT = re.compile(r"\b(?:[a-z][a-zA-Z0-9]*[A-Z][a-zA-Z0-9]*|[A-Z][a-z]+[A-Z][a-zA-Z0-9]*|[a-zA-Z][a-zA-Z0-9]*_[a-zA-Z0-9_]+)\b")


def _is_word_token(word):
    if len(word) < 4:
        return False
    if word.isupper() and len(word) > 6:
        return False
    has_inner_cap = any(c.isupper() for c in word[1:])
    if has_inner_cap and not word.isupper():
        return True
    return word[0].isupper()


def _passes_name(word, real_word):
    has_inner_cap = any(c.isupper() for c in word[1:])
    if has_inner_cap and not word.isupper():
        return True
    return bool(real_word) and real_word(word.lower()) is False


def names_in(text, real_word=None):
    """Capitalised names, CamelCase words, inner-cap words and 2-3 word groups; nearest to end first, max 60."""
    if not text:
        return []
    masked = _SKIP_SPAN.sub(lambda m: " " * len(m[0]), text)
    tokens = []
    for m in _WORD.finditer(masked):
        w = m[0]
        if _is_word_token(w):
            tokens.append((m.start(), m.end(), w, _passes_name(w, real_word)))
    out, seen = [], set()

    def add(item):
        if item not in seen:
            seen.add(item)
            out.append(item)

    for i in range(len(tokens) - 1, -1, -1):
        if tokens[i][3]:
            add(tokens[i][2])
        if len(out) >= 60:
            break
        parts = [tokens[i][2]]
        has_ok = tokens[i][3]
        end_idx = i
        for j in range(i - 1, max(-1, i - 3), -1):
            gap = masked[tokens[j][1]:tokens[end_idx][0]]
            if not re.fullmatch(r"[ \t]+", gap):
                break
            parts.insert(0, tokens[j][2])
            has_ok = has_ok or tokens[j][3]
            end_idx = j
            if has_ok:
                add(" ".join(parts))
            if len(out) >= 60:
                break
        if len(out) >= 60:
            break
    return out[:60]


def identifiers_in(text):
    """Multi-part code identifiers (camelCase, PascalCase, snake_case) from editor text, nearest to end first."""
    if not text:
        return []
    out, seen = [], set()
    for m in reversed(list(_IDENT.finditer(text))):
        w = m[0]
        if len(w) > 60 or w.startswith("__") or w in seen:
            continue
        parts = [p for p in re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", w).split("_") if p]
        if len(parts) < 2:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= 200:
            break
    return out


class Context:
    """Looks at the focused text box and window title on its own thread, in memory only."""

    def __init__(self, front, log=lambda e: None):
        self.front, self.log = front, log
        self._jobs = queue.Queue()
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._done.set()
        self._gen = 0
        self._names = []
        self._identifiers = []
        self._thread = threading.Thread(target=self._run, daemon=True, name="context")
        self._thread.start()

    def look(self, scan=True):
        try:
            hwnd, pid = self.front()
        except Exception as e:
            self.log(e)
            with self._lock:
                self._gen += 1
                self._names = []
                self._identifiers = []
                self._done.set()
            return
        with self._lock:
            self._gen += 1
            gen = self._gen
            self._names = []
            self._identifiers = []
            self._done.clear()
        ticket = (gen, hwnd, pid)
        if scan:
            self._jobs.put(("look", ticket))
        else:
            self._done.set()
        return ticket

    def _matches(self, ticket, window):
        return ticket and window and ticket[0] == self._gen and ticket[1] == window and self.front() == ticket[1:]

    def identifiers(self, ticket, window, timeout=0.3):
        if not self._matches(ticket, window):
            return []
        self._done.wait(timeout)
        with self._lock:
            return list(self._identifiers) if self._matches(ticket, window) else []

    def spell(self, text, ticket, window, timeout=0.5):
        if not text or not self._matches(ticket, window):
            return text
        done = threading.Event()
        box = [text]
        self._jobs.put(("spell", text, ticket, window, done, box))
        if done.wait(timeout) and self._matches(ticket, window):
            return box[0]
        return text

    def around(self, ticket, window, timeout=0.25, same=False):
        if not self._matches(ticket, window):
            return None
        done, box = threading.Event(), []
        self._jobs.put(("around", ticket, window, done, box, same))
        if done.wait(timeout) and box and self._matches(ticket, window):
            return box[0]
        done.set()

    def keep(self, ticket, window):
        """Remembers the text box that is being written in."""
        if self._matches(ticket, window):
            self._jobs.put(("keep", ticket))

    def back(self, ticket, window, tail, select=False, timeout=0.6):
        """Puts the caret behind `tail` again after a click elsewhere in the same window."""
        if not self._matches(ticket, window):
            return False
        done, box = threading.Event(), []
        self._jobs.put(("back", ticket, window, tail, done, box, select))
        if not done.wait(timeout):
            done.set()  # too late: it must not move the caret any more
        return bool(box)

    def field(self, shown="", select=False, timeout=1.0):
        """The text box that has the focus now, whichever window it is in; see learn.Reader.field. With `select` the `shown` words in it
        are selected, so that typing replaces them. -> None, or that answer with "edges" (the text around the caret) and "selected"."""
        done, box = threading.Event(), []
        self._jobs.put(("field", shown, select, done, box))
        if not done.wait(timeout):
            done.set()
        return box[0] if box else None

    def nonword(self, text):
        done, box = threading.Event(), []
        self._jobs.put(("nonword", text, done, box))
        return done.wait(0.15) and bool(box) and box[0]

    def _run(self):
        reader = None
        while True:
            job = self._jobs.get()
            if job[0] == "nonword":
                _, text, done, box = job
                try:
                    if reader is None:
                        from .learn import Reader
                        reader = Reader()
                    box.append(any(reader.real_word(word) is False for word in name_form(text).split()))
                except Exception as e:
                    self.log(e)
                finally:
                    done.set()
                continue
            if job[0] in ("keep", "back"):
                try:
                    if reader is None:
                        from .learn import Reader
                        reader = Reader()
                    if job[0] == "keep":
                        reader.keep(job[1][2])
                    elif not job[4].is_set() and self._matches(job[1], job[2]) and reader.back(job[1][2], job[3], job[6]):
                        job[5].append(True)
                except Exception as e:
                    self.log(e)
                finally:
                    if job[0] == "back":
                        job[4].set()
                continue
            if job[0] == "field":
                _, shown, select, done, box = job
                try:
                    if reader is None:
                        from .learn import Reader
                        reader = Reader()
                    pid = self.front()[1]
                    got = None if done.is_set() else reader.field(pid, shown)
                    if got:
                        got["selected"] = bool(select and got["has"] and not done.is_set() and reader.back(pid, shown, True))
                        edges = reader.around(pid, self.log)
                        got["edges"] = edges and (*edges, [])
                        box.append(got)
                except Exception as e:
                    self.log(e)
                finally:
                    done.set()
                continue
            if job[0] == "around":
                _, ticket, window, done, box, same = job
                try:
                    if not done.is_set() and self._matches(ticket, window):
                        if reader is None:
                            from .learn import Reader
                            reader = Reader()
                        edges = reader.around(ticket[2], self.log, same)
                        if edges is not None and self._matches(ticket, window):
                            box.append((*edges, list(self._names)))
                except Exception as e:
                    self.log(e)
                finally:
                    done.set()
                continue
            if job[0] == "spell":
                _, text, ticket, window, done, box = job
                try:
                    with self._lock:
                        names = list(self._names) if self._matches(ticket, window) else []
                    if names:
                        box[0] = apply_names(names, text, reader.real_word)
                except Exception as e:
                    self.log(e)
                finally:
                    done.set()
                continue
            _, ticket = job
            gen, hwnd, pid = ticket
            try:
                if reader is None:
                    from .learn import Reader
                    reader = Reader()
                found, idents = [], []
                if pid and self._matches(ticket, hwnd):
                    box = reader.read(pid) or ""
                    if self._matches(ticket, hwnd):
                        title = win.title_of(hwnd) or ""
                        full = box + ("\n" + title if title else "")
                        found = names_in(full, reader.real_word)
                        idents = identifiers_in(box)
                with self._lock:
                    if gen == self._gen:
                        self._names = found
                        self._identifiers = idents
                        self._done.set()
            except Exception as e:
                self.log(e)
                with self._lock:
                    if gen == self._gen:
                        self._names = []
                        self._identifiers = []
                        self._done.set()
