"""Voice commands: "open Chrome", "यूट्यूब वर गाणी लाव", "click Save". They only work after their own shortcut, never while dictating.
understand() turns the words into actions with fixed rules, so nothing is guessed by an AI model. Hands carries them out.
It never pays, sends, deletes or confirms anything, and never types into a page."""
import ctypes
import ctypes.wintypes as w
import json
import os
import re
import subprocess
import time
from collections import namedtuple
from urllib.parse import quote_plus

import numpy as np

from . import win
from .core import _distance, _key_limit, maybe_names, name_form, sound_key

Action = namedtuple("Action", "kind what say", defaults=("", ""))  # say: what the pill shows
TOKEN = re.compile(r"[\w\u0900-\u097F\u200c\u200d]+(?:[.'’+&-]+[\w\u0900-\u097F\u200c\u200d]+)*")

VERBS = {
    "open": "open launch start ughad ughada ughda khol kholo kholna chalu suru shuru ओपन लॉन्च लाँच स्टार्ट उघड उघडा उघडून उघडं उघडो खोल खोलो खोला खोलना खोलून खोलकर चालू चालु सुरू सुरु शुरू शुरु दाखव दाखवा दिखाओ दिखा show",
    "play": "play lav laav lava lagao chalao bajao vajav प्ले लाव लावा लावून लगा लगाओ लगाना चला चलाओ चलाव चलाना चलव वाजव वाजवा बजाओ बजा ऐकव सुनाओ सुना",
    "close": "close band बंद क्लोज क्लोज़",
    "search": "search find shodh shodha dhundo khojo सर्च शोध शोधा शोधून ढूंढो ढूँढो ढूंढ ढूँढ खोजो खोज",
    "click": "click press tap select dab daba dabao क्लिक दाब दाबा दाबून दबा दबाओ दबाव प्रेस टॅप टैप सिलेक्ट",
}
VERB = {word: kind for kind, words in VERBS.items() for word in words.split()}
VERB_KEYS = {sound_key(word): kind for word, kind in VERB.items() if len(sound_key(word)) >= 5}
FILL = set("""please can could you now just the a an my me for to hey ok okay lekhani want i kindly
कर करा करो करना करून करके दे दो द्या देना दीजिए दिजिए कृपया प्लीज प्लीज़ जरा ज़रा आता अब अभी मला मुझे मेरा मेरी माझं माझा माझी हे ते तो ती वह यह ओके लेखणी लेखनी चल चलो हां हो ना रे अरे
एक kar kara karo de do dya mala mujhe zara jara ata pls""".split())
AFTER = set("वर वरती वरून पर पे में मे मध्ये मधे मधून ला को से on in at from var la ko par pe mein madhe var varti चं चा ची चे का की के".split())
THING = set("app application website site page button link tab window browser ॲप अॅप अ‍ॅप ऐप एप ॲप्लिकेशन एप्लिकेशन वेबसाइट वेबसाईट साइट साईट पेज बटन बटण बटनावर बटणावर बटनवर लिंक टॅब टैब विंडो ब्राउझर ब्राउज़र ब्राउजर".split())
NOT = set("don't dont not never नको नका मत नकोस नाही नहीं".split())
AND = re.compile(r"\s+(?:and then|and|then|आणि|अन्|और|फिर|मग|नंतर)\s+|\s*[,;।]\s*|[.?!]\s+", re.I)
SUFFIX = ("मध्ये", "मधे", "वरती", "वरून", "वर", "ला", "को", "पर", "में")
CHANNEL = {"channel", "चॅनल", "चॅनेल", "चैनल", "चॅनलला"}

