"""From a request to the row and back, on an empty Brain: the cases of a real day. The API runs as it does at work, and everybody comes through edge's door."""

import json
import unittest
import uuid

from core.api.connections import broker_right
from core.tests import brain

NOTE = {"kind": "Note", "title": "What we agreed", "text": "The heron stands on Tuesday"}


class ADay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.here = cls.enterClassContext(brain.whole("a_day"))
        cls.anna, cls.boris, cls.eve = (cls.here.sign_in(name) for name in ("Anna", "Boris", "Eve"))

    def row(self, id): return self.here.owner.execute("SELECT body::text, rev, owner::text, by::text, ended FROM node WHERE id = %s", (id,)).fetchone()

    def answered(self, answer, status, why=None): self.assertEqual((answer.status, answer.why), (status, why), answer.body)

    def test_a_text_comes_back_as_it_was_written(self):
        id = self.anna.makes(**NOTE)
        body, rev, owner, by, ended = self.row(id)
        self.assertEqual((json.loads(body), rev, owner, by, ended), (NOTE, 1, self.anna.account, self.anna.account, None))
        read = self.anna.reads(id)
        self.answered(read, 200)
        self.assertEqual((read.body["body"], read.body["rev"], read.body["may_change"]), (NOTE, 1, True))
        [(op, writer)] = self.here.owner.execute("SELECT body->>'op', by::text FROM fact WHERE node = %s AND body->>'op' = 'node.create'", (id,)).fetchall()
        self.assertEqual((op, writer), ("node.create", self.anna.account))

    def a_group(self, name, *ops):
        """Anna makes a Group, and whoever makes one keeps it -> its id"""
        made = self.anna.write({"op": "make", "as": "group", "body": {"kind": "Group", "name": name}}, *ops)
        self.answered(made, 200)
        return made.body["results"][0]["id"]

    def test_somebody_is_asked_in_by_an_address_and_taken_out_again(self):
        id = self.anna.makes(**NOTE)
        group = self.a_group("Readers", {"op": "link", "src": id, "dst": "$group", "kind": "lies_in"})
        self.answered(self.eve.reads(id), 404, "not_found")
        self.answered(self.anna.write({"op": "invite", "group": group, "who": brain.address_of("Eve")}), 200)
        self.answered(self.eve.reads(id), 404, "not_found")                                        # Eve does not know Anna, and has not said yes
        [waits] = self.eve.ask("GET", "/v1/waiting").body["waiting"]
        self.assertEqual((waits["node"], waits["gives"], waits["by"]["id"]), (group, "see", self.anna.account))
        self.answered(self.eve.write({"op": "accept", "node": group}), 200)
        seen = self.eve.reads(id)
        self.answered(seen, 200)
        self.assertEqual((seen.body["body"], seen.body["may_change"]), (NOTE, False))
        self.answered(self.eve.ask("PUT", "/v1/node/" + id, {"rev": 1, "change": {"fields": {"title": "Mine"}}}), 403, "not_allowed")
        given = {"src": self.eve.account, "dst": group}
        self.answered(self.anna.write({"op": "link", **given, "kind": "change"}, {"op": "unlink", **given, "kind": "see"}), 200)      # the page of a Group says both in one write
        self.assertTrue(self.eve.reads(id).body["may_change"])
        self.answered(self.anna.write({"op": "link", **given, "kind": "see"}), 200)                 # and with no word of the old one it goes too
        self.assertFalse(self.eve.reads(id).body["may_change"])
        self.answered(self.anna.write({"op": "unlink", "src": self.eve.account, "dst": group, "kind": "see"}), 200)
        self.answered(self.eve.reads(id), 404, "not_found")
        self.assertEqual(self.row(id)[1], 1)

    def test_a_group_is_made_joined_and_left(self):
        group = self.a_group("Acme")
        made = self.anna.write({"op": "make", "in": group, "body": NOTE})
        self.answered(made, 200)
        id = made.body["results"][0]["id"]
        self.answered(self.boris.write({"op": "accept", "node": group}), 404, "not_found")          # nobody asked him in
        self.answered(self.anna.write({"op": "invite", "group": group, "who": brain.address_of("Boris"), "gives": "change"}), 200)
        self.answered(self.boris.reads(id), 404, "not_found")                                       # he was asked, and has not agreed
        self.answered(self.boris.write({"op": "accept", "node": group}), 200)
        self.answered(self.boris.reads(id), 200)
        [his] = [one for one in self.boris.ask("GET", "/v1/whoami").body["groups"] if one["id"] == group]
        self.assertEqual((his["name"], his["body"], his["keeper"]), ("Acme", {"kind": "Group", "name": "Acme"}, False))      # whoever has a Right in a Group sees the Group
        self.answered(self.boris.reads(group), 200)
        self.assertEqual(broker_right.groups_to_share_with(self.boris.account), [(group, "Acme")])    # he may change what is there, so he may share a key of his own with it
        self.answered(self.boris.write({"op": "leave", "group": group}), 200)
        self.answered(self.boris.reads(id), 404, "not_found")
        self.assertNotIn(group, [one["id"] for one in self.boris.ask("GET", "/v1/whoami").body["groups"]])

    def test_all_of_a_write_or_none_of_it(self):
        before = self.here.owner.execute("SELECT count(*) FROM node").fetchone()
        no = self.anna.write({"op": "make", "body": NOTE, "as": "note"}, {"op": "end", "id": str(uuid.uuid4())})
        self.answered(no, 404, "not_found")
        self.assertEqual(self.here.owner.execute("SELECT count(*) FROM node").fetchone(), before)

    def test_a_file(self):
        content = bytes(range(256)) * 40
        put = self.anna.ask("POST", "/v1/bytes", content, Content_Type="application/x-made-up")
        self.answered(put, 201)
        got = self.anna.ask("GET", "/v1/bytes/" + put.body["id"])
        self.assertEqual((got.status, got.body), (200, content))
        self.assertIn("attachment", got.headers["content-disposition"])         # what it says it is never runs as a page of ours
        self.answered(self.eve.ask("GET", "/v1/bytes/" + put.body["id"]), 404, "not_found")

    def test_it_is_found_by_its_words_by_whoever_sees_it(self):
        id = self.boris.makes(kind="Note", title="A bittern in the reeds")
        found = lambda who: [node["id"] for node in who.ask("GET", "/v1/find?words=bittern").body["nodes"]]
        self.assertEqual((found(self.boris), found(self.eve)), ([id], []))

    def test_what_is_new_is_told_to_whoever_waits_for_it(self):
        id = self.anna.makes(**NOTE)
        place = self.anna.ask("GET", "/v1/changes?nodes=" + id).body["place"]          # a place goes on with the question it came from
        self.answered(self.anna.ask("PUT", "/v1/node/" + id, {"rev": 1, "change": {"fields": {"title": "New"}}}), 200)
        heard = []                                                          # that it was made may come too, if it had no number yet when the place was given
        while "node.edit" not in heard:
            came = self.anna.ask("GET", "/v1/changes?seconds=20&nodes=%s&place=%s" % (id, place))
            self.answered(came, 200)
            self.assertEqual({one["node"] for one in came.body["changes"]}, {id})
            heard, place = heard + [one["body"]["op"] for one in came.body["changes"]], came.body["place"]
        self.assertEqual((heard[-1], heard.count("node.edit")), ("node.edit", 1))

    def test_what_is_ended_is_gone_and_can_be_brought_back(self):
        id = self.anna.makes(**NOTE)
        self.answered(self.anna.write({"op": "end", "id": id}), 200)
        self.assertIsNotNone(self.row(id)[4])
        self.assertTrue(self.anna.reads(id).body["ended"])
        self.answered(self.anna.write({"op": "bring_back", "id": id}), 200)
        self.assertEqual((self.row(id)[4], json.loads(self.row(id)[0])), (None, NOTE))

    def test_a_login_that_was_ended_opens_nothing(self):
        again = self.here.sign_in("Anna")
        self.assertEqual(again.account, self.anna.account)
        self.assertEqual(again.ask("GET", "/v1/whoami").body["account"]["id"], self.anna.account)
        self.assertLess(again.ask("POST", "/api/auth/signout").status, 400)
        self.answered(again.ask("GET", "/v1/whoami"), 401, "sign_in")
        self.answered(self.anna.ask("GET", "/v1/whoami"), 200)              # her other browser is still signed in

    def test_what_was_answered_is_there_when_the_process_dies(self):
        with brain.whole("a_bad_day") as here:
            carl = here.sign_in("Carl")
            id = carl.makes(**NOTE)
            here.kill(0)
            here.begin_again(0)
            read = carl.reads(id)
            self.answered(read, 200)                                        # and the login still opens: nothing of it was in the process
            self.assertEqual(read.body["body"], NOTE)


if __name__ == "__main__": unittest.main()
