"""Logic without any Windows or window code, so it can be tested: key gestures, cutting audio, tidying text."""
import re
import unicodedata

import numpy as np

RATE = 16000


class KeyMachine:
    """hold key = record while held; double tap = hands-free until the next tap; Esc = discard;
    key + any other key = it was a normal shortcut, so discard."""
    TAP, GAP = 0.35, 0.7
    ESC = 0x1B

    def __init__(self):
        self.state, self.down, self.since, self.last_tap = "idle", False, 0.0, None

    def trigger(self, down, now):
        if down == self.down:
            return []
        self.down = down
        if self.state == "idle" and down:
            double = self.last_tap is not None and now - self.last_tap < self.GAP
            self.last_tap = None
            self.state, self.since = ("locked" if double else "holding"), now
            return ["begin", "lock"] if double else ["begin"]
        if self.state == "holding" and not down:
            self.state = "idle"
            if now - self.since < self.TAP:
                self.last_tap = now
                return ["cancel"]
            return ["finish"]
        if self.state == "locked" and down:
            self.state = "idle"
            return ["finish"]
        return []

    def key(self, code, down):
        if down and (self.state == "holding" or self.state == "locked" and code == self.ESC):
            self.state = "idle"
            return ["cancel"]
        return []

    def click(self):
        self.last_tap = None
        if self.state == "idle":
            self.state = "locked"
            return ["begin", "lock"]
        self.state = "idle"
        return ["finish"]

    def reset(self):
        self.state, self.last_tap = "idle", None


# ---- audio

LIMIT, SEARCH, WINDOW = 10 * RATE, 4 * RATE, RATE // 10  # the big model drops words from longer stretches of fast speech


def cut_point(x):
    """Where to cut a talk so its first part can become text while you go on: in a pause of half a second after at least 5 s,
    in a short pause of 0.2 s after 7 s, or else at the quietest 0.1 s in the last 4 s of a 10 s stretch. None: not yet."""
    if len(x) >= 6 * RATE:
        db = levels(x[:LIMIT])
        quiet = db < np.percentile(db, 95) - 18
        for start, n in ((50, 5), (70, 2)):  # tenths of a second
            for i in range(start, len(db) - n + 1):
                if quiet[i:i + n].all() and (n == 5 or len(db) >= 90):
                    return int((i + n / 2) * WINDOW)
    if len(x) < LIMIT:
        return None
    part = x[LIMIT - SEARCH:LIMIT].astype(np.float64)
    c = np.concatenate([[0], np.cumsum(part * part)])
    starts = np.arange(0, len(part) - WINDOW, RATE // 50)
    return LIMIT - SEARCH + int(starts[np.argmin(c[starts + WINDOW] - c[starts])]) + WINDOW // 2


def cut_spoken(x):
    """The same while somebody waits for the text: a little shorter, or the last piece takes too long."""
    return cut_long(x, 9, 16)


def cut_long(x, least=15, most=28):
    """Where to cut a meeting: the big model makes fewer mistakes when it hears more at once, and nobody waits for the last word.
    In the first pause of half a second after 15 s, or else at the quietest 0.5 s before 28 s. None: not yet."""
    if len(x) < (least + 1) * RATE:
        return None
    db = levels(x[:most * RATE])
    quiet = db < np.percentile(db, 95) - 18
    for i in range(least * 10, len(db) - 4):
        if quiet[i:i + 5].all():
            return int((i + 2.5) * WINDOW)
    if len(x) < most * RATE:
        return None
    return int((min(range(least * 10, len(db) - 4), key=lambda i: db[i:i + 5].mean()) + 2.5) * WINDOW)


def slower(x, factor=1.25):
    """The same voice at the same pitch, stretched out: very fast speech becomes readable for the models."""
    n, hop, seek = 640, 320, 160
    win = np.hanning(n).astype(np.float32)
    total = int(len(x) * factor)
    out, weight = np.zeros(total + 2 * n, np.float32), np.zeros(total + 2 * n, np.float32)
    x = np.concatenate([x, np.zeros(3 * n + seek, np.float32)])
    before = None
    for o in range(0, total, hop):
        at = int(o / factor)
        if before is not None:  # shift a little so the waves line up with the previous slice
            low = max(0, at - seek)
            area = x[low:at + seek + n]
            fit = np.correlate(area, x[before + hop:before + hop + n], "valid") / np.sqrt(np.convolve(area ** 2, np.ones(n), "valid") + 1e-6)
            at = low + int(np.argmax(fit))
        out[o:o + n] += x[at:at + n] * win
        weight[o:o + n] += win
        before = at
    return (out / np.maximum(weight, 0.1))[:total].astype(np.float32)


def too_fast(x, text):
    """More than 4 words per second of actual speech."""
    db = levels(x)
    seconds = float((db > np.percentile(db, 95) - 30).sum()) / 10
    return seconds > 1.5 and len(text.split()) / seconds > 4


def levels(x):
    """dB of every tenth of a second."""
    n = len(x) // WINDOW
    return 20 * np.log10(np.maximum(np.sqrt((x[:n * WINDOW].reshape(n, WINDOW).astype(np.float64) ** 2).mean(1)), 1e-6)) if n else np.array([-120.0])


def is_silent(x):
    """Speech goes up and down, room noise stays level. A quiet microphone alone doesn't count as silence."""
    if len(x) < RATE // 4:
        return True
    db = levels(x)
    top = np.percentile(db, 95)
    return bool(top < -75 or (top < -40 and top - np.percentile(db, 10) < 8))


def empty_reason(audio, short=False):
    if short:
        return "Hold the key while you speak"
    if not len(audio):
        return "Didn't hear anything"
    peak = np.max(np.abs(audio))
    if peak == 0:
        return "The microphone sends no sound"
    if peak < 0.01 or len(audio) >= WINDOW and np.percentile(levels(audio), 95) < -48:
        return "I couldn't hear you. Speak a little closer"
    return "I heard sound but no words"


def boost(x):
    """The models want a normal volume; laptop microphones are often quiet."""
    return x * gain(x)


def gain(x):
    peak = float(np.abs(x).max()) if len(x) else 0
    return min(0.6 / peak, 100) if 0 < peak < 0.6 else 1.0


# ---- Devanagari in English letters, the way people type it in chats

_CONS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
                 "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l".split()))