# name, page, search page, other spellings
SITES = (
    ("YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query={}", "यूट्यूब युट्यूब युट्युब यूट्युब यू-ट्यूब|you tube|यू ट्यूब|u tube"),
    ("Google", "https://www.google.com/", "https://www.google.com/search?q={}", "गुगल गूगल"),
    ("Gmail", "https://mail.google.com/", "", "जीमेल जिमेल|g mail|जी मेल"),
    ("WhatsApp", "https://web.whatsapp.com/", "", "व्हॉट्सॲप व्हाट्सएप व्हॉट्सअप व्हाट्सऐप वॉट्सऐप व्हॉट्सअॅप वॉट्सॲप whatsup|whats app|व्हॉट्स ॲप|व्हाट्स ऐप|whatsapp web"),
    ("Instagram", "https://www.instagram.com/", "", "इंस्टाग्राम इन्स्टाग्राम इंस्टा insta"),
    ("Facebook", "https://www.facebook.com/", "", "फेसबुक|face book"),
    ("ChatGPT", "https://chatgpt.com/", "", "चॅटजीपीटी चैटजीपीटी|chat gpt|चॅट जीपीटी|चैट जीपीटी"),
    ("Claude", "https://claude.ai/", "", "क्लॉड क्लाउड"),
    ("Gemini", "https://gemini.google.com/", "", "जेमिनी जेमिनाय"),
    ("GitHub", "https://github.com/", "https://github.com/search?q={}", "गिटहब|git hub|गिट हब"),
    ("LinkedIn", "https://www.linkedin.com/", "", "लिंक्डइन लिंक्डिन|linked in"),
    ("X", "https://x.com/", "", "twitter ट्विटर"),
    ("Telegram", "https://web.telegram.org/", "", "टेलिग्राम टेलीग्राम"),
    ("Amazon", "https://www.amazon.in/", "https://www.amazon.in/s?k={}", "ॲमेझॉन अमेज़न अमेझॉन अमेजन अॅमेझॉन"),
    ("Flipkart", "https://www.flipkart.com/", "https://www.flipkart.com/search?q={}", "फ्लिपकार्ट|flip kart"),
    ("Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/{}", "maps मॅप्स मैप्स map नकाशा|google map|गुगल मॅप|गूगल मैप|गुगल मॅप्स"),
    ("Google Drive", "https://drive.google.com/", "", "drive ड्राइव्ह ड्राइव|गुगल ड्राइव्ह|गूगल ड्राइव"),
    ("Google Docs", "https://docs.google.com/", "", "docs डॉक्स|गुगल डॉक्स"),
    ("Google Sheets", "https://sheets.google.com/", "", "sheets शीट्स|गुगल शीट्स"),
    ("Google Calendar", "https://calendar.google.com/", "", "calendar कॅलेंडर कैलेंडर|गुगल कॅलेंडर"),
    ("Google Meet", "https://meet.google.com/", "", "गुगल मीट|गूगल मीट"),
    ("Google Translate", "https://translate.google.com/", "", "translate ट्रान्सलेट ट्रांसलेट"),
    ("Google Photos", "https://photos.google.com/", "", "गुगल फोटोज|google photo"),
    ("Wikipedia", "https://www.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search={}", "विकिपीडिया विकिपिडिया"),
    ("Netflix", "https://www.netflix.com/", "", "नेटफ्लिक्स"),
    ("Hotstar", "https://www.hotstar.com/", "", "हॉटस्टार|jio hotstar|hot star"),
    ("Spotify", "https://open.spotify.com/", "https://open.spotify.com/search/{}", "स्पॉटिफाय स्पॉटिफाई"),
    ("IRCTC", "https://www.irctc.co.in/", "", "आयआरसीटीसी आईआरसीटीसी"),
    ("Kaggle", "https://www.kaggle.com/", "", "कॅगल कैगल"),
)
SITE = {s[0]: s for s in SITES}
BROWSER_EXE = {"Google Chrome": "chrome.exe", "Microsoft Edge": "msedge.exe", "Brave": "brave.exe", "Firefox": "firefox.exe"}
APP_WORDS = {"क्रोम": "chrome", "एज": "edge", "ब्रेव्ह": "brave", "ब्रेव": "brave", "वर्ड": "word", "एक्सेल": "excel", "पॉवरपॉइंट": "powerpoint", "पावरपॉइंट": "powerpoint",
             "नोटपॅड": "notepad", "नोटपैड": "notepad", "कॅल्क्युलेटर": "calculator", "कॅल्क्युलेटर": "calculator", "कैलकुलेटर": "calculator", "कॅलक्युलेटर": "calculator",
             "सेटिंग": "settings", "सेटिंग्ज": "settings", "सेटिंग्स": "settings", "कॅमेरा": "camera", "कैमरा": "camera", "पेंट": "paint", "ब्लेंडर": "blender",
             "व्हीएलसी": "vlc", "वीएलसी": "vlc", "टर्मिनल": "terminal", "घड्याळ": "clock", "setting": "settings", "crome": "chrome", "krome": "chrome", "drone": "chrome", "chrom": "chrome"}
FOLDERS = {"Downloads": "downloads download डाउनलोड डाउनलोड्स डाऊनलोड डाऊनलोड्स", "Documents": "documents डॉक्युमेंट्स डॉक्यूमेंट्स",
           "Pictures": "pictures पिक्चर्स", "Desktop": "desktop डेस्कटॉप", "This PC": "explorer computer संगणक कंप्यूटर"}
FOLDER_PATH = {"Downloads": "shell:Downloads", "Documents": "shell:Personal", "Pictures": "shell:My Pictures", "Desktop": "shell:Desktop", "This PC": "shell:MyComputerFolder"}
FOLDER = {word: name for name, words in FOLDERS.items() for word in words.split()}
FOLDER_WORD = {"folder", "फोल्डर", "फ़ोल्डर"}

