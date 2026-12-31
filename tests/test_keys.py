import ctypes
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from boltype import win


def _make_listener(code):
    actions = []
    with patch.object(win.threading, "Thread"):
        listener = win.KeyListener(code, actions.append)
    return listener, actions


class KeyCodeTests(unittest.TestCase):
    def test_existing_keys_unchanged(self):
        for name, vk in win.KEYS.items():
            self.assertIs(type(win.key_code(name)), int)
            self.assertEqual(win.key_code(name), vk)

    def test_allowed_names(self):
        self.assertEqual(win.key_code("Left Ctrl"), 0xA2)
        self.assertEqual(win.key_code("Left Alt"), 0xA4)
        self.assertEqual(win.key_code("Insert"), 0x2D)
        self.assertEqual(win.key_code("Scroll Lock"), 0x91)
        self.assertEqual(win.key_code("Menu key"), 0x5D)
        for n in range(1, 25):
            if n in (1, 5, 11, 12):
                self.assertIsNone(win.key_code(f"F{n}"))
            else:
                self.assertEqual(win.key_code(f"F{n}"), 0x6F + n)
        for pair in ("Ctrl+Win", "Ctrl+Shift", "Alt+Win", "Shift+Win"):
            self.assertIsNotNone(win.key_code(pair))
        self.assertEqual(win.key_code("Middle mouse button"), 4)
        self.assertEqual(win.key_code("Mouse button 4"), 5)
        self.assertEqual(win.key_code("Mouse button 5"), 6)

    def test_refused_names(self):
        bad = (
            "Shift", "Left Shift", "Right Shift", "Win", "Left Win", "Right Win",
            "Caps Lock", "Esc", "Escape", "Space", "Enter", "A", "a", "Z", "0", "9",
            "Left mouse button", "Right mouse button", "Ctrl+Alt", "Alt+Shift",
            "Win+Ctrl", "F1", "F5", "F11", "F12", "F0", "F25", "", None, 123,
        )
        for name in bad:
            self.assertIsNone(win.key_code(name), name)

    def test_key_held(self):
        with patch.object(win.user32, "GetAsyncKeyState", side_effect=lambda vk: 0x8000 if vk == 0x5C else 0):
            self.assertTrue(win.key_held(win.key_code("Ctrl+Win")))
            self.assertTrue(win.key_held(win.key_code("Shift+Win")))
            self.assertFalse(win.key_held(win.key_code("Ctrl+Shift")))
            self.assertFalse(win.key_held(win.key_code("Right Ctrl")))
        with patch.object(win.user32, "GetAsyncKeyState", side_effect=lambda vk: 0x8000 if vk == 5 else 0):
            self.assertTrue(win.key_held(win.key_code("Mouse button 4")))
            self.assertFalse(win.key_held(win.key_code("Mouse button 5")))
        self.assertFalse(win.key_held(None))

    def test_clicked_ignores_dictation_mouse_button(self):
        def fake_state(vk):
            return 0x8001 if vk == 4 else 0

        with patch.object(win.user32, "GetAsyncKeyState", side_effect=fake_state), \
                patch.object(win.user32, "GetCursorPos"), \
                patch.object(win.user32, "WindowFromPoint", return_value=1), \
                patch.object(win.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", os.getpid() + 1)):
            self.assertTrue(win.clicked())
            self.assertFalse(win.clicked(but=4))
            self.assertTrue(win.clicked(but=5))


class PairTests(unittest.TestCase):
    def test_single_modifier_does_nothing(self):
        listener, actions = _make_listener(win.key_code("Ctrl+Win"))
        listener.handle(0xA2, True)
        listener.handle(0xA2, False)
        listener.handle(0x5B, True)
        listener.handle(0x5B, False)
        self.assertEqual(actions, [])

    def test_hold_and_release_either_side(self):
        listener, actions = _make_listener(win.key_code("Ctrl+Win"))
        with patch.object(win.time, "monotonic", side_effect=[10.0, 11.0]):
            listener.handle(0xA3, True)   # Right Ctrl
            listener.handle(0x5C, True)   # Right Win
            self.assertEqual(actions, ["begin"])
            listener.handle(0xA2, True)   # Left Ctrl added while held: no extra trigger
            self.assertEqual(actions, ["begin"])
            listener.handle(0x5C, False)  # Release Win -> finish
            self.assertEqual(actions, ["begin", "finish"])
            listener.handle(0xA3, False)
            listener.handle(0xA2, False)
            self.assertEqual(actions, ["begin", "finish"])

    def test_double_tap_locks_and_stops(self):
        listener, actions = _make_listener(win.key_code("Ctrl+Shift"))
        times = iter([1.0, 1.1, 1.3, 1.4, 3.0, 3.1])
        with patch.object(win.time, "monotonic", side_effect=lambda: next(times)):
            listener.handle(0xA2, True)
            listener.handle(0xA0, True)
            listener.handle(0xA0, False)
            listener.handle(0xA2, False)
            self.assertEqual(actions, ["begin", "tap"])
            listener.handle(0xA1, True)
            listener.handle(0xA3, True)
            listener.handle(0xA3, False)
            listener.handle(0xA1, False)
            self.assertEqual(actions, ["begin", "tap", "begin", "lock"])
            listener.handle(0xA2, True)   # single modifier while locked does nothing
            self.assertEqual(actions, ["begin", "tap", "begin", "lock"])
            listener.handle(0xA0, True)
            listener.handle(0xA0, False)
            listener.handle(0xA2, False)
            self.assertEqual(actions, ["begin", "tap", "begin", "lock", "finish"])

    def test_other_key_cancels_while_held(self):
        listener, actions = _make_listener(win.key_code("Ctrl+Win"))
        with patch.object(win.time, "monotonic", side_effect=[1.0, 2.0]):
            listener.handle(0xA2, True)
            listener.handle(0x5B, True)
            listener.handle(0x41, True)  # 'A'
            self.assertEqual(actions, ["begin", "cancel"])
            listener.handle(0x5B, False)
            listener.handle(0xA2, False)
            self.assertEqual(actions, ["begin", "cancel"])


class MouseTests(unittest.TestCase):
    def test_rawmouse_offsets(self):
        self.assertEqual(win.RAWMOUSE.flags.offset, 24)
        self.assertEqual(win.RAWMOUSE.button_flags.offset, 28)
        self.assertEqual(win.RAWMOUSE.button_data.offset, 30)
        self.assertEqual(ctypes.sizeof(win.RAWMOUSE), 48)

    def test_raw_mouse_events_and_device_zero_ignored(self):
        listener, actions = _make_listener(4)

        def feed(mouse_struct):
            def fake_get(handle, cmd, buf_ptr, size_ptr, hdr_size):
                ctypes.memmove(buf_ptr, ctypes.byref(mouse_struct), ctypes.sizeof(mouse_struct))
                return ctypes.sizeof(mouse_struct)
            with patch.object(win.user32, "GetRawInputData", side_effect=fake_get):
                listener._raw(1)

        with patch.object(win.time, "monotonic", side_effect=[1.0, 2.0]):
            feed(win.RAWMOUSE(type=0, size=48, device=0, button_flags=0x10))  # injected: ignored
            self.assertEqual(actions, [])
            feed(win.RAWMOUSE(type=0, size=48, device=99, button_flags=0x10))
            feed(win.RAWMOUSE(type=0, size=48, device=99, button_flags=0x20))
            self.assertEqual(actions, ["begin", "finish"])

        self.assertEqual(listener.mouse_events(0x40, 1), [(5, True)])
        self.assertEqual(listener.mouse_events(0x80, 1), [(5, False)])
        self.assertEqual(listener.mouse_events(0x40, 2), [(6, True)])
        self.assertEqual(listener.mouse_events(0x80, 2), [(6, False)])
        self.assertEqual(listener.mouse_events(0x100, 0), [(6, True)])
        self.assertEqual(listener.mouse_events(0x200, 0), [(6, False)])

    def test_raw_mouse_registered_only_when_needed(self):
        calls = []

        def fake_reg(dev_ptr, count, size):
            d = ctypes.cast(dev_ptr, ctypes.POINTER(win.RAWDEVICE)).contents
            calls.append((d.page, d.usage, d.flags, d.hwnd))
            return 1

        listener, _ = _make_listener(0xA3)
        listener.hwnd = 1234
        with patch.object(win.user32, "RegisterRawInputDevices", side_effect=fake_reg), \
                patch.object(win.user32, "PostMessageW") as post:
            listener._sync_mouse()
            self.assertEqual(calls, [])

            # Switching to a mouse button posts 0x8001 and registers RIDEV_INPUTSINK
            listener.set_key(5)
            post.assert_called_with(1234, 0x8001, 0, 0)
            listener._sync_mouse()
            self.assertEqual(calls[-1], (1, 2, 0x100, 1234))

            # Switching back to keyboard posts 0x8001 and removes with RIDEV_REMOVE
            listener.set_key(0xA3)
            listener._sync_mouse()
            self.assertEqual(calls[-1], (1, 2, 0x1, None))

            # Capture registers while active and removes when stopped
            listener.capture(lambda *_: None)
            listener._sync_mouse()
            self.assertEqual(calls[-1], (1, 2, 0x100, 1234))
            listener.capture_stop()
            listener._sync_mouse()
            self.assertEqual(calls[-1], (1, 2, 0x1, None))


class CaptureTests(unittest.TestCase):
    def test_single_key_and_modifier_recorded_on_release(self):
        listener, actions = _make_listener(0xA3)
        results = []
        listener.capture(lambda n, p: results.append((n, p)))
        listener.handle(0xA2, True)  # Left Ctrl down: not finished yet
        self.assertEqual(results, [])
        listener.hotkey(win.HOTKEYS["meeting"])  # shortcuts do nothing while capturing
        self.assertEqual(actions, [])
        listener.handle(0xA2, False)
        self.assertEqual(results, [("Left Ctrl", "")])

        # Key released that was already held before capture started is ignored
        results.clear()
        listener.capture(lambda n, p: results.append((n, p)))
        listener.handle(0x0D, False)
        self.assertEqual(results, [])
        listener.handle(0x7C, True)  # F13
        self.assertEqual(results, [])
        listener.handle(0x7C, False)
        self.assertEqual(results, [("F13", "")])

    def test_pair_recorded_and_held_key_ignored_afterwards(self):
        listener, actions = _make_listener(0xA3)
        results = []
        listener.capture(lambda n, p: results.append((n, p)))
        listener.handle(0xA2, True)   # Left Ctrl down
        listener.handle(0x5B, True)   # Left Win down
        self.assertEqual(results, [])
        listener.handle(0x5B, False)  # Release Win -> pair recorded
        self.assertEqual(results, [("Ctrl+Win", "")])
        listener.set_key(win.key_code("Ctrl+Win"))
        listener.handle(0xA2, True)   # repeat of held Ctrl starts nothing
        listener.handle(0xA2, False)  # release of held Ctrl starts nothing
        self.assertEqual(actions, [])

    def test_mouse_button_recorded_on_press_and_release_ignored(self):
        listener, actions = _make_listener(0xA3)
        results = []
        listener.capture(lambda n, p: results.append((n, p)))
        listener.handle(4, True)
        self.assertEqual(results, [("Middle mouse button", "")])
        listener.set_key(4)
        listener.handle(4, True)   # repeat ignored
        listener.handle(4, False)  # release ignored
        self.assertEqual(actions, [])
        listener.handle(4, True)   # next press starts dictation
        self.assertEqual(actions, ["begin"])

    def test_esc_and_stop_and_called_once(self):
        listener, actions = _make_listener(0xA3)
        results = []
        listener.capture(lambda n, p: results.append((n, p)))
        listener.handle(0x1B, True)
        self.assertEqual(results, [("", "")])
        listener.capture_stop()
        self.assertEqual(results, [("", "")])
        listener.handle(0x1B, False)  # releasing Esc starts nothing
        self.assertEqual(actions, [])

        results.clear()
        listener.capture(lambda n, p: results.append((n, p)))
        listener.capture_stop()
        self.assertEqual(results, [("", "")])
        listener.handle(0xA3, True)
        listener.handle(0xA3, False)
        self.assertEqual(results, [("", "")])

    def test_refused_keys_report_problem(self):
        cases = [
            ([(0xA0, True), (0xA0, False)], "Shift"),
            ([(0x5B, True), (0x5B, False)], "Win"),
            ([(0x70, True), (0x70, False)], "F1"),
            ([(0x74, True), (0x74, False)], "F5"),
            ([(0x7A, True), (0x7A, False)], "F11"),
            ([(0x7B, True), (0x7B, False)], "F12"),
            ([(0x14, True), (0x14, False)], "Caps Lock"),
            ([(0x41, True), (0x41, False)], "Letters"),
            ([(0x31, True), (0x31, False)], "Letters"),
            ([(0x20, True), (0x20, False)], "Letters"),
            ([(0x0D, True), (0x0D, False)], "Letters"),
            ([(0xA2, True), (0xA4, True), (0xA4, False)], "Ctrl+Alt"),
            ([(0xA2, True), (0x41, True), (0x41, False)], "single key"),
            ([(0xA2, True), (0xA0, True), (0xA4, True), (0xA4, False)], "two"),
        ]
        for events, word in cases:
            listener, _ = _make_listener(0xA3)
            results = []
            listener.capture(lambda n, p: results.append((n, p)))
            for vk, down in events:
                listener.handle(vk, down)
            self.assertEqual(len(results), 1, events)
            self.assertEqual(results[0][0], "", events)
            self.assertIn(word, results[0][1], events)


if __name__ == "__main__":
    unittest.main()
