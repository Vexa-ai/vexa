"""The mover for a value that becomes a fact (pkg/schema/to_fact.py), on the stand-in brain.

    python3 installer/pkg/tests/to_fact_test.py
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from to_link_test import Brain, state, written                           # noqa: E402
from pkg.schema import to_fact                                           # noqa: E402
from pkg.schema.records import Late                                      # noqa: E402
from pkg.schema.to_link import Unfit                                     # noqa: E402

COUNT = {"type": "Shop", "field": "staff", "fact": "headcount", "as": "count", "with": {"note": "staff_note"}, "set": {}, "holds": "number"}


def brain():
    b = Brain()
    b.add("s1", {"kind": "Shop", "name": "A", "staff": 12, "staff_note": "from its page", "stage": "old"})
    b.add("s2", {"kind": "Shop", "name": "B", "staff": 7})
    b.add("s3", {"kind": "Shop", "name": "C", "staff": "about ten"})
    b.add("s4", {"kind": "Shop", "name": "D", "staff": 40})
    b.add("s5", {"kind": "Shop", "name": "E", "staff": None, "staff_note": "not known"})
    b.add("s6", {"kind": "Shop", "name": "F", "staff": 3})
    b.add("s7", {"kind": "Shop", "name": "G", "staff": 9})
    b.apply([{"op": "fact", "node": b.sid("s4"), "body": {"kind": "headcount", "count": 55, "note": "new"}, "source": "a person"},
             {"op": "fact", "node": b.sid("s6"), "body": {"kind": "headcount", "count": 3}, "source": "a person"},
             {"op": "fact", "node": b.sid("s7"), "body": {"kind": "headcount_removed"}, "source": "a person"}])
    return b


def facts(b, key):
    return [f["body"] for f in b.facts.get(b.sid(key), [])]


class DryRun(unittest.TestCase):
    def test_it_lists_and_writes_nothing(self):
        b = brain()
        before = state(b)
        plan = to_fact.dry_run(b, COUNT)
        self.assertEqual(state(b), before)
        self.assertEqual({s["id"]: s["fact"] for s in plan["write"]},
                         {b.sid("s1"): {"kind": "headcount", "count": 12, "note": "from its page"}, b.sid("s2"): {"kind": "headcount", "count": 7}})
        self.assertEqual({left["id"]: left["why"] for left in plan["left"]},
                         {b.sid("s3"): "its value is no whole number above 0", b.sid("s4"): "it has another headcount fact",
                          b.sid("s7"): "it has another headcount_removed fact"})
        self.assertEqual(plan["nothing"], 2)                              # s5 has no value, s6 has the very fact

    def test_a_move_that_says_nothing_sound_is_refused(self):
        for turned in ({"fact": "Head Count"}, {"as": "kind"}, {"as": None}, {"with": {"count": "staff_note"}}, {"set": {"count": "x"}},
                       {"holds": "date"}, {"type": "shop"}, {"fact": None}, {"field": "kind"}):
            with self.subTest(turned=turned), self.assertRaises(Unfit):
                to_fact.dry_run(brain(), dict(COUNT, **turned))
            with self.subTest(turned=turned), self.assertRaises(Unfit):
                to_fact.write(brain(), {"move": dict(COUNT, **turned), "write": []})

    def test_a_whole_web_address(self):
        for good in ("https://acme.example", "https://acme.example/", "https://www.acme.example/about/us"):
            self.assertTrue(to_fact.web(good), good)
        for bad in ("acme.example", "http://acme.example", "https://acme", "https://a.example/?q=1", "https://a.example/#x", "https://u:p@a.example",
                    "https://a.example/a b", "https://a.example:x/", 5, None, "https://a.example/" + "x" * 500):
            self.assertFalse(to_fact.web(bad), bad)

    def test_a_page_on_linkedin_and_a_picture(self):
        linkedin, picture = to_fact.HOLDS["linkedin"], to_fact.HOLDS["picture"]
        self.assertTrue(linkedin("https://www.linkedin.com/in/one") and linkedin("https://linkedin.com/company/one"))
        self.assertFalse(linkedin("https://linkedin.com.example/in/one") or linkedin("https://acme.example") or linkedin("linkedin.com/in/one"))
        self.assertTrue(picture("https://pics.example/a.jpg?s=96") and picture("/v1/bytes/01a27537-0000-7000-8000-000000000000"))
        self.assertFalse(picture("/v1/other") or picture("http://pics.example/a.jpg") or picture("data:image/png;base64,AA") or picture(None))


class Write(unittest.TestCase):
    def test_the_fact_is_written_and_nothing_else(self):
        b = brain()
        records, links = json.dumps(b.records), set(b.links)
        done = to_fact.write(b, json.loads(json.dumps(to_fact.dry_run(b, COUNT))))
        self.assertEqual((set(done["written"]), done["left"], done["stopped"]), ({b.sid("s1"), b.sid("s2")}, [], None))
        self.assertEqual(facts(b, "s1"), [{"kind": "headcount", "count": 12, "note": "from its page"}])
        self.assertEqual((json.dumps(b.records), b.links), (records, links))
        self.assertEqual(facts(b, "s4"), [{"kind": "headcount", "count": 55, "note": "new"}])

    def test_a_second_run_writes_nothing(self):
        b = brain()
        plan = to_fact.dry_run(b, COUNT)
        to_fact.write(b, plan)
        before, b.sent = state(b), []
        again = to_fact.write(b, plan)
        self.assertEqual((again["written"], len(again["already"]), again["left"], b.sent), ([], 2, [], []))
        self.assertEqual(to_fact.dry_run(b, COUNT)["write"], [])
        self.assertEqual(state(b), before)

    def test_what_changed_since_is_left(self):
        b = brain()
        plan = to_fact.dry_run(b, COUNT)
        b.apply([{"op": "edit", "id": b.sid("s1"), "rev": 1, "set": {"staff": 13}},
                 {"op": "fact", "node": b.sid("s2"), "body": {"kind": "headcount", "count": 8}, "source": "a person"}])
        done = to_fact.write(b, plan)
        why = {left["id"]: left["why"] for left in done["left"]}
        self.assertEqual((why[b.sid("s1")], why[b.sid("s2")]), ("changed since the dry run", "since the dry run: it has another headcount fact"))
        self.assertEqual(facts(b, "s2"), [{"kind": "headcount", "count": 8}])

    def test_the_file_is_not_taken_at_its_word(self):
        b = brain()
        plan = to_fact.dry_run(b, COUNT)
        first = next(s for s in plan["write"] if s["id"] == b.sid("s1"))
        for turned, why in (({"fact": {"kind": "headcount", "count": 99}}, "not the one"), ({"rev": 4}, "changed"), ({"fact": None}, "line")):
            with self.subTest(turned=turned):
                b.sent = []
                done = to_fact.write(b, dict(plan, write=[dict(first, **turned)]))
                self.assertEqual((done["written"], b.sent, len(done["left"])), ([], [], 1))
                self.assertIn(why, done["left"][0]["why"])

    def test_a_late_answer_stops_it_and_the_same_write_goes_on(self):
        b = brain()
        for n in range(45):
            b.add("more%d" % n, {"kind": "Shop", "staff": n + 1})
        plan, real = to_fact.dry_run(b, COUNT), b.write

        def late_after_one(ops):
            if len(b.sent) == 1:
                raise Late("the brain took 4.0 s")
            return real(ops)
        with mock.patch.object(b, "write", late_after_one):
            done = to_fact.write(b, plan)
        self.assertEqual((len(done["written"]), len(done["unknown"]), len(done["not_written"])), (20, 20, 7))
        rest = to_fact.write(b, plan)
        self.assertEqual((len(rest["already"]), len(rest["written"]), rest["stopped"]), (20, 27, None))
        self.assertTrue(all(len(said) == 1 for said in b.facts.values()))


class Back(unittest.TestCase):
    def test_nothing_is_undone_and_each_fact_that_stays_is_named(self):
        b = brain()
        plan = to_fact.dry_run(b, COUNT)
        _, sent = written(b, to_fact, plan)
        before = state(b)
        done = to_fact.back(b, plan, sent)
        self.assertEqual((done["undone"], len(done["nothing"]), done["left"], state(b)), ([], 2, [], before))
        self.assertEqual(done["stays"], {b.sid(key): "its headcount fact" for key in ("s1", "s2")})


if __name__ == "__main__":
    unittest.main()
