"""The logo in the taskbar and on the shortcuts."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from boltype import app, win


class Logo(unittest.TestCase):
    def test_file_has_every_size(self):
        with open(app.LOGO, "rb") as f:
            data = f.read()
        self.assertEqual(data[:4], b"\0\0\1\0")
        self.assertEqual([data[6 + 16 * i] or 256 for i in range(data[4])], [16, 20, 24, 32, 40, 48, 64, 128, 256])

    def test_shortcuts_get_the_new_logo_once(self):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "boltype"))
            logo = os.path.join(folder, "boltype", "logo.ico")
            with open(logo, "wb") as f:
                f.write(b"new")
            with patch.object(app, "LOGO", logo), patch.object(win, "shortcuts", return_value=["a.lnk"]), \
                    patch.object(win, "name_shortcut", side_effect=[True, False, False]), patch.object(win, "icons_changed") as told, \
                    patch.object(win, "picture_shortcuts") as pointed:
                app.show_logo()
                app.show_logo()
                told.assert_called_once()
                with open(logo, "wb") as f:
                    f.write(b"another")
                app.show_logo()
            self.assertEqual((told.call_count, pointed.call_count), (2, 2))
            left = [n for n in os.listdir(folder) if n.endswith(".ico")]
            self.assertEqual([os.path.join(folder, n) for n in left], [pointed.call_args[0][1]])


if __name__ == "__main__":
    unittest.main()
