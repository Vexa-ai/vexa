"""One write as one caller: first of all it is said who acts, a failed one writes nothing, and its connection is always given back."""

import contextlib
import types
import unittest

from core.api.request import outside, refusal, transaction
from core.api.request.forms import Caller
from shared import postgres

ANNA = Caller("00000000-0000-0000-0000-0000000000a1", "browser")


class Refused(postgres.Error):
    def __init__(self): super().__init__("not yours", "42501")


class StandInDatabase:
    """One connection. `did` keeps what came to it, in order."""

    def __init__(self): self.did, self.lent = [], 0

    @contextlib.contextmanager
    def connection(self, seconds):
        self.lent += 1
        try: yield self
        finally: self.lent -= 1

    @contextlib.contextmanager
    def transaction(self):
        try: yield
        except BaseException: self.did.append("nothing written"); raise
        self.did.append("written")

    def execute(self, sql, values):
        if sql == "no": raise Refused
        self.did.append((sql, values))
        return types.SimpleNamespace(fetchall=list)


class AsCaller(unittest.TestCase):
    def setUp(self):
        self.database = StandInDatabase()
        outside.use(outside.Outside(database=self.database))

    def test_first_of_all_who_acts(self):
        with transaction.as_caller(ANNA) as base: base.execute("SELECT 1")
        first, second, end = self.database.did
        self.assertIn("core_act_as", first[0])
        self.assertEqual(first[1][:len(ANNA)], tuple(ANNA))
        self.assertEqual((second, end), (("SELECT 1", ()), "written"))

    def test_a_failed_one_writes_nothing_and_gives_back(self):
        with self.assertRaises(refusal.Refusal) as said:
            with transaction.as_caller(ANNA) as base: base.execute("no")
        self.assertEqual(said.exception.why, "not_found")
        self.assertNotIn("ask the person", said.exception.say)
        self.assertEqual((self.database.did[-1], self.database.lent), ("nothing written", 0))
        with transaction.as_caller(ANNA): pass                  # and the next one goes

    def test_a_program_hears_that_it_may_not_have_been_given(self):
        with self.assertRaises(refusal.Refusal) as said:
            with transaction.as_caller(ANNA._replace(through="program")) as base: base.execute("no")
        self.assertIn("ask the person", said.exception.say)

    def test_one_inside_another_is_a_fault(self):
        """The inner one would be written although the outer one fails."""
        with self.assertRaises(RuntimeError):
            with transaction.as_caller(ANNA), transaction.as_caller(ANNA): pass
        self.assertEqual(self.database.lent, 0)


if __name__ == "__main__": unittest.main()
