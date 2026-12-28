"""The mover on a real core (packages/tests/fresh_brain.py): what the core's own history keeps of a move, who reads it, and that the move
can be put back from it.

    python3 installer/pkg/tests/to_link_real_core_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.join(HERE, "..", "..", "..", "packages", "tests")]
from fresh_brain import FreshBrain, browser, tool                        # noqa: E402
from to_link_test import written                                         # noqa: E402
from moving import plan_file                                             # noqa: E402
from pkg.moves import sent as ledger, moves, batches, to_link                     # noqa: E402
from pkg.moves.records import Records, body_of                                   # noqa: E402
from pkg.send import HttpBrain, NoAnswer, SignedIn                                           # noqa: E402
from pkg.send.sign_in import register                      # noqa: E402

CODE = 103
MOVE = {"type": "Loan", "field": "books", "target": "Book", "by": ["name"], "link": CODE, "dir": "out", "unless": None}


class Person:
    """somebody signed in to the brain, with a home of their own"""
    def __init__(self, brain, name):
        os.environ["VEXA_PKG_HOME"] = brain.path(name)
        register(brain.origin, lambda url: browser(url, name + "@example.com"), 60)
        self.http = HttpBrain(brain.origin, token=SignedIn(brain.origin).token())
        self.id = self.brain().answer("whoami", {})["caller"]

    def brain(self):
        return Records(self.http, filed=True)

    def write(self, *ops):
        return self.brain().write(list(ops))

    def made(self, **body):
        return self.write({"op": "node", "body": body})[0]["id"]

    def read(self, record):
        """the record with its facts, or None when it is out of their sight"""
        status, answer = self.brain().ask("get_node", {"id": record, "facts_limit": 200})
        return None if status == 404 else answer

    def core_facts(self, record):
        return [f for f in self.read(record)["facts"] if f["source"] == "core"]

    def halves(self, record):
        """{pair number: (side, when)} of the links of the move's code that the core's history says were added to the record"""
        return {f["body"]["lid"]: (f["body"]["side"], f["at"]) for f in self.core_facts(record)
                if f["body"].get("op") == "link.add" and f["body"]["kind"] == CODE}

    def links(self, record):
        return {(l["dir"], l["id"]) for l in self.read(record)["links"] if l["kind"] == CODE}


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.priya, cls.tom = Person(cls.server, "priya"), Person(cls.server, "tom")
        cls.shelf = cls.priya.made(kind="Folder", name="shelf")

    def filed(self, **body):
        """a record in the one folder of them all: a name counts only between records that share one"""
        made = self.priya.made(**body)
        self.priya.write({"op": "link", "src": made, "dst": self.shelf, "kind": "in"})
        return made

    def moved(self, **turned):
        """a loan of two books, one of them linked by hand before; then the move -> (loan, red, blue)"""
        priya, move = self.priya, dict(MOVE, **turned)
        names = [name + uuid.uuid4().hex for name in ("Red", "Blue")]     # of this move alone: the brain is one for all tests
        red, blue = (self.filed(kind="Book", name=name) for name in names)
        loan = self.filed(kind="Loan", books=names, note="kept")
        ends = lambda book: {"src": loan, "dst": book} if move["dir"] == "out" else {"src": book, "dst": loan}
        priya.write(dict(ends(red), op="link", kind=CODE))
        plan = to_link.dry_run(priya.brain(), move)
        plan["write"] = [step for step in plan["write"] if step["id"] == loan]
        self.assertEqual([step["links"] for step in plan["write"]], [[blue]])
        done = to_link.write(priya.brain(), json.loads(json.dumps(plan)))
        self.assertEqual((done["written"], done["left"], done["stopped"]), ([loan], [], None))
        self.assertEqual(priya.links(loan), {(move["dir"], red), (move["dir"], blue)})
        self.assertEqual(body_of(priya.read(loan))["books"], names)
        return loan, red, blue

    def test_who_reads_what(self):
        priya, tom = self.priya, self.tom
        loan, red, blue = self.moved()
        self.assertIsNone(tom.read(loan))                                  # the move gave nobody sight
        priya.write({"op": "link", "src": tom.id, "dst": loan, "kind": "see"})
        seen = json.dumps(tom.read(loan))
        for hidden in (red, blue, "link.add"):
            self.assertNotIn(hidden, seen)                                # neither a target nor the core's history
        self.assertIsNone(tom.read(blue))

        priya.write({"op": "link", "src": tom.id, "dst": loan, "kind": "change"})
        self.assertEqual(sorted(side for side, _ in tom.halves(loan).values()), ["src", "src"])
        self.assertNotIn(blue, json.dumps(tom.read(loan)))                 # that a link was added, not to what

        for book in (red, blue):
            priya.write({"op": "link", "src": tom.id, "dst": book, "kind": "see"})
        self.assertEqual(tom.links(loan), {("out", red), ("out", blue)})
        self.assertEqual(tom.core_facts(blue), [])                         # seeing a book shows nothing of its history

        for book in (red, blue):
            priya.write({"op": "link", "src": tom.id, "dst": book, "kind": "change"})
        joined = {book for book in (red, blue) if set(tom.halves(book)) & set(tom.halves(loan))}
        self.assertEqual(joined, {red, blue})

    def test_what_somebody_took_out_stays_out_and_a_way_back_with_no_answer_is_done_once(self):
        priya, book = self.priya, self.filed(kind="Book", name="Twice")
        one, two = self.filed(kind="Loan", ref=book, no=1), self.filed(kind="Loan", ref=book, no=2)
        plan = to_link.dry_run(priya.brain(), dict(MOVE, field="ref", by=["id"]))
        plan["write"] = [step for step in plan["write"] if step["id"] in (one, two)]
        link, real = {"src": two, "dst": book, "kind": CODE}, Records.write

        def lost(records, ops, arrives):
            if arrives:
                real(records, ops)
            raise NoAnswer("nothing came back")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plan.json")

            def go(way, arrives=None):
                with contextlib.nullcontext() if arrives is None else mock.patch.object(Records, "write", lambda records, ops: lost(records, ops, arrives)):
                    noted, sent = ledger.start(priya.brain(), path, way)
                    return {"write": to_link.write, "back": to_link.back}[way](noted, plan, sent)
            self.assertEqual(set(go("write")["written"]), {one, two})
            priya.write(dict(link, op="unlink", src=one))
            for _ in range(2):
                done = go("write")
                self.assertEqual((done["written"], done["already"], done["left"]), ([], [two], [{"id": one, "why": ledger.CHANGED_SINCE}]))
            self.assertIsNotNone(go("back", arrives=False)["stopped"])
            self.assertEqual(priya.links(two), {("out", book)})
            self.assertEqual((go("back")["left"], priya.links(one), priya.links(two)), ([], set(), set()))

            self.assertEqual(go("write")["written"], [two])
            self.assertIsNotNone(go("back", arrives=True)["stopped"])
            priya.write(dict(link, op="link"))                            # by hand, after the way back was done
            self.assertEqual((go("back")["left"], priya.links(two)), ([], {("out", book)}))

    def test_the_command_stops_for_an_automation_that_came_since_and_for_another_person(self):
        priya, folder = self.priya, tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        real, sent = Records.write, []
        plan = plan_file(os.path.join(folder.name, "plan.json"), "Ticket",
                         [("shelf", "to-link", {"type": "Ticket", "field": "ref", "target": "Folder", "by": ["id"], "link": CODE})])
        for at in range(0, 7):
            priya.write(*[{"op": "node", "body": {"kind": "Ticket", "ref": self.shelf, "no": at * 20 + n}} for n in range(20)])

        def go(do, *more, who=priya, at="run"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(moves, "HttpBrain", lambda at=None: who.http):
                code = moves.run([plan, do, "--at", os.path.join(folder.name, at), "--pause", "0", "--late", "60", *more])
            return code, out.getvalue()
        self.assertEqual(go("look")[0], 0)
        for do in ("write", "back"):
            with self.assertRaisesRegex(SystemExit, "not made by the person"):
                go(do, who=self.tom)

        def watched(name):
            return {"op": "node", "body": {"kind": "Automation", "name": name, "trigger": {"on": "unlink", "kind": "Ticket", "link": CODE}, "enabled": False,
                                           "steps": [{"action": "write_fact", "body": {"kind": "seen"}}]}}

        def comes(records, ops):
            sent.append(ops)
            if len(sent) == 1:
                real(records, [watched("came late")])
            return real(records, ops)
        with mock.patch.object(Records, "write", comes):
            code, said = go("write")
        self.assertEqual((code, len(sent)), (1, batches.WATCHED), said)     # it stopped at the next look
        self.assertIn("came late", said)
        self.assertIn("written %d," % (batches.WATCHED * batches.BATCH), said)
        for do, at in (("write", "run"), ("back", "run"), ("look", "another")):
            with self.assertRaisesRegex(SystemExit, "came late"):
                go(do, at=at)
        code, said = go("write", "--automations", "came late")
        self.assertEqual((code, "written 40, already there 100, left 0" in said), (0, True), said)
        code, said = go("back", "--automations", "came late")
        self.assertEqual((code, "undone 140, nothing to undo 0, left 0" in said), (0, True), said)

    def test_which_records_hold_a_value_in_a_field(self):
        names = ["held %d" % n for n in range(300)]                       # more conditions than one question has room for
        alone, listed, inside, ended, other = (self.filed(kind="Shelfmark", **{field: name}) for field, name in (
            ("name", "held 1"), ("aliases", ["x", "held 299"]), ("name", "is held 2 there"), ("name", "held 3"), ("name", "something else")))
        self.priya.write({"op": "end", "id": ended})
        found = self.priya.brain().holding("Shelfmark", ["name", "aliases"], names)
        self.assertLessEqual({alone, listed, ended}, set(found))
        self.assertNotIn(other, found)
        self.assertEqual(self.priya.brain().holding("Shelfmark", ["name"], []), [])

    def test_the_way_back_of_links_whose_other_end_ended_or_went_out_of_sight(self):
        priya, tom = self.priya, self.tom
        book = tom.made(kind="Book", name="Lent")
        tom.write({"op": "link", "src": priya.id, "dst": book, "kind": "see"})
        ended = self.filed(kind="Book", name="Ended")
        move = dict(MOVE, field="ref", by=["id"])
        for end, take_away in ((ended, lambda: priya.write({"op": "end", "id": ended})),
                               (book, lambda: tom.write({"op": "unlink", "src": priya.id, "dst": book, "kind": "see"}))):
            with self.subTest(end="ended" if end == ended else "out of sight"):
                loan = self.filed(kind="Loan", ref=end)
                plan = to_link.dry_run(priya.brain(), move)
                plan["write"] = [step for step in plan["write"] if step["id"] == loan]
                done, sent = written(priya.brain(), to_link, plan)
                self.assertEqual(done["written"], [loan])
                take_away()
                self.assertEqual(priya.links(loan), set())                # the core shows neither of them to a plain read
                done = to_link.back(priya.brain(), plan, sent)
                if end == ended:
                    self.assertEqual((done["undone"], done["left"]), ([loan], []))
                    self.assertEqual({l["id"] for l in priya.brain().with_ended(loan)["links"] if l["kind"] == CODE}, set())
                else:
                    self.assertEqual((done["undone"], done["nothing"], [left["id"] for left in done["left"]]), ([], [], [loan]))
                    again = tom.brain()
                    again.attempt = "again"                               # else the core answers from the receipt of the first, equal one
                    again.write([{"op": "link", "src": priya.id, "dst": book, "kind": "see"}])
                    self.assertEqual(priya.links(loan), {("out", book)})    # it stood all along
                    self.assertEqual(to_link.back(priya.brain(), plan, sent)["undone"], [loan])

    def test_the_same_write_again_after_its_link_was_taken_out_is_not_said_to_be_written(self):
        priya = self.priya
        book, loan = self.filed(kind="Book", name="Solo"), self.filed(kind="Loan", books=["Solo"])
        plan = to_link.dry_run(priya.brain(), MOVE)
        plan["write"] = [step for step in plan["write"] if step["id"] == loan]
        self.assertEqual(to_link.write(priya.brain(), plan)["written"], [loan])
        priya.write({"op": "unlink", "src": loan, "dst": book, "kind": CODE})
        done = to_link.write(priya.brain(), plan)
        self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([], [loan]))
        self.assertEqual(priya.links(loan), set())


if __name__ == "__main__":
    unittest.main()
