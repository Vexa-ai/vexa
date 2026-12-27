"""The mover for values that become a record of their own, on a real core (packages/tests/fresh_brain.py): the record, where it is filed,
who sees it, the way back.

    python3 installer/pkg/tests/to_record_real_core_test.py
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
from pkg.schema import to_record                                         # noqa: E402
from pkg.schema.records import body_of                                   # noqa: E402

LINK = 179


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class ToRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.priya, cls.tom = Person(cls.server, "priya"), Person(cls.server, "tom")

    def setUp(self):
        mark = uuid.uuid4().hex[:8]                                       # of this test alone: the brain is one for all tests
        self.move = {"type": "Shop" + mark, "field": "website", "make": "Page" + mark, "as": "url", "with": {}, "set": {"category": "website"},
                     "holds": "web", "link": LINK, "dir": "out", "into": None}

    def brain(self, person):
        return to_record.records_for(person.http, self.move)

    def shop(self, folder, url):
        shop = self.priya.made(kind=self.move["type"], website=url)
        self.priya.write({"op": "link", "src": shop, "dst": folder, "kind": "in"})
        return shop

    def ends(self, person, shop):
        return {l["id"] for l in person.read(shop)["links"] if l["kind"] == LINK}

    def test_made_once_linked_and_found_again_after_the_way_back(self):
        priya = self.priya
        folder = priya.made(kind="Folder", name="ours")
        one, two = (self.shop(folder, "https://a.example") for _ in range(2))
        plan = json.loads(json.dumps(to_record.dry_run(self.brain(priya), self.move)))
        self.assertEqual({s["id"] for s in plan["write"]}, {one, two})
        done, sent = written(self.brain(priya), to_record, plan)
        self.assertEqual((set(done["written"]), done["left"], done["stopped"]), ({one, two}, [], None))
        (page,) = self.ends(priya, one)
        self.assertEqual(self.ends(priya, two), {page})
        self.assertEqual(body_of(priya.read(page)), {"kind": self.move["make"], "url": "https://a.example", "category": "website"})
        self.assertEqual(set(to_record.write(self.brain(priya), plan)["already"]), {one, two})
        self.assertEqual(set(to_record.back(self.brain(priya), plan, sent)["undone"]), {one, two})
        self.assertEqual((self.ends(priya, one), body_of(priya.read(one))["website"]), (set(), "https://a.example"))
        self.assertEqual({s["there"] for s in to_record.dry_run(self.brain(priya), self.move)["write"]}, {page})

    def test_whoever_sees_the_folder_sees_the_new_record_and_nobody_else(self):
        priya, tom = self.priya, self.tom
        shared, private = priya.made(kind="Folder", name="shared"), priya.made(kind="Folder", name="private")
        priya.write({"op": "link", "src": tom.id, "dst": shared, "kind": "see"})
        seen, hidden = self.shop(shared, "https://seen.example"), self.shop(private, "https://hidden.example")
        self.assertEqual((body_of(tom.read(seen))["website"], tom.read(hidden)), ("https://seen.example", None))
        done = to_record.write(self.brain(priya), to_record.dry_run(self.brain(priya), self.move))
        self.assertEqual(set(done["written"]), {seen, hidden})
        (page,), (secret,) = self.ends(priya, seen), self.ends(priya, hidden)
        self.assertEqual((body_of(tom.read(page))["url"], self.ends(tom, seen)), ("https://seen.example", {page}))
        self.assertEqual((tom.read(secret), tom.read(hidden)), (None, None))


if __name__ == "__main__":
    unittest.main()
