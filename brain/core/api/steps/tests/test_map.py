"""What a service says again is written again, and only on the Node that was filed for this very person."""

import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.steps import map as mapped
from core.api.steps.for_a_person import by_grant
from core.api.steps.tests.small_brain import ANNA, OTHER, SmallBrain, automation, id_of, so_far

SHARED, OWN = id_of(40), id_of(31)                    # the Collection each Group has for itself, and Anna's own of it
FOR_ANNA = by_grant(ANNA, id_of(50))
BESIDE = {"kind": "Place", "match": None, "once": [], "newer": {}}


class BesideTheMainOne(unittest.TestCase):
    def setUp(self):
        self.brain = SmallBrain()
        self.enterContext(self.brain.in_place())
        self.brain.answers(core_own_collection=[OWN])

    def again(self, lies_in):
        node = self.brain.add(20, {"kind": "Place", "name": "Room 1"}, links=[{"id": lies_in, "kind": "in", "way": "out"}])
        place = (SHARED, FOR_ANNA)
        writer = mapped._Writer(id_of(60), {}, so_far(), automation(), {"connection": "stars", "person": ANNA, "about": None, "inputs": {}, "asked": "1"})
        return writer._change(BESIDE, node, place, {"name": "Room 2"}, "part")

    def test_the_second_run_writes_in_a_persons_own_collection(self):
        self.assertEqual(self.again(OWN), 1)
        caller, _, _ = self.brain.writes[0]
        self.assertEqual((caller.acts_for, caller.grant), (ANNA, FOR_ANNA["grant"]))        # so the Grant is asked again in the write

    def test_one_that_lies_somewhere_else_is_left_alone(self):
        for elsewhere in (OTHER, SHARED):
            with self.assertRaises(Refusal) as no: self.again(elsewhere)
            self.assertEqual((no.exception.why, self.brain.writes), ("taken", []))

    def test_the_same_is_said_again_once_under_a_new_grant(self):
        """What a service says of somebody ends with the Grant it came by. Connected anew it says the same, and without a new Fact nothing would hold it."""
        thing = {"kind": "Place", "match": "id", "once": [], "newer": {}, "unread": []}
        node = self.brain.add(20, {"kind": "Place"})
        for by_whom, says in ((id_of(50), 1), (id_of(50), 0), (id_of(51), 1), (id_of(51), 0)):
            who = automation(); who["caller"] = who["caller"]._replace(acts_for=ANNA, grant=by_whom)
            writer = mapped._Writer(id_of(60), {"per_person": True}, so_far(), who, {"connection": "stars", "person": ANNA, "about": None, "inputs": {}, "asked": str(len(self.brain.writes))})
            before = len(self.brain.writes)
            writer._say_again(thing, node, (OWN, FOR_ANNA), {"name": "Room 1"}, "part")
            said = [op for _, ops, _ in self.brain.writes[before:] for op in ops]
            self.assertEqual(len(said), says)
            for op in said: self.brain.nodes[node]["facts"].insert(0, {"source": op["source"], "body": op["body"]})


class OneAnswer(unittest.TestCase):
    def test_what_the_database_would_not_take_is_counted(self):
        """The others are written. Left out without a word, its owner would believe that all is there."""
        answers = iter((([id_of(1)], 2), Refusal(422, "could_not_work"), Refusal(409, "refused"), ([id_of(2)], 2)))

        def write(writer, thing):
            came = next(answers)
            if isinstance(came, Refusal): raise came
            return came
        got = {"wrong": None, "nodes": [{}] * 4, "left_out": 0, "unnamed": 0}
        with mock.patch.object(mapped.mapping, "nodes_from", return_value=got), mock.patch.object(mapped, "setting"), mock.patch.object(mapped._Writer, "write", write):
            came = mapped.write_nodes({}, id_of(60), {}, so_far(), automation(), {})
        self.assertEqual(came, {"made": [id_of(1), id_of(2)], "wrote": 4, "refused": {"could_not_work": 1, "refused": 1}})

    def test_what_was_written_without_its_link_is_counted(self):
        """The note is there and the way to what it is about was refused. What it is about may also not be there yet: that is no fault."""
        def write(writer, thing): return [], writer._link_about({"about": thing}, id_of(1), (OWN, None), "part")

        def there(about, who):
            if about == "not there": raise Refusal(404, "not_found")
            return id_of(2)
        got = {"wrong": None, "nodes": ["there", "not there"], "left_out": 0, "unnamed": 0}
        with mock.patch.object(mapped.mapping, "nodes_from", return_value=got), mock.patch.object(mapped, "setting"), mock.patch.object(mapped._Writer, "write", write), \
             mock.patch.object(mapped, "node_at", there), mock.patch.object(mapped._Writer, "_write_all", side_effect=Refusal(409, "refused")):
            came = mapped.write_nodes({}, id_of(60), {}, so_far(), automation(), {})
        self.assertEqual(came["refused"], {"link_to_what_it_is_about": 1})


if __name__ == "__main__": unittest.main()
