"""A joined file of the Shell is made from its sources in order, each after its name, and served alone; a missing source is refused."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.read import Refused                                            # noqa: E402
from pkg.release.files import served_files                              # noqa: E402

LINE = 'package = Package("Shell", "1.0.0", joined={"ui/all.js": ["ui/a.js", "ui/b.js"]})\n'
PAGE = b'<script src="{/*shell-at*/}/all.js"></script>'


def test_joined_file_is_made_and_served_alone():
    files = served_files({"package.py": LINE, "ui/host.html": PAGE, "ui/a.js": b"one()", "ui/b.js": b"two()"})
    assert files["/panel/next/all.js"] == "/* ui/a.js */\none()\n/* ui/b.js */\ntwo()\n"
    assert "/panel/next/a.js" not in files and "/panel/next/b.js" not in files
    assert b"/panel/next/all.js?v=" in files["/panel"]


def test_a_missing_source_is_refused():
    try:
        served_files({"package.py": LINE, "ui/host.html": PAGE, "ui/a.js": b"one()"})
    except Refused as refused:
        assert "ui/b.js" in str(refused)
    else:
        raise AssertionError("a missing source was served")


if __name__ == "__main__":
    test_joined_file_is_made_and_served_alone()
    test_a_missing_source_is_refused()
    print("PASS")
