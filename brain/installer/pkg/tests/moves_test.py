"""Every move of one Type from a plan file (pkg/schema/moves.py), on the stand-in brain.

    python3 installer/pkg/tests/moves_test.py
"""
import contextlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import to_link_test                                                      # noqa: E402
from to_record_test import Brain                                         # noqa: E402
from moving import command, plan_file                                    # noqa: E402
from pkg.schema import moves, to_fact                                    # noqa: E402
from pkg.schema.records import Late                                      # noqa: E402
from pkg.schema.to_link import Unfit                                     # noqa: E402


def brain():
    b = Brain()
    b.add("acme", {"kind": "Company", "name": "Acme", "aliases": ["Acme Inc"]})
    b.add("twin1", {"kind": "Company", "name": "Twin"})
    b.add("twin2", {"kind": "Company", "name": "Twin"})
    b.add("fr", {"kind": "Country", "name": "France", "code": "FR"})
    people = {"p1": {"company": "Acme", "linked_in": "https://www.linkedin.com/in/one", "summary": "Runs it", "confidence": "high"},
              "p2": {"company": "Acme Inc", "location": "France", "photo": "https://pics.example/a.jpg?s=9", "photo_src": "other"},
              "p3": {"company": "acme", "location": "Paris", "linked_in": "linkedin.com/in/three"},
              "p4": {"company": "Twin", "badges": ["a", "b"]}, "p5": {"company": "Nobody"}, "p6": {}}
    for key, more in people.items():
        b.add(key, dict({"kind": "Person", "name": key}, **more))
        b.links.add((b.sid(key), "folder", "in"))
    b.links.add((b.sid("p6"), b.sid("acme"), 102))
    b.add("p7", {"kind": "Person", "name": "p7", "company": "Acme"})
    b.links.add((b.sid("p7"), b.sid("acme"), 102))                       # moved already
    b.links |= {(b.sid(key), "folder", "in") for key in ("acme", "twin1", "twin2", "fr")}
    return b


PERSON = [("works-at", "to-link", {"type": "Person", "field": "company", "target": "Company", "by": ["name", "aliases"], "link": 102}),
          ("based-in", "to-link", {"type": "Person", "field": "location", "target": "Country", "by": ["name"], "link": 181}),
          ("page", "to-record", {"type": "Person", "field": "linked_in", "make": "PublicPage", "as": "url", "holds": "linkedin", "link": 179}),
          ("photo", "to-fact", {"type": "Person", "field": "photo", "fact": "photo", "as": "url", "holds": "picture", "with": {"src": "photo_src"}}),
          ("summary", "to-fact", {"type": "Person", "field": "summary", "fact": "summary", "as": "text", "holds": "text"}),
          ("badges", "to-fact", {"type": "Person", "field": "badges", "fact": "badges", "as": "items", "holds": "list"})]
CALL = [("bot", "to-record", {"type": "Meeting", "field": "remote_id", "make": "Bot", "as": "remote_id", "with": {"outcome": "bot_outcome"}, "link": 103, "dir": "in"}, "its page"),
        ("brief", "to-link", {"type": "Brief", "field": "meeting", "target": "Meeting", "by": ["id"], "link": 104})]


