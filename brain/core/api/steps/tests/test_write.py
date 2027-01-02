"""Nothing is written by a Worker that lost its run, twice, or over what is newer."""

import hashlib
import unittest

from core.api.nodes.write import Made
from core.api.request.refusal import Refusal
from core.api.steps import one_step
from core.api.steps.tests.small_brain import ANNA, GRANT, OTHER, WORKS, SmallBrain, a_grant, automation, so_far, tool


class Write(unittest.TestCase):
    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())
        self.node = self.brain.add(20, {"kind": "Meeting", "state": "planned", "said_at": "2030-01-31T09:00:00Z"})

    def do(self, step, **who): return one_step.do_step({"node": self.node, **step}, so_far(), automation(**who))

    def test_a_run_that_is_no_longer_ours_writes_nothing(self):
        def lost(base): raise Refusal(409, "over")
        with self.assertRaises(Refusal) as no: self.do({"op": "edit", "fields": {"state": "ended"}}, need_run=lost)
        self.assertEqual((no.exception.why, self.brain.writes), ("over", []))

    def test_done_again_it_is_the_same_write(self):
        fact = {"op": "add_fact", "body": {"kind": "seen", "at": {"op": "now", "args": []}}}
        self.do(fact), self.do(fact), self.do(fact, work="run/2")
        numbers = [request for _, _, request in self.brain.writes]
        self.assertEqual((numbers[0] == numbers[1], numbers[0] == numbers[2]), (True, False))

    def test_what_was_written_before_its_worker_died_is_not_refused(self):
        """The conditions are of the text before the write. Asked again after it, they would end the run and leave out the Steps that follow."""
        step = {"op": "edit", "fields": {"state": "ended"}, "from": {"state": "planned"}}
        self.assertEqual(self.do(step)["wrote"], 1)
        [(_, _, mine)] = self.brain.writes
        sent = hashlib.sha256(mine.encode()).hexdigest()
        self.brain.nodes[self.node]["body"]["state"] = "ended"
        self.brain.database.told["core_answer_of"] = lambda request: [{"ops": sent, "answer": [{"id": self.node, "rev": 2}]} if request == mine else None]
        self.assertEqual((self.do(step)["answer"], len(self.brain.writes)), ({"id": self.node, "rev": 2}, 1))
        self.assertRaises(Refusal, self.do, step, work="run/2")             # another run finds that it is not so

    def test_an_older_event_says_nothing_new(self):
        for at, wrote in (("2030-01-31T08:59:59Z", 0), ("2030-01-31T09:00:01Z", 1)):
            step = {"op": "edit", "fields": {"state": "ended"}, "newer": {"field": "said_at", "value": at}}
            self.assertEqual(self.do(step)["wrote"], wrote)

    def test_the_mark_that_it_stays_inside(self):
        for stays, wrote in ((True, 1), (False, 0)): self.assertEqual(self.do({"op": "edit", "inside_only": stays}, work="run/%s" % stays)["wrote"], wrote)
        [(_, ops, _)] = self.brain.writes
        self.assertEqual(ops, [{"op": "edit", "id": self.node, "rev": 1, "inside_only": True}])
        self.assertRaises(Refusal, self.do, {"op": "edit", "inside_only": "no"})

    def test_what_it_says_already_is_not_written(self):
        self.assertEqual((self.do({"op": "edit", "fields": {"state": "planned"}})["wrote"], self.brain.writes), (0, []))

    def test_what_a_person_wrote_in_since_is_not_tied_anew(self):
        """A mistake here takes from somebody what they have. That only what the Automation made is tied at all, the database says."""
        event = self.brain.add(21, {"kind": "Event"})
        renamed = self.brain.add(23, {"kind": "Meeting"}, by=ANNA, owner=WORKS)
        tied = self.brain.add(24, {"kind": "Meeting"}, by=ANNA, owner=WORKS, links=[{"id": event, "kind": "owned_by", "way": "out"}])
        for op, src, dst, may in (("link", self.node, event, 1), ("unlink", self.node, event, 1), ("link", tied, event, 1), ("link", tied, tied, 1), ("unlink", renamed, event, 1),
                                  ("link", renamed, event, 0)):
            with self.subTest(op=op, src=src, dst=dst):
                step, before = {"op": op, "src": src, "dst": dst, "kind": "owned_by"}, len(self.brain.writes)
                self.assertEqual((self.do(step)["wrote"], len(self.brain.writes) - before), (may, may))

    def test_it_ends_with_the_grant_of_the_person_it_is_for(self):
        self.brain.add(6, {"kind": "Connection", "name": "calendar", "auth": "person"}, trusted=True)
        step = {"op": "link", "src": self.node, "dst": {"grant": "calendar", "of": {"op": "get", "args": ["trigger.person"]}}, "kind": "owned_by"}
        for given in (a_grant(), None, a_grant(automation=OTHER)):
            self.brain.grant, self.brain.writes = given, []
            began = so_far(trigger={"person": ANNA, "grant": GRANT})
            with self.subTest(given=given):
                if given != a_grant():
                    with self.assertRaises(Refusal) as no: one_step.do_step(step, began, automation())
                    self.assertEqual((no.exception.why, self.brain.writes), ("connect_first", []))
                else:
                    one_step.do_step(step, began, automation())
                    [(caller, ops, _)] = self.brain.writes
                    self.assertEqual((caller.acts_for, caller.grant, ops), (ANNA, GRANT, [{"op": "link", "src": self.node, "dst": GRANT, "kind": "owned_by"}]))

    def test_a_mark_that_the_brain_believes_cannot_be_put(self):
        for source, may in (("review:7", False), ("review:plan-7", True), ("broker:meetings", False), ("core", False)):
            step = {"op": "add_fact", "body": {"kind": "seen"}, "source": source}
            if may: self.assertEqual(self.do(step)["wrote"], 1)
            else: self.assertRaises(Refusal, self.do, step)


