"""One copy of each program per computer. When a connection breaks, the server can take many minutes to notice, and the
old copy would go on using memory and processor time that the new one needs."""
import os
import signal
import sys
import time


def speaking():
    """The file the worker of this computer locks while it writes down speech."""
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    return f"speaking-{tag if tag.isalnum() else 'all'}.lock"


def alone(name):
    """Ends the copy that the same computer started before. Without a tag (older versions of the app) nothing happens."""
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    if not tag.isalnum():
        return
    path = f"{name}-{tag}.pid"

    def runs(pid):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                words = f.read().decode(errors="replace").split("\0")
            return any(w.endswith(name + ".py") for w in words) and tag in words
        except OSError:
            return False

    try:
        with open(path) as f:
            old = int(f.read())
    except (OSError, ValueError):
        old = 0
    if old and old != os.getpid() and runs(old):
        for sign, seconds in ((signal.SIGINT, 1.5), (signal.SIGKILL, 1)):  # first politely, so that it tidies up
            try:
                os.kill(old, sign)
            except OSError:
                break
            end = time.time() + seconds
            while runs(old) and time.time() < end:
                time.sleep(0.05)
            if not runs(old):
                break
    with open(f"{path}.{os.getpid()}", "w") as f:
        f.write(str(os.getpid()))
    os.replace(f"{path}.{os.getpid()}", path)
