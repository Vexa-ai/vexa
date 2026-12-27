"""The mover for a value that becomes a fact, on a real core (packages/tests/fresh_brain.py): the fact, and who reads it.

    python3 installer/pkg/tests/to_fact_real_core_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import json
import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from to_link_real_core_test import Person                                # noqa: E402
from fresh_brain import FreshBrain, tool                                 # noqa: E402
from to_link_test import written                                         # noqa: E402
from pkg.schema import to_fact                                           # noqa: E402
from pkg.schema.to_link import body_of                                   # noqa: E402

MOVE = {"field": "staff", "fact": "headcount", "as": "count", "with": {"note": "staff_note"}, "set": {}, "holds": "number"}


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class ToFact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.priya, cls.tom = Person(cls.server, "priya"), Person(cls.server, "tom")

    def setUp(self):
        self.kind = "Shop" + uuid.uuid4().hex[:8]                          # of this test alone: the brain is one for all tests

    def brain(self, person, move):
        return to_fact.records_for(person.http, move)

    def facts(self, person, record):
        return [f["body"] for f in person.read(record)["facts"] if f["source"] != "core"]

    def test_the_value_is_a_fact_and_the_record_is_as_it_was(self):
        priya, move = self.priya, dict(MOVE, type=self.kind)
        full, bad = (priya.made(kind=self.kind, name=name, **more) for name, more in (("A", {"staff": 12, "staff_note": "said"}), ("B", {"staff": "ten"})))
        newer = priya.made(kind=self.kind, name="C", staff=4)
        priya.write({"op": "fact", "node": newer, "body": {"kind": "headcount", "count": 9}, "source": "a person"})
        plan = json.loads(json.dumps(to_fact.dry_run(self.brain(priya, move), move)))
        self.assertEqual(([s["id"] for s in plan["write"]], {left["id"] for left in plan["left"]}), ([full], {bad, newer}))
        before = body_of(priya.read(full))
        done, sent = written(self.brain(priya, move), to_fact, plan)
        self.assertEqual(done["written"], [full])
        self.assertEqual((self.facts(priya, full), body_of(priya.read(full))), ([{"kind": "headcount", "count": 12, "note": "said"}], before))
        self.assertEqual(to_fact.write(self.brain(priya, move), plan)["already"], [full])
        self.assertEqual(to_fact.back(self.brain(priya, move), plan, sent)["stays"], {full: "its headcount fact"})
        self.assertEqual(to_fact.dry_run(self.brain(priya, move), move)["write"], [])

    def test_the_fact_is_read_by_whoever_saw_the_field_and_by_nobody_else(self):
        priya, tom, move = self.priya, self.tom, dict(MOVE, type=self.kind)
        seen, hidden = (priya.made(kind=self.kind, name=name, staff=5) for name in "AB")
        priya.write({"op": "link", "src": tom.id, "dst": seen, "kind": "see"})
        self.assertEqual(body_of(tom.read(seen))["staff"], 5)
        done = to_fact.write(self.brain(priya, move), to_fact.dry_run(self.brain(priya, move), move))
        self.assertEqual(set(done["written"]), {seen, hidden})
        self.assertEqual(self.facts(tom, seen), [{"kind": "headcount", "count": 5}])
        self.assertIsNone(tom.read(hidden))
        named = {"type": self.kind, "field": "name", "fact": "title", "as": "text", "with": {}, "set": {}, "holds": None}
        refused = to_fact.write(self.brain(tom, named), to_fact.dry_run(self.brain(tom, named), named))
        self.assertEqual((refused["written"], [left["id"] for left in refused["left"]]), ([], [seen]))


if __name__ == "__main__":
    unittest.main()