_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f"}
_VOWEL = {"अ": "a", "आ": "aa", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ru", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e", "ॲ": "a"}
_SIGN = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ru", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e"}
_SPECIAL = {"है": "hai", "हैं": "hain", "में": "mein", "मैं": "main", "नहीं": "nahi", "यह": "yeh", "वह": "woh", "आहे": "aahe", "आहेत": "aahet",
            "नाही": "nahi", "आणि": "aani", "मी": "mi", "और": "aur", "क्या": "kya", "हूँ": "hoon", "हूं": "hoon", "ज्ञ": "dny"}


def _word_to_roman(w):
    if w in _SPECIAL:
        return _SPECIAL[w]
    units = []  # [consonant, vowel, tail]; vowel "a*" is the unwritten one
    chars = unicodedata.normalize("NFD", w)
    for i, c in enumerate(chars):
        if c in _CONS:
            units.append([_CONS[c], "a*", ""])
        elif c == "\u093c" and units:
            before = chars[i - 1]
            units[-1][0] = _NUKTA.get(before, units[-1][0])
        elif c == "\u094d" and units:
            units[-1][1] = ""
        elif c in _SIGN and units:
            units[-1][1] = _SIGN[c]
        elif c in _VOWEL:
            units.append(["", _VOWEL[c], ""])
        elif c in "ंँ" and units:
            units[-1][2] = "n"
        elif c == "ः" and units:
            units[-1][2] = "h"
        elif "०" <= c <= "९":
            units.append([str(ord(c) - ord("०")), "", ""])
        else:
            units.append([c, "", ""])
    # Marathi writes a final "a" as a dot: दिसतं is dista, खरंच is kharach.
    if len(units) > 1 and units[-1][1] == "a*" and units[-1][2] == "n":
        units[-1][1:] = ["a", ""]
    elif len(units) > 2 and w.endswith("ंच") and units[-2][1] == "a*":
        units[-2][1:] = ["a", ""]
    # Drop the unwritten "a" at the end, and in the middle between two sounded syllables (karanaa -> karna).
    if len(units) > 1 and units[-1][1] == "a*" and not units[-1][2] and units[-2][1]:
        units[-1][1] = ""
    for i in range(len(units) - 2, 0, -1):
        if units[i][1] == "a*" and not units[i][2] and units[i - 1][1] and units[i + 1][1] and units[i + 1][0]:
            units[i][1] = ""
    return "".join(a + v.replace("*", "") + t for a, v, t in units)


def to_roman(text):
    return re.sub(r"[\u0900-\u0963\u0966-\u097F]+", lambda m: _word_to_roman(m[0]), text).replace("।", ".")


# ---- user's own words

def apply_corrections(pairs, text):
    """pairs: (heard, write). Whole words, any capitalisation, longer ones first."""
    for heard, write in sorted(pairs, key=lambda p: -len(p[0])):
        if heard.strip():
            write = write.replace("\\n", "\n")  # so a short cue can write a whole block, such as an address
            body = r"\s+".join(map(re.escape, heard.split()))
            text = re.sub(rf"(?<![\w\u0900-\u097F]){body}(?![\w\u0900-\u097F])", lambda _: write, text, flags=re.I)
    return text


