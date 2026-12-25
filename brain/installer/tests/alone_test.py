"""alone.py refuses packages that use each other, and goes on past a tool step that finds nothing, failing a case that expects a record."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import alone                                                              # noqa: E402


class Outside:
    asked = []


class FindsNothing:
    """a brain whose every tool step is a get of a record that is not there"""
    records = {}

    def run_tool(self, tool, given, person, opened=None, outside=None):
        return [None]


class Alone(unittest.TestCase):
    def test_packages_that_use_each_other_are_refused_by_name(self):
        uses = {"a": {"B": "^1.0"}, "b": {"A": "^1.0"}}
        with mock.patch.object(alone, "compiled", lambda name, root: {"release.json": {"uses": uses[name]}}):
            with self.assertRaises(SystemExit) as refused:
                alone.with_used("a", "root")
        self.assertIn("a -> b -> a", str(refused.exception.code))

    def test_what_a_package_uses_comes_before_it(self):
        uses = {"a": {"B": "^1.0"}, "b": {}}
        with mock.patch.object(alone, "compiled", lambda name, root: {"release.json": {"uses": uses[name]}}):
            self.assertEqual(list(alone.with_used("a", "root")), ["b", "a"])

    def test_a_get_that_finds_nothing_fails_a_case_that_expects_a_record_and_the_run_goes_on(self):
        tools = {"look": {"input_schema": {"properties": {}}}}
        cases = [{"tool": "look", "with": {}, "as": "ann"}, {"tool": "look", "with": {}, "as": "ann", "existing": True},
                 {"tool": "look", "with": {}, "as": "ann", "existing": False}, {"tool": "look", "with": {}, "as": "ann", "leaves": {"name": "A"}}]
        self.assertEqual(alone.differs_in_tools(FindsNothing(), tools, Outside(), cases), ["look: found no record"] * 3)


if __name__ == "__main__":
    unittest.main()
