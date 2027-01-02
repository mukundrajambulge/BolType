import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace
from boltype.place import nowhere, place


class PlaceTests(unittest.TestCase):
    """A made-up screen: `plan` says what happens at which second."""

    def run_(self, plan, got, since=0.0, shown="hello there", program="chrome.exe", busy=99, select=True):
        self.t, self.wrote, self.asked, self.click, self.keys = 100.0, [], [], (0.0, 0, 0), []
        plan, self.got = sorted(plan), got
        mouse = SimpleNamespace(TERMINALS={"cmd.exe"}, last_click=(0.0, 0, 0), buttons_down=lambda: False, clicked=lambda: False,
                                target=lambda: (7, program, None))

        def sleep(s):
            self.t += s
            while plan and self.t - 100 >= plan[0][0]:
                _, what, value = plan.pop(0)
                if what == "click":
                    mouse.last_click = (self.t, *value)
                elif what == "field":
                    self.got = value
                elif what == "key":
                    self.keys.append(1)
        mouse.last_click = (99.0, 5, 5) if since < 100 else mouse.last_click

        def field(shown, choose):
            return self.got and dict(self.got, selected=choose and select and self.got["has"], edges=None)

        def typed():
            return bool(self.keys and [self.keys.clear()])
        return place(shown, since, field, typed, lambda: self.t - 100 >= busy, lambda g, w, p: self.wrote.append((self.t - 100, g)) or True,
                     lambda: self.asked.append(self.t - 100), sleep=sleep, now=lambda: self.t, mouse=mouse)

    HERE = {"rect": (0, 0, 10, 10), "same": False, "has": False}
    BACK = {"rect": (50, 50, 60, 60), "same": True, "has": True}

    def test_already_clicked_into_another_field(self):
        self.assertEqual(self.run_([], self.HERE), "written")
        self.assertEqual(self.asked, [])
        self.assertLess(self.wrote[0][0], 1)

    def test_back_in_the_first_field_replaces_the_live_words(self):
        self.assertEqual(self.run_([], self.BACK), "written")
        self.assertTrue(self.wrote[0][1]["selected"]); self.assertEqual(self.asked, [])

    def test_waits_for_a_click_in_a_field(self):
        self.assertEqual(self.run_([(3, "click", (500, 500)), (6, "field", self.HERE), (6, "click", (4, 4))], None), "written")
        self.assertEqual(len(self.asked), 1); self.assertGreater(self.wrote[0][0], 5.9)

    def test_focus_that_moved_by_itself_is_not_a_choice(self):
        other = dict(self.HERE, rect=(200, 200, 300, 300))
        self.assertEqual(self.run_([], other), "no click")
        self.assertEqual(self.wrote, [])

    def test_pasting_or_typing_ends_it(self):
        self.assertEqual(self.run_([(4, "key", 0), (5, "field", self.HERE), (5, "click", (4, 4))], None), "key")
        self.assertEqual(self.wrote, [])

    def test_a_new_dictation_ends_it(self):
        self.assertEqual(self.run_([], None, busy=2), "new dictation")

    def test_live_words_that_cannot_be_selected_need_a_click(self):
        self.assertEqual(self.run_([(4, "click", (55, 55))], self.BACK, select=False), "written")
        self.assertGreater(self.wrote[0][0], 3.9)

    def test_terminal_only_after_a_click(self):
        self.assertEqual(self.run_([], None, program="cmd.exe"), "no click")
        self.assertEqual(self.run_([(4, "click", (900, 900))], None, program="cmd.exe"), "written")


    def test_beside_every_field_of_a_browser(self):
        ask = lambda field, click=5.0, browser=True, caret=False: nowhere(lambda: field, 7, 4.0, lambda s: None, SimpleNamespace(
            clicked=lambda: False, last_click=(click, 1, 1), like_a_browser=lambda w: browser, has_caret=lambda: caret))
        self.assertTrue(ask(None))
        self.assertFalse(ask(self.HERE)); self.assertFalse(ask(None, click=3.0)); self.assertFalse(ask(None, browser=False)); self.assertFalse(ask(None, caret=True))


if __name__ == "__main__":
    unittest.main()
