"""The mover (pkg/moves/to_link.py): a field that holds another record's id, key or name becomes a link, on the stand-in brain.

    python3 installer/pkg/tests/to_link_test.py
"""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES                                               # noqa: E402,F401
from fake import FakeBrain                                               # noqa: E402
from pkg.send import NoAnswer, Refused                                   # noqa: E402
from pkg.moves import sent as ledger, batches, to_link                            # noqa: E402

MOVE = {"type": "Loan", "field": "book_name", "target": "Book", "by": ["name"], "link": 103, "dir": "out", "unless": None}


class Brain(FakeBrain):
    """the stand-in as records.py gives a brain: an ended record is not among its kind's, and a refused batch writes nothing"""
    def __init__(self):
        super().__init__()
        self.sent, self.refuse = [], lambda ops: False

    def of_kind(self, kind):
        return [r for r in self.ever_of_kind(kind) if not r.get("ended")]

    def ever_of_kind(self, kind):
        return [self.get(i) for i, r in list(self.records.items()) if json.loads(r["body"]).get("kind") == kind]

    def me(self):
        return self.caller

    def with_ended(self, record_id):
        return self.get(record_id, with_ended=True)

    def get(self, record_id, with_ended=False):
        record = super().get(record_id, with_ended)
        if record:
            record["filed_in"] = [{"dst": l["id"]} for l in record["links"] if l["kind"] == "in" and l["dir"] == "out"]
            record["links"] = [l for l in record["links"] if l["kind"] != "in"]
        return record

    def holding(self, kind, fields, values):
        bodies = {i: json.loads(r["body"]) for i, r in self.records.items()}
        return [i for i, body in bodies.items() if body.get("kind") == kind
                and any(held in values for field in fields for held in to_link.several(body.get(field)))]

    def refresh(self, ids):
        """nothing is kept here: every read is a new one"""

    def write(self, ops):
        self.sent.append(ops)
        if self.refuse(ops):
            raise Refused("not_allowed", "may not")
        kept = copy.deepcopy((self.records, self.links, self.facts))
        results = [{"existing": True} if op["op"] == "link" and (op["src"], op["dst"], op["kind"]) in self.links else {} for op in ops]
        try:
            self.apply(ops)
        except AssertionError as stale:
            self.records, self.links, self.facts = kept
            raise Refused("not_found" if "no such" in str(stale) else "409", str(stale)) from stale
        return results

    def apply(self, ops):
        """what somebody else writes, too: nothing of it is counted as sent"""
        for op in ops:
            if op["op"] == "link":
                self.links.add((op["src"], op["dst"], op["kind"]))
            elif op["op"] == "unlink":
                assert (op["src"], op["dst"], op["kind"]) in self.links, "no such link"      # the core refuses the whole batch for it
                self.links.remove((op["src"], op["dst"], op["kind"]))
            elif op["op"] == "end":
                self.ended[op["id"]] = "person"
            else:
                super().write([op])


class Shelf(Brain):
    """each record made here is filed in one folder"""
    def add(self, *given, **more):
        made = super().add(*given, **more)
        self.links.add((made, "folder", "in"))
        return made


def brain():
    """three books, one of them ended, two of one name; and loans that name them"""
    b = Shelf()
    for key, name in (("red", "Red"), ("twin1", "Twin"), ("twin2", "Twin"), ("old", "Old")):
        b.add(key, {"kind": "Book", "name": name, "isbn": "isbn-" + key})
    b.apply([{"op": "end", "id": b.sid("old")}])
    for key, name in (("l1", "Red"), ("l2", "Twin"), ("l3", "Nobody"), ("l4", "Old"), ("l5", "red"), ("l6", "Red")):
        b.add(key, {"kind": "Loan", "book_name": name})
    b.add("l7", {"kind": "Loan"})
    return b


def state(b):
    return copy.deepcopy((b.records, b.links, b.facts, b.ended))


