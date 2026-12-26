"""Hears whether somebody speaks, however quietly, and who speaks when. Used on the PC and, the same file, on the user's server.
seg.onnx: pyannote segmentation 3.0 (who is active, up to three voices in 10 s). voice.onnx: CAM++ from 3D-Speaker (a voice as 512 numbers).
The numbers of a voice stay in memory and are gone when the notes are finished."""
import os

import numpy as np

RATE, FRAME, FIRST = 16000, 270, 495  # samples from one answer of seg.onnx to the next, and the middle of the first
WINDOW = 10 * RATE
VOICES = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0], [1, 0, 1], [0, 1, 1]], np.float32)  # what its seven answers mean
CHANGE = 0.42  # less alike before and after a moment than this: somebody else goes on
SAME = 0.42  # two voices more alike than this are one person


def _filters():
    mel = lambda f: 1127 * np.log(1 + f / 700)
    edges = np.linspace(mel(20), mel(RATE / 2), 82)
    m = mel(np.arange(257) * RATE / 512)
    return np.stack([np.maximum(0, np.minimum((m - a) / (b - a), (c - m) / (c - b))) for a, b, c in zip(edges, edges[1:], edges[2:])]).T.astype(np.float32)


_MEL, _WINDOW = _filters(), (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85


def fbank(x):
    """Like Kaldi: 80 bands every 10 ms, minus their mean."""
    n = 1 + (len(x) - 400) // 160
    f = np.lib.stride_tricks.sliding_window_view(x, 400)[::160][:n].astype(np.float64)
    f = f - f.mean(1, keepdims=True)
    f = np.concatenate([f[:, :1] * 0.03, f[:, 1:] - 0.97 * f[:, :-1]], 1) * _WINDOW
    y = np.log(np.maximum((np.abs(np.fft.rfft(f, 512)) ** 2) @ _MEL, 1.2e-7)).astype(np.float32)
    return y - y.mean(0)


def even(x):
    """The loudness the models like, whatever the microphone gives. A click must not decide, so not by the peak."""
    n = len(x) // 1600
    if not n:
        return x
    top = np.percentile(np.sqrt((x[:n * 1600].reshape(n, 1600).astype(np.float64) ** 2).mean(1)), 90)
    return np.clip(x * min(0.08 / max(top, 1e-7), 3000), -1, 1).astype(np.float32)


class Voices:
    def __init__(self, folder, threads=2):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
        self.seg, self.voice = (ort.InferenceSession(os.path.join(folder, n), o, providers=["CPUExecutionProvider"]) for n in ("seg.onnx", "voice.onnx"))

    def active(self, x):
        """-> for every 17 ms how sure each of three voices is speaking; for at most 10 s"""
        x = even(np.asarray(x[:WINDOW], np.float32))
        n = len(x) // 1600
        if n > 10:  # a soft voice next to a loud one: lift what is well above the room
            db = 20 * np.log10(np.maximum(np.sqrt((x[:n * 1600].reshape(n, 1600) ** 2).mean(1)), 1e-6))
            near = np.array([db[max(0, i - 7):i + 8].max() for i in range(n)])
            gain = np.clip(-22 - near, 0, min(12, max(0, -34 - np.percentile(db, 5))))
            x = np.clip(x * 10 ** (np.interp(np.arange(len(x)), np.arange(n) * 1600 + 800, gain) / 20), -1, 1).astype(np.float32)
        if len(x) < RATE // 2:
            x = np.pad(x, (0, RATE // 2 - len(x)))
        return np.exp(self.seg.run(None, {"x": x[None, None]})[0][0]) @ VOICES

    def speech(self, x):
        """-> for every 0.1 s whether somebody speaks"""
        out = np.zeros(max(1, len(x) // 1600), bool)
        for start in range(0, max(1, len(x) - RATE // 4), WINDOW):
            on = self.active(x[start:start + WINDOW]).max(1) > 0.5
            at = (start + FIRST + np.flatnonzero(on) * FRAME) // 1600
            out[at[at < len(out)]] = True
        return out

    def print_of(self, x):
        v = self.voice.run(None, {"x": fbank(even(x))[None]})[0][0]
        return v / max(np.linalg.norm(v), 1e-9)

    def turns(self, x):
        """Who speaks when in at most 10 s. -> [(start, end, voice print or None if too short)], in samples; covers all of x"""
        p = self.active(x)
        who = np.where(p.max(1) > 0.5, p.argmax(1), -1)
        runs = []  # [voice, first, last]
        for i, w in enumerate(who):
            if w >= 0:
                if runs and runs[-1][0] == w:
                    runs[-1][2] = i
                else:
                    runs.append([int(w), i, i])
        while len(runs) > 1:  # a voice of less than 0.6 s is a cough, a "hm" or a mistake: it joins its longer neighbour
            i = min(range(len(runs)), key=lambda i: runs[i][2] - runs[i][1])
            if (runs[i][2] - runs[i][1] + 1) * FRAME >= 0.6 * RATE:
                break
            side = [j for j in (i - 1, i + 1) if 0 <= j < len(runs)]
            j = max(side, key=lambda j: runs[j][2] - runs[j][1])
            runs[j][1:] = [min(runs[i][1], runs[j][1]), max(runs[i][2], runs[j][2])]
            del runs[i]
            merged = [runs[0]]
            for r in runs[1:]:
                if r[0] == merged[-1][0]:
                    merged[-1][2] = r[2]
                else:
                    merged.append(r)
            runs = merged
        if not runs:
            return []
        def own(v, first, last):
            """What this voice says alone between two frames."""
            alone = (p[first:last + 1, v] > 0.5) & (np.delete(p[first:last + 1], v, 1).max(1) < 0.5)
            parts = [x[max(0, FIRST + i * FRAME - FRAME // 2):FIRST + i * FRAME + FRAME // 2] for i in first + np.flatnonzero(alone)]
            return np.concatenate(parts) if parts else x[:0]
        # the model sometimes takes two people for one: find the moment where the voice before and the voice after differ most
        loud, bits, step, wide = p.max(1), [], int(0.4 * RATE / FRAME), int(1.4 * RATE / FRAME)

        def split(v, first, last):
            if last - first < 2 * wide:
                return [(v, first, last)]
            at = list(range(first, last - wide + 1, step))
            heard = [own(v, i, i + wide) for i in at]
            seen = [(i, self.print_of(y)) for i, y in zip(at, heard) if len(y) >= 0.7 * RATE]
            best = (CHANGE, None)
            for c in range(first + wide, last - wide + 1, step // 2):
                before, after = [q for i, q in seen if i + wide <= c + 6][-4:], [q for i, q in seen if i >= c - 6][:4]
                if before and after:
                    x_, y_ = np.sum(before, 0), np.sum(after, 0)
                    best = min(best, (float(x_ @ y_ / np.linalg.norm(x_) / np.linalg.norm(y_)), c), key=lambda b: b[0])
            if best[1] is None:
                return [(v, first, last)]
            low = max(first + wide // 2, best[1] - step)
            cut = low + int(np.argmin(loud[low:best[1] + step]))
            return split(v, first, cut) + split(v, cut + 1, last)
        for r in runs:
            bits += split(*r)
        said = [own(*b) for b in bits]
        ids = group([self.print_of(y) if len(y) >= 0.5 * RATE else None for y in said], [len(y) / RATE for y in said], 0.38, 0.9)
        turns = []  # [voice, bits]
        for i, n in enumerate(ids):
            if turns and turns[-1][0] == n:
                turns[-1][1].append(i)
            else:
                turns.append([n, [i]])
        prints = {}
        for n in set(ids):
            y = np.concatenate([said[i] for i, m in enumerate(ids) if m == n])
            prints[n] = self.print_of(y) if len(y) >= 0.8 * RATE else None, len(y) / RATE
        cuts = [0] + [FIRST + (bits[a[1][-1]][2] + bits[b[1][0]][1]) * FRAME // 2 for a, b in zip(turns, turns[1:])] + [len(x)]
        return [(cuts[i], cuts[i + 1], *prints[t[0]]) for i, t in enumerate(turns)]


def group(prints, seconds, same=SAME, least=1.5):
    """Which voice prints are one person. Short ones only join a voice, they never make a new one. -> a number for each, 0 = spoke first"""
    known = [i for i, p in enumerate(prints) if p is not None]
    sure = sorted(sorted((i for i in known if seconds[i] >= least), key=lambda i: -seconds[i])[:400]) or known[:1]  # enough, also for hours of talk
    P = np.stack([prints[i] for i in sure]) if sure else np.zeros((0, 1))
    like = P @ P.T
    where = [[k] for k in range(len(sure))]
    size = [seconds[i] for i in sure]
    link = like.copy()
    np.fill_diagonal(link, -9)
    alive = list(range(len(sure)))
    while len(alive) > 1:
        sub = link[np.ix_(alive, alive)]
        a, b = np.unravel_index(np.argmax(sub), sub.shape)
        if sub[a, b] < same:
            break
        a, b = alive[a], alive[b]
        link[a] = link[:, a] = (link[a] * size[a] + link[b] * size[b]) / (size[a] + size[b])
        link[a, a] = -9
        size[a] += size[b]
        where[a] += where[b]
        alive.remove(b)
    if least > 1 and any(size[a] >= 4 for a in alive):  # a voice heard for less than 3 s in all is more likely a mistake than a person
        alive = [a for a in alive if size[a] >= 3]
    centre = [np.sum([P[k] * seconds[sure[k]] for k in where[a]], 0) for a in alive]
    centre = [c / np.linalg.norm(c) for c in centre]
    mine = {sure[k]: n for n, a in enumerate(alive) for k in where[a]}
    out, last = [], 0
    for i, p in enumerate(prints):
        if p is not None and centre:
            last = mine[i] if i in mine else int(np.argmax([c @ p for c in centre]))
        out.append(last)
    order = list(dict.fromkeys(out))
    return [order.index(o) for o in out]
