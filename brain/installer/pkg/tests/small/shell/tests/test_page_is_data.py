"""A record's text can never act on the page: it is only ever put there as text.

Run: python3 installer/pkg/tests/small/shell/tests/test_page_is_data.py
"""
import os
import re
import unittest

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui")


def text(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


class Page(unittest.TestCase):
    def test_the_page_has_no_way_to_run_a_records_text(self):
        source = "".join(map(text, ("host.html", "shell.js", "read.js")))
        for way in (r"innerHTML", r"outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\b", r"new Function", r"srcdoc",
                    r"DOMParser", r"createContextualFragment", r"\bon[a-z]+=", r"import\("):
            self.assertIsNone(re.search(way, source), way)

    def test_the_page_loads_nothing_from_another_site(self):
        for address in re.findall(r'(?:src|href)="([^"]+)"', text("host.html")):
            self.assertRegex(address, r"^/[^/]")


if __name__ == "__main__":
    unittest.main()
