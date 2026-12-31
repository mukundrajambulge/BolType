"""Runs on the user's own server, started by BolType over SSH; it ends when the connection does. Opens no port, stores no sound or text.
Built with Indic-Transcribe-Flex from Bodhan AI / AI4Bharat (Indic Open Model License v1.0). Base model: Canary-1B-v2 by NVIDIA (CC-BY-4.0).

In:  one line {"n": bytes, "lang": "hi", "roman": false}, then n bytes of 16 kHz 16-bit mono sound.   Out: one line {"text": ...}
     {"n": bytes, "voices": true}: who speaks when, see voices.py
     {"more": key, "at": sample, "scale": loudest, "n": bytes}: a dictation while it is spoken. No answer.
     {"key": key, "from": sample, "to": sample, "gain": 1.0, "lang": "hi"}: write down that part of it. Out: {"got": is it all here?}, then the text."""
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

from one import alone, speaking  # noqa: E402

alone("worker")
first = open(speaking(), "a")  # locked while this program works: the grammar model waits then, see editor.py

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


def take(n):
    """Straight from the line: a buffer would hide what has already arrived from select()."""
    got = bytearray()
    while len(got) < n:
        some = os.read(0, n - len(got))
        if not some:
            raise SystemExit
        got += some
    return bytes(got)


def question():
    line = bytearray()
    while not line.endswith(b"\n"):
        line += take(1)
    return json.loads(line)


sessions, voices = {}, None
KEEP = 120 * 16000  # samples


def say(answer):
    out.write(json.dumps(answer, ensure_ascii=False) + "\n")
    out.flush()



def lost(text):
    return "REDACTED" in text or not any(c.isalnum() for c in text)


def write_down(run, sound):
    """Sometimes the model says "REDACTED", nothing, or one word for ever. Without its first moment, often half a word, the same sound is mostly understood."""
    text, problem = "", None
    for start in (0, 4800):
        try:
            text = run(sound[start:]).strip()
            problem = None
        except Exception as e:
            if type(e).__name__ != "OutputRepetition":
                raise
            problem = e
            continue
        if not lost(text) or len(sound) < 9600:
            break
    if problem and not text:
        raise problem
    return text


class Spoken:
    """The dictation that is being spoken now, in memory only."""
    key, first, end, parts = None, 0, 0, []

    def more(self, key, at, sound):
        if key != self.key or at != self.end:
            self.key, self.first, self.end, self.parts = key, at, at, []
        self.parts.append(sound)
        self.end += len(sound)
        while self.end - self.first - len(self.parts[0]) > KEEP:
            self.first += len(self.parts.pop(0))

    def part(self, key, start, end):
        if key != self.key or not self.first <= start < end <= self.end:
            return None
        return np.concatenate(self.parts)[start - self.first:end - self.first]


spoken = Spoken()
say({"ready": True})
while select.select([0], [], [], 1200)[0]:  # 20 minutes without a question: the connection may be dead, and the memory is needed
    try:
        ask = question()
        sound = np.frombuffer(take(ask["n"]), np.int16).astype(np.float32) / 32768
        if "more" in ask:
            spoken.more(ask["more"], ask["at"], sound * ask["scale"])
            continue
        if "key" in ask:
            sound = spoken.part(ask["key"], ask["from"], ask["to"])
            say({"got": sound is not None})
            if sound is None:
                continue
            sound = np.clip(sound * ask["gain"], -1, 1)
        if ask.get("ack"):  # so the app knows at once whether the line is stuck or the answer just takes time
            say({"got": True})
        if ask.get("voices"):
            if voices is None:
                from voices import Voices
                voices = Voices("voices", 4)
            say({"text": [(int(a), int(b), None if p is None else [round(float(v), 4) for v in p], s) for a, b, p, s in voices.turns(sound)]})
            continue
        fcntl.flock(first, fcntl.LOCK_EX)
        style, began = "roman" if ask.get("roman") else "mixed", time.time()
        if style not in sessions:
            sessions[style] = load(style)
        run = lambda x: sessions[style].run(x, language=ask["lang"]).text
        if len(sound):
            text = write_down(run, sound)
        else:  # warm up, and keep the model in memory
            run(np.zeros(16000, np.float32))
            text = ""
        say({"text": text, "seconds": round(time.time() - began, 2)})
    except Exception as e:
        say({"error": f"{type(e).__name__}: {e}"})
    finally:
        fcntl.flock(first, fcntl.LOCK_UN)
