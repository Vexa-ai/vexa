"""The mover on a real core (packages/tests/fresh_brain.py): what the core's own history keeps of a move, who reads it, and that the move
can be put back from it.

    python3 installer/pkg/tests/to_link_real_core_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import json
import os
import sys
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.join(HERE, "..", "..", "..", "packages", "tests")]
from fresh_brain import FreshBrain, browser, tool                        # noqa: E402
from pkg.schema import to_link                                           # noqa: E402
from pkg.schema.records import Records                                   # noqa: E402
from pkg.send import HttpBrain, SignedIn                                           # noqa: E402
from pkg.send.sign_in import register                      # noqa: E402

CODE = 103
MOVE = {"type": "Loan", "field": "books", "target": "Book", "by": ["name"], "link": CODE, "dir": "out", "clear": True}


class Person:
    """somebody signed in to the brain, with a home of their own"""
    def __init__(self, brain, name):
        os.environ["VEXA_PKG_HOME"] = brain.path(name)
        register(brain.origin, lambda url: browser(url, name + "@example.com"), 60)
        self.http = HttpBrain(brain.origin, token=SignedIn(brain.origin).token())
        self.id = self.brain().answer("whoami", {})["caller"]

    def brain(self):
        return Records(self.http)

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
        cls.ann, cls.bo = Person(cls.server, "ann"), Person(cls.server, "bo")

    def moved(self, **turned):
        """a loan of two books, one of them linked by hand before; then the move -> (loan, red, blue, the body before)"""
        ann, move = self.ann, dict(MOVE, **turned)
        names = [name + uuid.uuid4().hex for name in ("Red", "Blue")]     # of this move alone: the brain is one for all tests
        red, blue = (ann.made(kind="Book", name=name) for name in names)
        loan = ann.made(kind="Loan", books=names, note="kept")
        ends = lambda book: {"src": loan, "dst": book} if move["dir"] == "out" else {"src": book, "dst": loan}
        ann.write(dict(ends(red), op="link", kind=CODE))
        before = ann.read(loan)["body"]
        plan = to_link.dry_run(ann.brain(), move)
        plan["write"] = [step for step in plan["write"] if step["id"] == loan]
        self.assertEqual([step["links"] for step in plan["write"]], [[blue]])
        done = to_link.write(ann.brain(), json.loads(json.dumps(plan)))
        self.assertEqual((done["written"], done["left"], done["stopped"]), ([loan], [], None))
        self.assertEqual(ann.links(loan), {(move["dir"], red), (move["dir"], blue)})
        self.assertNotIn("books", to_link.body_of(ann.read(loan)))
        return loan, red, blue, before

    def test_a_move_is_put_back_from_the_history_and_the_link_made_by_hand_stays(self):
        for way, side, far in (("out", "src", "dst"), ("in", "dst", "src")):
            with self.subTest(dir=way):
                ann = self.ann
                loan, red, blue, before = self.moved(dir=way)
                (edit,) = [f for f in ann.core_facts(loan) if f["body"].get("op") == "node.edit"]
                self.assertEqual(edit["body"]["prev"], before)
                mine = {lid for lid, (at_side, when) in ann.halves(loan).items() if at_side == side and when == edit["at"]}
                self.assertEqual(len(mine), 1)                            # the other half-record is of the link made by hand
                made = [book for book in (red, blue) if any(ann.halves(book).get(lid, ("", 0))[0] == far for lid in mine)]
                self.assertEqual(made, [blue])

                receipts = [f["body"]["answer"] for f in ann.core_facts(ann.id) if f["body"].get("kind") == "receipt"]
                ends = {"src": loan, "dst": blue} if way == "out" else {"src": blue, "dst": loan}
                self.assertIn([dict(ends, kind=CODE)], [[r for r in answer if "src" in r] for answer in receipts if {"id": loan, "rev": 2} in answer])

                ann.write({"op": "edit", "id": loan, "rev": 2, "set": {"books": json.loads(edit["body"]["prev"])["books"]}},
                          *[dict({"src": loan, "dst": book} if way == "out" else {"src": book, "dst": loan}, op="unlink", kind=CODE) for book in made])
                self.assertEqual(to_link.body_of(ann.read(loan)), json.loads(before))
                self.assertEqual(ann.links(loan), {(way, red)})

    def test_who_reads_what(self):
        ann, bo = self.ann, self.bo
        loan, red, blue, before = self.moved()
        self.assertIsNone(bo.read(loan))                                  # the move gave nobody sight
        ann.write({"op": "link", "src": bo.id, "dst": loan, "kind": "see"})
        seen = json.dumps(bo.read(loan))
        for hidden in ("Red", "Blue", red, blue, "link.add", "node.edit"):
            self.assertNotIn(hidden, seen)                                # neither the value, nor a target, nor that there was a move
        self.assertIsNone(bo.read(blue))

        ann.write({"op": "link", "src": bo.id, "dst": loan, "kind": "change"})
        self.assertIn(before, [f["body"].get("prev") for f in bo.core_facts(loan)])
        self.assertEqual(sorted(side for side, _ in bo.halves(loan).values()), ["src", "src"])
        self.assertNotIn(blue, json.dumps(bo.read(loan)))                 # that a link was added, not to what

        for book in (red, blue):
            ann.write({"op": "link", "src": bo.id, "dst": book, "kind": "see"})
        (edit,) = [f for f in bo.core_facts(loan) if f["body"].get("op") == "node.edit"]
        self.assertEqual([l["id"] for l in bo.read(loan)["links"] if l["kind"] == CODE and l["at"] == edit["at"]], [blue])
        self.assertEqual(bo.core_facts(blue), [])                         # seeing a book shows nothing of its history

        for book in (red, blue):
            ann.write({"op": "link", "src": bo.id, "dst": book, "kind": "change"})
        joined = {book for book in (red, blue) if set(bo.halves(book)) & set(bo.halves(loan))}
        self.assertEqual(joined, {red, blue})

    def test_the_same_write_again_after_its_link_was_taken_out_is_not_said_to_be_written(self):
        ann = self.ann
        book, loan = ann.made(kind="Book", name="Solo"), ann.made(kind="Loan", books=["Solo"])
        plan = to_link.dry_run(ann.brain(), dict(MOVE, clear=False))
        plan["write"] = [step for step in plan["write"] if step["id"] == loan]
        self.assertEqual(to_link.write(ann.brain(), plan)["written"], [loan])
        ann.write({"op": "unlink", "src": loan, "dst": book, "kind": CODE})
        done = to_link.write(ann.brain(), plan)
        self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([], [loan]))
        self.assertEqual(ann.links(loan), set())


if __name__ == "__main__":
    unittest.main()
