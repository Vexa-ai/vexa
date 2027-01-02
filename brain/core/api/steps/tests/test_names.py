"""What is made twice under one name is made once. A long name must be found again by whoever looks for it, and must not be taken for another."""

import unittest

from core.api.language.target import short_name
from core.api.steps.inputs import name_of, node_of
from core.api.steps.tests.small_brain import WORKS, SmallBrain, automation, so_far, tool

LONG = "carl@example.com " * 40


def named(key): return {"key": key, "within": WORKS, "prefix": "who"}


class Names(unittest.TestCase):
    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())

    def test_two_long_names_are_two_and_each_fits(self):
        for who, name in ((automation(), named), (automation(), str), (tool(), str)):
            made = [name_of(name(LONG + guest), so_far(), who)[0] for guest in ("anna", "berta", "anna")]
            self.assertEqual((made[0] == made[1], made[0] == made[2], max(map(len, made)) <= 200), (False, True, True))

    def test_what_was_made_under_a_long_name_is_found_by_it(self):
        node = self.brain.add(20, {"kind": "Task"})
        self.brain.names[name_of(named(LONG), so_far(), automation())[0]] = node
        self.assertEqual(node_of(named(LONG), so_far(), automation()), node)

    def test_a_name_that_fits_stays_as_it_is(self):
        self.assertEqual(name_of(named("a" * 196), so_far(), automation())[0], "who:" + "a" * 196)
        self.assertEqual(len(short_name("b" * 199, "c")), 200)


if __name__ == "__main__": unittest.main()
