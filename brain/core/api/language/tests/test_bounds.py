"""One value can stop nobody: it is given up when it would read or build too much. And what a person sent is never obeyed."""

import time
import unittest

from core.api.language.condition import check_condition, search_for
from core.api.language.input_form import may_run
from core.api.language.step import for_each
from core.api.language.target import node_said
from core.api.language.tool import check_tool
from core.api.language.value import NOTHING, value_of
from core.api.request.refusal import Refusal


def op(name, *args): return {"op": name, "args": list(args)}


class Bounds(unittest.TestCase):
    def test_a_list_multiplied_by_itself(self):
        many = {"record": {"many": list(range(3000))}}
        again = op("map", op("get", "record.many"), "a", op("map", op("get", "record.many"), "b", op("var", "a")))
        self.assertIs(value_of(again, many), NOTHING)

    def test_a_long_text_for_each_of_many(self):
        said = {"record": {"many": list(range(9000)), "text": "a" * 60000}}
        self.assertIs(value_of(op("map", op("get", "record.many"), "a", op("get", "record.text")), said), NOTHING)

    def test_a_text_as_long_as_one_may_be_is_looked_through_in_a_moment(self):
        """It is judged inside a write, which holds a connection to the database for so long."""
        began = time.process_time()
        for said in ({"key": {"inputs": [str(number) for number in range(100_000)]}}, {"body": {"kind": "Note", "x" * 1_000_000: [0] * 100_000}},
                     {"body": {"kind": "Note", "text": [{"op": 1}] * 50_000}}):
            wrong = check_tool({"kind": "Tool", "name": "add", "input_schema": {"type": "object"}, "steps": [{"op": "make", "body": {"kind": "Note"}, **said}]})
            self.assertTrue(0 < len(wrong) <= 100)
        self.assertLess(time.process_time() - began, 5)


class WhatIsNotThere(unittest.TestCase):
    def test_an_input_left_out_finds_nothing_and_breaks_no_search(self):
        """The database takes only what may say yes or no, so what stands there for nothing is of any kind."""
        left_out, done = op("eq", op("get", "inputs.state"), "done"), op("eq", op("get", "record.state"), "done")
        self.assertIs(search_for(left_out, {"inputs": {}}), False)
        self.assertEqual(search_for({"any": [left_out, done]}, {"inputs": {}}), {"any": [done]})
        self.assertEqual(check_condition(search_for(op("or", left_out, done), {"inputs": {}}), search=True), [])

    def test_the_record_inside_an_object_is_the_one_searched(self):
        said = op("eq", op("get", "record.at"), {"day": op("get", "record.day")})
        self.assertEqual(search_for(said, {"record": {"day": "monday"}}), said)

    def test_what_is_missing_or_no_list_is_no_empty_one(self):
        step = {"op": "end", "node": op("get", "each.item"), "why": "old", "each": {"list": op("get", "inputs.tasks")}}
        self.assertEqual(for_each(step, {"inputs": {"tasks": []}}), {"items": []})
        for sent in ({}, {"tasks": None}, {"tasks": "a text"}):
            with self.subTest(sent), self.assertRaises(Refusal): for_each(step, {"inputs": sent})


class WhatOthersCall(unittest.TestCase):
    def test_only_a_package_brings_one_that_files_something(self):
        said = {"kind": "Tool", "name": "add_task", "input_schema": {"type": "object"},
                "steps": [{"op": "make", "within": "@seed:tasks:tasks", "body": {"kind": "Task"}}]}
        self.assertEqual(check_tool(said, shared=True, of_package=True), [])
        self.assertTrue(check_tool(said, shared=True))

    def test_a_pattern_comes_to_an_end(self):
        for pattern, longest in ((r"^[a-z]+\.[a-z0-9.-]+$", 80), (r"^(0\.[0-9]*[1-9][0-9]*|[1-9][0-9]*(\.[0-9]+)?)$", 12), (r"^[*+?]{3}$", 3)):
            self.assertTrue(may_run(pattern, longest), pattern)
        for pattern, longest in (("^(a+)+$", 40), ("a*a*a*a*a*b", 100), ("^a{0,90}a{0,90}a{0,90}a{0,90}b", 100), (r"(a)\1", 10), ("^a$", None), ("[a", 5)):
            self.assertFalse(may_run(pattern, longest), pattern)


class WhatAPersonSent(unittest.TestCase):
    said = {"inputs": {"state": op("coalesce", op("get", "record.state"), "x"), "id": op("get", "record.secret")},
            "record": {"secret": "11111111-1111-4111-8111-111111111111"}}

    def test_is_no_part_of_a_search(self):
        """Obeyed, it would compare the field with itself and find every Node."""
        got = search_for(op("eq", op("get", "record.state"), op("get", "inputs.state")), self.said)
        self.assertEqual(got, op("eq", op("get", "record.state"), op("field", None, "nothing")))

    def test_names_no_node(self):
        with self.assertRaises(Refusal) as refused: node_said(op("get", "inputs.id"), self.said)
        self.assertEqual(refused.exception.why, "invalid")


if __name__ == "__main__": unittest.main()
