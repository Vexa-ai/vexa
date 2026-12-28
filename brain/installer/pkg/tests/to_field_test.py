"""The mover for a renamed field (pkg/moves/to_field.py): the values move to the new name, on the stand-in brain.

    python3 installer/pkg/tests/to_field_test.py
"""
import copy
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES                                               # noqa: E402,F401
from fake import FakeBrain                                               # noqa: E402
from pkg.send import Refused                                             # noqa: E402
from pkg.moves.records import Late                                      # noqa: E402
from pkg.moves import sent as ledger, to_field, to_link                         # noqa: E402
from to_link_test import written                                         # noqa: E402

MOVE = {"type": "Loan", "field": "note", "to": "remark"}


class Brain(FakeBrain):
    """the stand-in as records.py gives a brain: an ended record is not among its kind's, and a refused batch writes nothing"""
    def __init__(self):
        super().__init__()
        self.sent, self.refuse = [], lambda ops: False

    def of_kind(self, kind):
        return [self.get(i) for i, r in list(self.records.items()) if json.loads(r["body"]).get("kind") == kind and i not in self.ended]

    def me(self):
        return self.caller

    def refresh(self, ids):
        """nothing is kept here: every read is a new one"""

    def write(self, ops):
        self.sent.append(ops)
        if self.refuse(ops):
            raise Refused("not_allowed", "may not")
        kept = copy.deepcopy((self.records, self.links, self.facts))
        try:
            self.apply(ops)
        except AssertionError as stale:
            self.records, self.links, self.facts = kept
            raise Refused("409", str(stale)) from stale
        return [{} for _ in ops]

    def apply(self, ops):
        for op in ops:
            if op["op"] == "end":
                self.ended[op["id"]] = "person"
            else:
                super().write([op])


def brain():
    b = Brain()
    b.add("l1", {"kind": "Loan", "note": "late"})
    b.add("l2", {"kind": "Loan", "note": ["a", "b"]})
    b.add("l3", {"kind": "Loan", "note": "x", "remark": "other"})
    b.add("l4", {"kind": "Loan", "note": "same", "remark": "same"})
    b.add("l5", {"kind": "Loan"})
    b.add("l6", {"kind": "Loan", "note": "gone"})
    b.apply([{"op": "end", "id": b.sid("l6")}])
    b.add("b1", {"kind": "Book", "note": "not a Loan"})
    return b


def body(b, key):
    return json.loads(b.records[b.sid(key)]["body"])


def state(b):
    return copy.deepcopy((b.records, b.links, b.facts, b.ended))


class DryRun(unittest.TestCase):
    def test_it_lists_and_writes_nothing(self):
        b = brain()
        before = state(b)
        plan = to_field.dry_run(b, MOVE)
        self.assertEqual(state(b), before)
        self.assertEqual({s["id"]: s["value"] for s in plan["write"]}, {b.sid("l1"): "late", b.sid("l2"): ["a", "b"], b.sid("l4"): "same"})
        self.assertEqual([(left["id"], left["why"]) for left in plan["left"]], [(b.sid("l3"), "remark holds another value")])
        self.assertEqual(plan["nothing"], 1)

    def test_a_move_that_says_nothing_sound_is_refused(self):
        for move in (dict(MOVE, to="note"), dict(MOVE, to="kind"), dict(MOVE, field="kind"), dict(MOVE, to="a b"), dict(MOVE, type="loan")):
            with self.subTest(move=move), self.assertRaises(to_link.Unfit):
                to_field.dry_run(brain(), move)
            with self.subTest(move=move), self.assertRaises(to_link.Unfit):
                to_field.write(brain(), {"move": move, "write": []})


