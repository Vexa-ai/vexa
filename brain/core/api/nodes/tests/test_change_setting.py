"""A yes to a new value of a Setting holds for the old value the person saw; and the yes and the new value are one write."""

import unittest

from core.api.nodes import change_setting
from core.api.nodes.tests.stand_in import ANNA, use
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal

ASKED = {"key": "share_outside", "value": False, "at": "all"}


class ChangeSetting(unittest.TestCase):
    def setUp(self):
        self.now, self.done = (True, True, "a Right may go to an email address", "opens", None), []
        self.database = use(core_setting_before=lambda **_: [self.now], core_set_setting=lambda **set: self.done.append(set) or [None])

    def press(self, seen):
        return change_setting.make(ANNA._replace(through="confirm"), ASKED, "request-0001", "a1", seen, lambda base: self.done.append("yes"))

    def test_the_yes_and_the_new_value_are_one_write_and_whoever_asked_finds_the_answer(self):
        made = self.press({"value": True, "set_at": None})
        self.assertEqual(self.done, ["yes", {"key": "share_outside", "value": False, "at": ALL, "whom": None}])
        self.assertEqual((made, len(self.database.acted)), ({"key": "share_outside", "at": ALL, "was": True, "value": False}, 1))
        self.assertEqual(self.database.kept["request-0001"]["answer"], [made])

    def test_what_somebody_set_meanwhile_is_not_written_over(self):
        self.now = (False, *self.now[1:])
        with self.assertRaises(Refusal) as said: self.press({"value": True, "set_at": None})
        self.assertEqual((said.exception.why, self.done), ("changed", []))

    def test_a_value_or_to_take_it_back_and_never_both_or_neither(self):
        for asked in ({"key": "share_outside"}, {**ASKED, "take_back": True}):
            with self.assertRaises(Refusal) as said: change_setting.look(ANNA, asked)
            self.assertEqual(said.exception.why, "invalid")

    def test_a_program_sets_it_for_its_person(self):
        program = ANNA._replace(account="00000000-0000-0000-0000-0000000000d1", through="program", acts_for=ANNA.account)
        self.assertEqual(change_setting.look(program, {"key": "share_outside", "value": False}).at, ANNA.account)


if __name__ == "__main__": unittest.main()