def written(b, mover, plan):
    """(what the mover's write says, what the file beside a plan says of it: this file's by now)"""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "plan.json")
        done = mover.write(ledger.start(b, path, "write")[0], plan)
        return done, ledger.Sent(path).ours()


class DryRun(unittest.TestCase):
    def test_it_lists_and_writes_nothing(self):
        b = brain()
        before = state(b)
        plan = to_link.dry_run(b, MOVE)
        self.assertEqual(state(b), before)
        self.assertEqual({s["id"] for s in plan["write"]}, {b.sid("l1"), b.sid("l6")})
        self.assertEqual({s["to"][0] for s in plan["write"]}, {b.sid("red")})
        self.assertEqual(plan["nothing"], 1)
        why = {left["id"]: left["why"] for left in plan["left"]}
        self.assertIn("several", why[b.sid("l2")])
        self.assertIn("none", why[b.sid("l3")])
        self.assertIn("ended", why[b.sid("l4")])
        self.assertIn("none", why[b.sid("l5")])                          # another case of the letters is not the name

    def test_by_id_and_by_a_key(self):
        b = brain()
        b.add("l8", {"kind": "Loan", "ref": b.sid("red"), "isbn": "isbn-twin2"})
        by_id = to_link.dry_run(b, dict(MOVE, field="ref", by=["id"]))
        self.assertEqual([s["to"] for s in by_id["write"]], [[b.sid("red")]])
        by_key = to_link.dry_run(b, dict(MOVE, field="isbn", by=["isbn"]))
        self.assertEqual([s["to"] for s in by_key["write"]], [[b.sid("twin2")]])

    def test_a_list_goes_whole_or_not_at_all(self):
        b = brain()
        b.add("l8", {"kind": "Loan", "books": ["Red", "Nobody"]})
        b.add("l9", {"kind": "Loan", "books": ["Red", "Red"]})
        plan = to_link.dry_run(b, dict(MOVE, field="books"))
        self.assertEqual([(s["id"], s["links"]) for s in plan["write"]], [(b.sid("l9"), [b.sid("red")])])
        self.assertEqual([left["id"] for left in plan["left"]], [b.sid("l8")])

    def test_a_record_already_linked_elsewhere_is_left(self):
        b = brain()
        b.links.add((b.sid("l1"), b.sid("twin1"), 103))
        why = {left["id"]: left["why"] for left in to_link.dry_run(b, MOVE)["left"]}
        self.assertIn("already linked to another Book", why[b.sid("l1")])

    def test_a_match_by_name_needs_one_collection_of_both(self):
        b = brain()
        l1, l6, red = b.sid("l1"), b.sid("l6"), b.sid("red")
        plan = to_link.dry_run(b, MOVE)
        b.links -= {(l1, "folder", "in"), (l6, "folder", "in")}
        b.links.add((l1, "elsewhere", "in"))                              # one filed in another collection, one in none
        why = {left["id"]: left["why"] for left in to_link.dry_run(b, MOVE)["left"]}
        self.assertEqual((why[l1], why[l6]), ("%s: %s" % (to_link.APART, red),) * 2)
        done = to_link.write(b, plan)
        self.assertEqual((done["written"], len(done["left"]), b.sent), ([], 2, []))
        self.assertTrue(all(to_link.APART in left["why"] for left in done["left"]))
        b.links.add((red, "elsewhere", "in"))                             # one collection of both is enough
        self.assertEqual([step["id"] for step in to_link.dry_run(b, MOVE)["write"]], [l1])
        b.links -= {(red, "elsewhere", "in"), (red, "folder", "in")}
        b.links.add((l1, red, 103))                                       # what is linked already needs nothing
        self.assertNotIn(l1, [left["id"] for left in to_link.dry_run(b, MOVE)["left"]])

    def test_an_id_needs_no_common_collection(self):
        b = brain()
        l8 = b.add("l8", {"kind": "Loan", "ref": b.sid("red"), "book_name": "Red"})
        b.links.discard((l8, "folder", "in"))
        for move in (dict(MOVE, field="ref", by=["id"]), dict(MOVE, unless="ref")):
            plan = to_link.dry_run(b, move)
            self.assertIn(l8, [step["id"] for step in plan["write"]])
        self.assertIn(l8, to_link.write(b, plan)["written"])

    def test_an_id_in_another_field_decides_over_the_name(self):
        b = brain()
        b.add("blue", {"kind": "Book", "name": "Blue"})
        says = {"same": b.sid("red"), "other": b.sid("blue"), "ended": b.sid("old"), "missing": "gone", "odd": {"id": 1}, "none": "", "list": [b.sid("red")]}
        for key, ref in says.items():
            b.add(key, {"kind": "Loan", "book_name": "Red", "ref": ref})
        plan = to_link.dry_run(b, dict(MOVE, unless="ref"))
        self.assertLessEqual({b.sid(key) for key in ("same", "none", "list", "l1", "l6")}, {step["id"] for step in plan["write"]})
        why = {left["id"]: left["why"] for left in plan["left"]}
        for key in ("other", "ended", "missing", "odd"):
            self.assertEqual(why[b.sid(key)], "ref says another record, or one that is not there")
        b.apply([{"op": "edit", "id": b.sid("same"), "rev": 1, "set": {"ref": b.sid("blue")}}])
        self.assertIn(b.sid("same"), [left["id"] for left in to_link.write(b, plan)["left"]])

    def test_a_record_that_names_itself_is_left(self):
        b = brain()
        plan = to_link.dry_run(b, dict(MOVE, type="Book", field="name"))
        self.assertEqual(plan["write"], [])
        self.assertIn("itself", {left["id"]: left["why"] for left in plan["left"]}[b.sid("red")])

    def test_why_a_record_is_left_names_no_value(self):
        b = brain()
        b.add("l8", {"kind": "Loan", "books": ["Red", "Secret title"]})
        for plan in (to_link.dry_run(b, MOVE), to_link.dry_run(b, dict(MOVE, field="books"))):
            self.assertTrue(plan["left"])
            for left in plan["left"]:
                self.assertTrue(left["value"])
                for value in ("Twin", "Nobody", "Old", "Secret"):
                    self.assertNotIn(value, left["why"])

    def test_a_move_that_says_nothing_sound_is_refused(self):
        for turned in ({"by": "name"}, {"by": []}, {"by": [1]}, {"target": None}, {"field": ""}, {"type": 5}, {"unless": ["ref"]}):
            with self.subTest(turned=turned), self.assertRaises(to_link.Unfit):
                to_link.dry_run(brain(), dict(MOVE, **turned))

    def test_a_link_that_gives_sight_is_refused(self):
        for code in (1, 2, 3, 5, 99, 110, 1000, "see", 103.0):
            with self.subTest(code=code), self.assertRaises(to_link.Unfit):
                to_link.dry_run(brain(), dict(MOVE, link=code))
            with self.subTest(code=code), self.assertRaises(to_link.Unfit):
                to_link.write(brain(), {"move": dict(MOVE, link=code), "write": []})


