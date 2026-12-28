"""A plan of three kinds of moves on a real core (packages/tests/fresh_brain.py), over many invented records with untidy values: a run that
stops halfway and goes on, a second run, what a second person sees before and after, a change made by hand, the way back.

    MOVES_RECORDS=2000 python3 installer/pkg/tests/moves_real_core_test.py
MOVES_RECORDS is how many shops; 150 when not given, and fewer leave no second batch to stop at. Needs PostgreSQL 16 or later (its
programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from to_link_real_core_test import Person as SignedIn                    # noqa: E402
from fresh_brain import FreshBrain, tool                                 # noqa: E402
from pkg.send import NoAnswer                                            # noqa: E402
from moving import plan_file                                             # noqa: E402
from pkg.moves import sent as ledger, moves, to_link, to_record                 # noqa: E402
from pkg.moves.records import Late, Records                             # noqa: E402
from pkg.moves.to_link import body_of                                   # noqa: E402

MANY = int(os.environ.get("MOVES_RECORDS") or "150")
AT_ONCE = 50
KINDS = ("Shop", "Town", "Page")
FACTS = ("headcount", "summary")
STEPS = [("town", "to-link", {"type": "Shop", "field": "town", "target": "Town", "by": ["name", "aliases"], "link": 181}),
         ("owner", "to-link", {"type": "Shop", "field": "owned_by", "target": "Shop", "by": ["id"], "link": 175}),
         ("page", "to-record", {"type": "Shop", "field": "website", "make": "Page", "as": "url", "set": {"category": "website"}, "holds": "web", "link": 179}),
         ("staff", "to-fact", {"type": "Shop", "field": "staff", "fact": "headcount", "as": "count", "holds": "number", "with": {"note": "staff_note"}}),
         ("summary", "to-fact", {"type": "Shop", "field": "summary", "fact": "summary", "as": "text", "holds": "text"})]
# values that nobody would file on purpose, and that are there all the same
ODD = (" France ", ["France"], {"name": "France"}, 7, 0, False, 1.5, "France\nParis", "ФРАНЦИЯ", "e\u0301t\u00e9 \U0001f680", "x" * 9000, [], [None], [["Tea"]], "a,b", "'\";--")
FIELDS = ("town", "owned_by", "website", "staff", "summary")


def shop(n):
    """an even one is filed in the shared folder and an odd one in the private one: so the address that many hold is asked for from both. In
    every fifth one field holds an odd value: all fields meet all of them when there are 5 * fields * values records"""
    some = {0: {"town": "Paris", "staff": n + 1, "staff_note": "its page", "website": "https://c%d.example" % n},
            1: {"town": "paris", "staff": "about ten", "website": "c%d.example" % n},
            2: {"town": "Lutetia", "website": "https://both.example"}, 3: {"town": "Twin", "summary": "Bakes", "website": "https://shared.example"},
            4: {"town": "", "summary": "", "staff": None}, 5: {"town": "Nowhere", "website": "https://both.example"},
            6: {"website": "https://shared.example", "stage": "old", "town": "Rome"}, 7: {"website": "https://shared.example", "town": "Paris"}}[n % 8]
    odd = {FIELDS[n // 5 % len(FIELDS)]: ODD[n // 5 // len(FIELDS) % len(ODD)]} if n % 5 == 4 else {}
    return {"kind": "Shop", "name": "Shop %d" % n, **some, **odd}


class Shared:
    """one brain with everything in it: half of the records in a folder that tom sees, half in one of priya's alone"""

    def __init__(self, server):
        self.priya, self.tom = SignedIn(server, "priya"), SignedIn(server, "tom")
        shared, private = (self.priya.made(kind="Folder", name=name) for name in ("shared", "private"))
        self.priya.write({"op": "link", "src": self.tom.id, "dst": shared, "kind": "see"})
        put = lambda bodies: self.put(bodies, (shared, private))
        put([{"kind": "Town", "name": "Paris", "aliases": ["Lutetia"]}, {"kind": "Town", "name": "Rome"}, {"kind": "Town", "name": "Twin"}, {"kind": "Town", "name": "Twin"}])
        shops = put(map(shop, range(MANY)))
        put({"kind": "Shop", "name": "Branch %d" % n, "owned_by": (shops[n], "gone", "Shop 1")[n % 3]} for n in range(MANY // 3))
        self.priya.write({"op": "fact", "node": shops[8], "body": {"kind": "headcount", "count": 5}, "source": "a person"})

    def put(self, bodies, folders):
        ids, ops = [], []
        for n, body in enumerate(bodies):
            ops += [{"op": "node", "as": "r%d" % n, "body": body}, {"op": "link", "src": "r%d" % n, "dst": folders[n % 2], "kind": "in"}]
        for at in range(0, len(ops), AT_ONCE):
            ids += [made["id"] for made in self.priya.write(*ops[at:at + AT_ONCE])[::2]]
        return ids


def seen(someone):
    """{id: (kind, body, links, facts)} of all that this person sees"""
    brain, out = Records(someone.http, facts=FACTS), {}
    for kind in KINDS:
        for r in brain.of_kind(kind):
            links = sorted((l["kind"], l["dir"], l["id"]) for l in r["links"])
            out[r["id"]] = (kind, body_of(r), links, [f["body"] for f in r["facts"] if f["source"] != "core"])
    return out


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class Rehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.all = Shared(cls.server)

    def run_it(self, do, folder, *more):
        out, plan = io.StringIO(), plan_file(os.path.join(folder, "plan.json"), "Shop", STEPS, {"stage": "no page shows it"})
        with contextlib.redirect_stdout(out), mock.patch.object(moves, "HttpBrain", lambda at=None: self.all.priya.http):
            code = moves.run([plan, do, "--at", os.path.join(folder, "run"), "--pause", "0", "--late", "60", *more])
        return code, out.getvalue()

    def test_the_whole_way(self):
        """a look, a write that stops halfway, the rest, a check, a second write; then a change by hand and the way back"""
        priya, tom, real = self.all.priya, self.all.tom, Records.write
        before, toms = seen(priya), seen(tom)
        with tempfile.TemporaryDirectory() as folder:
            began = time.monotonic()
            code, said = self.run_it("look", folder)
            print("\n%d records seen, look %.0f s\n%s" % (len(before), time.monotonic() - began, said))
            self.assertEqual((code, seen(priya)), (0, before))
            self.run_it("left", folder)
            self.listed(folder)

            sent = []

            def stops(records, ops):
                sent.append(ops)
                if len(sent) == 2:
                    raise Late("the brain took 9.0 s")
                return real(records, ops)
            with mock.patch.object(Records, "write", stops):
                self.assertEqual(self.run_it("write", folder)[0], 1)
            began = time.monotonic()
            _, said = self.run_it("write", folder)
            print("write %.0f s\n%s" % (time.monotonic() - began, "\n".join(line for line in said.splitlines() if "  left: " not in line)))
            self.assertNotIn("stopped before the end", said)
            code, said = self.run_it("check", folder)
            self.assertEqual(code, 0, said)

            after = seen(priya)
            self.assertEqual({i: r[1] for i, r in after.items() if i in before}, {i: r[1] for i, r in before.items()})      # every old value stands
            self.assertEqual(sorted(set(before) - set(after)), [])
            self.toms_view(toms, seen(tom), after)
            with mock.patch.object(Records, "write", lambda records, ops: self.fail("a second run wrote")):
                self.run_it("write", folder)
            self.assertEqual(seen(priya), after)

            changed = self.by_hand(before, after)
            _, said = self.run_it("back", folder)
            self.assertNotIn("stopped before the end", said)
            end = seen(priya)
            for i, (kind, body, links, _) in before.items():
                self.assertEqual(end[i][1], dict(body, mine="yes") if i == changed else body)
                self.assertEqual(end[i][2], links, "the links of a %s" % kind)
            self.run_it("back", folder)
            self.assertEqual(seen(priya), end)
            self.lost(folder)
            self.assertEqual(seen(priya), end)
            link = next(dict(src=i, dst=l[2], kind=l[0]) for i, r in before.items() if i != changed for l in after[i][2]
                        if l not in r[2] and l[1] == "out" and l[2] != changed)
            priya.write(dict(link, op="link"))                             # one of its links, made by hand after the way back
            by_hand = seen(priya)
            self.run_it("write", folder)                      # the same links again: the brain has receipts of the first ones
            again = seen(priya)
            others = lambda state: {i: [l for l in r[2] if l[2] != changed] for i, r in state.items() if i != changed}
            self.assertEqual(others(again), others(after))                 # the record changed by hand is left, and all others are as after the first
            self.run_it("back", folder)
            self.assertEqual(seen(priya), by_hand)
            priya.write(dict(link, op="unlink"))

    def lost(self, folder):
        """the answer of the first batch is lost, and the way back asks the brain's receipt what it said"""
        real = Records.write

        def loses(records, ops):
            real(records, ops)
            raise NoAnswer("nothing came back")
        with mock.patch.object(Records, "write", loses):
            self.assertEqual(self.run_it("write", folder)[0], 1)
        _, said = self.run_it("back", folder)
        self.assertNotIn(ledger.NOT_KNOWN, said)

    def toms_view(self, was, now, whole):
        self.assertEqual(sorted(set(was) - set(now)), [])
        self.assertEqual({i: now[i][1] for i in was}, {i: r[1] for i, r in was.items()})
        told = json.dumps([r[1] for r in was.values()])
        for i in set(now) - set(was):                                      # what is new to him says only what he could read before
            kind, body, _, _ = now[i]
            self.assertEqual(kind, "Page")
            for field, value in body.items():
                if field not in ("kind", "category"):
                    self.assertIn(json.dumps(value), told)
        self.assertLess(len(now), len(whole))

    def listed(self, folder):
        """the look leaves what is not to be taken as sure"""
        for step, reason in (("page", to_record.ELSEWHERE % "Page"), ("town", to_link.APART), ("owner", "fits none")):
            with open(os.path.join(folder, "run", step + ".json"), encoding="utf-8") as f:
                self.assertIn(reason, {left["why"].split(":")[0] for left in json.load(f)["left"]})

    def by_hand(self, before, after):
        """a person adds a word to a moved record: the way back leaves the word there"""
        moved = next(i for i in before if after[i][2] != before[i][2])
        rev = self.all.priya.read(moved)["rev"]
        self.all.priya.write({"op": "edit", "id": moved, "rev": rev, "set": {"mine": "yes"}})
        self.addCleanup(lambda: self.all.priya.write({"op": "edit", "id": moved, "rev": self.all.priya.read(moved)["rev"], "unset": ["mine"]}))
        return moved


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class SecondPerson(unittest.TestCase):
    """what tom sees after each single step, record by record, against what he saw just before it; and again after that step's way back"""

    def test_each_step(self):
        server = FreshBrain()
        self.addCleanup(server.close)
        Rehearsal.all = everyone = Shared(server)
        case = Rehearsal()
        tom, first = everyone.tom, seen(everyone.priya)
        for step, _, _ in STEPS:
            with self.subTest(step=step), tempfile.TemporaryDirectory() as folder:
                was = seen(tom)
                self.assertEqual(case.run_it("look", folder, "--only", step)[0], 0)
                _, said = case.run_it("write", folder, "--only", step)
                self.assertNotIn("stopped before the end", said)
                self.assertNotIn("\nwritten 0, already there 0,", said)       # else the step shows nothing here
                now = seen(tom)
                more = self.nothing_less(was, now)
                print("%s: %s; to tom: %d links, %d facts, %d records more" % (step, said.strip().splitlines()[-1], *more))
                _, said = case.run_it("back", folder, "--only", step)
                self.assertNotIn("stopped before the end", said)
                end = seen(tom)
                self.assertEqual({i: r[:3] for i, r in end.items() if i in was}, {i: r[:3] for i, r in was.items()})      # every link as it was
                self.assertEqual({i: r[3] for i, r in end.items()}, {i: r[3] for i, r in now.items()})                    # a fact stays
        last = seen(everyone.priya)
        self.assertEqual({i: last[i][:3] for i in first}, {i: r[:3] for i, r in first.items()})

    def nothing_less(self, was, now):
        """each record he saw is there with its body, its links and its facts; what is new says only what he could read, and goes only to
        what he sees -> how many links, facts and records are new"""
        links = facts = 0
        told = {json.dumps(value) for r in was.values() for value in r[1].values()}
        for i, (kind, body, ends, said) in was.items():
            self.assertEqual((now[i][0], now[i][1]), (kind, body))
            self.assertEqual([l for l in ends if l not in now[i][2]], [])
            self.assertEqual(now[i][3][len(now[i][3]) - len(said):], said)                    # newest first: the older ones as they were
            new = [l for l in now[i][2] if l not in ends]
            for _, _, end in new:
                self.assertTrue(end in now or Records(Rehearsal.all.tom.http).get(end) is not None)
            for fact in now[i][3][:len(now[i][3]) - len(said)]:
                self.assertLessEqual({json.dumps(value) for name, value in fact.items() if name != "kind"}, {json.dumps(value) for value in body.values()})
                facts += 1
            links += len(new)
        for i in set(now) - set(was):
            self.assertLessEqual({json.dumps(value) for name, value in now[i][1].items() if name not in ("kind", "category")}, told)
        return links, facts, len(set(now) - set(was))


if __name__ == "__main__":
    unittest.main()
