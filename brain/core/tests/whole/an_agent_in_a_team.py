"""Nora and Boris work in one team, and Nora's own agent does a job of hers as a real one does: it takes the job, asks for whom it is here, looks around, and writes what it found into the
CRM of the team, where Boris reads it. BRAIN_PACKAGES names the folder where the Packages lie; without it there is nothing to try."""

import json
import os
import unittest
import urllib.parse
from unittest import mock

from a_new_person import PACKAGES, Assistant, ByPerson, first_id, job_of

from core.api.signin import admit
from core.tests import brain


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class AnAgentInATeam(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = cls.here = cls.enterClassContext(brain.whole("an_agent_in_a_team"))
        cls.dana, cls.nora, cls.boris = (here.sign_in(name) for name in ("Dana", "Nora", "Boris"))
        ByPerson(cls.dana).puts_in(PACKAGES)
        made = cls.nora.write({"op": "make", "as": "team", "body": {"kind": "Group", "name": "Team"}})
        cls.team = made.body["results"][0]["id"]
        for answer in (cls.nora.write({"op": "invite", "group": cls.team, "who": brain.address_of("Boris"), "gives": "change"}), cls.boris.write({"op": "accept", "node": cls.team})):
            if answer.status != 200: raise AssertionError(answer.body)

    def begins(self, person):
        """a job of this person, taken by their own agent in a chat -> (the agent, what it calls a Tool with)"""
        company = self.done(person.ask("POST", "/v1/tool", {"name": "add_company", "inputs": {"name": "Oakfield", "domain": "oakfield.example", "picture": "none", "not_these": []}}).body)[0]
        job = job_of(person, person.ask("POST", "/v1/tool", {"name": "research", "inputs": {"about": company}}).body["results"])
        person.ask("POST", "/v1/tool", {"name": "give_to_my_agent", "inputs": {"job": job, "rev": 1}})
        agent = Assistant(person)
        agent.calls("open", node=job)
        self.done(agent.calls("took_job", taken_by="Assistant", open_rev=person.reads(job).body["rev"]))
        return agent, company

    def done(self, said):
        self.assertIn("results", said, said)
        return [made for made in map(first_id, said["results"]) if made]

    def looks_around(self, agent):
        """as every agent begins, at a job too"""
        agent.calls("whoami")
        agent.asks("initialize")
        for kind in ("Group", "User", "Connection"): agent.calls("find", kind=kind)

    def test_what_it_found_goes_to_the_team(self):
        for person, other, name in ((self.nora, self.boris, "Larkfield"), (self.boris, self.nora, "Pinemoor")):         # who keeps the team, and who is only in it
            with self.subTest(person.name):
                agent, _ = self.begins(person)
                self.looks_around(agent)
                found = self.done(agent.calls("add_company", name=name, domain="%s.example" % name.lower(), picture="none", not_these=[]))[0]
                self.assertEqual(other.reads(found).status, 200)

    def test_who_came_by_an_invitation_is_named_as_anybody_else(self):
        self.assertEqual(self.nora.write({"op": "invite", "group": self.team, "who": brain.address_of("Carl")}).status, 200)
        with mock.patch.object(admit, "admitted", lambda host, way, trusted, brought: way._replace(brought=True)): carl = self.here.sign_in("Carl")      # no list lets them in
        self.assertEqual(carl.write({"op": "accept", "node": self.team}).status, 200)
        does = lambda tool, **inputs: self.done(self.nora.ask("POST", "/v1/tool", {"name": tool, "inputs": inputs}).body)
        company = does("add_company", name="Elmfield", domain="elmfield.example", picture="none", not_these=[])[0]
        deal = does("add_deal", name="Team plan", company=company)[0]
        does("set_deal_owner", deal=deal, owner=carl.account)

    def test_a_deal_goes_from_one_to_the_other(self):
        """by a press, and by the agent of whoever has it. Whoever sees the deal reads whose it is, and it is one person's at a time"""
        asked = urllib.parse.quote(json.dumps({"pieces": ["links"], "links": {"kinds": ["User"], "fields": ["name"]}}))

        def owners(person, of):
            read = person.ask("GET", "/v1/node/%s?wants=%s" % (of, asked))
            self.assertEqual(read.status, 200, read.body)
            return [(link["id"], bool(link.get("body", {}).get("name"))) for link in read.body["links"] if link["way"] == "out"]

        agent, company = self.begins(self.nora)
        self.looks_around(agent)
        deal = self.done(agent.calls("add_deal", company=company, name="First year"))[0]
        for owner in (self.boris, self.nora):
            with self.subTest("the agent gives it to", owner=owner.name):
                self.done(agent.calls("set_deal_owner", deal=deal, owner=owner.account))
                for person in (self.nora, self.boris): self.assertEqual(owners(person, deal), [(owner.account, True)], person.name)
        for person, owner in ((self.nora, self.boris), (self.boris, self.nora), (self.boris, self.boris)):
            with self.subTest("by a press of", person=person.name, owner=owner.name):
                self.done(person.ask("POST", "/v1/tool", {"name": "set_deal_owner", "inputs": {"deal": deal, "owner": owner.account}}).body)
                for one in (self.nora, self.boris): self.assertEqual(owners(one, deal), [(owner.account, True)], one.name)
        self.assertEqual(self.nora.reads(self.boris.account).status, 200)       # an Account is seen where it was given a Right (core/sql/access): here in their team
        # nobody names somebody they share no Group with
        self.assertNotIn("results", self.nora.ask("POST", "/v1/tool", {"name": "set_deal_owner", "inputs": {"deal": deal, "owner": self.dana.account}}).body)
        self.assertEqual(owners(self.nora, deal), [(self.boris.account, True)])
        # somebody from outside, in a Group where this one deal is shared, is told nothing of its owner: a link is listed to who sees its other end
        eve = self.here.sign_in("Eve")
        shared = self.nora.write({"op": "make", "as": "few", "body": {"kind": "Group", "name": "Few"}}, {"op": "link", "src": deal, "dst": "$few", "kind": "lies_in"})
        few = shared.body["results"][0]["id"]
        for answer in (self.nora.write({"op": "invite", "group": few, "who": brain.address_of("Eve")}), eve.write({"op": "accept", "node": few})):
            self.assertEqual(answer.status, 200, answer.body)
        self.assertEqual(owners(eve, deal), [])
        self.assertEqual(eve.reads(self.boris.account).status, 404)
        self.assertEqual(eve.ask("GET", "/v1/people?ids=" + self.boris.account).body["people"], [])
        self.assertEqual(eve.ask("GET", "/v1/walk?node=%s&kind=see&way=in" % self.boris.account).status, 404)
        self.assertEqual(eve.ask("GET", "/v1/walk?node=%s&kind=held_by" % deal).body["nodes"], [])
        self.assertNotIn(self.boris.account, [one["id"] for one in eve.ask("GET", "/v1/find?kind=User").body["nodes"]])


if __name__ == "__main__": unittest.main()
