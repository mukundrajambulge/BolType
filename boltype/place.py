"""Puts a finished text into the text field the user clicks, when it couldn't go where the dictation began."""
import time

from . import win

WAIT = 30  # seconds for a click; the text is on the clipboard too
QUIET = 0.5  # seconds without a key before the first try


def inside(rect, click, since):
    at, x, y = click
    return at >= since and rect[0] <= x < rect[2] and rect[1] <= y < rect[3]


def nowhere(field, window, since, sleep=time.sleep, mouse=win):
    """After a click during the dictation: does nothing in the front window take text? Only asked of browsers and apps built like them,
    because they say so reliably; letters typed beside their text fields are simply lost."""
    mouse.clicked()
    if mouse.last_click[0] < since or not mouse.like_a_browser(window):
        return False
    for _ in range(4):  # the first answer can come before the page is ready to give one
        if field() or mouse.has_caret():
            return False
        sleep(0.1)
    return True


def place(shown, since, field, typed, busy, write, ask, wait=WAIT, sleep=time.sleep, now=time.monotonic, mouse=win):
    """shown: live words that may still stand in the box where the dictation began. since: clicks from then on count.
    field(shown, select) -> see Context.field. typed(): was a key pressed since the last call? busy(): has a new dictation begun?
    write(field) -> whether the text was written. ask(): tell the user to click. -> how it went."""
    begun = quiet = now()
    asked = False
    mouse.clicked()  # also keeps the place of a click that nobody has looked at yet
    while now() - begun < wait:
        if busy():
            return "new dictation"
        if typed():
            if asked:
                return "key"  # pasted it, or went on typing
            quiet = now()
        mouse.clicked()
        if mouse.buttons_down() or not asked and now() - quiet < QUIET and now() - begun < 5:
            sleep(0.03)
            continue
        window, program, problem = mouse.target()
        got = None
        if window and not problem:
            if program in mouse.TERMINALS:
                if asked and mouse.last_click[0] >= since:
                    got = {"edges": None, "selected": False}
            else:
                got = field(shown, False)
                if got and got["same"] and got["has"]:
                    chosen = field(shown, True)
                    got = chosen if chosen and (chosen["selected"] or asked and inside(chosen["rect"], mouse.last_click, since)) else None
                elif got and not inside(got["rect"], mouse.last_click, since):
                    got = None  # the focus came here by itself, for example with another chat
        if got and not busy() and not typed():
            return "written" if write(got, window, program) else "failed"
        if not asked:
            asked, since = True, now()
            ask()
        sleep(0.05)
    return "no click"