def sound_key(word):
    """Rough sound of a word in either script, so 'पुणे' and 'Pune' match."""
    s = _word_to_roman(word) if re.search(r"[\u0900-\u097F]", word) else word.lower()
    for a, b in (("wh", "v"), ("vh", "v"), ("ph", "f"), ("ck", "k"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("gh", "g"), ("kh", "k"),
                 ("yu", "u"), ("ow", "o"), ("aa", "a"), ("ee", "i"), ("oo", "u"),
                 ("w", "v"), ("z", "j"), ("x", "ks"), ("q", "k"), ("y", "i")):
        s = s.replace(a, b)
    s = re.sub(r"c(?!h)", "k", s)
    s = re.sub(r"(.)\1+", r"\1", s)
    return re.sub(r"(?<=..[^aeiou])[ae]$", "", s)


def _phrase_key(phrase):
    """Sound key for a dictionary entry; splits camelCase so 'GitHub' doesn't fold 'th'."""
    return "".join(sound_key(p) for p in re.sub(r"([a-z])([A-Z])", r"\1 \2", phrase).split())


def _key_limit(length):
    return 0 if length < 6 else 1 if length < 10 else 2


def _distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


_SHORT_WORDS = frozenset(
    "or to is so that the a an in on of at by as it if be we he me my no "
    "ला चा ची चे ने को का की के है आहे".split()
)
_INITIAL_VOWELS = "aeiou"


def _has_closer_subspan(got, ends, key, distance):
    for start in (0, *ends[:-1]):
        for end in ends:
            if (start or end < len(got)) and abs(end - start - len(key)) <= distance:
                part = got[start:end]
                if (part[0] == key[0] or (len(key) >= 8 and part[0] in _INITIAL_VOWELS
                                          and key[0] in _INITIAL_VOWELS)) and _distance(part, key) <= distance:
                    return True
    return False


def apply_dictionary(words, text, deferred=()):
    """Names spelled the user's way, also when split, joined or in the other script.
    Compares 1 to 4 whole words; short words must sound the same."""
    by_first = {}
    for w in words:
        want = w.strip()
        if not want:
            continue
        key = _phrase_key(want)
        if len(key) < 3:
            continue
        initials = _INITIAL_VOWELS if len(key) >= 8 and key[0] in _INITIAL_VOWELS else key[0]
        entry = (want, key, len(key), _key_limit(len(key)), len(want.split()))
        for initial in initials:
            by_first.setdefault(initial, []).append(entry)
    if not by_first:
        return text
    tokens = list(re.finditer(r"[\w\u0900-\u097F]+", text))
    if not tokens:
        return text
    t_keys = [sound_key(t[0]) for t in tokens]
    t_short = [t[0].lower() in _SHORT_WORDS for t in tokens]
    t_content = [len(k) >= 3 and not s for k, s in zip(t_keys, t_short)]
    # precompute whether consecutive tokens are separated only by spaces, tabs or hyphens (never punctuation/newlines)
    joined_next = [bool(re.fullmatch(r"[ \t-]+", text[tokens[j].end():tokens[j + 1].start()])) for j in range(len(tokens) - 1)]
    out, pos, i, total = [], 0, 0, len(tokens)
    while i < total:
        first_key = t_keys[i]
        group = by_first.get(first_key[:1])
        if not group:
            i += 1
            continue
        # build candidate 1..4 word keys once at this position
        cands, ends, acc, has_content = [], [], "", False
        for n in range(1, min(4, total - i) + 1):
            if n > 1 and not joined_next[i + n - 2]:
                break
            idx = i + n - 1
            acc += t_keys[idx]
            has_content = has_content or t_content[idx]
            can_match = (n == 1) or (has_content and not t_short[idx])
            ends.append(len(acc))
            if can_match:
                cands.append((n, acc, len(acc)))
        best, best_score = None, None
        for want, key, klen, limit, wc in group:
            for n, got, glen in cands:
                if abs(glen - klen) > limit or (tokens[i].start(), tokens[i + n - 1].end(), want) in deferred:
                    continue
                d = _distance(got, key) if limit else int(got != key)
                score = (d, abs(n - wc), -klen)
                if d <= limit and (best_score is None or score < best_score):
                    if n > 1 and _has_closer_subspan(got, ends[:n], key, d):
                        continue
                    best, best_score = (want, n), score
        if best:
            out += [text[pos:tokens[i].start()], best[0]]
            pos = tokens[i + best[1] - 1].end()
            i += best[1]
        else:
            i += 1
    return "".join(out) + text[pos:]


_NAME_TOKEN = re.compile(r"[\w\u0900-\u0963\u0966-\u097F]+")
_NAME_VOWELS = str.maketrans("", "", _INITIAL_VOWELS)
_COMMON_HEARD = frozenset("""
about after again all also always am and another any are around away back bad
because been before being between big both bring but call called came can cannot case change check
come could day did different do does doing don done down each end enough even ever every
family far fast feel few find first for found free friend from full get give go goes going
good got great had hard has have having help her here him his home hope how into its just
keep kind know last late later leave left less let life like line little long look lot made make man
many may mean might more most move much must name near need never new next night none not now off often
old once one only open other our out over own part people place please put read real really right run
said same santa saw say school see send set she should show small some something soon start still stop
such take talk tell than thank their them then there these they thing things think this those though through
time today together tomorrow too took top try turn two under up us use used very want was way well went were
what when where which while who why will with without work world would write year yes yet you your data dash
aur hai hain nahi nahin mein mai main mera mere meri mujhe tum aap apna apne apni kya kyon kaise kab kahan
wala wale wali karo karna kiya raha rahe rahi tha the thi ho hua hona hoga ab bahut sab kuch kuchh yeh woh
आणि पण नाही होते होता होती आहेत या तो ती ते त्याला त्यांनी तिने तुम्ही आम्ही माझा माझी माझे मला आपले
तुमचे तुमच्या तुमचा कसा कशी कुठे कधी काय का किती आता आज उद्या काल इथे तिथे मग नंतर आधी अजून खूप सगळे
सर्व काही असे असा अशी म्हणून तसे जरा चला करणे करा केले करतो करते झाला झाली झाले पुन्हा वेळ काम घर वर
खाली पर्यंत सोबत पासून और नहीं हैं मैं मेरे मेरी मेरा मुझे तुम आप अपना अपने अपनी क्यों कैसे कब कहाँ क्या
करना करो किया रहा रहे रही था थी थे हो हुआ होना होगा अब बहुत सब कुछ यह वह यहाँ वहाँ फिर भी साथ लिए सिर्फ
""".split())


def name_form(text):
    return " ".join(_NAME_TOKEN.findall(text.casefold()))


def _one_edit_keys(key):
    return {key, *(key[:i] + key[i + 1:] for i in range(1, len(key)))}


def maybe_names(names, text, exclude=None):
    """Up to four non-overlapping sound-alikes, strongest first, for checking in context."""
    by_edit, by_consonants, longest = {}, {}, 0
    for name in names:
        name = name.strip()
        if sum(c.isalpha() for c in name) < 4:
            continue
        key = _phrase_key(name)
        if len(key) >= 4:
            entry = (key, name_form(name).replace(" ", ""), " ".join(name.casefold().split()), name)
            longest = max(longest, len(key))
            for variant in _one_edit_keys(key):
                by_edit.setdefault(variant, set()).add(entry)
            consonants = key.translate(_NAME_VOWELS)
            if len(consonants) >= 2:
                by_consonants.setdefault((key[0], consonants), set()).add(entry)
    if not by_edit:
        return []
    tokens = list(_NAME_TOKEN.finditer(text))
    keys = [sound_key(t[0]) for t in tokens]
    forms = [t[0].casefold() for t in tokens]
    gaps = [text[a.end():b.start()] for a, b in zip(tokens, tokens[1:])]
    joined = [re.fullmatch(r"[ \t-]+", gap) for gap in gaps]
    skip = [form in _SHORT_WORDS or form in _COMMON_HEARD or not any(c.isalpha() for c in form)
            for form in forms]
    for i, gap in enumerate(gaps):
        if gap in ("'", "’"):
            skip[i] = skip[i + 1] = True
    matches = []
    for i, token in enumerate(tokens):
        key = ""
        santa_ji = (forms[i:i + 2] == ["santa", "ji"] and joined[i]
                    and (i == 0 or gaps[i - 1] not in ("'", "’")))
        for j in range(i, min(i + (2 if santa_ji else 3), len(tokens))):
            code_x = j == i + 1 and forms[i:j + 1] == ["code", "x"]
            if (skip[j] and not (santa_ji and j == i)) or (len(forms[j]) == 1 and not code_x):
                break
            if j > i and not joined[j - 1]:
                break
            key += keys[j]
            if len(key) > longest + 3:
                break
            if not key or (santa_ji and j == i):
                continue
            # Try the full sound as well, since some names end in s themselves.
            sounds = (key[:-1], key) if key.endswith("s") and len(key) > 3 else (key,)
            form = "".join(forms[i:j + 1])
            heard = " ".join(text[token.start():tokens[j].end()].casefold().split())
            for got in sounds:
                if len(got) < 4:
                    continue
                similar = set()
                for variant in _one_edit_keys(got):
                    similar.update(by_edit.get(variant, ()))
                consonants = got.translate(_NAME_VOWELS)
                same_consonants = by_consonants.get((got[0], consonants), set())
                for entry in similar | same_consonants:
                    want, spelling, written, name = entry
                    if heard == written or (form != spelling and spelling.startswith(form)) or (got != want and want.startswith(got)):
                        continue
                    gap = abs(len(got) - len(want))
                    if (code_x and spelling != "codex") or (santa_ji and spelling != "santaji"):
                        continue
                    if len(want) < 5 and (gap > 1 or len(consonants) < 2 or consonants[:2] != want.translate(_NAME_VOWELS)[:2]):
                        # This vowel and consonant change is a common transcription of Kaggle.
                        if (form, spelling) != ("cattle", "kaggle"):
                            continue
                    limit = 2 if entry in same_consonants and (min(len(got), len(want)) >= 5 or len(consonants) >= 3) else 1
                    if gap > limit:
                        continue
                    if entry in similar and gap:
                        distance = 1
                    elif len(got) == len(want):
                        distance = sum(a != b for a, b in zip(got, want))
                        if distance > 1 and limit == 2:
                            distance = _distance(got, want)
                    else:
                        distance = _distance(got, want)
                    if distance <= limit:
                        matches.append((distance, j - i, -len(want), token.start(), tokens[j].end(), name))
            if code_x:
                break
    result = []
    for _, _, _, start, end, name in sorted(matches):
        match = (start, end, text[start:end], name)
        if (not exclude or not exclude(*match)) and all(end <= a or start >= b for a, b, _, _ in result):
            result.append(match)
            if len(result) == 4:
                break
    return result


def claude_tokens(names, text, roman=False):
    name = next((n.strip() for n in names if n.strip().casefold() == "claude"), None)
    if not name:
        return []
    heard, link, token = "clouds?|क्लाउड", "का|के|की|चे|चा|ची", "tokens?|टोकन"
    if roman:
        heard, link, token = heard + "|klaud", link + "|kaa?|ke|ki|che|cha|chi", token + "|tokan"
    pattern = rf"(?<![\w\u0900-\u0963\u0966-\u097F])({heard})(?=[ \t]+(?:(?:{link})[ \t]+)?(?:{token})(?![\w\u0900-\u0963\u0966-\u097F]))"
    return [(m.start(), m.end(), m[0], name) for m in re.finditer(pattern, text, re.I)]


_COMMON_NAMES = frozenset(
    "will may mark rose grace bill hope faith joy june april august rob bob pat sue art grant "
    "chase hunter mason page lane reed dean wade glen dale dawn iris lily amber ruby jade ivy sage".split()
)


def apply_names(names, text, real_word=None):
    """Stricter than apply_dictionary: exact sound keys (>=4 sounds), never swallows neighbours,
    skips real English words (unless same letters in another case) and lower-cased common names."""
    by_wc = {}
    for w in names:
        want = w.strip()
        parts = want.split()
        if not parts:
            continue
        key = _phrase_key(want)
        if len(key) < 4:
            continue
        by_wc.setdefault(len(parts), {}).setdefault(key, want)
        flat_key = "".join(sound_key(p) for p in parts)
        if len(flat_key) >= 4:
            by_wc[len(parts)].setdefault(flat_key, want)
    if not by_wc:
        return text
    tokens = list(re.finditer(r"[\w\u0900-\u097F]+", text))
    if not tokens:
        return text
    t_keys = [sound_key(t[0]) for t in tokens]
    joined_next = [bool(re.fullmatch(r"[ \t-]+", text[tokens[j].end():tokens[j + 1].start()])) for j in range(len(tokens) - 1)]
    widths = sorted(by_wc.keys(), reverse=True)
    out, pos, i, total = [], 0, 0, len(tokens)
    while i < total:
        matched = None
        for n in widths:
            if i + n > total:
                continue
            if n > 1 and not all(joined_next[i + k] for k in range(n - 1)):
                continue
            got_key = "".join(t_keys[i:i + n])
            if len(got_key) < 4:
                continue
            want = by_wc[n].get(got_key)
            if not want:
                continue
            raw = text[tokens[i].start():tokens[i + n - 1].end()]
            if raw == want:
                matched = (want, n)
                break
            words = [t[0] for t in tokens[i:i + n]]
            if any(w.islower() and w in _COMMON_NAMES for w in words):
                continue
            same_letters = re.sub(r"\s+", " ", raw).lower() == re.sub(r"\s+", " ", want).lower()
            if not same_letters and real_word and all(real_word(w.lower()) is True for w in words):
                continue
            matched = (want, n)
            break
        if matched:
            out += [text[pos:tokens[i].start()], matched[0]]
            pos = tokens[i + matched[1] - 1].end()
            i += matched[1]
        else:
            i += 1
    return "".join(out) + text[pos:]


# ---- tidying

_L, _R = r"(?<![\w\u0900-\u097F'-])", r"(?![\w\u0900-\u097F'-])"

_CODE_STOP = frozenset("is equals equal and or in to from with for if then end of as आणि मध्ये ला".split())
_CODE_EXTS = frozenset("py js ts tsx jsx html css json md java cpp c h go rs sql txt yml yaml".split())
_CODE_CUE = re.compile(
    rf"{_L}(camel\s+case|snake\s+case|pascal\s+case|kebab\s+case|dash\s+case|constant\s+case|all\s+caps){_R}[ \t]+",
    re.I,
)
_CODE_FILE = re.compile(
    rf"{_L}(?:(at|tag)[ \t]+)?([A-Za-z_][A-Za-z0-9_-]*)[ \t]+dot[ \t]+([A-Za-z0-9]+){_R}",
    re.I,
)


def _format_ident(kind, words):
    low = [w.lower() for w in words]
    if kind == "camel":
        return low[0] + "".join(w.capitalize() for w in low[1:])
    if kind == "pascal":
        return "".join(w.capitalize() for w in low)
    if kind == "snake":
        return "_".join(low)
    if kind in ("kebab", "dash"):
        return "-".join(low)
    return "_".join(w.upper() for w in low)


def _ident_parts(name):
    return tuple(p.lower() for p in re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.replace("-", "_")).split("_") if p)