# whole sentences without a name in them; the words may come in any order, and nothing else may be said
FIXED = (
    ("down", "Scrolling down", "scroll down|scroll|page down|खाली|खाली स्क्रोल|खाली जा|नीचे|नीचे स्क्रोल|नीचे जाओ|स्क्रोल डाउन|स्क्रोल|निचे"),
    ("up", "Scrolling up", "scroll up|page up|वर स्क्रोल|वर जा|ऊपर|ऊपर स्क्रोल|ऊपर जाओ|स्क्रोल अप|वरती|वरती जा|वर"),
    ("back", "Going back", "back|go back|मागे|मागे जा|पीछे|पीछे जाओ|वापस|वापस जाओ|बॅक|बैक|परत जा"),
    ("forward", "Going forward", "forward|go forward|पुढे|पुढे जा|आगे|आगे जाओ"),
    ("refresh", "Reloading", "refresh|reload|रिफ्रेश|रिलोड|रीलोड|refresh page"),
    ("new tab", "New tab", "new tab|open new tab|नवीन टॅब|नवीन टॅब उघड|नया टैब|नया टैब खोलो|न्यू टॅब|न्यू टैब|न्यू टॅब उघड|new tab उघड|new tab खोलो|नवा टॅब|नवा टॅब उघड"),
    ("next tab", "Next tab", "next tab|पुढचा टॅब|अगला टैब|पुढची टॅब|नेक्स्ट टॅब|नेक्स्ट टैब"),
    ("close tab", "Closing the tab", "close tab|close this tab|टॅब बंद|टैब बंद|tab बंद|हा टॅब बंद|यह टैब बंद"),
    ("minimise", "Making it small", "minimize|minimise|minimize window|मिनिमाइज|मिनिमाईज|लहान"),
    ("desktop", "Showing the desktop", "show desktop|minimize all|सगळं मिनिमाइज"),
    ("pause", "Play or pause", "play|pause|resume|stop music|stop video|pause video|थांबव|थांब|थांबवा|रुको|रोको|रोक|पॉज|पॉझ|play music|resume video|गाणं थांबव|व्हिडिओ थांबव|गाना रोको|वीडियो रोको"),
    ("louder", "Louder", "louder|volume up|increase volume|आवाज वाढव|आवाज वाढवा|आवाज़ बढ़ाओ|आवाज बढ़ाओ|व्हॉल्यूम वाढव|volume वाढव|वॉल्यूम बढ़ाओ|volume बढ़ाओ|मोठा आवाज"),
    ("quieter", "Quieter", "quieter|volume down|decrease volume|lower volume|आवाज कमी|आवाज़ कम|आवाज कम|व्हॉल्यूम कमी|वॉल्यूम कम|volume कमी|volume कम"),
    ("mute", "Sound off or on", "mute|unmute|म्यूट|अनम्यूट|आवाज बंद|आवाज़ बंद"),
    ("next", "Next one", "next song|next video|next|पुढचं गाणं|पुढचे गाणे|अगला गाना|नेक्स्ट|पुढचा व्हिडिओ|अगला वीडियो"),
)
PAY = set("pay payment payments upi पे पेमेंट पेमेन्ट भुगतान पैसे".split())
# buttons that only the user may press, also when the program shows them in another language
NEVER = re.compile(r"\b(pay|payment|send|delete|remove|buy|purchase|order|checkout|confirm|submit|transfer|withdraw|donate|erase|format|uninstall|subscribe|"
                   r"post|publish|share|reply|forward|discard|reset|accept|agree|allow|authori[sz]e|approve|sign ?out|log ?out|shut ?down|restart|place bid|don'?t save|empty|unsubscribe|deactivate|install)\b"
                   r"|पाठव|भेज|हटा|मिटा|डिलीट|काढून|खरेद|खरीद|पेमेंट|भुगतान|पैसे|सबमिट|कन्फर्म|पुष्टी|पुष्टि|ऑर्डर|सेंड|शेअर|शेयर|पोस्ट|स्वीकार|सहमत|परवानगी|अनुमति", re.I)


def _norm(token):
    return token.lower().replace("’", "'").replace("\u200d", "").replace("\u200c", "").replace("अॅ", "ॲ")


def _key(text):
    return "".join(sound_key(APP_WORDS.get(_norm(t), _norm(t))) for t in TOKEN.findall(text))


def _spellings(site):
    groups = site[3].split("|")
    return [site[0], *groups[0].split(), *groups[1:]]


_SITE_KEYS = {}
_TOGETHER = [(re.compile(r"(?<!\w)" + r"[\s-]+".join(map(re.escape, n.split())) + r"(?!\w)", re.I), s[0]) for s in SITES for n in _spellings(s)[1:] if " " in n]
for _s in SITES:
    for _name in _spellings(_s):
        _SITE_KEYS.setdefault("".join(_norm(t) for t in TOKEN.findall(_name)), _s[0])
        if len(_key(_name)) >= 4:
            _SITE_KEYS.setdefault(_key(_name), _s[0])


def _strip(token):
    """यूट्यूबवर -> यूट्यूब"""
    for end in SUFFIX:
        if token.endswith(end) and len(token) > len(end) + 2:
            return token[:-len(end)]
    return token


def _site(words):
    plain = "".join(map(_norm, words))
    found = _SITE_KEYS.get(plain) or (_SITE_KEYS.get(_key(" ".join(words))) if len(_key(" ".join(words))) >= 4 else None)
    if not found and words and _strip(_norm(words[-1])) != _norm(words[-1]):
        found = _SITE_KEYS.get("".join(map(_norm, words[:-1])) + _strip(_norm(words[-1])))
    return found


def _verb(token):
    token = _norm(token)
    return VERB.get(token) or VERB_KEYS.get(sound_key(token))


def _trim(tokens, extra=frozenset()):
    """Without the small words at both ends; those in the middle belong to the name."""
    small = lambda t: _norm(t) in FILL or _norm(t) in AFTER or _norm(t) in extra
    tokens = list(tokens)
    while tokens and small(tokens[0]):
        tokens.pop(0)
    while tokens and small(tokens[-1]):
        tokens.pop()
    return tokens


def _take_site(tokens):
    """-> (site, tokens without it): only at the beginning or the end, where people say it."""
    for n in (3, 2, 1):
        if len(tokens) < n:
            continue
        for at in (0, len(tokens) - n):
            name = _site(tokens[at:at + n])
            if name:
                rest = tokens[:at] + tokens[at + n:]
                return name, rest
    for i, t in enumerate(tokens[:-1]):  # "lofi YouTube वर लाव": a word like वर or on right beside it
        if _site([t]) and (_norm(tokens[i + 1]) in AFTER or i and _norm(tokens[i - 1]) in ("on", "in")):
            return _site([t]), tokens[:i] + tokens[i + 1:]
    return None, tokens


