"""What was filled in is judged before anything is done: all that is wrong is named at once, and nothing unknown goes through."""

import unittest

from core.api.tools.inputs import check_inputs

TOOL = {"input_schema": {"required": ["title"], "properties": {
    "title": {"type": "string", "maxLength": 5}, "count": {"type": "integer", "minimum": 1}, "tags": {"type": "array", "items": {"type": "string"}}}}}


class Inputs(unittest.TestCase):
    def wrong(self, inputs):
        return {one["name"] for one in check_inputs(TOOL, inputs)}

    def test_whole(self):
        self.assertEqual(self.wrong({"title": "Plan", "count": 2, "tags": ["a"]}), set())

    def test_all_that_is_wrong_at_once(self):
        self.assertEqual(self.wrong({"count": 0, "tags": ["a", 1], "other": 1}), {"title", "count", "tags", "other"})

    def test_true_is_no_number(self):
        self.assertEqual(self.wrong({"title": "Plan", "count": True}), {"count"})


if __name__ == "__main__": unittest.main()