def code_words(text, known=()):
    """Formats spoken identifier cues, file names and uniquely matching known editor identifiers."""
    if not text:
        return text

    # Apply formatting cues left-to-right consuming the captured words.
    out, pos = [], 0
    for m in _CODE_CUE.finditer(text):
        if m.start() < pos:
            continue
        kind = m[1].split()[0].lower()
        rest = text[m.end():]
        collected, end = [], 0
        for w in re.finditer(r"[A-Za-z0-9]+", rest):
            if collected:
                if not re.fullmatch(r"[ \t]+", rest[end:w.start()]):
                    break
            elif re.search(r"[\n.,?!;:]", rest[:w.start()]):
                break
            if w[0].lower() in _CODE_STOP:
                break
            collected.append(w[0])
            end = w.end()
            if len(collected) >= 4:
                break
        if collected:
            out += [text[pos:m.start()], _format_ident(kind, collected)]
            pos = m.end() + end
    text = "".join(out) + text[pos:]

    def file_repl(m):
        ext = m[3].lower()
        if ext not in _CODE_EXTS:
            return m[0]
        return ("@" if m[1] else "") + m[2] + "." + ext

    text = _CODE_FILE.sub(file_repl, text)

    if known:
        buckets = {}
        for ident in known:
            s = ident.strip()
            parts = _ident_parts(s)
            if len(parts) >= 2:
                buckets.setdefault(parts, set()).add(s)
        unique = {k: next(iter(v)) for k, v in buckets.items() if len(v) == 1}
        if unique:
            widths = sorted({len(k) for k in unique}, reverse=True)
            tokens = list(re.finditer(r"[A-Za-z0-9]+", text))
            if tokens:
                joined_next = [bool(re.fullmatch(r"[ \t]+", text[tokens[j].end():tokens[j + 1].start()])) for j in range(len(tokens) - 1)]
                out, pos, i, total = [], 0, 0, len(tokens)
                while i < total:
                    hit = None
                    for n in widths:
                        if i + n > total:
                            continue
                        if n > 1 and not all(joined_next[i + k] for k in range(n - 1)):
                            continue
                        key = tuple(t[0].lower() for t in tokens[i:i + n])
                        want = unique.get(key)
                        if want:
                            # Skip tokens already joined by '_', '-' or '.'
                            start, end = tokens[i].start(), tokens[i + n - 1].end()
                            if start and text[start - 1] in "_-.@":
                                continue
                            if re.match(r"[_-]|\.\w", text[end:end + 2]):
                                continue
                            hit = (want, n)
                            break
                    if hit:
                        out += [text[pos:tokens[i].start()], hit[0]]
                        pos = tokens[i + hit[1] - 1].end()
                        i += hit[1]
                    else:
                        i += 1
                text = "".join(out) + text[pos:]
    return text