def _take_browser(tokens, apps):
    """"क्रोममध्ये YouTube उघड", "open Gmail in Chrome" -> (chrome.exe, the rest)"""
    for i, t in enumerate(tokens):
        attached = _strip(_norm(t)) != _norm(t)
        beside = i + 1 < len(tokens) and _norm(tokens[i + 1]) in AFTER or i and _norm(tokens[i - 1]) in ("in", "on")
        if not (attached or beside):
            continue
        word = _strip(_norm(t)) if attached else _norm(t)
        word = APP_WORDS.get(word, word)
        for name, exe in BROWSER_EXE.items():
            if word in name.lower().split() and word not in ("google", "microsoft") and name in apps:
                rest = tokens[:i] + tokens[i + 1 + (not attached and i + 1 < len(tokens) and _norm(tokens[i + 1]) in AFTER):]
                if rest and _norm(rest[-1]) == "in":
                    rest.pop()
                return exe, [x for x in rest if _norm(x) not in ("google", "microsoft") or len(rest) == 1]
    return "", tokens


def find_app(spoken, apps):
    """The installed program whose name was said, or None. Close spellings count, a mere resemblance doesn't."""
    said = [APP_WORDS.get(_norm(t), _norm(t)) for t in TOKEN.findall(spoken)]
    key, best = "".join(map(sound_key, said)), []
    if not key:
        return None
    for name in apps:
        parts = [_norm(t) for t in TOKEN.findall(name)]
        if parts == said:
            return name
        whole = "".join(map(sound_key, parts))
        if whole == key:
            best.append((1, len(name), name))
        elif any(parts[i:i + len(said)] == said for i in range(len(parts))):
            best.append((2 + (parts[-len(said):] != said), len(name), name))
        elif len(key) >= 4 and any("".join(map(sound_key, parts[i:j])) == key for i in range(len(parts)) for j in range(i + 1, len(parts) + 1)):
            best.append((4, len(name), name))
        elif whole[:1] == key[:1] and _distance(whole, key) <= _key_limit(min(len(whole), len(key))):
            best.append((5, len(name), name))
    return min(best)[2] if best else None


