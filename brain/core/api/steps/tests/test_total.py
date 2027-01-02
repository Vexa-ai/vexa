"""A sum is over all that is linked, or it is not written."""

import unittest

from core.api.request.refusal import Refusal
from core.api.steps import one_step
from core.api.steps.tests.small_brain import SETTINGS, SmallBrain, automation, id_of, so_far

HIDDEN = id_of(29)


class Reduce(unittest.TestCase):
    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())
        parts = [self.brain.add(21 + n, {"kind": kind, "size": size}) for n, (kind, size) in enumerate((("Part", 2), ("Part", 3), ("Note", 9)))]
        self.whole = self.brain.add(20, {"kind": "Whole"}, links=[self.link(one) for one in parts])

    @staticmethod
    def link(node): return {"id": node, "kind": "Part", "way": "in"}

    def reduce(self, settings=SETTINGS, **more):
        step = {"op": "reduce", "node": self.whole, "link": "Part", "way": "in", "sum": "count", "unread": "stop", "field": "parts", "usual": 0, **more}
        wrote = one_step.do_step(step, so_far(settings=settings), automation())["wrote"]
        return self.brain.writes[-1][1][0]["change"]["fields"]["parts"] if wrote else None

    def refused(self, why, **more):
        with self.assertRaises(Refusal) as no: self.reduce(**more)
        self.assertEqual((no.exception.why, self.brain.writes), (why, []))

    def test_every_linked_one_counts_and_only_of_the_kind_that_is_named(self):
        self.assertEqual((self.reduce(), self.reduce(kind="Part")), (3, 2))
        self.assertEqual(self.reduce(where={"op": "eq", "args": [{"op": "get", "args": ["record.size"]}, 3]}), 1)

    def test_what_it_says_already_is_not_written(self):
        self.brain.nodes[self.whole]["body"]["parts"] = 3
        self.assertIsNone(self.reduce())

    def test_one_that_may_not_be_read_stops_it(self):
        self.brain.nodes[self.whole]["links"].append(self.link(HIDDEN))
        self.refused("not_found")
        self.refused("not_found", kind="Part")            # its Kind is not known either

    def test_or_is_left_out_when_the_step_says_so(self):
        self.brain.nodes[self.whole]["links"].append(self.link(HIDDEN))
        self.assertEqual(self.reduce(unread="leave_out"), 3)

    def test_a_part_is_never_taken_for_the_whole(self): self.refused("too_big", settings={**SETTINGS, "linked_nodes": 2})


if __name__ == "__main__": unittest.main()
