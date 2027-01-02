"""HTML that is kept loads nothing from outside: an address outside would learn who opened the page, and when. And a Tool that could not work is refused
when it is written."""

import collections
import json
import time
import types
import unittest
from unittest import mock

from core.api.nodes import settings
from core.api.nodes.wrong import refuse_unworkable, refuse_wrong, unsafe_in
from core.api.request.refusal import Refusal

LOADS = (
    '<img src="https://example.test/a.png">', '<img src="//example.test/a.png">', '<img src=" \\\\example.test/a.png">',
    '<img src="ht\ntps://example.test/a">',
    '<img srcset="a.png 1x, https://example.test/b.png 2x">', '<div style="background: url(https://example.test/a)">',
    '<style>@import "https://example.test/a";</style>',
    '<style>p { background: u\\72l(https://example.test/a) }</style>',
    '<link rel="stylesheet" href="https://example.test/a.css">', '<base href="https://example.test/">',
    '<meta http-equiv="refresh" content="0; url=https://example.test">', '<iframe srcdoc="hello"></iframe>',
    '<svg><image href="https://example.test/a"/></svg>', '<svg><rect fill="url(https://example.test/a)"/></svg>',
    '<img src="https://example.test/a.png" src="/a.png">', '<img src="/a.png" src="https://example.test/a.png">',
    "<style/>p { background: url(/a) }", '<svg><style><img src="https://example.test/a"></style></svg>', '<style>@import"https://example.test/a";</style>',
    """<style>p { background: image-set("a.png" type("image/png") 1x, "https://example.test/b.png" 2x) }</style>""",
)
STAYS = ('<a href="https://example.test">read on</a>', '<img src="data:image/png;base64,AAAA">',
         '<img src="/v1/bytes/1">', "<p>https://example.test</p>", "a < b",
         """<style>p { background: image-set("a.png" type("image/png") 1x); content: "https: a word" }</style>""")


class Wrong(unittest.TestCase):
    def test_the_text_is_judged_as_it_is_read(self):
        """The sign < may be typed as a number, and a browser gets the sign."""
        page = '{"kind": "Page", "html": "\\u003cimg src=\'https://example.test/a\'>"}'
        described = collections.namedtuple("Described", "html")(["html"])
        with self.assertRaises(Refusal) as said:
            refuse_wrong(types.SimpleNamespace(execute=lambda sql, values: [described]), json.loads(page))
        self.assertEqual((said.exception.status, said.exception.why), (422, "not_safe"))

    def test_what_loads_is_found(self):
        for html in LOADS:
            with self.subTest(html=html):
                self.assertTrue(unsafe_in(html))

    def test_what_loads_nothing_stays(self):
        for html in STAYS:
            with self.subTest(html=html):
                self.assertEqual(unsafe_in(html), [])

    def test_a_long_page_is_looked_through_in_a_moment(self):
        """It is judged inside a write, which holds a connection to the database for so long."""
        began = time.process_time()
        self.assertEqual(unsafe_in("<style>%s</style>" % ("image-set(" * 50_000)), [])
        self.assertEqual(len(unsafe_in("".join("<img src=//a%d>" % number for number in range(50_000)))), 100)
        self.assertLess(time.process_time() - began, 5)

    def test_a_tool_makes_what_every_description_of_the_kind_would_take(self):
        """One that only warns lets the Node pass, and which one holds is known only where the Node lies."""
        tool = {"kind": "Tool", "name": "add_task", "description": "Add a task.", "input_schema": {"type": "object", "properties": {}},
                           "steps": [{"op": "make", "body": {"kind": "Task"}}]}
        refuses, warns = ((says, {"fields": {"state": {"required": True}, "about": {}}}) for says in (True, False))

        def written_where(*descriptions):
            refuse_wrong(types.SimpleNamespace(execute=lambda sql, values: descriptions), tool)
        written_where()
        written_where(refuses, warns)
        with self.assertRaises(Refusal) as said:
            written_where(refuses)
        self.assertEqual((said.exception.status, said.exception.why), (422, "could_not_work"))

    def test_a_clock_faster_than_allowed_is_refused_also_when_its_setting_comes_with_it(self):
        """Else a first install lets it pass, nothing it says is ever done, and the next install stops."""
        look = {"kind": "Automation", "name": "look", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "11111111-1111-4111-8111-111111111112",
                "trigger": {"every": {"op": "setting", "args": ["meetings.look_seconds"]}}, "steps": [{"op": "require", "that": {"op": "eq", "args": [1, 1]}}]}
        with mock.patch.object(settings, "values", lambda: {"schedule_min_seconds": 60, "automation_steps": 20}):
            refuse_unworkable(look, lambda kind: set(), brought={"meetings.look_seconds": 60})
            with self.assertRaises(Refusal) as said: refuse_unworkable(look, lambda kind: set(), brought={"meetings.look_seconds": 5})
        self.assertIn("schedule_min_seconds", str(said.exception.answer()["wrong"]))


if __name__ == "__main__":
    unittest.main()
