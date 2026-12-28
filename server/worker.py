"""Runs on the user's own server, started by BolType over SSH; it ends when the connection does. Opens no port, stores no sound or text.
Built with Indic-Transcribe-Flex from Bodhan AI / AI4Bharat (Indic Open Model License v1.0). Base model: Canary-1B-v2 by NVIDIA (CC-BY-4.0).

In:  one line {"n": bytes, "lang": "hi", "roman": false}, then n bytes of 16 kHz 16-bit mono sound.   Out: one line {"text": ...}
     {"n": bytes, "voices": true}: who speaks when, see voices.py"""
import fcntl
import glob
import json
import select
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
os.environ["TRANSCRIBE_LIBRARY"] = glob.glob(os.path.join(HERE, "tc/*/libtranscribe.so"))[0]
out = os.fdopen(os.dup(1), "w", encoding="utf-8")  # the library may print; keep that away from the answers
os.dup2(os.open(os.devnull, os.O_WRONLY), 1)

from one import alone  # noqa: E402

alone("worker")

import numpy as np  # noqa: E402
import transcribe_cpp  # noqa: E402

# transcribe.cpp always asks for the "native script" style. The model file says which codes fill those three slots,
# so they are set just before loading. Mixed: digits, English words in English letters. Roman: everything in English letters.
SLOTS, STYLES = (2101, 2197, 2289), {"mixed": (8, 11, 13), "roman": (9, 10, 13)}
KEYS = (b"noitn_id", b"notimestamp_id", b"nodiarize_id")


def load(style):
    with open("flex.gguf", "r+b") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for at, name, code in zip(SLOTS, KEYS, STYLES[style]):
            f.seek(at - 4 - len(name))
            if f.read(len(name)) != name:
                raise SystemExit("this is not the model file the worker was written for")
            f.seek(at)
            f.write(struct.pack("<I", code))
        f.flush()
        f.seek(0)
        while f.read(1 << 24):  # the library reads the model only while it works: from a slow disk the first words would take half a minute
            pass
        return transcribe_cpp.Model("flex.gguf").session(n_threads=4)


sessions, voices = {}, None


def say(answer):
    out.write(json.dumps(answer, ensure_ascii=False) + "\n")
    out.flush()


say({"ready": True})
while select.select([sys.stdin], [], [], 1200)[0]:  # 20 minutes without a question: the connection may be dead, and the memory is needed
    line = sys.stdin.buffer.readline()
    if not line:
        break
    try:
        ask = json.loads(line)
        sound = np.frombuffer(sys.stdin.buffer.read(ask["n"]), np.int16).astype(np.float32) / 32768
        if ask.get("ack"):  # so the app knows at once whether the line is stuck or the answer just takes time
            say({"got": True})
        if ask.get("voices"):
            if voices is None:
                from voices import Voices
                voices = Voices("voices", 4)
            say({"text": [(int(a), int(b), None if p is None else [round(float(v), 4) for v in p], s) for a, b, p, s in voices.turns(sound)]})
            continue
        style, began = "roman" if ask.get("roman") else "mixed", time.time()
        if style not in sessions:
            sessions[style] = load(style)
        text = sessions[style].run(sound if len(sound) else np.zeros(16000, np.float32), language=ask["lang"]).text.strip()  # no sound: warm up, and keep the model in memory
        if not len(sound):
            text = ""
        say({"text": text, "seconds": round(time.time() - began, 2)})
    except Exception as e:
        say({"error": f"{type(e).__name__}: {e}"})
