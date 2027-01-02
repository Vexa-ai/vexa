"""A service is asked for a person only by their living Grant, once for each question, and no page is lost."""

import unittest

from core.api.request.refusal import Refusal
from core.api.steps import one_step
from core.api.steps.tests.small_brain import ANNA, GRANT, OTHER, SETTINGS, SmallBrain, a_grant, automation, id_of, so_far

FOR_ANNA = {"fact": {"kind": "hook", "person": ANNA}}


def get(path): return {"op": "get", "args": [path]}


def page(number, following): return {"items": [{"id": "star-%d" % number, "name": "Star"}], "next": following}


class AskService(unittest.TestCase):
    def setUp(self):
        self.brain, self.places = SmallBrain(), []
        self.enterContext(self.brain.in_place())
        self.brain.add(50, {"kind": "Connection", "name": "stars", "auth": "person"}, trusted=True)
        self.mapping = {"kind": "Mapping", "each": "answer.items", "key": get("id"), "node": {"within": id_of(40), "kind": "Star", "match": "star_id"},
                        "fields": {"name": get("name")}, "next": {"input": "page", "value": get("answer.next"), "resume": True}}
        self.brain.add(51, self.mapping, trusted=True)

    def ask(self, kept=None, settings=SETTINGS, **more):
        who = automation(place=lambda source, node: kept, save_place=lambda source, node, value: self.places.append(value))
        return one_step.do_step({"op": "ask_service", "connection": "stars", "call": "read", **more}, so_far(settings=settings, **FOR_ANNA), who)

    def pages(self, *pages, **more):
        self.brain.service = list(pages)
        return self.ask(mapping=id_of(51), **more)

    def refused(self, why, **more):
        with self.assertRaises(Refusal) as no: self.ask(**{"as": ANNA}, **more)
        self.assertEqual((no.exception.why, self.brain.asked, self.brain.writes), (why, [], []))

    def test_not_without_a_grant_that_lives_and_names_us(self):
        for grant in (None, a_grant(state="waiting"), a_grant(automation=OTHER)):
            self.brain.grant = grant
            with self.subTest(grant): self.refused("connect_first")

    def test_what_came_for_a_person_is_asked_and_written_by_their_grant(self):
        self.brain.grant = a_grant()
        self.pages(page(1, None), **{"as": ANNA})
        for caller in (self.brain.asked[0][0], self.brain.writes[0][0]): self.assertEqual((caller.acts_for, caller.grant), (ANNA, GRANT))

    def test_page_after_page_and_the_same_questions_when_it_is_done_again(self):
        self.pages(page(1, 2), page(2, None))
        self.pages(page(1, 2), page(2, None))
        self.assertEqual([inputs for _, _, inputs, _ in self.brain.asked], [{}, {"page": 2}] * 2)
        numbers = [number for _, _, _, number in self.brain.asked]
        self.assertEqual((numbers[:2] == numbers[2:], numbers[0] == numbers[1]), (True, False))
        self.assertEqual(self.places, ["2", None] * 2)

    def test_it_goes_on_from_where_the_last_run_stopped(self):
        few = {**SETTINGS, "request_pieces": 1}
        self.pages(page(1, 2), settings=few)
        self.assertEqual(self.places, ["2"])
        self.pages(page(2, None), settings=few, kept="2")
        self.assertEqual(self.brain.asked[-1][2], {"page": 2})

    def test_more_pages_than_it_may_read_are_not_dropped_in_silence(self):
        del self.mapping["next"]["resume"]
        with self.assertRaises(Refusal) as no: self.pages(page(1, 2), settings={**SETTINGS, "request_pieces": 1})
        self.assertEqual(no.exception.why, "too_big")

    def test_a_worker_that_lost_the_run_asks_nothing(self):
        def lost(base): raise Refusal(409, "over")
        who = automation(need_run=lost)
        with self.assertRaises(Refusal) as no: one_step.do_step({"op": "ask_service", "connection": "stars", "call": "read"}, so_far(), who)
        self.assertEqual((no.exception.why, self.brain.asked), ("over", []))


if __name__ == "__main__": unittest.main()
