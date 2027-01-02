"""Many people and two copies of the API at one time: nothing that was answered is lost, nothing is done twice, and whoever cannot be served hears that they may
ask again. How fast it is, `shared/load` measures."""

import random
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from core.tests import brain
from shared import postgres

PEOPLE, TURNS, COPIES = 24, 8, 2
LATER = {429, 503}          # too much of one person at one time, or somebody else is at it: asked again it goes through. Nothing was done
SECONDS = 240               # for one test. A write that waits for ever is a fault too


class ManyAtOnce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.here = cls.enterClassContext(brain.whole("many", COPIES))
        cls.people = [cls.here.sign_in("Person%d" % number) for number in range(PEOPLE)]
        cls.anna = cls.people[0]
        made = cls.anna.write({"op": "make", "as": "all", "body": {"kind": "Group", "name": "Everybody here"}},
                              {"op": "make", "in": "$all", "body": {"kind": "Note", "title": "a number", "number": 0}})
        if made.status != 200: raise AssertionError(made)
        group, cls.of_all = (one["id"] for one in made.body["results"])
        for person in cls.people[1:]:
            asked = cls.anna.write({"op": "invite", "group": group, "who": brain.address_of(person.name), "gives": "change"})
            said = person.write({"op": "accept", "node": group})
            if (asked.status, said.status) != (200, 200): raise AssertionError((asked, said))

    def tearDown(self):
        """Whatever was written: all that is made from other rows is as those say, and each change has a number of its own."""
        self.assertEqual([row for row in self.here.owner.execute("SELECT * FROM core_check_made()") if row[1]], [])
        self.assertEqual(self.here.owner.execute("SELECT number, count(*) FROM change WHERE number IS NOT NULL GROUP BY number HAVING count(*) > 1").fetchall(), [])

    def at_once(self, do, *each):
        """do(number, one of each) for all of them, begun together. -> what each gave"""
        with ThreadPoolExecutor(len(each[0])) as pool: return list(pool.map(do, range(len(each[0])), *each, timeout=SECONDS))

    def test_nobody_writes_over_another(self):
        """All count in one Node. The number at the end is how often somebody was told that it was written."""
        id = self.of_all
        place = self.anna.ask("GET", "/v1/changes?nodes=" + id).body["place"]

        def count(number, person):
            copy, read = number % COPIES, person.reads(id, number % COPIES).body
            for _ in range(TURNS):
                while True:
                    answer = person.ask("PUT", "/v1/node/" + id, {"rev": read["rev"], "change": {"fields": {"number": read["body"]["number"] + 1}}}, copy)
                    self.assertIn((answer.status, answer.why), ((200, None), (409, "changed"), (503, "busy")))
                    read = person.reads(id, copy).body
                    if answer.status == 200: break
                    time.sleep(random.uniform(0, 0.05))

        self.at_once(count, self.people)
        last = self.anna.reads(id).body
        self.assertEqual((last["body"]["number"], last["rev"]), (PEOPLE * TURNS, PEOPLE * TURNS + 1))
        for rev in range(1, last["rev"]): self.assertEqual(self.anna.ask("GET", "/v1/node/%s/rev/%d" % (id, rev)).body["body"]["number"], rev - 1)
        self.assertEqual(self.told_of(id, place, PEOPLE * TURNS), list(range(2, last["rev"] + 1)))

    def told_of(self, id, place, many):
        """The numbers of the texts that somebody hears of who listens from `place` on. Each comes once and in order, whichever copy they ask."""
        heard, until = [], time.monotonic() + 60
        while len(heard) < many and time.monotonic() < until:
            came = self.anna.ask("GET", "/v1/changes?seconds=5&nodes=%s&place=%s" % (id, place), copy=len(heard) % COPIES).body
            heard, place = heard + [one["body"]["rev"] for one in came["changes"] if one["body"]["op"] == "node.edit"], came["place"]
        return heard

    def test_one_request_sent_many_times_is_done_once(self):
        ask = {"body": {"kind": "Note", "title": "only one"}, "request": "sent-by-every-window"}
        came = self.at_once(lambda number, _: self.anna.ask("POST", "/v1/node", ask, number % COPIES), self.people)
        self.assertEqual({answer.status for answer in came} - {200, 201} - LATER, set())
        self.assertEqual(len({answer.body["results"][0]["id"] for answer in came if answer.status not in LATER}), 1)
        self.assertEqual(self.here.owner.execute("SELECT count(*) FROM node WHERE body LIKE '%only one%'").fetchone(), (1,))

    def test_one_name_leads_to_one_node(self):
        ask = {"body": {"kind": "Note", "title": "of that name"}, "key": "notes:one"}
        came = self.at_once(lambda number, _: self.anna.ask("POST", "/v1/node", ask, number % COPIES), self.people)
        self.assertEqual({answer.status for answer in came} - {200, 201} - LATER, set())
        self.assertEqual(len({answer.body["results"][0]["id"] for answer in came if answer.status < 300}), 1)
        self.assertEqual(self.here.owner.execute("SELECT count(*) FROM node WHERE body LIKE '%of that name%'").fetchone(), (1,))

    def test_what_is_shared_in_every_order_waits_for_no_other_for_ever(self):
        """Anna shares the same six Nodes in a Group of each, and takes them out again, all at once."""
        nodes = [self.anna.makes(title="one of six") for _ in range(6)]
        groups = [self.anna.write({"op": "make", "body": {"kind": "Group", "name": "of one"}}).body["results"][0]["id"] for _ in self.people[1:]]
        for group, person in zip(groups, self.people[1:], strict=True):
            for by, op in ((self.anna, {"op": "invite", "group": group, "who": brain.address_of(person.name)}), (person, {"op": "accept", "node": group})):
                answer = by.write(op)
                self.assertEqual(answer.status, 200, answer)

        def share(number, person, group):
            there = False
            for _ in range(TURNS):
                asked = [{"op": "unlink" if there else "link", "src": id, "dst": group, "kind": "lies_in"} for id in random.sample(nodes, len(nodes))]
                answer = self.anna.write(*asked, copy=number % COPIES)
                self.assertIn(answer.status, {200} | LATER, answer)
                if answer.status == 200: there = not there
                self.assertEqual({person.reads(id, number % COPIES).status for id in nodes}, {200 if there else 404})       # all six, or none of them

        self.at_once(share, self.people[1:], groups)

    def test_what_a_keeper_sets_counts_in_every_copy(self):
        """Within the seconds that the answer names. The other copy had the old value a moment ago."""
        keeper = self.here.sign_in(brain.KEEPER)
        def asks(): return self.anna.ask("GET", "/v1/find?kind=Note&most=900", copy=1).status
        for value, status in ((500, 400), (1000, 200)):
            self.assertNotEqual(asks(), status)
            given = keeper.ask("POST", "/v1/setting", {"key": "page_most", "value": value})
            began = time.monotonic()
            self.assertEqual(given.status, 200, given.body)
            while asks() != status:
                self.assertLess(time.monotonic() - began, given.body["counts_within_seconds"])
                time.sleep(0.05)
            print("a Setting counted in the other copy after %.2f s" % (time.monotonic() - began), file=sys.stderr)

    def test_whoever_waits_too_long_hears_it(self):
        id = self.anna.makes(title="held")
        change = {"rev": 1, "change": {"fields": {"title": "changed"}}}
        with postgres.connect(dbname=self.here.database) as other, other.transaction():
            other.execute("SELECT 1 FROM node WHERE id = %s FOR UPDATE", (id,))
            answer = self.anna.ask("PUT", "/v1/node/" + id, change)
            self.assertEqual((answer.status, answer.why), (503, "busy"))
            self.assertEqual(self.anna.reads(id).status, 200)                # who only reads waits for nobody
        self.assertEqual(self.anna.ask("PUT", "/v1/node/" + id, change).status, 200)


if __name__ == "__main__": unittest.main()