def _apart(a, b):
    """How differently two sound keys sound, 0 to 1. A wrong vowel counts for little: kloud, klaud."""
    row = [0.5 * i if i and b[i - 1] in "aeiou" else float(i) for i in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        cost = lambda c: 0.5 if c in "aeiou" else 1.0
        prev, row[0] = row[0], row[0] + cost(x)
        for j, y in enumerate(b, 1):
            swap = 0 if x == y else 0.4 if x in "aeiou" and y in "aeiou" else 1.0
            prev, row[j] = row[j], min(row[j] + cost(x), row[j - 1] + cost(y), prev + swap)
    return row[-1] / max(len(a), len(b), 1)


def nearest(spoken, apps):
    """For a name that fits nothing exactly: the program or site that sounds most like it, if it is clearly the closest. -> (kind, name)"""
    said = [_norm(t).replace("'", "") for t in TOKEN.findall(spoken)]
    key, first = "".join(map(sound_key, said)), {}
    if len(key) < 4:
        return None
    for kind, names in (("app", [(n, n) for n in apps]), ("site", [(w, s[0]) for s in SITES for w in _spellings(s)])):
        for way, name in names:
            parts = [_norm(t) for t in TOKEN.findall(way)]
            initials = len(said) > 1 and len(parts) > len(said) and parts[-1] == said[-1] and "".join(p[0] for p in parts[:-1]) == "".join(said[:-1])  # VS Code
            keys = ["".join(map(sound_key, parts)), *(sound_key(p) for p in parts if len(parts) > 1 and len(p) > 4)]
            far = 0.0 if initials else min(_apart(key, k) + 0.03 * (i > 0) for i, k in enumerate(keys) if k)
            same = name.split()[0].lower()  # Telegram Desktop and the site Telegram are one thing
            if same not in first or (far, kind) < first[same][:2]:
                first[same] = (far, kind, name)
    ranked = sorted(first.values())
    if ranked and ranked[0][0] <= 0.25 and (len(ranked) < 2 or ranked[1][0] - ranked[0][0] >= 0.08):
        return ranked[0][1:]
    return None


# In a dictation "cloud" may be the cloud or Claude. Without a model that reads the sentence, the words beside it decide.
NAMED_BEFORE = set("open launch ask asked asking tell told telling use used using uses install installed uninstall via ओपन यूज युज".split())
NAMED_AFTER = set("""app apps application code opus sonnet haiku token tokens chat ai subscription plugin ॲप ऐप ॲप्लिकेशन एप्लिकेशन कोड टोकन टोकन्स एआय एआई
उघड उघडा उघडून खोल खोलो ओपन चालू install इन्स्टॉल""".split())
ASKED_AFTER = {("ला", "सांग"), ("ला", "सांगा"), ("ला", "विचार"), ("ला", "विचारा"), ("ला", "सांगितलं"), ("को", "बोलो"), ("को", "बोल"), ("को", "पूछो"), ("को", "पूछ"), ("को", "बताओ"), ("se", "pucho"), ("से", "पूछो"), ("कडून", "करून")}
NOT_NAMED = set("""storage server servers computing backup backups based service services provider providers platform platforms run hosting native
स्टोरेज सर्व्हर सर्वर बॅकअप सर्व्हिस""".split())
OFTEN_NAMED = frozenset("claude chatgpt gemini codex antigravity github notion figma canva youtube whatsapp telegram instagram blender chrome vercel docker".split())
USES = {"use", "used", "using", "uses", "via"}
ARTICLES = {"the", "my", "our", "your", "this", "that", "a"}
LINKS = {"or", "and", "किंवा", "आणि", "या", "और", "वा"}


def name_programs(text, apps, ignored=()):
    """Writes the program's name where a word that sounds like it clearly means the program. -> (text, [(heard, name)])"""
    names = list(dict.fromkeys([*(re.sub(r"\s+[\d.]+$", "", a) for a in apps), *(s[0] for s in SITES)]))
    tokens = [(m.start(), m.end(), _norm(m[0])) for m in TOKEN.finditer(text)]
    at, changes = {s: i for i, (s, _, _) in enumerate(tokens)}, []
    for start, end, heard, name in maybe_names(names, text, lambda s, e, h, n: (name_form(h), name_form(n)) in ignored):
        i = at.get(start)
        if i is None or len(TOKEN.findall(name)) > 2 or heard.lower() in (name.lower() + "s", name.lower()):
            continue
        j = next((k for k in range(i, len(tokens)) if tokens[k][1] >= end), i)
        word = lambda k: tokens[k][2] if 0 <= k < len(tokens) else ""
        b = i - 1
        while word(b) in ARTICLES:
            b -= 1
        if b < i - 1 and word(b) in USES:  # "use the cloud" isn't "use Claude"
            b = -1
        if word(j + 1) in NOT_NAMED or word(b) in ("google", "oracle", "aws", "azure"):
            continue
        pair = lambda k: word(k) in OFTEN_NAMED or word(k) + word(k + 1) in OFTEN_NAMED
        beside = pair(j + 1) or word(j + 1) in LINKS and pair(j + 2) or word(b) in LINKS and (pair(b - 1) or pair(b - 2)) or word(b) in OFTEN_NAMED
        if word(b) in NAMED_BEFORE or word(j + 1) in NAMED_AFTER or (word(j + 1), word(j + 2)) in ASKED_AFTER or beside and name.lower() in OFTEN_NAMED:
            changes.append((start, end, heard, name))
    for start, end, _, name in sorted(changes, reverse=True):
        text = text[:start] + name + text[end:]
    return text, [(heard, name) for _, _, heard, name in changes]


def _address(tokens):
    """"example.com", "example dot com", "example डॉट कॉम\""""
    text = re.sub(r"\s*(?:\bdot\b|डॉट)\s*", ".", " ".join(tokens), flags=re.I)
    text = text.replace(".कॉम", ".com").replace(".इन", ".in").replace(" ", "").lower()
    return text if re.fullmatch(r"(?:[a-z0-9-]+\.)+(?:com|in|org|net|ai|io|dev|edu|gov|app|co)", text) else ""


def _one(text, apps):
    tokens = TOKEN.findall(text)
    plain = [_norm(t) for t in tokens]
    if not tokens or NOT & set(plain):
        return None
    core = [t for t in plain if t not in FILL]
    said = " ".join(core)
    for kind, say, ways in FIXED:
        for way in ways.split("|"):
            if said == way or " ".join(t for t in plain if t not in FILL or t in way.split()) == way:
                return Action(kind, "", say)
    lead = next((i for i, t in enumerate(plain) if t not in FILL), None)
    if lead is None:
        return None
    kind, at = _verb(tokens[lead]), lead
    if not kind:
        for i in range(len(tokens) - 1, -1, -1):
            if plain[i] in FILL:
                continue
            kind, at = _verb(tokens[i]), i
            break
    googled = plain[lead] in ("google", "गुगल", "गूगल") and len(core) > 1
    if not kind and googled:
        kind, at = "search", lead
    if PAY & set(plain) and kind not in ("search", "play"):
        return Action("refuse", "", "Payments stay in your hands. Say “open” and the app's name")
    if not kind:
        return None
    rest = _trim(tokens[:at] + tokens[at + 1:])
    if kind != "search" and kind != "play" and len(rest) > 8:
        return None
    if kind == "click":
        name = " ".join(_trim(rest, THING))
        return Action("click", name, f"Looking for “{name}”") if name else None
    if kind == "close":
        what = [t for t in rest if _norm(t) not in THING and _norm(t) not in ("this", "it", "हा", "ही", "हें", "इसे", "ये", "याला")]
        if not what:
            return Action("close", "", "Closing this window")
        app = find_app(" ".join(what), apps)
        return Action("close", app, f"Closing {app}") if app else None
    if kind == "open":
        name = _trim(rest, THING) or rest
        if not name:
            return None
        words = [_norm(t) for t in name]
        folder = next((FOLDER[x] for x in words if x in FOLDER), None)
        if folder and all(x in FOLDER or x in FOLDER_WORD or x in ("file", "फाइल", "फाईल") for x in words):
            return Action("folder", folder, f"Opening {folder}")
        app = None if words in (["google"], ["गुगल"], ["गूगल"]) else find_app(" ".join(name), apps) or find_app(_site(name) or "", apps)
        if app:
            return Action("app", app, f"Opening {app}")
    browser, rest = _take_browser(rest, apps)
    site, left = _take_site(_trim(rest, THING if kind == "open" else frozenset()))
    channel = any(_norm(t) in CHANNEL for t in left)
    if channel:
        left = [t for t in left if _norm(t) not in CHANNEL]
    query = " ".join(_trim(left, THING if kind == "open" else frozenset()))
    if kind == "play":
        song = re.sub(r"^(?:song|गाणं|गाणे|गाना)\s+(?=\S)", "", query)
        if site not in (None, "YouTube"):
            return Action("page", (SITE[site][2].format(quote_plus(query)) if query and SITE[site][2] else SITE[site][1], browser), f"Opening {site}")
        if not song:
            return Action("page", (SITE["YouTube"][1], browser), "Opening YouTube") if site else None
        return Action("channel" if channel else "play", (song, browser), f"Playing “{song}” on YouTube" if not channel else f"Opening the channel “{song}”")
    if kind == "search":
        site = site or "Google"
        if not query:
            return None
        if not SITE[site][2]:
            return Action("page", (SITE[site][1], browser), f"Opening {site}")
        return Action("page", (SITE[site][2].format(quote_plus(query)), browser), f"Searching {site} for “{query}”")
    if channel and query:
        return Action("channel", (query, browser), f"Opening the channel “{query}”")
    if site and not query:
        return Action("page", (SITE[site][1], browser), f"Opening {site}")
    if site and SITE[site][2]:
        return Action("page", (SITE[site][2].format(quote_plus(query)), browser), f"Searching {site} for “{query}”")
    where = _address(_trim(rest, THING))
    if where:
        return Action("page", ("https://" + where + "/", browser), f"Opening {where}")
    close = nearest(" ".join(name), apps)
    if close:
        return Action("app", close[1], f"Opening {close[1]}") if close[0] == "app" else Action("page", (SITE[close[1]][1], browser), f"Opening {close[1]}")
    return Action("unknown", " ".join(name), f"I can't find “{' '.join(name)}” on this PC")


def understand(text, apps=()):
    """-> up to three actions, or [] when it isn't a command"""
    text = re.sub(r"[“”\"]", "", text).strip()
    for spoken, name in _TOGETHER:  # you tube -> YouTube
        text = spoken.sub(name, text)
    parts, whole = [], [p for p in re.split(AND, text) if p and p.strip()]
    joints = re.findall(AND, text)
    for i, part in enumerate(whole):
        got = _one(part, apps)
        if parts and (got is None or got.kind == "unknown" or not any(_verb(t) for t in TOKEN.findall(part))) \
                and not (got and got.kind not in ("unknown", "pause", "next")):
            parts[-1] += (joints[i - 1] if i - 1 < len(joints) else " ") + part  # "rock and roll"
        else:
            parts.append(part)
    if len(parts) > 3:
        return []
    out = [_one(p, apps) for p in parts]
    if not out or None in out:
        one = _one(text, apps)
        return [one] if one else []
    if len(out) > 1:  # "open YouTube and play …" needs one page, not two
        out = [a for i, a in enumerate(out) if not (a.kind == "page" and a.what[0] == SITE["YouTube"][1] and i + 1 < len(out) and out[i + 1].kind in ("play", "channel"))]
        for i in range(len(out) - 1):  # "open Chrome and search …": in that browser, without an empty window before it
            if out[i].kind == "app" and out[i].what in BROWSER_EXE and out[i + 1].kind in ("page", "play", "channel") and not out[i + 1].what[1]:
                out[i + 1] = out[i + 1]._replace(what=(out[i + 1].what[0], BROWSER_EXE[out[i].what]))
                out[i] = None
        out = [a for a in out if a]
    return out


def quiet_since(wav, rate=16000):
    """Seconds of quiet after the last words, or None when nothing was said yet."""
    n = rate // 20
    if len(wav) < 6 * n:
        return None
    x = np.asarray(wav[:len(wav) // n * n], np.float64).reshape(-1, n)
    db = 10 * np.log10(np.maximum((x * x).mean(1), 1e-10))
    loud, floor = np.percentile(db, 97), np.percentile(db, 10)
    if loud < -50 or loud - floor < 10:
        return None
    spoken = np.flatnonzero(db > max(floor + 6, loud - 25))
    if len(spoken) < 4 or spoken[-1] < 12 and len(spoken) < 8:  # a click, or the app's own sound at the start
        return None
    return (len(db) - 1 - spoken[-1]) / 20


JUNK = re.compile(r"uninstall|read ?me|documentation|\bhelp\b|website|manual|licen[sc]e|release notes|\bfaqs?\b|what's new|\bweb ?site\b|report a|deinstall", re.I)


def installed():
    """{name: id} of the programs in the Start menu"""
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                         capture_output=True, timeout=20, creationflags=0x08000000, stdin=subprocess.DEVNULL).stdout
    got = json.loads(out.decode("utf-8", "replace") or "[]")
    return {a["Name"]: a["AppID"] for a in (got if isinstance(got, list) else [got])
            if a.get("Name") and a.get("AppID") and not JUNK.search(a["Name"])
            and not re.search(r"^https?:|\.(?:url|html?|txt|pdf|chm|rtf|md)$", a["AppID"], re.I)}


P = ctypes.c_void_p
BUTTON, CHECK, COMBO, EDIT, LINK, LISTITEM, MENUITEM, RADIO, TABITEM, TREEITEM, SPLIT = 50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50024, 50031
CLICKABLE = {BUTTON, CHECK, COMBO, EDIT, LINK, LISTITEM, MENUITEM, RADIO, TABITEM, TREEITEM, SPLIT}
PATTERNS = ((10000, "fb377fbe-8ea6-46d5-9c73-6499642d3059"), (10010, "a8efa66a-0fda-421a-9194-38021f3578ea"),
            (10015, "94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70"), (10005, "619be086-1f4e-4ee4-bafa-210128738730"))  # invoke, select, toggle, expand
VALUE = (10002, "a94cd8b1-0844-4cd6-9d2d-640537ab39e9")
Item = namedtuple("Item", "name kind box element")


def _same_place(a, b):
    """One lies inside the other: a button and the link around it."""
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3] or b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2] and b[3] >= a[3]


