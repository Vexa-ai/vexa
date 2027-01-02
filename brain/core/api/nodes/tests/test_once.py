"""A request that is sent twice writes once, and is answered twice."""

import unittest

from core.api.nodes.tests.stand_in import ANNA, use
from core.api.nodes.write import write
from core.api.request.refusal import Refusal
from shared import postgres

NOTE = "00000000-0000-0000-0000-0000000000b1"
MAKE = [{"op": "make", "body": {"kind": "Note", "text": "bread"}}]
NUMBER = "request-1"


class Met(postgres.Error):
    def __init__(self): super().__init__("met another write", "40001")


class Once(unittest.TestCase):
    def test_the_second_time_nothing_is_written(self):
        database = use(core_make_at=[(NOTE, 1, True)])
        first, second = write(ANNA, MAKE, request=NUMBER), write(ANNA, MAKE, request=NUMBER)
        self.assertEqual(first, {"results": [{"id": NOTE, "rev": 1}]})
        self.assertEqual(second, {**first, "again": True})
        self.assertEqual(database.times("core_make_at"), 1)

    def test_the_same_number_with_something_else_is_refused(self):
        database = use(core_make_at=[(NOTE, 1, True)])
        write(ANNA, MAKE, request=NUMBER)
        with self.assertRaises(Refusal) as said:
            write(ANNA, [{"op": "make", "body": {"kind": "Note", "text": "milk"}}], request=NUMBER)
        self.assertEqual((said.exception.status, said.exception.why), (409, "request_reused"))
        self.assertEqual(database.times("core_make_at"), 1)

    def test_a_write_that_failed_keeps_no_answer(self):
        """Otherwise the caller, asking again, would hear that it was done."""
        turns = []

        def make(**_):
            turns.append(1)
            if len(turns) == 1:
                raise Met
            return [(NOTE, 1, True)]
        database = use(core_make_at=make)
        self.assertEqual(write(ANNA, MAKE, request=NUMBER), {"results": [{"id": NOTE, "rev": 1}]})    # it met another write, and began again
        self.assertEqual((len(turns), database.times("core_save_answer")), (2, 1))

    def test_a_trial_keeps_nothing(self):
        database = use(core_make_at=[(NOTE, 1, True)])
        self.assertTrue(write(ANNA, MAKE, try_only=True)["tried"])
        self.assertEqual(database.kept, {})

    def test_what_stands_beside_the_write_is_lost_with_it(self):
        """A yes must not be noted when what it allowed was not done."""
        def refuse(base, results):
            raise Refusal(409, "over")
        database = use(core_make_at=[(NOTE, 1, True)])
        with self.assertRaises(Refusal):
            write(ANNA, MAKE, request=NUMBER, last=refuse)
        self.assertEqual(database.kept, {})


if __name__ == "__main__":
    unittest.main()