_NOISE = r"[Uu]+h+m*|[Uu]+m+|[Ee]rm+|[Ee]r|[Hh]m+|[Mm]m+|[Aa]+h+|अह+|अं+|अँ|आं|अम+्?म*|उम्म+|उम|उह|हम्म+|ह्म्म*|ऊं|एं|अ(?!\s+[\u0905-\u0939]" + _R + ")"
_STUTTER = ("I|the|The|a|my|My|we|We|and|And|to|is|it|It|he|He|she|She|they|They|of|in|for|with|but|But|so|So|you|You|"
            "मी|मैं|मला|आणि|और|पण|तर|की|कि|है|आहे|आपण|हम|मुझे|तुला|लेकिन|मतलब|म्हणजे")


def _loose(word):
    """A word as people might spell it: यानी, yaani and yani are the same, यांनी is not."""
    return to_roman(word).lower().replace("aa", "a").replace("ee", "i").replace("oo", "u")


def _leave_out(text, pattern):
    def gone(m):
        before, after = m[1] or "", m[3] or ""
        if after.strip()[:1] in tuple(".?!…"):
            return after
        return ", " if "," in before + after and before.strip() + after.strip() != "" and before else " "
    return re.sub(rf"(,\s*|\s+|^){_L}({pattern}){_R}(\s*[,.?!…]*)", gone, text)


def fluent(text, extra=()):
    """Without uh, um and अं, words said twice while thinking, and the words the user wants left out.
    Doubled words that mean something, such as हळू हळू or कभी कभी, stay."""
    was, extra = text, {_loose(w.strip()) for w in extra if w.strip()}
    words = [re.escape(w) for w in set(re.findall(r"[\w\u0900-\u097F]+", text)) if _loose(w) in extra]
    for _ in range(2):  # two fillers in a row
        text = _leave_out(text, "|".join([_NOISE] + words))
    text = re.sub(rf"{_L}({_STUTTER})(?:,?\s+(?i:\1){_R})+", r"\1", text)
    text = re.sub(r"\s+([,.?!])(?=\s|$)", r"\1", re.sub(r"[ \t]+", " ", text))
    text = re.sub(r"([.?!]),(?=\s|$)", r"\1", text).strip(" ,")
    return text if re.search(r"[\w\u0900-\u097F]", text) else was  # a lone "hmm" was meant


_ENGLISH = dict(zip(
    "द दी दैट दिस धिस इज इज़ इट एंड ऐंड अँड टू ऑफ फॉर फोर यू विथ वी बट सो ऑन ऑर कैन विल हैव व्हाट वॉट "
    "शी ही हैज़ हैज हॅज शुड बी नीड एज ॲज अ\u200dॅज आर वॉज नॉट माय मी हाउ इफ इट्स दे देअर देन दोज दीज व्हेन वेन वुड कुड डोंट जस्ट फ्रॉम".split(),
    "the the that this this is is it and and and to of for for you with we but so on or can will have what what "
    "she he has has has should be need as as as are was not my me how if it's they there then those these when when would could don't just from".split(),
))
_ENGLISH.update({'अ\u200dॅण्ड': 'and', 'फ़ॉर': 'for', 'व्हॉट': 'what', 'नो': 'no', 'Iट': 'it', 'Iज': 'is'})

_UNSURE = frozenset("ही मी बी सो शी दे दी बट ऑन यू आर देन".split())


def english_words(text):
    """Replace Hindi/Marathi transliterations of English words per clause, then those in an English stretch of a mixed one."""
    word_re = r"[^\W\d_][\w\u0900-\u097F'\u200d]*(?:-[\w\u0900-\u097F'\u200d]+)*"
    pat = re.compile(_L + "(" + "|".join(sorted(_ENGLISH, key=len, reverse=True)) + ")" + _R)

    def ok(ws):
        others = [w for w in ws if w not in _ENGLISH]
        return sum(w.isascii() for w in others) >= max(2, 0.8 * len(others))

    all_ok = ok(re.findall(word_re, text))
    parts = re.split(r"([.?!।,;\r\n]+)", text)
    cap = True
    for idx in range(0, len(parts), 2):
        clause = parts[idx]
        if idx > 0 and any(c in ".?!" for c in parts[idx - 1]):
            cap = True
        matches = list(re.finditer(word_re, clause))
        ws = [m[0] for m in matches]
        if ws and (ok(ws) if len(ws) >= 5 else all_ok):
            has_dev = any(not w.isascii() and w not in _ENGLISH for w in ws)
            pos = {m.start(): i for i, m in enumerate(matches)}

            def repl(m):
                w = m[1]
                if w in _UNSURE:
                    i = pos.get(m.start())
                    if i is None or has_dev or (w == "मी" and not ok(ws)) or not all(x.isascii() or x in _ENGLISH for x in ws[max(0, i - 3):i + 4]):
                        return w
                out = _ENGLISH[w]
                if cap and not clause[:m.start()].strip():
                    out = out[0].upper() + out[1:]
                return out

            parts[idx] = pat.sub(repl, clause)
        if clause.strip():
            cap = False
    return _english_runs(_english_stretches("".join(parts), word_re), word_re)


