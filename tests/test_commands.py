import unittest

import numpy as np

from boltype.commands import Item, NEVER, find_app, pick, quiet_since, understand

APPS = {n: n for n in ("Google Chrome", "Brave", "Calculator", "Word", "Excel", "Notepad", "Settings", "VLC media player", "Blender 5.1", "Telegram Desktop",
                       "Microsoft Edge", "Word Pad Classic", "Camera", "Paint", "Visual Studio Code", "Outlook", "File Explorer", "Google Play Games")}


def short(text):
    return [(a.kind, a.what[0] if isinstance(a.what, tuple) else a.what) for a in understand(text, APPS)]


class Understand(unittest.TestCase):
    def each(self, kind, what, *ways):
        for text in ways:
            with self.subTest(text):
                self.assertEqual(short(text), [(kind, what)])

    def test_open_programs(self):
        self.each("app", "Google Chrome", "Open Chrome.", "open google chrome", "Chrome उघड", "क्रोम उघड.", "क्रोम उघडा", "क्रोम चालू कर", "क्रोम खोलो", "क्रोम ओपन कर", "ओपन क्रोम",
                  "please open Chrome", "मला क्रोम उघडून दे", "chrome open karo", "Can you open Chrome?", "क्रोम शुरू करो")
        self.each("app", "Calculator", "कॅल्क्युलेटर उघड", "कैलकुलेटर खोलो", "open the calculator app", "start calculator")
        self.each("app", "Blender 5.1", "open Blender", "ब्लेंडर उघड")
        self.each("app", "Telegram Desktop", "open Telegram", "टेलिग्राम उघड")
        self.each("app", "Word", "open Word", "वर्ड उघड")
        self.each("app", "Settings", "सेटिंग्ज उघड", "open settings")
        self.each("folder", "Downloads", "open downloads", "डाउनलोड फोल्डर उघड", "open my downloads folder")

    def test_open_pages(self):
        y = "https://www.youtube.com/"
        self.each("page", y, "open YouTube", "यूट्यूब उघड", "YouTube खोलो", "युट्यूब चालू कर", "Open YouTube in Chrome", "क्रोममध्ये यूट्यूब उघड", "क्रोम में यूट्यूब खोलो", "YouTube लाव", "Open you tube.")
        self.assertEqual(understand("क्रोममध्ये यूट्यूब उघड", APPS)[0].what[1], "chrome.exe")
        self.each("page", "https://web.whatsapp.com/", "open WhatsApp", "व्हॉट्सॲप उघड", "व्हाट्सएप खोलो")
        self.each("page", "https://mail.google.com/", "जीमेल उघड", "open my Gmail")
        self.each("page", "https://example.com/", "open example.com", "open example dot com")
        self.each("page", "https://www.google.com/", "open Google", "गुगल उघड")

    def test_play(self):
        self.each("play", "lofi music", "play lofi music", "Play lofi music on YouTube", "YouTube वर lofi music लाव", "यूट्यूबवर lofi music लाव", "lofi music YouTube वर लाव", "यूट्यूब पर lofi music चलाओ",
                  "open YouTube and play lofi music", "यूट्यूब उघड आणि lofi music लाव")
        self.each("play", "rock and roll", "play rock and roll")
        self.each("channel", "MrBeast", "open YouTube channel MrBeast", "MrBeast channel उघड", "open the MrBeast channel on YouTube", "MrBeast चॅनल लाव")

    def test_search(self):
        g = "https://www.google.com/search?q="
        self.each("page", g + "weather+in+Pune", "search weather in Pune", "Search for weather in Pune", "google weather in Pune", "weather in Pune सर्च कर", "गुगल वर weather in Pune शोध", "Search Google for weather in Pune")
        self.each("page", "https://www.amazon.in/s?k=headphones", "search headphones on Amazon", "ॲमेझॉन वर headphones शोध")
        got = understand("open Chrome and search for cricket score", APPS)
        self.assertEqual([(a.kind, a.what) for a in got], [("page", (g + "cricket+score", "chrome.exe"))])

    def test_click_and_keys(self):
        self.each("click", "Save", "click Save", "Save वर क्लिक कर", "click the Save button", "Save बटन दाब", "Save button दबाओ", "press save".replace("save", "Save"))
        self.each("click", "New chat", "click on New chat")
        self.each("down", "", "scroll down", "खाली जा", "नीचे स्क्रोल करो", "खाली स्क्रोल कर")
        self.each("up", "", "scroll up", "वर जा", "ऊपर जाओ")
        self.each("back", "", "go back", "मागे जा", "पीछे जाओ")
        self.each("new tab", "", "open a new tab", "नवीन टॅब उघड", "नया टैब खोलो")
        self.each("close tab", "", "close this tab", "टॅब बंद कर", "close the tab")
        self.each("pause", "", "pause", "play", "गाणं थांबव", "pause the video")
        self.each("louder", "", "volume up", "आवाज वाढव", "आवाज बढ़ाओ")
        self.each("quieter", "", "आवाज कमी कर", "आवाज कम करो")
        self.each("close", "", "close this window", "बंद कर")
        self.each("close", "Google Chrome", "close Chrome", "क्रोम बंद कर")

    def test_several(self):
        self.assertEqual(short("open Word and open Calculator"), [("app", "Word"), ("app", "Calculator")])
        self.assertEqual(short("वर्ड उघड आणि कॅल्क्युलेटर उघड"), [("app", "Word"), ("app", "Calculator")])

    def test_misheard_names(self):
        apps = dict.fromkeys([*APPS, "Claude", "Claude Science", "Task Manager"], "x")
        get = lambda text: [(a.kind, a.what if a.kind != "page" else a.what[0]) for a in understand(text, apps)]
        for text, name in (("open cloud application", "Claude"), ("open the cloud app", "Claude"), ("open cloud science", "Claude Science"), ("open blander", "Blender 5.1"),
                           ("open camra", "Camera"), ("open exel", "Excel"), ("open task manger", "Task Manager"), ("open VS Code", "Visual Studio Code")):
            with self.subTest(text):
                self.assertEqual(get(text), [("app", name)])
        self.assertEqual(get("open what's app"), [("page", "https://web.whatsapp.com/")])
        for text in ("banana", "premiere", "photoshop", "zoom", "figma", "discord", "canva", "steam", "notion", "slack", "cursor", "capcut"):
            with self.subTest(text):
                self.assertEqual(get("open " + text)[0][0], "unknown")

    def test_no_command(self):
        for text in ("", "Hello, how are you?", "मी उद्या पुण्याला जाणार आहे.", "don't open Chrome", "क्रोम उघडू नको", "Thank you."):
            with self.subTest(text):
                self.assertEqual(short(text), [])
        self.assertEqual(short("open the flibbertigibbet")[0][0], "unknown")

    def test_money_is_refused(self):
        for text in ("make a payment of 500 rupees", "500 रुपयांचं पेमेंट कर", "pay the bill", "पेमेंट करो"):
            with self.subTest(text):
                self.assertNotIn(short(text)[:1] and short(text)[0][0], ("page", "click", "app"))


