"""One request holds every package, and what is written is what was looked at. Runs against doubles/releases.py."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from doubles.releases import StandInBrain                               # noqa: E402
from pkg import send                                                    # noqa: E402
from pkg.send import Answer, Change                                     # noqa: E402


def tool(name, says="", **more):
    return {"key": "tool:" + name, "body": {"kind": "Tool", "name": name, "says": says}, **more}


def notes(version="1.0.0", *records, **more):
    return Change("Notes", version, records or (tool("note"),), **more)


def put(brain, *changes):
    return send.write(brain, changes, send.look(brain, changes).digest)


class OneRequest(unittest.TestCase):
    def setUp(self):
        self.brain = StandInBrain()

    def refused(self, reason, do, *args):
        with self.assertRaises(send.Refused) as caught:
            do(*args)
        self.assertEqual(caught.exception.reason, reason)

    def test_looking_writes_nothing(self):
        before = dict(self.brain.records)
        self.assertEqual([one["change"] for one in send.look(self.brain, [notes()]).changes], ["new"])
        self.assertEqual(self.brain.records, before)

    def test_what_was_looked_at_is_written(self):
        put(self.brain, notes())
        self.assertEqual(self.brain.read("tool:note")["name"], "note")

    def test_a_brain_that_changed_in_between_refuses(self):
        put(self.brain, notes())
        after = [notes("1.1.0", tool("note"), tool("find_note"))]
        seen = send.look(self.brain, after)
        self.brain.change_meanwhile("tool:note", {"kind": "Tool", "name": "note", "says": "someone else"})
        self.refused("changed_since", send.write, self.brain, after, seen.digest)

    def test_two_packages_come_in_together_or_not_at_all(self):
        tasks = Change("Tasks", "1.0.0", (tool("task", links=[{"kind": "in", "dst_key": "tool:note"}]),), {"Notes": "^1.0"})
        self.refused("in_the_way", put, self.brain, tasks)
        self.assertIsNone(self.brain.read("tool:task"))
        put(self.brain, notes(), tasks)
        self.assertIsNotNone(self.brain.read("tool:task"))

    def asked(self):
        """what the brain is asked from now on, in order"""
        asked, apply = [], self.brain.apply

        def keep(request):
            asked.append(request)
            return apply(request)
        self.brain.apply = keep
        self.addCleanup(self.brain.__dict__.pop, "apply", None)
        return asked

    def test_a_lost_answer_is_asked_for_again_under_the_same_id(self):
        for lost in ("answer", "request"):
            for write in (lambda brain, change: put(brain, change), lambda brain, change: send.write_only(brain, [change], ["new"])):
                with self.subTest(lost):
                    self.brain = StandInBrain()
                    asked = self.asked()
                    self.brain.lose_next(lost)
                    answer = write(self.brain, notes())
                    self.assertEqual(([one["change"] for one in answer.changes], answer.late), (["new"], False))
                    first, second = [one for one in asked if "dry_run" not in one]
                    self.assertEqual(first, second)
                    self.assertEqual(self.brain.records[self.brain.sid("tool:note")]["rev"], 1)          # written once

    def test_each_write_has_an_id_of_its_own_and_a_look_has_none(self):
        asked = self.asked()
        put(self.brain, notes())
        put(self.brain, notes("1.1.0", tool("note", "more")))
        look, first, _, second = asked
        self.assertNotIn("request_id", look)
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertRegex(first["request_id"], r"^[A-Za-z0-9._:-]{8,128}$")

    def test_nothing_is_sent_after_an_answer(self):
        put(self.brain, notes())
        asked = self.asked()
        self.refused("changed_since", send.write, self.brain, [notes("1.1.0", tool("other"))], "0")
        self.assertEqual(len(asked), 1)
        send.write_only(self.brain, [notes("1.2.0", tool("note"), tool("other"))], ["new", "changed"])
        self.assertEqual(len(asked), 2)

    def test_a_refusal_of_the_second_stands_when_the_first_was_not_done(self):
        self.brain.lose_next("request")
        self.refused("changed_since", send.write, self.brain, [notes()], "0")
        self.assertIsNone(self.brain.read("tool:note"))

    def test_a_refusal_of_the_second_while_the_first_was_being_written_is_no_refusal(self):
        class Slow(StandInBrain):
            def apply(self, request):
                if "request_id" in request and not self.receipts:
                    super().apply(request)
                    self.receipts = {"another": None}                    # the second came before there was a receipt
                    raise send.NoAnswer("no answer came")
                return super().apply(request)
        brain = Slow()
        self.assertTrue(put(brain, notes()).late)

    def test_a_second_that_was_not_sent_leaves_the_first_not_known(self):
        class Full(StandInBrain):
            tries = 0

            def apply(self, request):
                if "request_id" not in request:
                    return super().apply(request)
                self.tries += 1
                raise send.NoAnswer("no answer came") if self.tries == 1 else send.Refused("not_sent", "not sent: no free place")
        with self.assertRaisesRegex(send.NoAnswer, "not known"):
            send.write(Full(), [notes()], "0")

    def test_two_lost_answers_are_settled_by_looking(self):
        self.brain.lose_next("answer", "answer")
        answer = put(self.brain, notes())
        self.assertEqual((answer.changes, answer.late), ((), True))          # late: what the write changed is not in it
        self.assertFalse(send.look(self.brain, [notes()]).late)

    def test_when_nobody_answers_or_something_is_left_to_change_it_is_not_known(self):
        class Deaf(StandInBrain):
            looks = ()

            def apply(self, request):
                if "dry_run" in request and self.looks:
                    return self.looks[0]
                raise send.NoAnswer("nobody there")
        gains = Answer("0", (), ({"who": "ann", "may": "see", "record": "tool:note", "moves": "gains"},), (), ())
        for looks in ((), (gains,), (Answer("0", ({"package": "Notes", "key": "tool:note", "change": "new"},), (), (), ()),)):
            brain = Deaf()
            brain.looks = looks
            with self.assertRaisesRegex(send.NoAnswer, "not known"):
                send.write(brain, [notes()], "0")

    def test_records_left_to_move_on_prove_neither(self):
        left = Answer("0", (), (), (), (), marked=({"package": "Notes", "record": "r", "stage": "to mend", "why": []},))

        class Moving(StandInBrain):
            second = send.NoAnswer("nobody there")

            def apply(self, request):
                if "dry_run" in request:
                    return left
                self.first, stop = False, send.NoAnswer("nobody there") if self.first else self.second
                raise stop
        for second in (send.NoAnswer("nobody there"), send.Refused("changed_since", "look again")):
            brain = Moving()
            brain.first, brain.second = True, second
            with self.subTest(str(second)), self.assertRaisesRegex(send.NoAnswer, "not known"):
                send.write(brain, [notes()], "0")

    def test_a_record_that_is_passed_by_does_not_hide_that_it_was_written(self):
        class Lost(StandInBrain):
            def apply(self, request):
                if "dry_run" in request:
                    return Answer("0", (), (), (), (), marked=({"package": "Notes", "record": "r", "stage": "passed by", "why": []},))
                raise send.NoAnswer("nobody there")
        self.assertTrue(send.write(Lost(), [notes()], "0").late)

    def test_whatever_stops_the_look_after_a_lost_write_it_is_not_known(self):
        class Lost(StandInBrain):
            stop = None

            def apply(self, request):
                raise self.stop if "dry_run" in request else send.NoAnswer("nobody there")
        for stop in (send.Refused("503", "the brain answered 503"), send.Refused("403", "not an operator"), SystemExit("the sign-in has ended")):
            brain = Lost()
            brain.stop = stop
            with self.subTest(str(stop)), self.assertRaisesRegex(send.NoAnswer, "not known"):
                send.write(brain, [notes()], "0")

    def test_only_writes_nothing_when_more_would_happen(self):
        put(self.brain, notes("1.0.0", tool("note"), tool("find_note")))
        less = [notes("1.1.0", tool("note"), tool("new_one"))]
        self.refused("not_only_these", send.write_only, self.brain, less, ["new", "changed"])
        self.assertIsNone(self.brain.read("tool:new_one"))
        send.write_only(self.brain, less, ["new", "changed", "gone"])

    def test_a_package_in_use_is_not_ended_alone(self):
        tasks = Change("Tasks", "1.0.0", (tool("task"),), {"Notes": "^1.0"})
        put(self.brain, notes(), tasks)
        self.refused("in_the_way", put, self.brain, Change("Notes", "1.0.0"))
        put(self.brain, Change("Tasks", "1.0.0"), Change("Notes", "1.0.0"))

    def test_a_second_install_changes_nothing(self):
        put(self.brain, notes())
        self.assertEqual(send.look(self.brain, [notes()]).changes, ())

    def test_what_a_person_edited_stays_and_the_packages_own_field_moves(self):
        put(self.brain, notes("1.0.0", tool("note", "first", once=True, owns=["says"])))
        self.brain.change_meanwhile("tool:note", {"kind": "Tool", "name": "mine", "says": "first"})
        put(self.brain, notes("1.1.0", tool("note", "second", once=True, owns=["says"])))
        self.assertEqual(self.brain.read("tool:note"), {"kind": "Tool", "name": "mine", "says": "second"})

    def test_a_literal_body_keeps_its_names(self):
        put(self.brain, notes("1.0.0", tool("note", "@seed:tool:note", literal=True), tool("other", "@seed:tool:note")))
        self.assertEqual(self.brain.read("tool:note")["says"], "@seed:tool:note")
        self.assertEqual(self.brain.read("tool:other")["says"], self.brain.sid("tool:note"))

    def test_a_kind_with_many_misfits_waits_to_be_named(self):
        fit = ({"kind": "Task", "records": 20, "misfits": 3, "why": "no due"}, {"kind": "Note", "records": 20, "misfits": 2, "why": ""})
        new, stays, moves = ({"package": "Notes", "key": "kind:Task", "change": "new"},), {"record": "r", "stage": "passed by"}, {"record": "s", "stage": "substrate"}
        for would in (dict(changes=new), dict(changes=new, marked=(stays,)), dict(changes=(), marked=(stays, moves))):
            with self.subTest(would):
                answer = Answer("0", access=(), fit=fit, in_the_way=(), **would)
                self.assertEqual(send.too_many_misfits(answer), ["Task"])
                self.assertEqual(send.too_many_misfits(answer, ["Task"]), [])
        self.assertEqual(send.too_many_misfits(Answer("0", (), (), fit, (), marked=(stays,))), [])      # nothing would change


if __name__ == "__main__":
    unittest.main()
