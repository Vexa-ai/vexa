"""A place opens only for whom it was given and for the same question; and that something changed which one may not see is not said."""

import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from core.api.changes import since, wait
from core.api.changes.tests.test_wait import answer_of
from core.api.keys.encrypted import Key
from core.api.keys.our_keys import Keys
from core.api.request import outside
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from shared.stand.database import StandInDatabase

ANNA, BORIS = Caller("00000000-0000-0000-0000-0000000000a1", "browser"), Caller("00000000-0000-0000-0000-0000000000a2", "browser")
NODE = "00000000-0000-0000-0000-0000000000e1"


def end(number, more=False, lost=False): return {"number": number, "more": more, "lost": lost}


def change(number):
    return {"id": number, "node": NODE, "body": {"op": "node.edit"}, "source": "core", "by": ANNA.account, "at": datetime(2030, 1, 1, tzinfo=timezone.utc)}


class Since(unittest.TestCase):
    def setUp(self):
        self.answers = []                       # one after the other
        self.database = StandInDatabase(core_changes=lambda **_: self.answers.pop(0))
        self.enterContext(mock.patch.object(wait, "_follow"))
        outside.use(outside.Outside(database=self.database, clock=lambda: 1000, chance=os.urandom, keys=Keys(encrypting=Key(b"a" * 32))))

    def asked(self): return [asked["after"] for asked in self.database.was_asked("core_changes")]

    def test_it_goes_on_from_its_place(self):
        self.answers = [[end(41)], [change(42), end(42)], [end(99, lost=True)]]
        first = since.changes_since(ANNA, None, [NODE])
        self.assertEqual(first["changes"], [])
        second = since.changes_since(ANNA, first["place"], [NODE])
        self.assertEqual([one["id"] for one in second["changes"]], [42])
        self.assertTrue(since.changes_since(ANNA, second["place"], [NODE])["all_again"])
        self.assertEqual(self.asked(), [None, 41, 42])

    def test_a_place_is_nobody_elses(self):
        self.answers = [[end(41)]]
        place = since.changes_since(ANNA, None, [NODE])["place"]
        for caller, text, nodes in ((BORIS, place, [NODE]), (ANNA, place, None), (ANNA, "41", [NODE])):
            with self.assertRaises(Refusal) as said: since.changes_since(caller, text, nodes)
            self.assertEqual(said.exception.why, "other_place")
        self.assertEqual(len(self.asked()), 1)

    def test_what_one_may_not_see_is_not_told_but_passed(self):
        self.answers = [[end(41, more=True)], [end(50)], [change(51), end(51)]]
        said = answer_of(since.next_changes(ANNA, None, None, 100, 0))
        self.assertEqual((said["changes"], said["more"]), ([], False))
        since.changes_since(ANNA, said["place"])
        self.assertEqual(self.asked()[-1], 50)

    def test_more_is_said_only_of_what_one_sees(self):
        self.answers = [[end(1)], [change(2), end(9, more=True)], [end(12)], [change(13), change(14), end(14)]]
        place = since.changes_since(ANNA, None)["place"]
        said = since.changes_since(ANNA, place, most=2)
        self.assertEqual((len(said["changes"]), said["more"]), (1, False))
        self.assertTrue(since.changes_since(ANNA, said["place"], most=2)["more"])

    def test_it_waits_on_past_much_that_is_not_for_them(self):
        self.answers = [[end(1)]] + [[end(n, more=True)] for n in range(2, 2 + since.READ_ON)] + [[change(90), end(90)]]
        place = since.changes_since(ANNA, None)["place"]
        with mock.patch.object(wait, "TURN", 0.01): said = answer_of(since.next_changes(ANNA, place, None, 100, 20))
        self.assertEqual([one["id"] for one in said["changes"]], [90])


if __name__ == "__main__": unittest.main()