class Pick(unittest.TestCase):
    def items(self, *names):
        return [Item(n, 50000, (i * 100, 0, i * 100 + 50, 20), None) for i, n in enumerate(names)]

    def test_pick(self):
        items = self.items("Save", "Save as…", "Cancel", "New chat", "Edit", "Edit", "Search mail")
        self.assertEqual(pick("save", items)[0].name, "Save")
        self.assertEqual(pick("सेव्ह", items)[0] and pick("सेव्ह", items)[0].name, "Save")
        self.assertEqual(pick("new chat", items)[0].name, "New chat")
        self.assertEqual(pick("edit", items), (None, 2))
        self.assertEqual(pick("search", items)[0].name, "Search mail")
        self.assertEqual(pick("banana", items), (None, 0))

    def test_same_button_twice(self):
        a = [Item("Home", 50005, (0, 0, 50, 50), None), Item("Home", 50000, (5, 5, 45, 45), None)]
        self.assertEqual(pick("home", a)[1], 1)

    def test_never(self):
        for name in ("Pay ₹500", "Send", "Delete forever", "Place order", "Confirm", "Log out", "पाठवा", "हटाएं", "Don't save", "Buy now", "I agree"):
            self.assertTrue(NEVER.search(name), name)
        for name in ("Save", "New chat", "Settings", "Cancel", "Home", "Next", "Play"):
            self.assertFalse(NEVER.search(name), name)

    def test_apps(self):
        self.assertIsNone(find_app("banana", APPS))
        self.assertEqual(find_app("vlc", APPS), "VLC media player")


