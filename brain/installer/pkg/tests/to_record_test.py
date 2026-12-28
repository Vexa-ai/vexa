"""The mover for values that become a record of their own (pkg/moves/to_record.py), on the stand-in brain.

    python3 installer/pkg/tests/to_record_test.py
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import to_link_test                                                      # noqa: E402
from pkg.moves import sent as ledger, to_record                                 # noqa: E402
from pkg.moves.records import Late                                      # noqa: E402
from pkg.moves.to_link import Unfit                                     # noqa: E402
from pkg.send import Refused                                             # noqa: E402

PAGE = {"type": "Shop", "field": "website", "make": "Page", "as": "url", "with": {}, "set": {"category": "website"}, "holds": "web",
        "link": 179, "dir": "out", "into": None}
BOT = {"type": "Call", "field": "bot_id", "make": "Bot", "as": "remote_id", "with": {"status": "status", "language": "spoken"}, "set": {}, "holds": None,
       "link": 103, "dir": "in", "into": None}


class Brain(to_link_test.Brain):
    """the stand-in with a batch that makes records, named within it, and that says where a record is filed"""
    def write(self, ops):
        self.sent.append(ops)
        if self.refuse(ops):
            raise Refused("not_allowed", "may not")
        kept, names, out = copy.deepcopy((self.records, self.links, self.facts)), {}, []
        try:
            for op in ops:
                op = {k: names.get(v, v) if k in ("src", "dst") else v for k, v in op.items()}
                if op["op"] == "node":
                    made = self.add("made-%d" % len(self.records), op["body"])
                    names[op["as"]] = made
                    out.append({"id": made, "rev": 1})
                    continue
                out.append({"existing": True} if op["op"] == "link" and (op["src"], op["dst"], op["kind"]) in self.links else {})
                self.apply([op])
        except AssertionError as stale:
            self.records, self.links, self.facts = kept
            raise Refused("not_found" if "no such" in str(stale) else "409", str(stale)) from stale
        return out


def shops():
    b = Brain()
    for key, more in (("s1", {"website": "https://a.example"}), ("s2", {"website": "https://a.example"}), ("s3", {"website": "a.example"}),
                      ("s4", {"website": "https://d.example"}), ("s5", {}), ("s6", {"website": "https://f.example"}), ("s7", {"website": "https://g.example"}),
                      ("s8", {"website": "https://h.example"})):
        b.add(key, dict({"kind": "Shop", "name": key}, **more))
        if key != "s6":
            b.links.add((b.sid(key), "folder", "in"))
    b.add("p4", {"kind": "Page", "url": "https://d.example", "category": "website"})
    b.add("p7", {"kind": "Page", "url": "https://other.example", "category": "website"})
    b.links.add((b.sid("s7"), b.sid("p7"), 179))
    b.add("p8", {"kind": "Page", "url": "https://h.example", "category": "social"})
    b.links.add((b.sid("p4"), "folder", "in"))
    return b


def pages(b):
    return {i: json.loads(r["body"])["url"] for i, r in b.records.items() if json.loads(r["body"])["kind"] == "Page"}


def moved(b, move=PAGE):
    plan = json.loads(json.dumps(to_record.dry_run(b, move)))
    return (plan, *to_link_test.written(b, to_record, plan))


class DryRun(unittest.TestCase):
    def test_it_lists_and_writes_nothing(self):
        b = shops()
        before = to_link_test.state(b)
        plan = to_record.dry_run(b, PAGE)
        self.assertEqual(to_link_test.state(b), before)
        self.assertEqual({s["id"]: s["there"] for s in plan["write"]}, {b.sid("s1"): None, b.sid("s2"): None, b.sid("s4"): b.sid("p4")})
        self.assertEqual({left["id"]: left["why"].split(":")[0] for left in plan["left"]},
                         {b.sid("s3"): "its value is no whole https address", b.sid("s6"): "it is filed nowhere",
                          b.sid("s7"): "already linked to another Page", b.sid("s8"): "the Page there says something else"})
        self.assertEqual(plan["nothing"], 1)

    def test_two_of_one_value_and_an_ended_one_are_left(self):
        b = shops()
        b.add("p4b", {"kind": "Page", "url": "https://d.example", "category": "website"})
        b.add("p1", {"kind": "Page", "url": "https://a.example", "category": "website"})
        b.apply([{"op": "end", "id": b.sid("p1")}])
        why = {left["id"]: left["why"] for left in to_record.dry_run(b, PAGE)["left"]}
        self.assertIn("several", why[b.sid("s4")])
        self.assertIn("ended", why[b.sid("s1")])

    def test_a_named_collection_has_to_be_the_records_own(self):
        b = shops()
        self.assertEqual({tuple(s["into"]) for s in to_record.dry_run(b, dict(PAGE, into="folder"))["write"] if not s["there"]}, {("folder",)})
        why = {left["id"]: left["why"] for left in to_record.dry_run(b, dict(PAGE, into="elsewhere"))["left"]}
        self.assertEqual(why[b.sid("s1")], "it is not filed in the collection named")

    def test_a_record_that_is_there_or_comes_elsewhere_is_not_taken(self):
        b = shops()
        b.links -= {(b.sid("p4"), "folder", "in"), (b.sid("s2"), "folder", "in")}
        b.links |= {(b.sid("p4"), "elsewhere", "in"),                     # found, in another collection
                    (b.sid("s2"), "elsewhere", "in")}                     # the first of its value, s1, makes it in the folder
        b.add("s9", {"kind": "Shop", "website": "https://a.example"})
        b.links |= {(b.sid("s9"), "folder", "in"), (b.sid("s9"), "elsewhere", "in")}      # in both: who sees it elsewhere would not see the page
        plan = to_record.dry_run(b, PAGE)
        why = {left["id"]: left["why"].split(":")[0] for left in plan["left"]}
        self.assertEqual([why.get(b.sid(key)) for key in ("s4", "s2", "s9")], [to_record.ELSEWHERE % "Page"] * 3)
        self.assertEqual([step["id"] for step in plan["write"]], [b.sid("s1")])
        to_record.write(b, plan)
        self.assertEqual(to_record.dry_run(b, PAGE)["write"], [])
        self.assertIn(b.sid("s9"), [left["id"] for left in to_record.dry_run(b, dict(PAGE, into="elsewhere"))["left"]])
        self.assertIn(b.sid("s9"), [step["id"] for step in to_record.dry_run(b, dict(PAGE, into="folder"))["write"]])

    def test_a_maker_that_is_left_at_the_write_hands_nothing_on(self):
        for batch in (20, 1):
            with self.subTest(batch=batch):
                b = Brain()
                for key, folders in (("s1", "AB"), ("s2", "A"), ("s3", "B"), ("s4", "A")):
                    b.add(key, {"kind": "Shop", "website": "https://a.example"})
                    b.links |= {(b.sid(key), folder, "in") for folder in folders}
                plan = to_record.dry_run(b, PAGE)
                self.assertEqual(len(plan["write"]), 4)
                b.apply([{"op": "edit", "id": b.sid("s1"), "rev": 1, "set": {"website": "https://new.example"}}])
                done = to_record.write(b, plan, batch=batch)
                self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([b.sid("s2"), b.sid("s4")], [b.sid("s1"), b.sid("s3")]))
                self.assertIn(to_record.ELSEWHERE % "Page", done["left"][1]["why"])

    def test_one_value_with_two_stories_is_left(self):
        b = Brain()
        for key, status in (("c1", "done"), ("c2", "failed")):
            b.add(key, {"kind": "Call", "bot_id": "7", "status": status})
            b.links.add((b.sid(key), "folder", "in"))
        plan = to_record.dry_run(b, BOT)
        self.assertEqual(([s["id"] for s in plan["write"]], [left["id"] for left in plan["left"]]), ([b.sid("c1")], [b.sid("c2")]))

    def test_a_move_that_says_nothing_sound_is_refused(self):
        for turned in ({"link": 5}, {"link": 110}, {"make": "Shop"}, {"make": "page"}, {"as": "category"}, {"holds": "x"}, {"into": 4}, {"dir": "both"}):
            with self.subTest(turned=turned), self.assertRaises(Unfit):
                to_record.dry_run(shops(), dict(PAGE, **turned))
            with self.subTest(turned=turned), self.assertRaises(Unfit):
                to_record.write(shops(), {"move": dict(PAGE, **turned), "write": []})


class Write(unittest.TestCase):
    def test_one_record_for_one_value_linked_and_filed_beside_its_own(self):
        b = shops()
        shops_before = {i: r["body"] for i, r in b.records.items()}
        _, done, _ = moved(b)
        self.assertEqual((len(done["written"]), done["left"], done["stopped"]), (3, [], None))
        (new,) = [i for i, url in pages(b).items() if url == "https://a.example"]
        self.assertEqual(json.loads(b.records[new]["body"]), {"kind": "Page", "url": "https://a.example", "category": "website"})
        self.assertLessEqual({(b.sid("s1"), new, 179), (b.sid("s2"), new, 179), (new, "folder", "in"), (b.sid("s4"), b.sid("p4"), 179)}, b.links)
        self.assertEqual({i: b.records[i]["body"] for i in shops_before}, shops_before)
        self.assertEqual({l[2] for l in b.links}, {179, "in"})

    def test_across_batches_it_is_made_once_too(self):
        b = shops()
        for n in range(45):
            b.add("m%d" % n, {"kind": "Shop", "website": "https://many.example"})
            b.links.add((b.sid("m%d" % n), "folder", "in"))
        _, done, _ = moved(b)
        self.assertEqual(len(done["written"]), 48)
        self.assertEqual(len(b.sent), 3)
        self.assertEqual(list(pages(b).values()).count("https://many.example"), 1)

    def test_a_second_run_writes_nothing(self):
        b = shops()
        plan, _, _ = moved(b)
        before, b.sent = to_link_test.state(b), []
        again = to_record.write(b, plan)
        self.assertEqual((again["written"], len(again["already"]), again["left"], b.sent), ([], 3, [], []))
        self.assertEqual(to_record.dry_run(b, PAGE)["write"], [])
        self.assertEqual(to_link_test.state(b), before)

    def test_other_fields_go_along_and_the_link_runs_from_the_made_record(self):
        b = Brain()
        b.add("c1", {"kind": "Call", "bot_id": "7", "status": "done", "spoken": "", "title": "A call"})
        b.links.add((b.sid("c1"), "folder", "in"))
        moved(b, BOT)
        (bot,) = [i for i, r in b.records.items() if json.loads(r["body"])["kind"] == "Bot"]
        self.assertEqual(json.loads(b.records[bot]["body"]), {"kind": "Bot", "remote_id": "7", "status": "done"})
        self.assertIn((bot, b.sid("c1"), 103), b.links)

    def test_what_changed_since_is_left(self):
        b = shops()
        plan = to_record.dry_run(b, PAGE)
        b.apply([{"op": "edit", "id": b.sid("s1"), "rev": 1, "set": {"website": "https://new.example"}},
                 {"op": "edit", "id": b.sid("p4"), "rev": 1, "set": {"category": "social"}}])
        b.links.discard((b.sid("s2"), "folder", "in"))
        b.links.add((b.sid("s2"), "elsewhere", "in"))
        done = to_record.write(b, plan)
        why = {left["id"]: left["why"] for left in done["left"]}
        self.assertEqual((done["written"], why[b.sid("s1")], why[b.sid("s2")]), ([], "changed since the dry run", "it is filed elsewhere since the dry run"))
        self.assertIn("says something else", why[b.sid("s4")])

    def test_a_record_that_somebody_makes_while_the_write_goes_is_taken(self):
        b = shops()
        plan, real = to_record.dry_run(b, PAGE), b.write
        plan["write"].sort(key=lambda step: step["id"] != b.sid("s4"))

        def write(ops):
            b.add("theirs", {"kind": "Page", "url": "https://a.example", "category": "website"})
            b.links.add((b.sid("theirs"), "folder", "in"))
            return real(ops)
        with mock.patch.object(b, "write", write):
            done = to_record.write(b, plan, batch=1)
        self.assertEqual((len(done["written"]), done["left"]), (3, []))
        self.assertEqual([i for i, url in pages(b).items() if url == "https://a.example"], [b.sid("theirs")])

    def test_one_refused_record_holds_up_no_other(self):
        b = shops()
        b.refuse = lambda ops: any(op.get("src") == b.sid("s1") for op in ops)
        _, done, _ = moved(b)
        self.assertEqual((set(done["written"]), [left["id"] for left in done["left"]]), ({b.sid("s2"), b.sid("s4")}, [b.sid("s1")]))
        self.assertEqual(list(pages(b).values()).count("https://a.example"), 1)

    def test_a_lost_answer_stops_it_and_the_same_write_makes_nothing_twice(self):
        b = shops()
        for n in range(45):
            b.add("m%d" % n, {"kind": "Shop", "website": "https://m%d.example" % n})
            b.links.add((b.sid("m%d" % n), "folder", "in"))
        plan, real = to_record.dry_run(b, PAGE), b.write

        def lost(ops):
            out = real(ops)
            if len(b.sent) == 2:
                raise Late("the answer was lost")                         # the brain had written
            return out
        with mock.patch.object(b, "write", lost):
            done = to_record.write(b, plan)
        self.assertEqual((len(done["written"]), len(done["unknown"]), len(done["not_written"])), (20, 20, 8))
        rest = to_record.write(b, plan)
        self.assertEqual((len(rest["already"]), len(rest["written"]), rest["left"], rest["stopped"]), (40, 8, [], None))
        self.assertEqual(len(set(pages(b).values())), len(pages(b)))


    def test_a_made_record_that_was_ended_or_changed_since_is_not_made_twice(self):
        for change in ([{"op": "edit", "rev": 1, "set": {"url": "https://a.example/en", "category": "social"}}], [{"op": "end"}]):
            with self.subTest(change=change):
                b = shops()
                plan, _, sent = moved(b)
                (new,) = [i for i, url in pages(b).items() if url == "https://a.example"]
                b.apply([dict(op, id=new) for op in change])
                before = pages(b)
                done = to_record.write(b, plan, sent)
                self.assertEqual((done["written"], {left["why"] for left in done["left"]}, pages(b)), ([], {ledger.CHANGED_SINCE}, before))


class Back(unittest.TestCase):
    def test_the_links_go_the_made_record_stays_and_is_found_again(self):
        b = shops()
        links = {l for l in b.links if l[2] == 179}
        plan, _, sent = moved(b)
        made = pages(b)
        done = to_record.back(b, plan, sent)
        self.assertEqual((len(done["undone"]), done["left"], done["stopped"]), (3, [], None))
        self.assertEqual(({l for l in b.links if l[2] == 179}, pages(b)), (links, made))
        self.assertEqual(len(to_record.back(b, plan, sent)["nothing"]), 3)
        again = to_record.dry_run(b, PAGE)
        self.assertTrue(len(again["write"]) == 3 and all(s["there"] for s in again["write"]))

    def test_a_made_record_that_a_person_changed_stays_linked_and_is_listed(self):
        b = shops()
        plan, _, sent = moved(b)
        b.apply([{"op": "edit", "id": b.sid("p4"), "rev": 1, "set": {"url": "https://d.example/en"}}])
        done = to_record.back(b, plan, sent)
        self.assertEqual([left["id"] for left in done["left"]], [b.sid("s4")])
        self.assertIn("has changed since", done["left"][0]["why"])
        self.assertIn((b.sid("s4"), b.sid("p4"), 179), b.links)

    def test_a_made_record_that_says_nothing_of_the_old_any_more_is_listed_too(self):
        b = shops()
        plan = to_record.dry_run(b, PAGE)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plan.json")
            to_record.write(ledger.start(b, path, "write")[0], plan)
            b.apply([{"op": "edit", "id": b.sid("p4"), "rev": 1, "set": {"url": "https://new.example", "category": "social"}}])
            noted, ours = ledger.start(b, path, "back")
            done = to_record.back(noted, plan, ours)
        self.assertEqual([left["id"] for left in done["left"]], [b.sid("s4")])

    def test_the_link_to_a_made_record_that_ended_goes_too(self):
        b = shops()
        links = {l for l in b.links if l[2] == 179}
        plan, _, sent = moved(b)
        b.apply([{"op": "end", "id": i} for i, url in pages(b).items() if url == "https://a.example"])
        done = to_record.back(b, plan, sent)
        self.assertEqual((len(done["undone"]), done["left"], {l for l in b.links if l[2] == 179}), (3, [], links))

    def test_only_what_was_sent(self):
        b = shops()
        plan, _, _ = moved(b)
        self.assertEqual(to_record.back(b, plan, ledger.Ours())["undone"], [])


if __name__ == "__main__":
    unittest.main()