def _bones(text):
    """Only the consonants: सेव्ह and Save, कॅन्सल and Cancel"""
    text = re.sub(r"c(?=[eiy])", "s", text.lower())
    return re.sub(r"[aeiouyh\W]", "", "".join(sound_key(t) for t in TOKEN.findall(text)))


def pick(name, items):
    """-> (the item that was named or None, how many fit equally well)"""
    said = " ".join(map(_norm, TOKEN.findall(name)))
    key, ranked = _key(name), []
    bones = _bones(name) if re.search(r"[\u0900-\u097F]", name) else ""
    if not said:
        return None, 0
    for item in items:
        words = [_norm(t) for t in TOKEN.findall(item.name)]
        text, own = " ".join(words), "".join(sound_key(t) for t in words)
        if text == said:
            rank = 0
        elif own == key and len(key) >= 3:
            rank = 1
        elif f" {text} ".startswith(f" {said} "):
            rank = 2
        elif f" {said} " in f" {text} " and len(said) >= 3:
            rank = 3
        elif own[:1] == key[:1] and len(key) >= 5 and _distance(own, key) <= max(1, _key_limit(min(len(own), len(key)))):
            rank = 4
        elif len(key) >= 5 and key in own:
            rank = 5
        elif len(bones) >= 2 and bones == _bones(item.name):
            rank = 6
        else:
            continue
        ranked.append((rank, item))
    if not ranked:
        return None, 0
    top = min(r for r, _ in ranked)
    best = []
    for rank, item in ranked:
        if rank == top and not any(_same_place(item.box, b.box) for b in best):
            best.append(item)
    return (best[0], 1) if len(best) == 1 else (None, len(best))