class Run(unittest.TestCase):
    def setUp(self):
        self.b = brain()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = os.path.join(folder.name, "run")

    def run_it(self, do, *more, plan=PERSON, type="Person", **how):
        return command(self.b, plan_file(self.at + ".plan", type, plan, {"confidence": "no page shows it"}), do, self.at, *more, **how)

    def test_the_whole_way(self):
        b = self.b
        before, bodies = to_link_test.state(b), {i: r["body"] for i, r in b.records.items()}
        code, said = self.run_it("look")
        self.assertEqual((code, to_link_test.state(b)), (0, before))
        self.assertIn("works-at: 2 to write, 3 left, 2 need nothing", said)
        self.assertIn("confidence stays, held by 1", said)
        self.assertNotIn("Nobody", said)
        self.assertEqual({stat.S_IMODE(os.stat(os.path.join(self.at, name)).st_mode) for name in os.listdir(self.at)}, {0o600})

        self.assertEqual(self.run_it("left")[0], 0)
        with open(os.path.join(self.at, "left.txt"), encoding="utf-8") as f:
            heading, *lines = f
        self.assertIn("hidden from you", heading)
        values = [line.rstrip("\n").split("\t")[3] for line in lines]
        self.assertEqual(sorted(values), sorted(['"acme"', '"Twin"', '"Nobody"', '"Paris"', '"linkedin.com/in/three"']))

        self.assertEqual(self.run_it("check")[0], 1)                      # there is still something to write
        self.assertEqual(self.run_it("write")[0], 0)
        self.assertIn((b.sid("p2"), b.sid("fr"), 181), b.links)
        self.assertEqual([f["body"] for f in b.facts[b.sid("p2")]], [{"kind": "photo", "url": "https://pics.example/a.jpg?s=9", "src": "other"}])
        self.assertEqual({i: b.records[i]["body"] for i in bodies}, bodies)
        code, said = self.run_it("check")
        self.assertEqual(code, 0, said)

        moved, b.sent = to_link_test.state(b), []
        self.assertEqual(self.run_it("write")[0], 0)
        self.assertEqual((b.sent, to_link_test.state(b)), ([], moved))

        self.assertEqual(self.run_it("back")[0], 0)
        self.assertEqual({l for l in b.links if l[2] != "in"}, {(b.sid("p6"), b.sid("acme"), 102), (b.sid("p7"), b.sid("acme"), 102)})
        self.assertEqual({i: b.records[i]["body"] for i in bodies}, bodies)

        self.assertEqual(self.run_it("write")[0], 0)                      # and once more after the way back
        self.assertEqual((b.links, self.run_it("check")[0]), (moved[1], 0))

    def test_the_first_lines_alone_and_then_the_rest(self):
        self.run_it("look", "--only", "works-at")
        self.assertIn("written 1,", self.run_it("write", "--only", "works-at", "--first", "1")[1])
        self.assertIn("written 1, already there 1", self.run_it("write", "--only", "works-at")[1])

    def test_a_stop_is_the_end_and_the_same_command_goes_on(self):
        self.run_it("look")
        real = self.b.write

        def late(ops):
            if len(self.b.sent) == 1:
                raise Late("the brain took 4.0 s")
            return real(ops)
        with mock.patch.object(self.b, "write", late):
            code, said = self.run_it("write")
        self.assertEqual((code, len(self.b.sent)), (1, 1))
        self.assertNotIn("badges:", said)
        self.assertEqual(self.run_it("write")[0], 0)
        self.assertEqual(self.run_it("check")[0], 0)

    def test_a_look_that_stops_keeps_what_it_has(self):
        with mock.patch.object(to_fact, "dry_run", mock.Mock(side_effect=Late("the brain took 4.0 s"))):
            code, said = self.run_it("look")
        self.assertEqual(code, 1)
        self.assertIn("goes on from what is there", said)
        with mock.patch.object(moves.to_link, "dry_run", mock.Mock(side_effect=AssertionError("looked twice"))):
            self.assertEqual(self.run_it("look")[0], 0)

    def test_a_value_gone_since_the_look_is_said(self):
        self.run_it("look")
        self.run_it("write")
        self.b.apply([{"op": "edit", "id": self.b.sid("p1"), "rev": 1, "unset": ["confidence"]}])
        code, said = self.run_it("check")
        self.assertEqual(code, 1)
        self.assertIn("Person.confidence: held by 1 records at the look, by 0 now", said)

    def test_a_renamed_field_goes_and_comes_back_and_its_old_name_is_not_counted(self):
        renamed = [("renamed", "to-field", {"type": "Person", "field": "summary", "to": "about"})]
        body = lambda: json.loads(self.b.records[self.b.sid("p1")]["body"])
        before = body()
        self.assertNotIn("hidden from you", self.run_it("look", plan=renamed)[1])
        self.assertEqual(self.run_it("write", plan=renamed)[0], 0)
        self.assertEqual((body().get("about"), "summary" in body()), ("Runs it", False))
        code, said = self.run_it("check", plan=renamed)
        self.assertEqual(code, 0, said)
        self.assertEqual((self.run_it("back", plan=renamed)[0], body()), (0, before))

    def test_a_look_holds_for_one_brain_and_no_file_of_it_goes_into_a_git_work_tree(self):
        self.run_it("look")
        with self.assertRaisesRegex(SystemExit, "not a dry run made on"):
            self.run_it("write", origin="https://other.example")
        subprocess.run(["git", "init", "-q", os.path.dirname(self.at)], check=True)
        with self.assertRaisesRegex(SystemExit, "git work tree"):
            self.run_it("write")
        self.assertEqual(self.b.sent, [])

    def test_a_step_that_waits_is_passed_over_until_it_is_named(self):
        b = self.b
        b.add("m1", {"kind": "Meeting", "remote_id": 7, "bot_outcome": "left", "title": "A call"})
        b.links.add((b.sid("m1"), "folder", "in"))
        self.assertIn("bot: passed over", self.run_it("look", plan=CALL, type="Meeting")[1])
        self.assertFalse(os.path.exists(os.path.join(self.at, "bot.json")))
        self.assertIn("bot: 1 to write", self.run_it("look", "--only", "bot", plan=CALL, type="Meeting")[1])
        self.run_it("write", "--only", "bot", plan=CALL, type="Meeting")
        (bot,) = [i for i, r in b.records.items() if json.loads(r["body"])["kind"] == "Bot"]
        self.assertEqual(json.loads(b.records[bot]["body"]), {"kind": "Bot", "remote_id": 7, "outcome": "left"})
        self.assertLessEqual({(bot, b.sid("m1"), 103), (bot, "folder", "in")}, b.links)
        code, said = self.run_it("back", plan=CALL, type="Meeting")                     # it was written, so it goes back without being named again
        self.assertEqual((code, (bot, b.sid("m1"), 103) in b.links), (0, False))
        self.assertIn("%s  stays: the Bot that was made" % bot, said)
        self.assertIn("brief: nothing was written from here", said)

    def test_the_way_back_names_each_fact_and_record_that_stays(self):
        self.run_it("look")
        self.run_it("write")
        code, said = self.run_it("back")
        self.assertEqual(code, 0)
        for key, kind in (("p1", "summary"), ("p2", "photo"), ("p4", "badges")):
            self.assertIn("%s  stays: its %s fact" % (self.b.sid(key), kind), said)
        self.assertEqual(said.count("the PublicPage that was made"), 1)
        self.assertIn("photo: written from here too, and not undone now", self.run_it("back", "--only", "works-at")[1])

    def test_the_way_back_with_a_lost_file_undoes_nothing_and_says_so(self):
        self.run_it("look")
        self.run_it("write")
        moved = to_link_test.state(self.b)
        for lost in ("works-at.json.sent", "works-at.json"):
            path = os.path.join(self.at, lost)
            os.rename(path, path + ".away")
            with self.subTest(lost=lost), self.assertRaisesRegex(SystemExit, "is lost"):
                self.run_it("back")
            with self.subTest(lost=lost, do="look"), self.assertRaisesRegex(SystemExit, "is lost") if lost.endswith(".json") else contextlib.nullcontext():
                self.run_it("look")                                       # no new file takes the lost one's place
            self.assertEqual(to_link_test.state(self.b), moved)
            os.rename(path + ".away", path)
        self.assertEqual(self.run_it("back")[0], 0)

    def test_nothing_goes_without_a_look_of_the_same_move(self):
        for do in ("write", "left"):
            with self.assertRaisesRegex(SystemExit, "run look first"):
                self.run_it(do)
        self.run_it("look")
        path = os.path.join(self.at, "works-at.json")
        with open(path) as f:
            found = json.load(f)
        found["move"]["link"] = 150
        with open(path, "w") as f:
            json.dump(found, f)
        with self.assertRaisesRegex(SystemExit, "another move"):
            self.run_it("write")
        self.assertEqual(self.b.sent, [])


class PlanFiles(unittest.TestCase):
    def test_one_that_says_something_else_is_refused(self):
        move = {"type": "Shop", "field": "owner", "target": "Human", "by": ["id"], "link": 150}
        good = ("a", "to-link", move)
        for steps in ([good, good], [("../x", *good[1:])], [("held", *good[1:])], [("a", "end", move)], [("a", "to-link", dict(move, clear=True))],
                      [("a", "to-link", {"type": "Shop"})], [("a", "to-link", dict(move, link=5))], [("a", "to-link", "Shop.owner")], [("a", "to-link")]):
            with self.subTest(steps=steps), tempfile.TemporaryDirectory() as folder, self.assertRaises(Unfit):
                moves.read(plan_file(os.path.join(folder, "plan.json"), "Shop", steps))

    def test_what_a_move_leaves_out_is_filled_in(self):
        with tempfile.TemporaryDirectory() as folder:
            (step,) = moves.read(plan_file(os.path.join(folder, "plan.json"), "Person", PERSON[:1]))["steps"]
        self.assertEqual(step["move"], dict(PERSON[0][2], dir="out", unless=None))


if __name__ == "__main__":
    unittest.main()
