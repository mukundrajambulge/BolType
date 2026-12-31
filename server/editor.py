"""Runs on the user's own server, started by BolType over SSH; it ends when the connection does. Opens no port, stores no text.
Gemma 4 E2B by Google (Apache License 2.0), run by llama.cpp (MIT License) behind a socket file only this user can open.

In:  one line {"messages": [...], "max": 200}.   Out: one line {"text": ...}"""
import ctypes
import fcntl
import http.client
import json
import select
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from one import alone, speaking

os.chdir(os.path.dirname(os.path.abspath(__file__)))
os.umask(0o077)
alone("editor")
os.nice(10)  # speech comes first, see give_way()
SOCK = os.path.abspath(f"editor-{os.getpid()}.sock")


class Local(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(400)
        self.sock.connect(SOCK)


def ask(path, body=None):
    c = Local("local")
    c.request("POST" if body else "GET", path, json.dumps(body) if body else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    got = json.loads(r.read())
    c.close()
    return r.status, got


def say(answer):
    print(json.dumps(answer), flush=True)


libc = ctypes.CDLL(None)
model = subprocess.Popen(["llama/llama-b13710/llama-server", "-m", "gemma.gguf", "--host", SOCK, "-t", "4", "-c", "8192", "-np", "1", "--reasoning", "off", "--no-webui"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=lambda: libc.prctl(1, signal.SIGKILL))  # never outlives this program
working = threading.Event()


def give_way():
    """While the worker writes down speech, this model stands still: side by side both take up to three times as long, and somebody waits
    for the speech. The system frees the worker's lock when it ends, however it ends, so the model never stays asleep."""
    with open(speaking(), "a") as f:
        while working.wait():
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                model.send_signal(signal.SIGSTOP)
                try:
                    fcntl.flock(f, fcntl.LOCK_SH)
                finally:
                    model.send_signal(signal.SIGCONT)
            fcntl.flock(f, fcntl.LOCK_UN)
            time.sleep(0.02)


threading.Thread(target=give_way, daemon=True).start()
working.set()
try:
    while True:
        if model.poll() is not None:
            raise SystemExit(1)
        try:
            if ask("/health")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.2)
    working.clear()
    say({"ready": True})
    while select.select([sys.stdin], [], [], 1200)[0]:  # 20 minutes without a question: the connection may be dead, and the memory is needed
        line = sys.stdin.buffer.readline()
        if not line:
            break
        try:
            working.set()
            q = json.loads(line)
            status, r = ask("/v1/chat/completions", {"messages": q["messages"], "max_tokens": q["max"], "temperature": 0, "cache_prompt": True})
            done = status == 200 and r["choices"][0]["finish_reason"] == "stop"  # not cut off in the middle
            say({"text": r["choices"][0]["message"]["content"].strip()} if done else {"error": "no complete answer"})
        except Exception as e:
            say({"error": f"{type(e).__name__}: {e}"})
        working.clear()
except KeyboardInterrupt:  # a newer copy takes over
    pass
finally:
    model.kill()
    if os.path.exists(SOCK):
        os.remove(SOCK)