class TheVersionThatWasRead(unittest.TestCase):
    def test_another_one_is_never_written_over(self):
        brain = SmallBrain()
        node = brain.add(20, {"kind": "Page", "text": "new"}, rev=3)
        with brain.in_place():
            for text in ("newer", "new"):                   # the same text again is no way round it
                for rev, why in ((2, "changed"), ("3", "invalid"), (None, "invalid")):
                    who = tool()
                    step = {"op": "edit", "node": node, "fields": {"text": text}, "rev": {"op": "get", "args": ["inputs.rev"]}}
                    with self.subTest(text=text, rev=rev), self.assertRaises(Refusal) as no:
                        one_step.do_step(step, so_far(inputs={} if rev is None else {"rev": rev}), who)
                    self.assertEqual((no.exception.why, who["gather"]), (why, []))
                    if why == "changed": self.assertEqual(no.exception.more, {"rev": 3})
            one_step.do_step(step, so_far(inputs={"rev": 3}), who)
            one_step.do_step({**step, "fields": {"text": "newer"}}, so_far(inputs={"rev": 3}), who)
            one_step.do_step({**step, "fields": {"kept": True}}, so_far(inputs={"rev": 3}), who)       # what this same call wrote is no other version
        self.assertEqual([op["rev"] for op in who["gather"]], [3, 4])


class NamedInAText(unittest.TestCase):
    def test_a_later_step_names_it_and_an_input_does_not(self):
        brain, who = SmallBrain(), tool()
        with brain.in_place():
            first = one_step.do_step({"op": "make", "body": {"kind": "Asked"}}, so_far(), who)["answer"]
            read = so_far(inputs={"text": str(first["id"])}, steps={"asked": first})
            one_step.do_step({"op": "make", "body": {"kind": "Job", "asked": {"op": "get", "args": ["steps.asked.id"]}, "text": {"op": "get", "args": ["inputs.text"]}}}, read, who)
        body = who["gather"][-1]["body"]
        self.assertEqual((body["asked"] == body["text"], type(body["asked"]), type(body["text"])), (True, Made, str))


class ForTheWholeGroup(unittest.TestCase):
    def test_every_tool_of_the_package_makes_the_same_one(self):
        """Else each agent has a town of its own, and what is linked to one is not found from the other."""
        brain, asked, first, second = SmallBrain(), [], tool(), tool()
        second["through"]["id"] = OTHER
        brain.database.told["core_my_group"] = lambda **said: asked.append((*said.values(),)) or [WORKS]
        step = {"op": "make", "key": {"key": "TKU", "within": "my_group", "prefix": "town"}, "bring_back": True, "body": {"kind": "Town"}}
        with brain.in_place():
            for who in (first, second): one_step.do_step(step, so_far(), who)
        self.assertEqual([(op["key"], op["within"], op["back"]) for who in (first, second) for op in who["gather"]], [("places:town:TKU", WORKS, True)] * 2)
        self.assertEqual(asked, [(first["through"]["group"],)] * 2)


class InOneCall(unittest.TestCase):
    def test_the_second_edit_stands_on_the_first(self):
        brain = SmallBrain()
        node = brain.add(20, {"kind": "Page", "parts": [{"text": "one two"}]})
        who = tool()
        first = {"op": "edit", "node": node, "places": [{"path": "parts.0.text", "old": "one", "new": "two"}]}
        with brain.in_place():
            one_step.do_step(first, so_far(), who)
            [op] = who["gather"]
            self.assertEqual((op["rev"], op["change"]), (1, {"places": [{"path": ["parts", 0, "text"], "old": "one", "new": "two"}]}))
            with self.assertRaises(Refusal): one_step.do_step(dict(first, places=[{"path": "parts.0.text", "old": "two", "new": "six"}]), so_far(), who)
            one_step.do_step({"op": "edit", "node": node, "fields": {"kept": True}}, so_far(), who)
        self.assertEqual(who["gather"][1]["rev"], 2)


if __name__ == "__main__": unittest.main()