class Write(unittest.TestCase):
    def test_the_link_is_made_and_nothing_else(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        ended, grants = dict(b.ended), {l for l in b.links if l[2] in ("see", "change")}
        done = to_link.write(b, json.loads(json.dumps(plan)))
        self.assertEqual(set(done["written"]), {b.sid("l1"), b.sid("l6")})
        self.assertIn((b.sid("l1"), b.sid("red"), 103), b.links)
        self.assertEqual({op["op"] for ops in b.sent for op in ops}, {"link"})
        self.assertEqual(json.loads(b.records[b.sid("l1")]["body"])["book_name"], "Red")
        self.assertEqual(b.facts, {})                                     # a fact is read by all who may see the record
        self.assertEqual((b.ended, {l for l in b.links if l[2] in ("see", "change")}), (ended, grants))

    def test_a_second_run_writes_nothing(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        to_link.write(b, plan)
        before, b.sent = state(b), []
        again = to_link.write(b, plan)
        self.assertEqual((again["written"], len(again["already"]), b.sent), ([], 2, []))
        self.assertEqual(to_link.dry_run(b, MOVE)["write"], [])
        self.assertEqual(state(b), before)

    def test_the_link_can_run_from_the_target(self):
        b = brain()
        to_link.write(b, to_link.dry_run(b, dict(MOVE, dir="in")))
        self.assertIn((b.sid("red"), b.sid("l1"), 103), b.links)
        self.assertEqual(to_link.dry_run(b, dict(MOVE, dir="in"))["write"], [])

    def test_a_record_changed_since_is_left(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        b.apply([{"op": "edit", "id": b.sid("l1"), "rev": 1, "set": {"other": "x"}}])
        done = to_link.write(b, plan)
        self.assertEqual(done["written"], [b.sid("l6")])
        self.assertEqual(done["left"], [{"id": b.sid("l1"), "why": "changed since the dry run"}])
        self.assertNotIn((b.sid("l1"), b.sid("red"), 103), b.links)

    def test_a_target_that_ended_since_is_left(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        b.apply([{"op": "end", "id": b.sid("red")}])
        done = to_link.write(b, plan)
        self.assertEqual((done["written"], len(done["left"]), b.sent), ([], 2, []))

    def test_one_refused_record_holds_up_no_other(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        b.refuse = lambda ops: any(op["src"] == b.sid("l1") for op in ops)
        done = to_link.write(b, plan)
        self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([b.sid("l6")], [b.sid("l1")]))

    def test_a_record_the_brain_was_busy_for_is_left_to_be_written_again(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        real = b.write

        def busy(ops):
            if any(op["src"] == b.sid("l1") for op in ops):
                raise Refused("lock_wait", "another write stood in the way")
            return real(ops)
        b.write = busy
        done = to_link.write(b, plan)
        self.assertEqual((done["written"], [left["id"] for left in done["left"]]), ([b.sid("l6")], [b.sid("l1")]))
        self.assertIn("busy", done["left"][0]["why"])
        self.assertIn("run write again", done["left"][0]["why"])

    def test_a_second_match_that_comes_while_the_write_goes_is_seen(self):
        b = brain()
        for n in range(20):
            b.add("more%d" % n, {"kind": "Loan", "book_name": "Red"})
        plan, real = to_link.dry_run(b, MOVE), b.write

        def write(ops):
            b.add("red2", {"kind": "Book", "name": ["Crimson", "Red"]})
            return real(ops)
        with mock.patch.object(b, "write", write):
            done = to_link.write(b, plan)
        self.assertEqual((len(done["written"]), len(done["left"])), (20, 2))
        self.assertTrue(all("fits several" in left["why"] for left in done["left"]))

    def test_it_writes_in_small_batches(self):
        b = brain()
        for n in range(45):
            b.add("more%d" % n, {"kind": "Loan", "book_name": "Red"})
        done = to_link.write(b, to_link.dry_run(b, MOVE))
        self.assertEqual(len(done["written"]), 47)
        self.assertEqual([len({op["src"] for op in ops}) for ops in b.sent], [20, 20, 7])


    def test_the_file_is_not_taken_at_its_word(self):
        """a line that says what no dry run would find now is left and listed, and nothing of it is sent"""
        b = brain()
        b.add("blue", {"kind": "Book", "name": "Blue"})
        red, blue, l1, l6 = (b.sid(k) for k in ("red", "blue", "l1", "l6"))
        plan = to_link.dry_run(b, MOVE)
        plan["write"].sort(key=lambda step: step["id"] != l1)
        for turned, why in (({"links": [blue]}, "links"), ({"links": [red, blue]}, "links"), ({"links": []}, "links"),
                            ({"to": [blue], "links": [blue]}, "another record"), ({"value": "Blue"}, "changed"), ({"id": red}, "no Loan"),
                            ({"links": "x"}, "line"), ({"rev": "1"}, "line"), ({"to": None}, "line")):
            with self.subTest(turned=turned):
                b.sent = []
                done = to_link.write(b, dict(plan, write=[dict(plan["write"][0], **turned)]))
                self.assertEqual((done["written"], b.sent, len(done["left"])), ([], [], 1))
                self.assertIn(why, done["left"][0]["why"])
        for turned in ({"dir": "both"}, {"link": 2}, {"extra": 1}):
            with self.subTest(turned=turned), self.assertRaises(to_link.Unfit):
                to_link.write(b, dict(plan, move=dict(MOVE, **turned)))
        self.assertEqual(to_link.write(b, dict(plan, write=["x", plan["write"][1]]))["written"], [l6])

    def test_a_target_that_no_longer_holds_the_value_is_left(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        b.apply([{"op": "edit", "id": b.sid("red"), "rev": 1, "set": {"name": "Crimson"}}])
        self.assertEqual((len(to_link.write(b, plan)["left"]), b.sent), (2, []))

        b = brain()                                                       # and so when it changes while the write runs
        plan, real = to_link.dry_run(b, MOVE), b.ever_of_kind

        def renamed_after(kind):
            held = real(kind)
            b.apply([{"op": "edit", "id": b.sid("red"), "rev": 1, "set": {"name": "Crimson"}}])
            return held
        b.ever_of_kind = renamed_after
        done = to_link.write(b, plan)
        self.assertEqual((len(done["left"]), b.sent), (2, []))
        self.assertEqual(done["left"][0]["why"], "since the dry run: fits none")

    def test_a_second_record_of_the_same_name_since_is_left(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        b.add("red2", {"kind": "Book", "name": "Red"})
        done = to_link.write(b, plan)
        self.assertEqual((len(done["left"]), b.sent), (2, []))
        self.assertIn("several", done["left"][0]["why"])

    def test_a_brain_that_is_down_stops_it_and_it_says_where(self):
        for error in (NoAnswer("the brain answered 500"), ConnectionResetError("gone"), SystemExit("sign in again")):
            b = brain()
            for n in range(45):
                b.add("more%d" % n, {"kind": "Loan", "book_name": "Red"})
            plan = to_link.dry_run(b, MOVE)

            def write(ops, real=b.write, brain=b, error=error):
                if len(brain.sent) == 1:
                    brain.sent.append(ops)
                    raise error
                return real(ops)
            with mock.patch.object(b, "write", write):
                done = to_link.write(b, plan)
            ids = [step["id"] for step in plan["write"]]
            self.assertEqual((done["written"], done["unknown"], done["not_written"], done["left"]), (ids[:20], ids[20:40], ids[40:], []), error)
            self.assertEqual(len(b.sent), 2)                              # it does not go on asking
            self.assertTrue(done["stopped"])
            again = to_link.write(b, plan)
            self.assertEqual((again["already"], again["written"], again["stopped"]), (ids[:20], ids[20:], None))

    def test_a_read_that_fails_stops_it_too(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)

        def get(record_id):
            raise NoAnswer("the brain answered 502")
        b.get = get
        done = to_link.write(b, plan)
        self.assertEqual((done["written"], done["unknown"], len(done["not_written"]), b.sent), ([], [], 2, []))

    def test_an_answer_from_an_old_receipt_is_not_written_now(self):
        b = brain()
        plan = to_link.dry_run(b, MOVE)
        old = lambda ops: [{"replayed": True} for _ in ops]
        with mock.patch.object(b, "write", old):
            done = to_link.write(b, plan)
        self.assertEqual((done["written"], done["already"], len(done["left"])), ([], [], 2))
        self.assertIn("wrote nothing now", done["left"][0]["why"])

        def landed_and_asked_again(ops, write=b.write):                   # the first answer was lost, and the brain had written
            write(ops)
            return old(ops)
        with mock.patch.object(b, "write", landed_and_asked_again):
            done = to_link.write(b, plan)
        self.assertEqual((done["written"], len(done["already"]), done["left"]), ([], 2, []))


class Back(unittest.TestCase):
    def moved(self, **turned):
        b = brain()
        b.links.add((b.sid("l6"), b.sid("red"), 103)) if turned.pop("by_hand", False) else None
        plan = to_link.dry_run(b, dict(MOVE, **turned))
        before = state(b)
        return b, plan, written(b, to_link, plan)[1], before

    def test_the_links_go_and_the_records_are_as_they_were(self):
        for turned in ({}, {"dir": "in"}):
            with self.subTest(**turned):
                b, plan, sent, (records, links, _, _) = self.moved(**turned)
                done = to_link.back(b, plan, sent)
                self.assertEqual((len(done["undone"]), done["left"], done["stopped"]), (2, [], None))
                self.assertEqual({i: json.loads(r["body"]) for i, r in b.records.items()}, {i: json.loads(r["body"]) for i, r in records.items()})
                self.assertEqual(b.links, links)
                self.assertEqual(len(to_link.back(b, plan, sent)["nothing"]), 2)

    def test_a_link_to_a_record_that_ended_since_is_taken_out_too(self):
        for turned in ({}, {"dir": "in"}):
            with self.subTest(**turned):
                b, plan, sent, (_, links, _, _) = self.moved(**turned)
                b.apply([{"op": "end", "id": b.sid("red")}])
                self.assertEqual([l for l in b.get(b.sid("l1"))["links"] if l["kind"] == 103], [])      # no plain read shows it
                done = to_link.back(b, plan, sent)
                self.assertEqual((len(done["undone"]), done["left"], b.links), (2, [], links))

    def test_a_link_to_a_record_out_of_sight_is_listed_and_one_taken_out_needs_nothing(self):
        b, plan, sent, _ = self.moved()
        l1, l6, red, real = b.sid("l1"), b.sid("l6"), b.sid("red"), b.get

        def hidden(record_id, with_ended=False):
            record = real(record_id, with_ended)
            return None if record_id == red else record and dict(record, links=[l for l in record["links"] if l["id"] != red])
        with mock.patch.object(b, "get", hidden):
            done = to_link.back(b, plan, sent)
        self.assertEqual((done["undone"], done["nothing"], {left["id"] for left in done["left"]}), ([], [], {l1, l6}))
        self.assertTrue(all("out of your sight" in left["why"] for left in done["left"]))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(batches.report_back(done), 1)
        b.links.discard((l1, red, 103))
        done = to_link.back(b, plan, sent)
        self.assertEqual((done["undone"], done["nothing"], done["left"]), ([l6], [l1], []))

    def test_a_link_that_was_there_before_stays(self):
        b, plan, sent, _ = self.moved(by_hand=True)
        to_link.back(b, plan, sent)
        self.assertEqual({l for l in b.links if l[2] == 103}, {(b.sid("l6"), b.sid("red"), 103)})

    def test_only_what_was_sent_is_undone_and_a_new_value_stays(self):
        b, plan, sent, _ = self.moved()
        self.assertEqual(to_link.back(b, plan, ledger.Ours())["undone"], [])
        b.apply([{"op": "edit", "id": b.sid("l1"), "rev": 1, "set": {"book_name": "New"}}])
        done = to_link.back(b, plan, sent)
        self.assertEqual((set(done["undone"]), done["left"]), ({b.sid("l1"), b.sid("l6")}, []))
        self.assertEqual(json.loads(b.records[b.sid("l1")]["body"])["book_name"], "New")


if __name__ == "__main__":
    unittest.main()