class Hands:
    """Carries the actions out. Use it from one thread only. tell(text) shows something in the pill."""

    def __init__(self, tell, log, diary=lambda text: None):
        self.tell, self.log, self.diary = tell, log, diary
        self.apps, self.ui, self.looked = {}, None, 0.0

    def refresh(self):
        if not self.apps or time.monotonic() - self.looked > 300:
            try:
                self.apps, self.looked = installed(), time.monotonic()
            except Exception as e:
                self.log(e)
        return self.apps

    def run(self, actions):
        for i, action in enumerate(actions):
            if i:
                time.sleep(1.0)
                self.tell(action.say)
            try:
                problem = self._do(action)
            except Exception as e:
                self.log(e)
                problem = "That didn't work. Please try again"
            self.diary(f"voice command {action.kind}: {'refused or failed' if problem else 'done'}")
            if problem:
                return self.tell(problem)

    def _do(self, a):
        if a.kind in ("refuse", "unknown"):
            return a.say
        if a.kind == "app":
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + self.apps[a.what]], close_fds=True)
        elif a.kind == "folder":
            subprocess.Popen(["explorer.exe", FOLDER_PATH[a.what]], close_fds=True)
        elif a.kind == "page":
            self._page(*a.what)
        elif a.kind in ("play", "channel"):
            return self._youtube(a.kind, *a.what)
        elif a.kind == "click":
            return self._click(a.what)
        elif a.kind == "close":
            return self._close(a.what)
        else:
            return self._keys(a.kind)

    def _page(self, url, browser=""):
        if not url.startswith("https://"):
            raise ValueError("not a web page")
        os.startfile(browser, arguments=url) if browser else os.startfile(url)

    def _close(self, app):
        window = win.front()[0]
        if not window or win._class(window) in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return "No window is open in front"
        if win.front()[1] == os.getpid():
            return "Lekhani's own window stays. Close it yourself"
        if app and find_app(app, [win.title_of(window).split(" - ")[-1].split(" — ")[-1]]) is None:
            return f"{app} isn't in front. Click its window first"
        ctypes.windll.user32.PostMessageW(w.HWND(window), 0x10, 0, 0)  # the program itself asks about unsaved work

    def _keys(self, kind):
        program = win.target()[1] or ""
        browser = program in win.BROWSERS
        media = {"pause": 0xB3, "next": 0xB0, "mute": 0xAD, "louder": 0xAF, "quieter": 0xAE}
        ctrl, shift, alt, windows = 0x11, 0x10, 0x12, 0x5B
        if kind in media:
            for _ in range(5 if kind in ("louder", "quieter") else 1):
                self._press(media[kind])
        elif kind in ("down", "up"):
            self._press(0x22 if kind == "down" else 0x21)
        elif kind == "minimise":
            ctypes.windll.user32.ShowWindow(w.HWND(win.front()[0]), 6)
        elif kind == "desktop":
            self._press(windows, 0x44)
        elif not browser:
            return "That works in a browser. Click its window first"
        else:
            self._press(*{"back": (alt, 0x25), "forward": (alt, 0x27), "refresh": (0x74,), "new tab": (ctrl, 0x54),
                          "next tab": (ctrl, 0x09), "close tab": (ctrl, 0x57)}[kind])

    def _press(self, *keys):
        if keys[0] not in (0xB3, 0xB0, 0xAD, 0xAF, 0xAE):
            for _ in range(20):  # the shortcut's own keys may still be down
                if not win.held_modifiers():
                    break
                time.sleep(0.05)
        send = ctypes.windll.user32.keybd_event
        far = lambda k: 1 if k in (0x21, 0x22, 0x25, 0x27, 0x5B) or 0xAD <= k <= 0xB3 else 0
        for k in keys:
            send(k, 0, far(k), 0)
        for k in reversed(keys):
            send(k, 0, far(k) | 2, 0)

    # ---- what the window in front shows

    def _items(self, window, kinds=CLICKABLE):
        from .loopback import GUID, _call, _release, ole32
        if self.ui is None:
            ole32.CoInitializeEx(None, 0)
            ui = P()
            ole32.CoCreateInstance(ctypes.byref(GUID("ff48dba4-60ef-4201-aa87-54103eef594e")), None, 1,
                                   ctypes.byref(GUID("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")), ctypes.byref(ui))
            self.ui = ui
        root, want, every, found, out = P(), P(), P(), P(), []
        try:
            _call(self.ui, 6, [w.HWND, P], window, ctypes.byref(root))
            _call(self.ui, 20, [P], ctypes.byref(want))
            for prop in (30003, 30005, 30010, 30022, 30001):  # kind, name, enabled, off screen, place
                _call(want, 3, [ctypes.c_int], prop)
            _call(self.ui, 18, [P], ctypes.byref(every))
            _call(root, 8, [ctypes.c_int, P, P, P], 4, every, want, ctypes.byref(found))
            count = ctypes.c_int()
            _call(found, 3, [P], ctypes.byref(count))
            for i in range(count.value):
                element, kind, on, off, box, text = P(), ctypes.c_int(), w.BOOL(), w.BOOL(), w.RECT(), P()
                _call(found, 4, [ctypes.c_int, P], i, ctypes.byref(element))
                keep = False
                try:
                    _call(element, 53, [P], ctypes.byref(kind))
                    if kind.value not in kinds:
                        continue
                    _call(element, 60, [P], ctypes.byref(on)); _call(element, 70, [P], ctypes.byref(off)); _call(element, 75, [P], ctypes.byref(box))
                    if not on.value or off.value or box.right <= box.left or box.bottom <= box.top:
                        continue
                    name = self._name(element)
                    if name:
                        keep = True
                        out.append(Item(name, kind.value, (box.left, box.top, box.right, box.bottom), element))
                except OSError:
                    pass  # it vanished while the page was still being built
                finally:
                    if not keep:
                        _release(element)
            return out
        finally:
            for x in (found, every, want, root):
                _release(x)

    def _name(self, element, index=55):
        from .learn import oleaut32
        from .loopback import _call
        s = P()
        _call(element, index, [P], ctypes.byref(s))
        if not s:
            return ""
        text = ctypes.wstring_at(s, oleaut32.SysStringLen(s))
        oleaut32.SysFreeString(s)
        return text.strip()

    def _drop(self, items):
        from .loopback import _release
        for item in items:
            _release(item.element)

    def _pattern(self, element, number, iid):
        from .loopback import GUID, _call
        p = P()
        try:
            _call(element, 14, [ctypes.c_int, P, P], number, ctypes.byref(GUID(iid)), ctypes.byref(p))
        except OSError:
            return None
        return p if p else None

    def _use(self, item):
        from .loopback import _call, _release
        if item.kind in (EDIT, COMBO):
            _call(item.element, 3, [])
            return True
        for number, iid in PATTERNS:
            p = self._pattern(item.element, number, iid)
            if p:
                try:
                    _call(p, 3, [])
                    return True
                except OSError as e:
                    self.log(e)
                finally:
                    _release(p)
        return False

    def _click(self, name):
        if NEVER.search(name):
            return f"“{name}” is for you to press"
        window, pid = win.front()
        if not window or pid == os.getpid():
            return "Click the window with that button first"
        items, count, item = [], 0, None
        try:
            for wait in (0, 0.5, 1.0):  # a browser only builds the list when somebody asks for it
                time.sleep(wait)
                self._drop(items)
                try:
                    items = self._items(window)
                except OSError:
                    items = []
                item, count = pick(name, items)
                if item or count:
                    break
            if count > 1:
                return f"“{name}” is there {count} times. Say more of its text"
            if not item:
                return f"I can't see “{name}” here"
            if NEVER.search(item.name):
                return f"“{item.name[:40]}” is for you to press"
            if win.front()[0] != window:
                return "You went to another window"
            if not self._use(item):
                return f"“{item.name[:40]}” can't be pressed this way"
            self.tell(f"Pressed “{item.name[:40]}”")
        finally:
            self._drop(items)

    def _youtube(self, kind, query, browser):
        """Opens the results and then the first one that isn't an advertisement."""
        before = win.front()[0]
        url = SITE["YouTube"][2].format(quote_plus(query)) + ("&sp=EgIQAg%253D%253D" if kind == "channel" else "")
        self._page(url, browser)
        sign = re.compile(r"youtube\.com/(?:@|channel/)" if kind == "channel" else r"youtube\.com/watch\?v=")
        words = [_norm(t) for t in TOKEN.findall(query)]
        from .loopback import _release
        end = time.monotonic() + 15
        while time.monotonic() < end:
            time.sleep(0.7)
            window = win.front()[0]
            title = _norm(win.title_of(window) or "")
            if "youtube" not in title or not all(x in title for x in words[:3]):
                continue
            try:
                items = self._items(window, {LINK})
            except OSError:
                continue
            try:
                for item in items:
                    p = self._pattern(item.element, *VALUE)
                    if not p:
                        continue
                    try:
                        address = self._name(p, 4)
                    except OSError:
                        continue
                    finally:
                        _release(p)
                    if sign.search(address) and "/shorts/" not in address and win.front()[0] == window:
                        if self._use(item):
                            return None
            finally:
                self._drop(items)
        return "The results are open. Pick one yourself"
