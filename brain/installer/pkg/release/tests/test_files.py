"""The files a package names are carried as they are, and each is text: a release keeps them as text."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.read import Refused                                            # noqa: E402
from pkg.release.files import add_files                                 # noqa: E402


def package(**files):
    return SimpleNamespace(dir="logo", line={"files": ["ui/*"]}, files={"package.py": b"", **files})


class Files(unittest.TestCase):
    def test_a_named_text_file_is_carried(self):
        parts = {}
        add_files(package(**{"ui/app.js": "let a = 1;\n"}), parts)
        self.assertEqual(parts, {"ui/app.js": b"let a = 1;\n"})

    def test_a_named_file_that_is_no_text_is_refused_by_its_path(self):
        with self.assertRaisesRegex(Refused, "ui/logo.png"):
            add_files(package(**{"ui/logo.png": b"\x89PNG\r\n\x1a\n\xff\xd8"}), {})


if __name__ == "__main__":
    unittest.main()
