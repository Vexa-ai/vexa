"""The mover for a renamed field on a real core (packages/tests/fresh_brain.py): the values move, how long that takes, what a stop in the
middle leaves, how the same write goes on from there, and the way back.

    python3 installer/pkg/tests/to_field_real_core_test.py
    TO_FIELD_RECORDS=50000 python3 installer/pkg/tests/to_field_real_core_test.py      the same on more records; each step says its time
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import json
import os
import sys
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from to_link_real_core_test import Person                                # noqa: E402
from fresh_brain import FreshBrain, tool                                 # noqa: E402
from pkg.schema import to_field                                          # noqa: E402
from pkg.schema.records import Records                                   # noqa: E402
from pkg.send import NoAnswer                                            # noqa: E402

RECORDS = int(os.environ.get("TO_FIELD_RECORDS") or 300)
MADE_AT_ONCE = 200                    # records in one write while the test makes them


class Stops(Records):
    """a brain whose answer is lost after `after` writes: that last write is done, and nothing after it is sent"""
    def __init__(self, http, after):
        super().__init__(http)
        self.after = after

    def write(self, ops):
        if self.after == 0:
            super().write(ops)
            raise NoAnswer("the answer was lost")
        self.after -= 1
        return super().write(ops)


def said(step, seconds, n):
    print("to-field on %d records: %-28s %7.1f s" % (n, step, seconds), flush=True)


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class Rename(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.ann, cls.bo = Person(cls.server, "priya"), Person(cls.server, "tom")

    def kind(self):
        return "Loan" + uuid.uuid4().hex[:8]                               # of this test alone: the brain is one for all tests

    def made(self, kind, n):
        """n records of kind, with a note and a field that stays; -> their ids"""
        ids = []
        for at in range(0, n, MADE_AT_ONCE):
            ops = [{"op": "node", "body": {"kind": kind, "note": "n%d" % i, "other": "kept"}} for i in range(at, min(n, at + MADE_AT_ONCE))]
            ids += [one["id"] for one in self.ann.write(*ops)]
        return ids

    def bodies(self, ids):
        brain = self.ann.brain()
        return {record["id"]: to_field.body_of(record) for record in brain.whole(ids)}

    def test_the_values_move_a_stop_leaves_each_record_whole_and_the_move_goes_back(self):
        ann, kind, n = self.ann, self.kind(), RECORDS
        t = time.monotonic(); ids = self.made(kind, n); said("made", time.monotonic() - t, n)
        taken = ann.made(kind=kind, note="x", remark="other")
        move = {"type": kind, "field": "note", "to": "remark"}

        t = time.monotonic(); plan = to_field.dry_run(ann.brain(), move); said("dry run", time.monotonic() - t, n)
        self.assertEqual((len(plan["write"]), [left["id"] for left in plan["left"]]), (n, [taken]))
        plan = json.loads(json.dumps(plan))

        batches = max(1, n // to_field.BATCH // 2)                             # the answer of the batch after half of them is lost
        t = time.monotonic(); stopped = to_field.write(Stops(ann.http, batches), plan); said("write, stopped half way", time.monotonic() - t, n)
        self.assertTrue(stopped["stopped"].startswith("NoAnswer"))
        self.assertEqual(len(stopped["written"]), batches * to_field.BATCH)
        self.assertEqual(len(stopped["unknown"]), min(to_field.BATCH, n - batches * to_field.BATCH))
        self.assertEqual(len(stopped["written"]) + len(stopped["unknown"]) + len(stopped["not_written"]), n)
        now = self.bodies(ids)
        moved = {i for i, b in now.items() if "remark" in b}
        self.assertEqual(moved, set(stopped["written"]) | set(stopped["unknown"]))     # the lost answer's write was done
        for i, b in now.items():                                                      # each record whole: one name or the other
            self.assertEqual(("note" in b) + ("remark" in b), 1, b)
            self.assertEqual(b["other"], "kept")

        t = time.monotonic(); rest = to_field.write(ann.brain(), plan); said("the same write again", time.monotonic() - t, n)
        self.assertEqual((len(rest["written"]), len(rest["already"]), rest["left"], rest["stopped"]),
                         (len(stopped["not_written"]), len(stopped["written"]) + len(stopped["unknown"]), [], None))
        now = self.bodies(ids)
        self.assertTrue(all(b == {"kind": kind, "other": "kept", "remark": "n%d" % i} for i, b in zip(range(n), (now[x] for x in ids))))
        self.assertEqual(to_field.body_of(ann.read(taken)), {"kind": kind, "note": "x", "remark": "other"})
        (edit,) = [f for f in ann.core_facts(ids[0]) if f["body"].get("op") == "node.edit"]
        self.assertEqual(json.loads(edit["body"]["prev"]), {"kind": kind, "note": "n0", "other": "kept"})   # the core keeps the body before

        back = to_field.dry_run(ann.brain(), {"type": kind, "field": "remark", "to": "note"})
        self.assertEqual([left["id"] for left in back["left"]], [taken])                 # its note holds another value: left, untouched
        t = time.monotonic(); done = to_field.write(ann.brain(), back); said("the way back", time.monotonic() - t, n)
        self.assertEqual((len(done["written"]), done["left"], done["stopped"]), (n, [], None))
        now = self.bodies(ids)
        self.assertTrue(all(now[x] == {"kind": kind, "other": "kept", "note": "n%d" % i} for i, x in enumerate(ids)))

    def test_it_moves_only_what_the_runner_may_change_and_gives_nobody_sight(self):
        ann, bo, kind = self.ann, self.bo, self.kind()
        loan = ann.made(kind=kind, note="private")
        ann.write({"op": "link", "src": bo.id, "dst": loan, "kind": "see"})
        plan = to_field.dry_run(bo.brain(), {"type": kind, "field": "note", "to": "remark"})
        self.assertEqual([step["id"] for step in plan["write"]], [loan])
        done = to_field.write(bo.brain(), plan)
        self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([], [loan]))
        self.assertEqual(to_field.body_of(ann.read(loan)), {"kind": kind, "note": "private"})
        hidden = ann.made(kind=kind, note="hers")
        to_field.write(ann.brain(), to_field.dry_run(ann.brain(), {"type": kind, "field": "note", "to": "remark"}))
        self.assertEqual(to_field.body_of(ann.read(hidden)), {"kind": kind, "remark": "hers"})
        self.assertIsNone(bo.read(hidden))


if __name__ == "__main__":
    unittest.main()
