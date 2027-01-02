"""What a site says is taken without a model; what it forbids is not opened."""

import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.tools import site

FIRST = b"""<html><head><title>Works</title><meta name=description content="Bridges in Norway"><script>var hidden = 1</script>
<script type="application/ld+json">{"@graph": [{"legalName": "Works AS", "address": {"addressLocality": "Bergen"}}]}</script></head>
<body><nav><a href="/about-us">About</a> <a href="/contact">Contact</a> <a href="/private/team">Team</a></nav><p>We mend <b>bridges</b>.</p>
<a href="tel:+47%205555">Call</a><a href="https://network.example/company/works?x=1">N</a><a href="https://network.example/company/works">N</a>
<a href="https://other.example/news/1">News</a></body></html>"""
ABOUT = b"""<nav><a href="/contact">Contact</a></nav><h1>Ola Nordmann</h1><div>Chief Executive</div><a href="https://network.example/company/works">N</a>"""
PAGES = {"/": FIRST, "": FIRST, "/about-us": ABOUT, "/contact": ABOUT, "/robots.txt": b"User-agent: *\nDisallow: /private/"}


class Site(unittest.TestCase):
    def read(self, pages=PAGES, address="works.example"):
        self.opened = []

        def get(at, most, seconds, takes, turns):
            self.opened.append(at)
            path = at.removeprefix("https://works.example")
            if path not in pages: raise Refusal(503, "no_answer", "Nobody.")
            return (429, b"") if pages[path] is None else (200, pages[path])
        self.waited = []
        with mock.patch.object(site, "get_public", get), mock.patch.object(site.time, "sleep", self.waited.append), mock.patch.object(site.settings, "value_of", return_value=100): return site.pages_of(address)

    def test_its_pages_are_lines_and_what_stands_on_each_stands_once(self):
        given = self.read()
        first, about = given["pages"][0]["lines"], given["pages"][1]["lines"]
        for line in ("Works", "Bridges in Norway", "legalName: Works AS", "addressLocality: Bergen", "We mend bridges.", "tel:+47 5555"): self.assertIn(line, first)
        self.assertNotIn("var hidden = 1", first)
        self.assertEqual(about, ["Ola Nordmann", "Chief Executive"] if "Contact" in first else ["Contact", "Ola Nordmann", "Chief Executive"])
        self.assertEqual(given["elsewhere"], ["https://network.example/company/works"])

    def test_what_it_forbids_to_programs_is_not_opened(self):
        self.read()
        self.assertNotIn("https://works.example/private/team", self.opened)
        self.assertEqual(self.read({**PAGES, "/robots.txt": b"User-agent: *\nDisallow: /"}), {"pages": [], "elsewhere": [], "pictures": []})

    def test_it_goes_as_slowly_as_the_site_asks_and_stops_when_it_is_too_often(self):
        self.read()
        self.assertEqual(self.waited, [1, 1])
        self.read({**PAGES, "/robots.txt": b"User-agent: *\nCrawl-delay: 4"})
        self.assertEqual(self.waited, [4, 4, 4])
        self.assertEqual(len(self.read({**PAGES, "/robots.txt": b"User-agent: *\nCrawl-delay: 60"})["pages"]), 1)
        self.assertEqual(len(self.read({**PAGES, "/about-us": None})["pages"]), 1)
        self.assertNotIn("https://works.example/contact", self.opened)
        self.assertEqual(self.read({**PAGES, "/": None, "": None})["pages"], [])

    def test_one_that_does_not_open_gives_nothing(self):
        self.assertEqual(self.read({}), {"pages": [], "elsewhere": [], "pictures": []})


if __name__ == "__main__": unittest.main()
