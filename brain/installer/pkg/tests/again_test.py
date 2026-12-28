"""A move, its way back, and the move again, by a command, on a stand-in brain that answers an equal write from its receipt as the core
does. So a write after a way back has to be a new one, and a write whose answer was lost the same one.

    python3 installer/pkg/tests/again_test.py
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from to_link_test import Brain                                           # noqa: E402
from to_record_test import Brain as Making                               # noqa: E402
from moving import command, plan_file                                    # noqa: E402
from pkg.moves import sent as ledger                                            # noqa: E402
from pkg.moves.records import request_id                                # noqa: E402
from pkg.send import NoAnswer                                            # noqa: E402


def receipts(kind):
    """the stand-in of this kind with receipts; lose: None, "answer" (written, the answer lost) or "request" (it never arrived)"""
    class Remembering(kind):
        attempt, lose = None, None

        def __init__(self):
            super().__init__()
            self.names, self.receipts = [], {}

        def write(self, ops):
            name, lose, self.lose = request_id(ops, self.attempt), self.lose, None
            self.names.append(name)
            if name in self.receipts:
                return [dict(result, replayed=True) for result in self.receipts[name]]
            if lose == "request":
                raise NoAnswer("nothing came back")
            self.receipts[name] = copy.deepcopy(super().write(ops))
            if lose == "answer":
                raise NoAnswer("nothing came back")
            return self.receipts[name]
    return Remembering()


class Again:
    """what holds for each mover; a class below gives its brain and its command. edits: the move edits the record, so its file is of one
    revision, and the move after a way back begins with a fresh look"""
    edits = False

    def setUp(self):
        self.b = self.brain()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = os.path.join(folder.name, "run")
        self.plan = plan_file(os.path.join(folder.name, "plan.json"), self.move["type"], [("step", self.verb, self.move)])
        self.before = self.state()
        self.look()

    def look(self):
        self.assertEqual(self.run_it("look")[0], 0)

    def fresh_look(self):
        self.at += "-again"
        self.look()

    def run_it(self, do):
        return command(self.b, self.plan, do, self.at)

    @property
    def path(self):
        return os.path.join(self.at, "step.json")

    def state(self):
        """what the move changes and its way back has to restore"""
        return {l for l in self.b.links if l[2] != "in"}, {i: json.loads(r["body"]) for i, r in self.b.records.items() if i not in self.made()}

    def made(self):
        return set()

    def write(self, says="written 2, already there 0, left 0"):
        code, said = self.run_it("write")
        self.assertEqual((code, says in said), (0, True), said)

    def back(self):
        code, said = self.run_it("back")
        self.assertEqual((code, "undone 2, nothing to undo 0, left 0" in said), (0, True), said)
        self.assertEqual(self.state(), self.before)

    def test_run_back_run_back(self):
        self.write()
        moved = self.state()
        self.assertNotEqual(moved, self.before)
        self.back()
        if self.edits:
            self.fresh_look()
        self.write()
        self.assertEqual(self.state(), moved)
        self.back()
        self.assertEqual(len(set(self.b.names)), 4)

    def test_a_lost_answer_then_the_same_again(self):
        for lose, says in (("answer", "written 0, already there 2, left 0"), ("request", "written 2, already there 0, left 0")):
            with self.subTest(lose=lose):
                self.setUp()
                self.b.lose = lose
                self.assertEqual(self.run_it("write")[0], 1)
                self.write(says)
                once = copy.deepcopy((self.b.records, self.b.links, self.b.facts))
                self.assertEqual(len(set(self.b.names)), 1)              # sent twice or once, it was one write
                self.write("written 0, already there 2, left 0")
                self.assertEqual((self.b.records, self.b.links, self.b.facts), once)

    def test_a_lost_answer_of_the_way_back_then_the_same_again(self):
        for lose in ("answer", "request"):
            with self.subTest(lose=lose):
                self.setUp()
                self.write()
                self.b.lose = lose
                self.assertEqual(self.run_it("back")[0], 1)
                self.assertEqual(self.run_it("back")[0], 0)
                self.assertEqual((self.state(), len(set(self.b.names))), (self.before, 2))
                if self.edits:
                    self.fresh_look()
                self.write()

    def test_without_the_file_of_attempts_nothing_is_written_twice(self):
        self.write()
        moved = copy.deepcopy((self.b.records, self.b.links, self.b.facts))
        os.remove(self.path + ".tries")
        self.write("written 0, already there 2, left 0")
        self.assertEqual((self.b.records, self.b.links, self.b.facts), moved)
        self.back()
        os.remove(self.path + ".tries")
        if self.edits:
            self.fresh_look()
        self.write()

    def test_a_lost_answer_then_the_way_back(self):
        """the receipt says what the lost answer would have said"""
        for lose in ("answer", "request"):
            with self.subTest(lose=lose):
                self.setUp()
                self.b.lose = lose
                self.assertEqual(self.run_it("write")[0], 1)
                code, said = self.run_it("back")
                self.assertEqual((code, ("undone 2," if lose == "answer" else "undone 0, nothing to undo 2,") in said), (0, True), said)
                self.assertEqual(self.state(), self.before)

    def test_a_lost_answer_that_nothing_can_tell_of_is_listed(self):
        """one of the two was changed by hand before anybody asked again: what stands of the other may be this file's or not"""
        self.b.lose = "answer"
        self.run_it("write")
        self.undo_by_hand()
        code, said = self.run_it("back")
        self.assertEqual((code, said.count(ledger.NOT_KNOWN)), (1, 1), said)

    def test_a_brain_that_is_down_when_a_lost_answer_is_asked_for_again(self):
        self.b.lose = "answer"
        self.run_it("write")
        self.b.lose = "request"
        self.b.receipts, kept = {}, self.b.receipts
        code, said = self.run_it("back")
        self.assertEqual((code, "stopped before the end" in said), (1, True))
        self.b.receipts = kept
        self.back()

    def test_what_is_kept_is_for_its_owner_alone(self):
        self.write()
        self.assertEqual({os.stat(self.path + end).st_mode & 0o777 for end in ("", ".sent", ".tries")}, {0o600})

    def test_a_lost_list_of_what_was_sent_is_an_error(self):
        self.write()
        moved = self.state()
        os.remove(self.path + ".sent")
        with self.assertRaisesRegex(SystemExit, "is lost"):
            self.run_it("back")
        with self.assertRaisesRegex(SystemExit, "is lost"):               # a write would begin a new list, and hide that the old one is gone
            self.run_it("write")
        self.assertEqual(self.state(), moved)

    def test_a_write_that_found_nothing_to_do_has_nothing_to_undo(self):
        self.write()
        self.fresh_look()
        self.write("written 0, already there 0, left 0")
        code, said = self.run_it("back")
        self.assertEqual((code, "undone 0, nothing to undo 0, left 0" in said), (0, True), said)

    def test_a_fresh_look_after_the_way_back_is_a_new_write_too(self):
        self.write()
        self.back()
        self.fresh_look()
        self.write()