_ALSO_ENGLISH = {**_ENGLISH, "देयर": "there", "देर": "there", "आई": "I", "लाइक": "like", "सम": "some", "मोर": "more", "एवरी": "every"}
_ONLY_IN_RUNS = frozenset("आई देर मोर सम ही शी दी बी".split())  # on their own they are mostly Marathi or Hindi words
_BEFORE_ME = frozenset("tell give let show send ask help for to with from".split())


def _english_runs(text, word_re):
    """What is still left in an almost completely English clause: two or more such words together, or one that nobody can take for another."""
    out = []
    for part in re.split(r"([.?!।,;\r\n]+)", text):
        found = list(re.finditer(word_re, part))
        words = [m[0] for m in found]
        if len(words) >= 6 and sum(w.isascii() for w in words) >= 0.7 * len(words):
            i, runs = 0, []
            while i < len(words):
                j = i
                while j < len(words) and words[j] in _ALSO_ENGLISH:
                    j += 1
                if j > i:
                    runs.append((i, j))
                i = max(j, i + 1)
            for i, j in reversed(runs):
                before, after = words[max(0, i - 3):i], words[j:j + 3]
                if not all(w.isascii() for w in before[-2:] + after[:2]) or sum(w.isascii() for w in before + after) < 4:
                    continue
                if j - i == 1 and (words[i] in _ONLY_IN_RUNS or words[i] == "मी" and (not before or before[-1].lower() not in _BEFORE_ME)):
                    continue
                for k in range(j - 1, i - 1, -1):
                    part = part[:found[k].start()] + _ALSO_ENGLISH[words[k]] + part[found[k].end():]
        out.append(part)
    return "".join(out)


def _english_stretches(text, word_re):
    english = lambda w: w.isascii() or w in _ENGLISH
    out = []
    for part in re.split(r"([.?!।,;\r\n]+)", text):
        found = list(re.finditer(word_re, part))
        words = [m[0] for m in found]
        for i in range(len(words) - 1, -1, -1):
            w = words[i]
            if w not in _ENGLISH:
                continue
            before, after = words[max(0, i - 2):i], words[i + 1:i + 3]
            if w == "बी":  # also a Marathi word: only after a word that needs "be"
                sure = before and before[-1].lower() in ("should", "would", "could", "can", "will", "must", "to", "शुड", "वुड", "कुड", "कैन", "विल") and after and after[0].isascii()
            else:
                sure = w not in _UNSURE and before and after and all(map(english, before + after)) and sum(x.isascii() for x in before + after) >= 3
            if sure:
                part = part[:found[i].start()] + _ENGLISH[w] + part[found[i].end():]
        out.append(part)
    return "".join(out)


def apostrophes(text):
    """The model sometimes writes "don t" and "it s"."""
    text = re.sub(r"\b(don|didn|doesn|can|won|isn|aren|wasn|weren|haven|hasn|hadn|couldn|shouldn|wouldn) t\b", r"\1't", text, flags=re.I)
    text = re.sub(r"\b(it|that|he|she|what|let|there|here|who|where|how) s\b", r"\1's", text, flags=re.I)
    return re.sub(r"\b(I|you|we|they) (m|re|ve|ll)\b", r"\1'\2", text, flags=re.I)


def scratched(text):
    """"scratch that" takes back the sentence before it."""
    return re.sub(r"(\s*)(?:[^.?!\n]|(?<=\d)\.(?=\d))*[.?!]?\s*\bscratch that\b[\s,.!]*", r"\1", text, flags=re.I)


_SORRY = r"no,? sorry|sorry|wait,? no|no,? wait|no,? no|I mean|सॉरी|माफ करा|नाही,? नाही|नहीं,? नहीं"
_COUNT = "one two three four five six seven eight nine ten eleven twelve एक दोन तीन चार पाच सहा सात आठ नऊ दहा दो पांच पाँच छह नौ दस".split()


def _number(word):
    return word[:1].isdigit() or word.lower() in _COUNT


def corrected(text):
    """"at 2, actually 3" -> "at 3"; "district Pune, sorry, district Latur" -> "district Latur". Only when what follows clearly
    replaces the words before: it starts with the same word, or a number follows a number, and it is about as long."""
    for cue in list(re.finditer(rf"[,.]?\s+{_L}({_SORRY}|actually){_R},?\s+", text, re.I))[::-1]:
        before, after = text[:cue.start()], text[cue.end():]
        tail = list(re.finditer(r"[^\s,]+", re.split(r"[.?!\n](?=\s|$)", before)[-1]))[-4:]
        base = len(before) - len(re.split(r"[.?!\n](?=\s|$)", before)[-1])
        clause = re.split(r"[,.?!\n](?:\s|$)", after)[0].split()
        if not tail or not clause or tail[-1][0].lower() in ("am", "i'm", "so", "very", "are", "is", "was", "be", "feel", "really", "we're"):
            continue
        same = [i for i, t in enumerate(tail) if t[0].lower() == clause[0].lower()] if cue[1].lower() != "actually" else []
        if not same and _number(clause[0]):
            same = [i for i, t in enumerate(tail) if _number(t[0])]
        if same and len(clause) <= len(tail) - same[-1] + 1:
            text = before[:base + tail[same[-1]].start()] + after
    return text