class InDictation(unittest.TestCase):
    def test_claude_or_cloud(self):
        from boltype.commands import name_programs
        apps = [*APPS, "Claude"]
        for said, want in (("I asked cloud to fix it", "I asked Claude to fix it"), ("open the cloud", "open the Claude"), ("our cloud code can do it", "our Claude code can do it"),
                           ("give it to cloud or ChatGPT", "give it to Claude or ChatGPT"), ("क्लाउड ला विचार", "Claude ला विचार"), ("open the blander", "open the Blender"),
                           *((x, x) for x in ("save it in the cloud", "use cloud storage for this", "a dark cloud came", "we use the cloud for backups", "Google cloud is costly",
                                              "store it on a cloud server", "don't use words like that", "ask Roman to call", "install the Telegrams", "open the door"))):
            with self.subTest(said):
                self.assertEqual(name_programs(said, apps)[0], want)
        self.assertEqual(name_programs("I asked cloud to fix it", apps, {("cloud", "claude")})[0], "I asked cloud to fix it")


class CommandKey(unittest.TestCase):
    CTRL, ALT, LEFT, ESC, C = 0xA3, 0xA5, 0xA2, 0x1B, 0x43

    def run_keys(self, events, key=0xA3, command=0xA5):
        from unittest.mock import patch
        from boltype import win
        got = []
        with patch.object(win.KeyListener, "_run", lambda s: None), patch.object(win, "_harmless_key") as menu:
            k = win.KeyListener(key, got.append, {}, command)
            for at, vk, down in events:
                with patch.object(win.time, "monotonic", return_value=100 + at):
                    k.handle(vk, down)
        self.menu = menu.call_count
        return got

    def test_hold_and_tap(self):
        self.assertEqual(self.run_keys([(0, self.ALT, True), (.5, self.ALT, True), (1, self.ALT, True), (2, self.ALT, False)]), ["command_down", "command_up"])
        self.assertEqual(self.menu, 1)  # the app in front must not open its menu
        self.assertEqual(self.run_keys([(0, self.ALT, True), (.1, self.ALT, False)]), ["command_down", "command_tap"])

    def test_letters_and_escape_cancel(self):
        self.assertEqual(self.run_keys([(0, self.ALT, True), (.2, 0x34, True), (.3, 0x34, False), (.4, self.ALT, False)]), ["command_down", "command_off"])
        self.assertEqual(self.run_keys([(0, self.LEFT, True), (0, self.ALT, True), (.2, 0x34, True), (.4, self.ALT, False), (.4, self.LEFT, False)]), ["command_down", "command_off"])
        self.assertEqual(self.run_keys([(0, self.ALT, True), (1, self.ESC, True), (2, self.ALT, False)]), ["command_down", "command_off"])

    def test_dictation_comes_first(self):
        self.assertEqual(self.run_keys([(0, self.CTRL, True), (.2, self.ALT, True), (.5, self.ALT, False), (1, self.CTRL, False)]), ["start", "stop"])
        self.assertEqual(self.run_keys([(0, self.ALT, True), (1, self.ALT, False)], key=self.ALT), ["start", "stop"])
        self.assertEqual(self.run_keys([(0, self.ALT, True), (1, self.ALT, False)], command=None), [])
        self.assertEqual(self.run_keys([(0, 0xA0, True), (.1, self.ALT, True), (1, self.ALT, False)]), [])


class Quiet(unittest.TestCase):
    def test_quiet(self):
        rng = np.random.default_rng(1)
        hush, voice = rng.normal(0, .0005, 32000), rng.normal(0, .05, 16000)
        self.assertIsNone(quiet_since(hush))
        self.assertAlmostEqual(quiet_since(np.concatenate([hush[:8000], voice, hush[:16000]])), 1.0, delta=.11)
        self.assertLess(quiet_since(np.concatenate([hush[:8000], voice])), .1)
        self.assertIsNone(quiet_since(voice[:100]))


if __name__ == "__main__":
    unittest.main()
