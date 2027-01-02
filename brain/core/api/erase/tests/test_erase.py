"""No text goes before all that is outside has, and one that fails keeps up nobody else."""

import contextlib
import itertools
import types
import unittest
from unittest import mock

from core.api.erase import erase
from core.api.request.refusal import Refusal

ANNA, BEN = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000b1"


class Erase(unittest.TestCase):
    def setUp(self):
        self.due, self.did, self.outside, self.shut_for_good = [ANNA], [], "ended", False
        self.begun, self.seconds, self.pieces = False, None, 2
        for name, what in (("as_caller", self.as_caller), ("TRIED", {}), ("disconnect", types.SimpleNamespace(close_all=self.close_all, all_connected=self.all_connected)), ("leave_to_the_brain", self.leave_to_the_brain)):
            self.enterContext(mock.patch.object(erase, name, what))
        self.enterContext(mock.patch.object(erase.time_limit, "begin", lambda seconds=None: None))
        self.enterContext(mock.patch.object(erase.fault, "say_fault", lambda *said: None))

    @contextlib.contextmanager
    def as_caller(self, caller): self.caller = caller; yield self

    def execute(self, sql, values=()):
        if "core_erases_due" in sql: return [types.SimpleNamespace(account=account, begun=self.begun, seconds=self.seconds) for account in self.due[:values[0]]]
        if "statement_timeout" in sql: return []
        self.did.append((self.caller.account, "open_again" if "(false)" in sql else sql.split("core_")[1].split("(")[0]))
        if "(false)" in sql and self.shut_for_good: raise Refusal(503, "busy")
        if "core_erase_words" in sql: return [(False,)]
        if "core_erase_piece" not in sql: return []
        self.pieces -= 1
        if isinstance(self.outside, Refusal) and self.begun: raise self.outside
        return [(self.pieces > 0,)]

    def leave_to_the_brain(self, account): self.did.append((account, "left to the Brain"))

    def all_connected(self, caller): return [] if (caller.account, "stop_first") in self.did else ["a line"]

    def close_all(self, caller, lines):
        self.lines = lines
        self.did.append((caller.account, "close"))
        if isinstance(self.outside, Exception) and caller.account == ANNA: raise self.outside
        return "ended" if isinstance(self.outside, Exception) else self.outside

    def test_the_order(self):
        self.assertEqual(erase.erase_when_due(), 0)
        self.assertEqual([what for _, what in self.did], ["stop_first", "close", "erase_begin", "erase_words", "erase_piece", "erase_piece", "erase_self"])
        self.assertEqual(self.lines, ["a line"])                                                  # looked for before the Account was shut: a shut one sees nothing

    def test_what_has_begun_goes_on_and_is_never_opened_again(self):
        """The key outside went before it began: it is not asked for again."""
        self.begun, self.seconds = True, 60
        with mock.patch.object(erase, "TURN_SECONDS", 0): self.assertEqual(erase.erase_when_due(), 0)
        self.assertEqual([what for _, what in self.did], ["erase_words", "erase_piece"])           # its time is over, and there is more
        self.assertNotIn(ANNA, erase.TRIED)                                                       # the next turn goes on at once
        self.outside, self.pieces = Refusal(500, "broken"), 99
        self.assertEqual(self.in_vain(erase.LAST_TRY + 1), [0] * (erase.LAST_TRY + 1))
        self.assertNotIn((ANNA, "open_again"), self.did)

    def test_one_not_done_after_a_day_is_told(self):
        self.begun, self.seconds = True, erase.LATE_SECONDS
        with mock.patch.object(erase, "TURN_SECONDS", 0): self.assertEqual(erase.erase_when_due(), 1)
        self.pieces = 1
        self.assertEqual(erase.erase_when_due(), 0)             # and not when this turn brings it to its end

    def test_a_piece_that_is_cut_off_is_made_smaller(self):
        asked, real = [], self.execute
        def execute(sql, values=()):
            if "core_erase_piece" not in sql: return real(sql, values)
            asked.append(values[0])
            if values[0] > erase.SMALLEST: raise Refusal(503, "busy")
            return [(False,)]
        with mock.patch.object(self, "execute", execute): self.assertEqual(erase.erase_when_due(), 0)
        self.assertEqual(asked, [erase.PIECE, erase.PIECE // 4, erase.PIECE // 16])

    def test_a_key_that_does_not_answer_holds_it_up_no_longer_than_that(self):
        self.outside, self.seconds = "ending", erase.CLOSING_SECONDS - 1
        erase.erase_when_due()
        self.assertNotIn((ANNA, "erase_begin"), self.did)
        self.seconds = erase.CLOSING_SECONDS
        erase.TRIED.clear()
        self.assertEqual(erase.erase_when_due(), 0)             # upkeep.py tells which key it is
        self.assertLess(self.did.index((ANNA, "left to the Brain")), self.did.index((ANNA, "erase_begin")))
        self.assertEqual(self.did[-1], (ANNA, "erase_self"))

    def test_nothing_goes_while_something_outside_is_there(self):
        self.outside = "ending"
        self.assertEqual(erase.erase_when_due(), 0)
        self.assertNotIn((ANNA, "erase_self"), self.did)

    def test_one_that_needs_another_keeper_waits_and_is_counted(self):
        self.outside = Refusal(409, "last_keeper")
        self.assertEqual((erase.erase_when_due(), erase.waiting_for_a_keeper()), (0, 1))
        self.due = []                                           # another Keeper was named, and another process did it; or it was taken back
        self.assertEqual((erase.erase_when_due(), erase.waiting_for_a_keeper()), (0, 0))

    def test_what_could_not_be_confirmed_is_told(self):
        self.outside = "not_confirmed"
        self.assertEqual(erase.erase_when_due(), 1)
        self.assertIn((ANNA, "erase_self"), self.did)

    def test_one_that_fails_waits_and_the_next_goes_on(self):
        self.due, self.outside = [ANNA, BEN], Refusal(503, "no_answer")
        self.assertEqual((erase.erase_when_due(), erase.TRIED[ANNA][0]), (0, 1))
        self.assertIn((BEN, "erase_self"), self.did)
        self.assertNotIn((ANNA, "erase_self"), self.did)
        erase.erase_when_due()
        self.assertEqual(erase.TRIED[ANNA][0], 1)               # its turn has not come yet

    def test_those_that_fail_do_not_hide_the_next(self):
        self.due, self.outside = [ANNA, BEN], Refusal(503, "no_answer")
        with mock.patch.object(erase, "LOOKED_AT", 1): erase.erase_when_due(), erase.erase_when_due()
        self.assertIn((BEN, "erase_self"), self.did)

    def in_vain(self, times):
        """So many turns, each an hour later. -> what each told"""
        clock = itertools.count(0, 3600)
        with mock.patch.object(erase.time, "monotonic", lambda: next(clock)): return [erase.erase_when_due() for _ in range(times)]

    def test_after_the_last_try_the_person_is_let_in_again(self):
        for outside in (Refusal(503, "no_answer"), "ending"):
            with self.subTest(outside):
                self.outside = outside
                erase.TRIED.clear(), self.did.clear()
                self.assertEqual(self.in_vain(erase.LAST_TRY), [0] * (erase.LAST_TRY - 1) + [1])
                self.assertEqual((self.did[-1], self.did.count((ANNA, "open_again"))), ((ANNA, "open_again"), 1))
                self.assertNotIn(ANNA, erase.TRIED)             # when it is due again, it begins anew

    def test_when_it_cannot_be_opened_it_is_tried_again_soon(self):
        self.outside, self.shut_for_good = Refusal(503, "no_answer"), True
        self.assertEqual(self.in_vain(erase.LAST_TRY)[-1], 1)
        self.assertEqual(erase.TRIED[ANNA][0], erase.LAST_TRY)


if __name__ == "__main__": unittest.main()