_NTH = ["1|one|एक|१", "2|two|दोन|दो|२", "3|three|तीन|३", "4|four|चार|४", "5|five|पाच|पांच|पाँच|५", "6|six|सहा|छह|६", "7|seven|सात|७", "8|eight|आठ|८", "9|nine|नऊ|नौ|९"]
_NUMBER_LABELS = frozenset(
    "room flat house gate platform bus seat roll phone mobile question chapter page unit lecture floor road plot shop table ward "
    "खोली घर गेट फ्लॅट प्रश्न धडा पान कमरा मकान सवाल पाठ".split()
)
_ORD_GROUPS = (
    ["first|firstly", "second|secondly", "third|thirdly", "fourth|fourthly", "fifth|fifthly"],
    ["पहिलं|पहिला|पहला|पहली", "दुसरं|दुसरा|दूसरा|दूसरी", "तिसरं|तिसरा|तीसरा|तीसरी", "चौथं|चौथा|चौथी", "पाचवं|पाचवा|पांचवा|पाँचवा|पांचवी|पाँचवी"],
)


def _format_list(text, marks):
    items = [text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))].strip(" ,") for i, m in enumerate(marks)]
    items = [re.sub(r"[,\s]+(?:and|आणि|और)$", "", x) for x in items]
    if any(len(x.split()) < 2 for x in items):
        return None  # "flat number 1 and number 2"
    items = [x[:1].upper() + x[1:] for x in items]
    head = text[:marks[0].start()].rstrip(" ,.:;")
    return (head + "\n" if head else "") + "\n".join(f"{i}. {x}" for i, x in enumerate(items, 1))


def listed(text):
    """"number one buy milk number two call Ravi" or "first ... second ... third ..." -> a numbered list."""
    marks, at = [], 0
    for words in _NTH:
        m = re.compile(rf"[,.:]?\s*{_L}(number|point|नंबर|पॉइंट|पॉईंट)\s+(?:{words}){_R}[,.:]?\s*", re.I).search(text, at)
        if not m:
            break
        marks.append(m); at = m.end()
    if len(marks) >= 2:
        before = [re.search(r"([\w\u0900-\u097F]+)[ \t]+$", text[:m.start(1)]) for m in marks[:2]]
        first, second = (m[1].lower() if m else "" for m in before)
        if first and (first == second or first in _NUMBER_LABELS):
            return text
        done = _format_list(text, marks)
        if done is not None:
            return done
    for group in _ORD_GROUPS:
        marks, at = [], 0
        for words in group:
            m = re.compile(rf"(?:^|(?<=[,.;:!?।])\s*){_L}(?:{words}){_R}[,:।]?\s*", re.I).search(text, at)
            if not m:
                break
            marks.append(m); at = m.end()
        if len(marks) >= 3:
            done = _format_list(text, marks)
            if done is not None:
                return done
    return text


_ABBR = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "eg", "ie", "no", "vol", "fig", "dept", "inc", "ltd", "co", "approx",
         "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
_OPENER = re.compile(r"^(?:also|next|now|however|finally|so|another)(?![\w])|^(?:आता|तसेच|पण|दुसरं|आणि\s+मग|अब|लेकिन|इसके\s+बाद)(?![\w\u0900-\u097F])", re.I)


def paragraphs(text):
    """Splits long single-block dictations (>60 words) into readable paragraphs at sentence boundaries."""
    if "\n" in text or len(text.split()) <= 60:
        return text
    sents, start = [], 0
    for m in re.finditer(r"([.?!।]+)\s+(?=\S)", text):
        punct = m[1]
        if punct == ".":
            before = text[start:m.start()]
            last = re.search(r"([A-Za-z]+)$", before)
            word = last[1] if last else ""
            if word.lower() in _ABBR or (len(word) == 1 and word.isupper()) or re.search(r"(?<![A-Za-z])[A-Za-z]\.[A-Za-z]$", before):
                continue
        part = text[start:m.end()].strip()
        if part:
            sents.append(part)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        sents.append(tail)
    if len(sents) < 3:
        return text
    counts = [len(s.split()) for s in sents]
    total = sum(counts)
    groups, cur, cur_w, done_w = [], [], 0, 0
    for i, (s, w) in enumerate(zip(sents, counts)):
        if cur:
            left = total - done_w
            opener = bool(_OPENER.match(s))
            if left >= 15 and ((len(cur) >= 2 and cur_w >= 35 and opener) or (len(cur) >= 4 and cur_w >= 40) or (len(cur) >= 2 and cur_w >= 65)):
                groups.append(" ".join(cur))
                cur, cur_w = [], 0
        cur.append(s)
        cur_w += w
        done_w += w
    if cur:
        groups.append(" ".join(cur))
    return "\n\n".join(groups)


_LONG = [(r"can't", "cannot"), (r"won't", "will not"), (r"shan't", "shall not"), (r"let's", "let us"), (r"(do|does|did|is|are|was|were|have|has|had|could|should|would|must|need)n't", r"\1 not"),
         (r"I'm", "I am"), (r"(I|you|we|they|who|there)'ve gotta", r"\1 have to"), (r"(you|we|they|who|there)'re", r"\1 are"), (r"(I|you|we|they|who|could|should|would)'ve", r"\1 have"),
         (r"(I|you|he|she|it|we|they|that|there|who)'ll", r"\1 will"), (r"(it|that|he|she|there|what|who|here|where)'s(?= (?:been|got|become|gone|done|had|\w{3,}ed)\b)", r"\1 has"),
         (r"(it|that|he|she|there|what|who|here|where)'s", r"\1 is"), (r"gonna", "going to"), (r"wanna", "want to"), (r"gotta", "have to"), (r"kinda", "somewhat"), (r"yeah|yep|yup", "yes"), (r"nope", "no"),
         (r"pls|plz", "please"), (r"btw", "by the way"), (r"thanks(?= for\b|[.!]|$)", "thank you")]


def formal(text):
    """Full forms instead of short ones ("I can't" -> "I cannot"), and full stops. Only fixed replacements, so the meaning stays.
    "Don't you think" keeps its short form: "do not you" is wrong."""
    text = text.replace("’", "'")
    for short, long in _LONG:
        def full(m, long=long):
            new = m.expand(long)
            return new[0].upper() + new[1:] if m[0][0].isupper() else new
        text = re.sub(rf"(?<![\w'])(?:{short})(?![\w'])" + (r"(?!\s+(?:I|you|he|she|it|we|they)\b)" if "n't" in short or short in ("can't", "won't", "shan't") else ""), full, text, flags=re.I)
    text = re.sub(r"!+", ".", text)
    if len(text.split()) > 3 and "\n" not in text and re.search(r"[\w\u0900-\u097F]$", text):
        text += "."
    return text


