"""A change of one field, or of some words, leaves the rest as it was, and a doubtful one changes nothing."""

import json
import unittest

from core.api.nodes.patch import patched
from core.api.request.refusal import Refusal

BODY = {"kind": "Page", "b": "one two one", "a": {"list": ["x y", 2]}}
TEXT = json.dumps(BODY)


class Patch(unittest.TestCase):
    def test_the_rest_stays(self):
        self.assertEqual(patched(TEXT, {"fields": {"b": 3}}), {**BODY, "b": 3})
        self.assertEqual(patched(TEXT, {"places": [{"path": ["b"], "old": "two", "new": "2"}]}), {**BODY, "b": "one 2 one"})
        self.assertEqual(patched(TEXT, {"places": [{"path": ["a", "list", 0], "old": "y", "new": "z"}]}), {**BODY, "a": {"list": ["x z", 2]}})
        self.assertEqual(patched(TEXT, {"without": ["b"]}), {"kind": "Page", "a": BODY["a"]})

    def test_nothing_new_is_the_very_text(self):
        self.assertIs(patched(TEXT, {"fields": {"b": "one two one"}, "without": ["c"]}), TEXT)

    def test_words_that_are_not_there_or_there_twice(self):
        for path in (["b"], ["c"], ["a", "list", 5], ["a", "list", 1], ["b", 0]):
            with self.subTest(path=path), self.assertRaises(Refusal) as said:
                patched(TEXT, {"places": [{"path": path, "old": "one", "new": "1"}]})
            self.assertEqual((said.exception.status, said.exception.why), (409, "not_there"))

    def test_the_kind_stays(self):
        for change in ({"fields": {"kind": "Note"}}, {"without": ["kind"]}, {"places": [{"path": ["kind"], "old": "Page", "new": "Note"}]}):
            with self.subTest(change=change), self.assertRaises(Refusal) as said:
                patched(TEXT, change)
            self.assertEqual(said.exception.why, "invalid")


if __name__ == "__main__":
    unittest.main()