class Links:
    """the movers that make links: two records, each with a link to the one end"""
    def ends(self):
        """[(src, dst, code)] of the move's links as they are now, in order"""
        return sorted(self.b.links - self.before[0] - {l for l in self.b.links if l[2] == "in"})

    def undo_by_hand(self):
        self.b.links.discard(self.ends()[0])

    def test_a_link_that_somebody_took_out_is_not_made_again(self):
        """neither by the same write nor by one after a back that found it gone"""
        self.write()
        one, two = self.ends()
        self.b.links.discard(one)
        for _ in range(2):
            code, said = self.run_it("write")
            self.assertEqual((code, "written 0, already there 1, left 1" in said, said.count(ledger.CHANGED_SINCE)), (1, True, 1), said)
            self.assertEqual(self.ends(), [two])
        self.assertEqual(self.run_it("back")[0], 0)
        code, said = self.run_it("write")
        self.assertEqual((code, "written 1, already there 0, left 1" in said, self.ends()), (1, True, [two]), said)

    def test_a_way_back_that_never_arrived_is_not_taken_for_done(self):
        """nothing came back, and somebody took one of the links out: the other is still this file's"""
        self.write()
        one, two = self.ends()
        self.b.lose = "request"
        self.assertEqual(self.run_it("back")[0], 1)
        self.b.links.discard(one)
        code, said = self.run_it("back")
        self.assertEqual((code, "undone 1, nothing to undo 1, left 0" in said, self.ends()), (0, True, []), said)

    def test_a_way_back_whose_answer_was_lost_leaves_what_somebody_made_since(self):
        self.write()
        one, two = self.ends()
        self.b.lose = "answer"
        self.assertEqual(self.run_it("back")[0], 1)
        self.b.links.add(one)
        code, said = self.run_it("back")
        self.assertEqual((code, "undone 0, nothing to undo 2, left 0" in said, self.ends()), (0, True, [one]), said)

    def test_of_a_batch_with_no_answer_only_a_part_stands(self):
        self.b.lose = "answer"
        self.run_it("write")
        one, two = self.ends()
        self.b.links.discard(one)
        code, said = self.run_it("write")
        self.assertEqual((code, said.count(ledger.NOT_KNOWN), self.ends()), (1, 1, [two]), said)

    def test_a_link_made_by_hand_after_the_way_back_stays(self):
        self.write()
        one, two = self.ends()
        self.back()
        self.b.links.add(one)
        self.write("written 1, already there 1, left 0")
        self.assertEqual(self.ends(), [one, two])
        code, said = self.run_it("back")
        self.assertEqual((code, "undone 1, nothing to undo " in said, self.ends()), (0, True, [one]), said)

    def test_a_link_made_by_hand_in_the_last_moment_stays(self):
        self.write()
        one, two = self.ends()
        self.back()
        real = self.b.write

        def late(ops):
            self.b.links.add(one)                                         # after the last read, before the write
            return real(ops)
        with mock.patch.object(self.b, "write", late):
            self.write()
        self.assertEqual(self.run_it("back")[0], 0)
        self.assertEqual(self.ends(), [one])

    def test_a_way_back_that_stops_halfway_goes_on_after_another_write(self):
        self.write()
        one, two = self.ends()
        self.b.refuse = lambda ops: any(op["op"] == "unlink" and one[:2] == (op["src"], op["dst"]) for op in ops)
        self.assertEqual(self.run_it("back")[0], 1)
        self.assertEqual(self.ends(), [one])
        self.b.refuse = lambda ops: False
        self.write("written 1, already there 1, left 0")
        self.back()                                                       # the link of the first write is still this file's


