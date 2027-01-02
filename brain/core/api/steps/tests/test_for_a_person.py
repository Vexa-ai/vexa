"""What is done for a person is done by their living Grant, and of nothing they do not see."""

import unittest

from core.api.request.forms import BROKER
from core.api.request.refusal import Refusal
from core.api.steps import for_a_person, inputs, one_step
from core.api.steps.tests.small_brain import ANNA, GRANT, OTHER, RUN, WORKS, SmallBrain, a_grant, automation, id_of, so_far

GROUP = id_of(30)           # the one she has for herself


class Grant(unittest.TestCase):
    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())

    def lives(self, grant):
        self.brain.grant = grant
        try: return for_a_person.living_grant(ANNA, id_of(50), so_far(), automation())["id"] == GRANT
        except Refusal as no: self.assertEqual(no.why, "connect_first")
        return False

    def test_it_names_the_account_that_acts(self):
        self.assertTrue(self.lives(a_grant()))
        for not_for_us in (None, a_grant(automation=RUN), a_grant(automation=OTHER), a_grant(state="waiting")): self.assertFalse(self.lives(not_for_us))

    def test_each_write_of_work_for_a_person_names_their_grant(self):
        node = self.brain.add(20, {"kind": "Task"})
        for step in ({"op": "edit", "node": node, "fields": {"state": "done"}}, {"op": "add_fact", "node": node, "body": {"kind": "seen"}},
                     {"op": "link", "src": node, "dst": node, "kind": "Blocks"}, {"op": "end", "node": node, "why": "gone"}):
            one_step.do_step(step, so_far(trigger={"person": ANNA, "grant": GRANT}), automation())
            caller = self.brain.writes[-1][0]
            self.assertEqual((caller.account, caller.acts_for, caller.grant), (WORKS, ANNA, GRANT))
            with self.assertRaises(Refusal): one_step.do_step(step, so_far(trigger={"person": ANNA}), automation())
        self.assertEqual(len(self.brain.writes), 4)


class ActFor(unittest.TestCase):
    """An event of a service begins for nobody. A Step says for whom it goes on, and only a living Grant of that person lets it."""
    EVENT = {"fact": {"kind": "hook", "event_id": "connect:" + GRANT, "body": {"person": ANNA}}, "fact_from": {"id": 1, "source": "broker:calendar", "by": BROKER}}
    STEP = {"op": "act_for", "of": {"op": "get", "args": ["fact.body.person"]}, "grant": "calendar"}

    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())
        self.brain.add(50, {"kind": "Connection", "name": "calendar", "auth": "person"}, trusted=True)
        self.brain.grant = a_grant()

    def refused(self, why, step=None, **more):
        with self.assertRaises(Refusal) as no: one_step.do_step(step or self.STEP, so_far(**{**self.EVENT, **more}), automation())
        self.assertEqual(no.exception.why, why)

    def test_what_comes_after_is_done_by_their_grant(self):
        self.assertEqual(one_step.do_step(self.STEP, so_far(**self.EVENT), automation())["for"], {"person": ANNA, "grant": GRANT})

    def test_an_event_that_names_somebody_gives_nothing_without_their_grant(self):
        for not_for_us in (None, a_grant(state="ended"), a_grant(automation=OTHER)):
            self.brain.grant = not_for_us
            self.refused("connect_first")

    def test_who_does_not_see_what_began_the_work(self):
        """An event may name anybody. What is done for them would tell them of a meeting that is not theirs."""
        meeting = self.brain.add(20, {"kind": "Meeting"})
        self.assertEqual(one_step.do_step(self.STEP, so_far(**self.EVENT, node=meeting), automation())["for"]["person"], ANNA)
        self.brain.hidden.add((ANNA, meeting))
        self.refused("not_found", node=meeting)

    def test_my_group_is_theirs_and_that_of_nobody_else(self):
        """The Package stands in front, as in its Tools, so both find the same."""
        asked = []
        self.brain.database.told["core_group_of_their_own"] = lambda **said: asked.append((*said.values(),)) or [GROUP if asked[-1] == (ANNA,) else None]
        key, who = {"key": "chosen", "within": "my_group", "prefix": "choice"}, automation()
        who["through"].update(package_name="calendar")
        with self.assertRaises(Refusal): inputs.name_of(key, so_far(), who)
        by_it = for_a_person.by_their_grant(so_far(trigger={"person": ANNA, "grant": GRANT}), who)
        self.assertEqual((inputs.name_of(key, so_far(), by_it), asked), (("calendar:choice:chosen", GROUP), [(None,), (ANNA,)]))


if __name__ == "__main__": unittest.main()