class Write(unittest.TestCase):
    def test_the_values_move_and_nothing_else(self):
        b = brain()
        done = to_field.write(b, json.loads(json.dumps(to_field.dry_run(b, MOVE))))
        self.assertEqual(set(done["written"]), {b.sid("l1"), b.sid("l2"), b.sid("l4")})
        self.assertEqual(body(b, "l1"), {"kind": "Loan", "remark": "late"})
        self.assertEqual(body(b, "l2"), {"kind": "Loan", "remark": ["a", "b"]})
        self.assertEqual(body(b, "l4"), {"kind": "Loan", "remark": "same"})
        self.assertEqual(body(b, "l3"), {"kind": "Loan", "note": "x", "remark": "other"})
        self.assertEqual(body(b, "b1"), {"kind": "Book", "note": "not a Loan"})
        self.assertEqual({op["op"] for ops in b.sent for op in ops}, {"edit"})
        self.assertTrue(all(op["rev"] == 1 for ops in b.sent for op in ops))
        self.assertEqual((b.links, b.facts), (set(), {}))

    def test_a_second_run_writes_nothing(self):
        b = brain()
        plan = to_field.dry_run(b, MOVE)
        to_field.write(b, plan)
        before, b.sent = state(b), []
        again = to_field.write(b, plan)
        self.assertEqual((again["written"], len(again["already"]), b.sent), ([], 3, []))
        self.assertEqual(to_field.dry_run(b, MOVE)["write"], [])
        self.assertEqual(state(b), before)

    def test_a_record_changed_since_is_left(self):
        b = brain()
        plan = to_field.dry_run(b, MOVE)
        b.apply([{"op": "edit", "id": b.sid("l1"), "rev": 1, "set": {"other": "x"}}])
        b.apply([{"op": "edit", "id": b.sid("l4"), "rev": 1, "set": {"remark": "new"}}])
        done = to_field.write(b, plan)
        self.assertEqual(done["written"], [b.sid("l2")])
        self.assertEqual(sorted(left["id"] for left in done["left"]), sorted([b.sid("l1"), b.sid("l4")]))
        self.assertEqual(body(b, "l1")["note"], "late")

    def test_a_change_in_the_last_moment_is_caught_by_the_edit(self):
        b = brain()
        plan = to_field.dry_run(b, MOVE)

        def late(ops, write=b.write):
            if not b.sent:
                b.apply([{"op": "edit", "id": b.sid("l1"), "rev": 1, "set": {"other": "x"}}])
            return write(ops)
        with mock.patch.object(b, "write", late):
            done = to_field.write(b, plan)
        self.assertEqual(sorted(done["written"]), sorted([b.sid("l2"), b.sid("l4")]))
        self.assertEqual([left["id"] for left in done["left"]], [b.sid("l1")])
        self.assertEqual(body(b, "l1")["note"], "late")

    def test_one_refused_record_holds_up_no_other(self):
        b = brain()
        plan = to_field.dry_run(b, MOVE)
        b.refuse = lambda ops: any(op["id"] == b.sid("l1") for op in ops)
        done = to_field.write(b, plan)
        self.assertEqual(sorted(done["written"]), sorted([b.sid("l2"), b.sid("l4")]))
        self.assertEqual([left["id"] for left in done["left"]], [b.sid("l1")])

    def test_it_writes_in_small_batches(self):
        b = brain()
        for n in range(45):
            b.add("more%d" % n, {"kind": "Loan", "note": "n%d" % n})
        done = to_field.write(b, to_field.dry_run(b, MOVE))
        self.assertEqual(len(done["written"]), 48)
        self.assertEqual([len(ops) for ops in b.sent], [20, 20, 8])

    def test_the_file_is_not_taken_at_its_word(self):
        b = brain()
        plan = to_field.dry_run(b, MOVE)
        first = next(step for step in plan["write"] if step["id"] == b.sid("l1"))
        for turned, why in (({"value": "early"}, "changed"), ({"rev": 7}, "changed"), ({"id": b.sid("b1")}, "no Loan"),
                            ({"rev": "1"}, "line"), ({"value": None, "id": None}, "line")):
            with self.subTest(turned=turned):
                b.sent = []
                done = to_field.write(b, dict(plan, write=[dict(first, **turned)]))
                self.assertEqual((done["written"], b.sent, len(done["left"])), ([], [], 1))
                self.assertIn(why, done["left"][0]["why"])

    def test_an_automation_on_the_type_must_be_named(self):
        b = brain()
        b.add("a1", {"kind": "Automation", "name": "late-loans", "trigger": {"on": "change", "kind": "Loan", "field": "note"}})
        b.add("a2", {"kind": "Automation", "name": "book-count", "trigger": {"on": "create", "kind": "Book"}})
        b.add("a3", {"kind": "Automation", "name": "loan-writer", "trigger": {"on": "create", "kind": "Book"},
                     "steps": [{"do": "create", "kind": "Loan"}]})
        with self.assertRaises(to_link.Unfit) as refused:
            to_field.dry_run(b, MOVE)
        self.assertIn("late-loans, loan-writer", str(refused.exception))
        self.assertNotIn("book-count", str(refused.exception))
        with self.assertRaises(to_link.Unfit):
            to_field.dry_run(b, MOVE, ["late-loans"])
        plan = to_field.dry_run(b, MOVE, ["late-loans", "loan-writer"])
        self.assertEqual(plan["automations"], ["late-loans", "loan-writer"])
        self.assertEqual(len(plan["write"]), 3)

    def test_a_late_answer_stops_it_and_the_same_write_goes_on(self):
        b = brain()
        for n in range(45):
            b.add("more%d" % n, {"kind": "Loan", "note": "n%d" % n})
        plan, real = to_field.dry_run(b, MOVE), b.write

        def late_after_one(ops):
            if len(b.sent) == 1:
                raise Late("the brain took 4.0 s")
            return real(ops)
        with mock.patch.object(b, "write", late_after_one):
            done = to_field.write(b, plan)
        self.assertEqual((len(done["written"]), len(done["unknown"]), len(done["not_written"])), (20, 20, 8))
        self.assertIn("Late", done["stopped"])
        rest = to_field.write(b, plan)
        self.assertEqual((len(rest["already"]), len(rest["written"]), rest["stopped"]), (20, 28, None))