class ToLink(Links, Again, unittest.TestCase):
    verb, move = "to-link", {"type": "Loan", "field": "book_name", "target": "Book", "by": ["name"], "link": 103}

    def brain(self):
        b = receipts(Brain)
        b.add("red", {"kind": "Book", "name": "Red"})
        for key in ("l1", "l2"):
            b.add(key, {"kind": "Loan", "book_name": "Red"})
        b.links |= {(b.sid(key), "folder", "in") for key in ("red", "l1", "l2")}
        return b


class ToField(Again, unittest.TestCase):
    verb, edits, move = "to-field", True, {"type": "Loan", "field": "note", "to": "remark"}

    def brain(self):
        b = receipts(Brain)
        for key in ("l1", "l2"):
            b.add(key, {"kind": "Loan", "note": "from " + key})
        return b

    def undo_by_hand(self):
        self.b.apply([{"op": "edit", "id": self.b.sid("l1"), "rev": 2, "set": {"note": "mine"}}])


class ToFact(unittest.TestCase):
    def test_a_lost_answer_then_the_same_again(self):
        for lose, says in (("answer", "written 0, already there 2, left 0"), ("request", "written 2, already there 0, left 0")):
            with self.subTest(lose=lose), tempfile.TemporaryDirectory() as folder:
                b, at = ToField().brain(), os.path.join(folder, "run")
                plan = plan_file(os.path.join(folder, "plan.json"), "Loan", [("step", "to-fact", {"type": "Loan", "field": "note", "fact": "remark", "as": "text"})])
                command(b, plan, "look", at)
                b.lose = lose
                self.assertEqual(command(b, plan, "write", at)[0], 1)
                code, said = command(b, plan, "write", at)
                self.assertEqual((code, says in said, [len(f) for f in b.facts.values()]), (0, True, [1, 1]), said)


class ToRecord(Links, Again, unittest.TestCase):
    verb, move = "to-record", {"type": "Shop", "field": "website", "make": "Page", "as": "url", "link": 179}

    def brain(self):
        b = receipts(Making)
        for key in ("s1", "s2"):
            b.add(key, {"kind": "Shop", "website": "https://one.example"})
            b.links.add((b.sid(key), "folder", "in"))
        return b

    def made(self):
        return {i for i, r in self.b.records.items() if json.loads(r["body"])["kind"] == "Page"}

    def test_the_record_is_made_once_however_often_it_goes(self):
        for _ in range(2):
            self.write()
            self.back()
        self.assertEqual(len(self.made()), 1)


class Attempts(unittest.TestCase):
    def test_a_new_one_begins_only_when_the_way_turns(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plan.json")
            names = [ledger.attempt(path, way) for way in ("write", "write", "back", "back", "write")]
            self.assertEqual((names[0], names[2], len(set(names))), (names[1], names[3], 3))
            with open(path + ".tries", "a") as f:
                f.write("0123")                                           # cut short
            self.assertEqual(ledger.attempt(path, "write"), names[4])
            last = ledger.attempt(path, "back")
            self.assertEqual(ledger.attempt(path, "back"), last)
            self.assertEqual(os.stat(path + ".tries").st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