def for_chat(text, style):
    """style: "" as spoken, "formal", "light" without the last full stop, "small" also in small letters."""
    if style == "formal":
        return formal(text)
    if style and text.endswith((".", "।")) and not text.endswith(".."):
        text = text[:-1]
    return text.lower() if style == "small" else text


_GOES_ON = frozenset("""a an the this that these those it its he she we you they my your his her our their me him us them and or but so because if when while where
what which who how why than then as at by for from in into of on to up out off with without about after before over under is are was were be been am do does did done
have has had will would can could should may might must not no yes also just only even still again already very too more most much many some any all both each every
like need want make take give get go going come see say said work use put tell think know look find keep let start stop open close write read right now here there
one two first last new good well oh okay whatever everything something anything other another same""".split())


def join(texts):
    """Pieces cut at a pause: a pause isn't the end of a sentence unless the next piece looks like a new one."""
    out = ""
    for t in filter(None, texts):
        if out.endswith(".") and not re.match(r"[A-Z0-9]", t):
            out = out[:-1]
        first = re.match(r"[A-Z][a-z]*(?![\w'’-])", t)
        if first and re.search(r"[\w,]$", out) and first[0].lower() in _GOES_ON:  # every piece begins with a capital
            t = t[0].lower() + t[1:]
        out += (" " if out else "") + t
    return out

_SPOKEN = [(r"new paragraph|नया पैराग्राफ|नवीन परिच्छेद|नवा परिच्छेद", "\n\n"), (r"new line|next line|नई लाइन|नयी लाइन|नवीन ओळ|नवी ओळ|नई line|नवीन line", "\n"),
           (r"question mark|प्रश्न चिन्ह|प्रश्नचिन्ह", "?"), (r"exclamation mark", "!"), (r"full stop|पूर्ण विराम|पूर्णविराम|फुल स्टॉप", "."),
           (r"comma|कॉमा|अल्प विराम|स्वल्पविराम|अल्पविराम", ",")]


def spoken_marks(text):
    """The models write no punctuation, so it can be said: "comma", "full stop", "question mark", "new line"."""
    for words, mark in _SPOKEN:
        text = re.sub(rf"\s*(?<![\w\u0900-\u097F])(?:{words})(?![\w\u0900-\u097F])\s*", mark if "\n" in mark else mark + " ", text, flags=re.I)
    return re.sub(r" *\n *", lambda m: m[0].strip(" "), text).strip(" ")


_ENTER = r"(?:enter|inter|entre|एंटर|इंटर|एन्टर|एण्टर|एंतर|इंतर|अंटर|ॲंटर|अँटर)"
_COMMAND = rf"(?:(?:press|hit|प्रेस|हिट)\s+(?:the\s+)?{_ENTER}(?:\s+(?:key|करो|कर|करा))?|{_ENTER}\s+(?:press|प्रेस|दबाओ|दबाएं|दबा दो|दाबा|दाब)(?:\s+(?:करो|कर|करा))?)"
_SEND = re.compile(rf"(?:^|[\s,.;।]+){_COMMAND}(?:[\s,.!;।]+{_COMMAND})?[\s.!।]*$", re.I)


def enter_said(text):
    """"I'm coming press enter" -> ("I'm coming", True). Only at the very end."""
    m = _SEND.search(text)
    return (text[:m.start()].rstrip(), True) if m else (text, False)


def capitals(text):
    """Capital letter at the start of English sentences, and for "I"."""
    text = re.sub(r"(?<![\w'])i(?=$|[\s,.?!']|'(?:m|ve|ll|d)\b)", "I", text)
    return re.sub(r"(^|[.!?]\s+|\n)([a-z])", lambda m: m[1] + m[2].upper(), text)


def fit(text, before, after, keep=()):
    """Fit a dictation between known edges of a caret or selection."""
    if not text.strip() or before is None or after is None:
        return text
    left = re.sub(r"[^\S\r\n\v\f\x85\u2028\u2029]+$", "", before)
    right = re.sub(r"^[^\S\r\n\v\f\x85\u2028\u2029]+", "", after)
    devanagari = bool(re.search(r"[\u0900-\u097F]", text))
    first = re.match(r"""[ "'“‘(\[{]*([^\W\d_]+(?:['’][^\W\d_]+)?)""", text)
    if first and not devanagari and left and (left[-1].isalnum() or left[-1] in ",;)]}"):
        word = first[1]
        key = word.casefold().replace("’", "'")
        if key not in {"i", "i'm", "i'll", "i've", "i'd"} and not any(c.isupper() for c in word[1:]) \
                and not any(name.strip() and key == name.split()[0].casefold().replace("’", "'") for name in keep):
            i = first.start(1)
            text = text[:i] + text[i].lower() + text[i + 1:]
    if before and not before[-1].isspace() and before[-1] not in "([{\"'“‘-–—/@#" and not text[0].isspace() and text[0] not in ",.?!;:)]}।":
        text = " " + text
    continues = right and (right[0].islower() or right[0] == "," or devanagari and "\u0904" <= right[0] <= "\u0963" and right[0].isalpha())
    tail = text.rstrip()
    if continues and tail[-1:] in ((".", "।") if devanagari else (".",)) and tail[-2:-1] not in (".", "!", "?", "।"):
        text = tail[:-1] + text[len(tail):]
    if after and after[0].isalnum() and text and not text[-1].isspace():
        text += " "
    return text


def tidy(text, corrections=(), dictionary=(), roman=False, marks=True, clean=True, leave_out=(), defer_names=False):
    text = re.sub(r"\[?\bREDACTED\b\]?\.?", "", text)  # the big model's word for noise
    text = english_words(text)
    text = apostrophes(re.sub(r"[ \t]+", " ", text).strip())
    if clean:
        text = listed(corrected(scratched(fluent(text, leave_out))))
    if marks:
        text = spoken_marks(text)
    if roman:
        text = to_roman(text)
    text = capitals(text)
    deferred = ()
    if defer_names:
        # Joining and transliteration can otherwise bypass the contextual and undo checks.
        fixed = claude_tokens(dictionary, text, roman)
        exclude = lambda start, end, *_: any(start < b and a < end for a, b, _, _ in fixed)
        deferred = {(a, b, name) for a, b, _, name in (*maybe_names(dictionary, text, exclude), *fixed)}
    return apply_corrections(corrections, apply_dictionary(dictionary, text, deferred))