class Back(unittest.TestCase):
    def moved(self):
        b = brain()
        plan, before = to_field.dry_run(b, MOVE), {i: json.loads(r["body"]) for i, r in b.records.items()}
        plan = json.loads(json.dumps(plan))
        return b, plan, written(b, to_field, plan)[1], before

    def test_each_record_is_as_it_was(self):
        b, plan, sent, before = self.moved()
        done = to_field.back(b, plan, sent)
        self.assertEqual((len(done["undone"]), done["left"], done["stopped"]), (3, [], None))
        self.assertEqual({i: json.loads(r["body"]) for i, r in b.records.items()}, before)
        b.sent = []
        self.assertEqual((len(to_field.back(b, plan, sent)["nothing"]), b.sent), (3, []))

    def test_only_what_was_sent_goes_back_and_what_a_person_changed_since_stays(self):
        b, plan, sent, _ = self.moved()
        self.assertEqual(to_field.back(b, plan, ledger.Ours())["undone"], [])
        b.apply([{"op": "edit", "id": b.sid("l1"), "rev": 2, "set": {"remark": "mine now"}}])
        b.apply([{"op": "edit", "id": b.sid("l2"), "rev": 2, "set": {"other": "added"}}])
        b.apply([{"op": "edit", "id": b.sid("l4"), "rev": 2, "set": {"note": "again"}}])
        done = to_field.back(b, plan, sent)
        self.assertEqual({left["id"]: left["why"] for left in done["left"]},
                         {b.sid("l1"): "remark has another value since", b.sid("l4"): "note has a value again"})
        self.assertEqual(done["undone"], [b.sid("l2")])
        self.assertEqual(body(b, "l1"), {"kind": "Loan", "remark": "mine now"})
        self.assertEqual(body(b, "l2"), {"kind": "Loan", "note": ["a", "b"], "other": "added"})
        self.assertEqual(body(b, "l4"), {"kind": "Loan", "remark": "same", "note": "again"})


if __name__ == "__main__":
    unittest.main()
