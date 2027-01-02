"""A meeting that was shown to a colleague and taken back, with the real Packages: while it is shown they get the meeting and nothing that hangs on it, and after it nothing.

`BRAIN_PACKAGES` names the folder with the Packages. Without it this is skipped."""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone

from a_new_person import PACKAGES, PAGE, Assistant, ByPerson, first_id
from core.api.connections import behind_node, described, grant
from core.api.nodes.write import write
from core.api.request.forms import Caller
from core.tests import brain

PLACES = ("/v1/find?most=100&order=new", "/v1/find?words=heron", "/v1/people", "/v1/waiting", "/v1/rights", "/v1/changes")


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class ASharedMeeting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = cls.enterClassContext(brain.whole("a_shared_meeting"))
        ByPerson(here.sign_in("Dana")).puts_in(PACKAGES)
        cls.anna, cls.boris = here.sign_in("Anna"), here.sign_in("Boris")
        [group] = cls.done(cls.anna, {"op": "make", "body": {"kind": "Group", "name": "Acme"}})
        cls.group = group["id"]
        cls.done(cls.anna, {"op": "invite", "group": group["id"], "who": brain.address_of("Boris")})
        cls.done(cls.boris, {"op": "accept", "node": group["id"]})

        cls.company, person = cls.presses("add_company", name="Oakfield", domain="oakfield.example", picture="none", not_these=[]), cls.presses("add_person", name="Mira Example", email="mira@oakfield.example", picture="none")
        cls.meeting = cls.anna.makes(kind="Meeting", title="The heron meeting", status="completed", started_at="2026-12-30T10:00:00Z")
        cls.done(cls.anna, {"op": "link", "src": cls.meeting, "dst": cls.company, "kind": "about"})
        cls.hanging = {
            "a moment": cls.presses("tell_moment", meeting=cls.meeting, said_by=person, act="decided", text="The heron flies to [[Oakfield|%s]]" % cls.company, said_at=5),
            "a promise": cls.presses("make_action", meeting=cls.meeting, title="Feed the heron", owner=person, said_at=9, stage="waiting"),
            "a page made from it": cls.presses("new_page", name="The heron page", html=PAGE, asks={})}
        cls.agent = Assistant(cls.boris)

    @staticmethod
    def done(person, *ops):
        answer = person.write(*ops)
        if answer.status != 200: raise AssertionError((person.name, answer))
        return answer.body["results"]

    @classmethod
    def presses(cls, tool, **inputs):
        said = cls.anna.ask("POST", "/v1/tool", {"name": tool, "inputs": inputs})
        if said.status != 200: raise AssertionError((tool, said.body))
        return first_id(said.body["results"])

    def boris_gets(self):
        """-> which of Anna's things are named to Boris or to his agent, by any way"""
        ways = [self.boris.ask("GET", place).body for place in (*PLACES, "/v1/walk?node=%s&kind=about&way=in&depth=3" % self.company)]
        ways += [self.agent.calls("find", most=100, order="new"), self.agent.calls("walk", node=self.company, kind="about", way="in")]
        said = json.dumps(ways)
        for name, id in {"the meeting": self.meeting, **self.hanging}.items():
            opened = {self.boris.reads(id).status, self.boris.ask("GET", "/v1/bytes/" + id).status}
            yield name, id in said or 200 in opened or "reason" not in self.agent.calls("open", node=id)

    def test_shown_and_taken_back(self):
        nothing = dict.fromkeys(["the meeting", *self.hanging], False)
        show = {"op": "link", "src": self.meeting, "dst": self.group, "kind": "lies_in"}
        self.assertEqual(dict(self.boris_gets()), nothing)
        self.done(self.anna, show)
        self.assertEqual(dict(self.boris_gets()), {**nothing, "the meeting": True})
        place = self.boris.ask("GET", "/v1/changes").body["place"]
        self.done(self.anna, {**show, "op": "unlink"})
        rev = self.anna.reads(self.meeting).body["rev"]
        self.assertEqual(self.anna.ask("PUT", "/v1/node/" + self.meeting, {"rev": rev, "change": {"fields": {"title": "The heron meeting, put right"}}}).status, 200)
        self.assertEqual(dict(self.boris_gets()), nothing)
        self.assertNotIn("heron", json.dumps(self.boris.ask("GET", "/v1/changes?place=" + place).body))

    def test_what_else_is_tied_to_a_person_or_a_meeting_does_not_hide_where_its_words_are(self):
        """As many of them as somebody likes: a busy person is found all the same, and so is the one Transcript of a long meeting."""
        me = Caller(self.anna.account, "browser")
        declared, there = described.first_declared(), described.by_name(me, "vexa-meetings")
        given = grant.give(me, there.id, (datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        automation = Caller(declared.automation, "automation", automation={"automation": declared.automation, "rev": 1, "item": "1", "depth": 1}, acts_for=self.anna.account, grant=given["id"])
        files = lambda body, about: write(automation, [{"op": "make", "as": "n", "body": body}, {"op": "link", "src": "$n", "dst": about, "kind": "about"}])["results"][0]["id"]
        files({"kind": "VexaUser", "vexa_user": "77", "person": self.anna.account}, self.anna.account)
        words = files({"kind": "Transcript", "number": 5, "vexa_user": "77", "connection": "vexa-meetings"}, self.meeting)
        for about in (self.anna.account, self.meeting):
            for _ in range(3): self.done(self.anna, *[op for n in range(20) for op in ({"op": "make", "as": "n%d" % n, "body": {"kind": "Note", "title": "one more"}},
                                                                                      {"op": "link", "src": "$n%d" % n, "dst": about, "kind": "about"})])
        self.assertEqual(behind_node._user_of(me, self.anna.account, there.id), "77")
        self.assertEqual(behind_node._where_it_is(me, self.meeting, "transcript.by_id")["id"], words)


if __name__ == "__main__": unittest.main()
