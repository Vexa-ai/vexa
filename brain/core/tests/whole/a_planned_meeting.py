"""A meeting out of a calendar, with a bot in it, comes to its end, and what came of it is written: by an agent beside the Brain, which the Brain pays for, and by the
person's own agent, which nobody pays for here. Nothing of it is seen by anybody else. The Brain and the Packages are real; that agent, the Broker, the model, the
calendar and the service of the bots are stand-ins. BRAIN_PACKAGES names the folder with the Packages."""

import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone

from a_new_person import PACKAGES, Assistant, first_id
from who_pays import THE_KEY, with_an_agent

from core.api.connections import events, grant
from core.api.nodes.settings import set_setting, values
from core.api.nodes.write import write
from core.api.request.forms import BROKER, Caller
from core.api.runs import schedule
from core.api.runs.load import automations
from core.tests import brain
from shared.stand.model import answer
from shared.stand.service import StandInBroker, StandInService

WHO_COMES, WHAT_CAME = "Say who is coming", "Take notes"
JOBS = (WHO_COMES, WHAT_CAME)
SAID, IN_SHORT = "They begin with the heron line, for one month.", "They begin on Monday"
THERE = {"nora": 71, "boris": 72}                           # who they are at the service of the bots


def at(minutes): return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Model:
    """It does each job as a good one would, one Tool after another. does: {the title of a job: what gives its next call, (Tool, inputs), or its words}."""

    def __init__(self): self.does, self.at = {}, {}

    def ask_model(self, messages, tools):
        title = next((title for title in self.does if '"title": "%s"' % title in json.dumps(messages, ensure_ascii=False).replace('\\"', '"')), None)
        calls, nth = self.does.get(title, []), self.at.get(title, 0)
        self.at[title] = nth + 1
        if nth >= len(calls): return answer({"says": "It is written."})
        said = calls[nth]()
        return answer({"says": said} if isinstance(said, str) else {"calls": said[0], "inputs": said[1]})


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class APlannedMeeting(unittest.TestCase):
    def setUp(self):
        self.calendar, self.bots, self.model = StandInService({}), StandInService({}), Model()
        broker = StandInBroker({"google-calendar": self.calendar, "vexa-meetings": self.bots}, self.model)
        here, dana = with_an_agent(self, "a_planned_meeting", broker)
        set_setting(dana, "paying_key", THE_KEY)
        self.here = here
        self.nora, self.boris = here.sign_in("Nora"), here.sign_in("Boris")
        self.connections = {name: id for name, id in here.owner.execute(
            "SELECT body::json->>'name', id::text FROM node WHERE kind = 'Connection' AND ended IS NULL").fetchall()}

    # ---- what the two services do

    def connects(self, person, name, account):
        """as when they came back from the service: they said yes, and the Broker has the key"""
        given = grant.give(Caller(person.account, "browser"), self.connections[name], at(60 * 24 * 30))
        broker = Caller(BROKER, "connection", acts_for=person.account, grant=given["id"])
        write(broker, [{"op": "add_fact", "node": given["id"], "source": "broker:" + name, "body": {"kind": "grant", "state": "active"}}])
        self.tells(name, "connect:" + given["id"], {"event_type": "grant.connected", "person": person.account, "grant": given["id"], "account": account, "at": at(0)})

    def tells(self, name, number, what):
        events.came({"node": self.connections[name], "source": "broker:" + name,
                                                   "body": {"kind": "hook", "connection": name, "event_id": number, "body": what}})

    def bot_says(self, person, status, **more):
        number = THERE[person.name.lower()]
        self.tells("vexa-meetings", "%d-%s" % (number, status), {"event_type": "meeting.status_change", "created_at": at(0), "data": {"meeting": {
            "id": 1000 + number, "user_id": number, "platform": "google_meet", "native_meeting_id": "abc-defg-" + person.name.lower(), "status": status,
            "created_at": self.began, "start_time": self.began, **more}}})

    # ---- what is there

    def nodes(self, person, kind): return person.ask("GET", "/v1/find?most=100&order=new&kind=" + kind).body["nodes"]
    def job(self, person, title): return next((node for node in self.nodes(person, "AgentJob") if node["body"]["title"] == title), None)

    def until(self, find, what):
        end = time.monotonic() + 60
        while time.monotonic() < end:
            found = find()
            if found: return found
            time.sleep(0.2)
        self.fail(what)

    def is_planned(self, person):
        """Their calendar is connected, and what stands in it plans a meeting. -> its id"""
        name = person.name.lower()
        self.calendar.answers = {"calendar.watch": {"id": "a", "expiration": "1"}, "calendar.events": {"items": [{
            "id": "event" + name, "status": "confirmed", "updated": at(-60), "summary": "The heron line", "start": {"dateTime": at(1)}, "end": {"dateTime": at(31)},
            "attendees": [{"email": brain.address_of(name), "self": True, "responseStatus": "accepted"}, {"email": "mira@oakfield.example", "displayName": "Mira Example"}],
            "conferenceData": {"conferenceId": "abc-defg-" + name, "entryPoints": [{"uri": "https://meet.google.com/abc-defg-" + name}]}}]}}
        self.bots.answers = {"bots": {"meetings": []}, "webhook.get": {}, "webhook.set": {"webhook_url": "https://brain.example/hook"},
                             "bot.start": {"id": 1000 + THERE[name], "status": "requested", "native_meeting_id": "abc-defg-" + name},
                             "transcript.there": {"id": 1000 + THERE[name], "platform": "google_meet", "native_meeting_id": "abc-defg-" + name},
                             "transcript.by_id": {"segments": [{"segment_id": "1", "speaker": "Mira Example", "text": "We take the heron line.", "start": 1.0, "end": 3.0, "completed": True}]}}
        self.connects(person, "vexa-meetings", THERE[name])
        self.connects(person, "google-calendar", brain.address_of(name))
        meeting = self.until(lambda: self.nodes(person, "Meeting"), "nothing is planned")[0]["id"]
        self.until(lambda: (self.job(person, WHO_COMES) or {"body": {}})["body"].get("asked"), "nobody is asked who is coming")
        return meeting

    def is_over(self, person):
        self.until(lambda: any(said["call"] == "bot.start" for said in self.bots.asked), "no bot was sent")
        self.began = at(0)
        self.bot_says(person, "active")
        self.until(lambda: any(person.reads(node["id"]).body["body"].get("status") == "active" for node in self.nodes(person, "Meeting")), "the meeting did not begin")
        self.bot_says(person, "completed", end_time=at(0))
        self.until(lambda: (self.job(person, WHAT_CAME) or {"body": {}})["body"].get("asked"), "nobody is asked what came of it")

    def lets_a_bot_in(self, person, meeting):
        self.until(lambda: "bots_join" in person.reads(meeting).body["body"], "it is not said by itself whether a bot comes")
        self.until(lambda: person.ask("POST", "/v1/tool", {"name": "let_bot_join", "inputs": {
            "meeting": meeting, "rev": person.reads(meeting).body["rev"], "join": "yes"}}).status == 200, "no bot may join")

    def recap(self, person):
        meeting = self.nodes(person, "Meeting")[0]["id"]
        return {"meeting": meeting, "rev": person.reads(meeting).body["rev"], "text": SAID, "outcome": IN_SHORT}

    def agrees_that_vexa_does(self, person):
        self.until(lambda: person.ask("GET", "/v1/payer").body.get("why") == "agree", "the key of the Brain is not known")
        node = first_id(person.ask("POST", "/v1/tool", {"name": "my_model_for_jobs", "inputs": {}}).body["results"])
        said = person.ask("POST", "/v1/tool", {"name": "agree_vexa_does", "inputs": {"terms": person.ask("GET", "/v1/payer").body["terms"]},
                                               "open": node, "open_rev": person.reads(node).body["rev"]})
        self.assertEqual(said.status, 200, said.body)

    def came_of_it(self, person, meeting):
        """Both jobs are done and the summary stands on the Meeting, for its person alone."""
        said = json.dumps(person.reads(meeting).body)
        for what in (SAID, IN_SHORT): self.assertIn(what, said)
        self.assertEqual({title: self.job(person, title)["body"]["stage"] for title in JOBS}, dict.fromkeys(JOBS, "done"))
        other = self.boris if person is self.nora else self.nora
        for kind in ("Meeting", "CalendarEvent", "Transcript", "AgentJob"):
            for node in self.nodes(person, kind): self.assertEqual((kind, other.reads(node["id"]).status), (kind, 404))

    # ---- the two agents

    def test_an_agent_beside_the_brain_writes_what_came_of_it(self):
        self.model.does = {
            WHO_COMES: [lambda: ("open", {"node": self.nodes(self.nora, "CalendarEvent")[0]["id"]}),
                        lambda: ("met_in_meeting", {"meeting": self.nodes(self.nora, "Meeting")[0]["id"], "person": self.nora.account})],
            WHAT_CAME: [lambda: IN_SHORT + "\n" + SAID]}           # the model of a job that lasts has no Tools
        self.agrees_that_vexa_does(self.nora)
        meeting = self.is_planned(self.nora)
        self.until(lambda: self.job(self.nora, WHO_COMES)["body"]["stage"] == "done", "it was not said who is coming")
        self.lets_a_bot_in(self.nora, meeting)
        self.is_over(self.nora)
        self.until(lambda: self.job(self.nora, WHAT_CAME)["body"]["stage"] == "done", "it was not written what came of it")
        self.came_of_it(self.nora, meeting)

    def test_a_persons_own_agent_does_both_in_one_chat(self):
        meeting = self.is_planned(self.boris)
        self.lets_a_bot_in(self.boris, meeting)
        self.is_over(self.boris)
        made = self.boris.write({"op": "make", "as": "both", "body": {"kind": "Group", "name": "Both"}}, {"op": "make", "in": "$both", "body": {"kind": "Note", "title": "For both"}})
        mine, (both, shared) = Assistant(self.boris), (one["id"] for one in made.body["results"])
        for said in (self.boris.write({"op": "invite", "group": both, "who": brain.address_of("Nora")}), self.nora.write({"op": "accept", "node": both})):
            self.assertEqual(said.status, 200, said.body)
        for title in reversed(JOBS): self.does_one(mine, title, meeting, shared)
        self.came_of_it(self.boris, meeting)
        self.assertNotIn(SAID, json.dumps(self.nora.reads(shared).body))

    def test_who_left_hears_nothing_any_more(self):
        """Boris disconnects while a bot of theirs is out. What it says reaches nobody, though the Brain still has them as that user: no Grant lives. By the clock that goes too."""
        meeting = self.is_planned(self.boris)
        self.until(lambda: self.known_there() == 1, "the Brain does not know which user Boris is there")
        self.assertEqual(self.boris.ask("POST", "/api/connections/%s/disconnect" % self.connections["vexa-meetings"]).status, 200)
        self.began = at(0)
        self.bot_says(self.boris, "active")
        self.until(lambda: self.here.owner.execute("SELECT 1 FROM run WHERE result->>'why' = 'connect_first'").fetchone(), "the event began nothing")
        self.assertEqual(self.nodes(self.boris, "Transcript"), [])
        self.assertNotEqual(self.boris.reads(meeting).body["body"].get("status"), "active")
        self.assertEqual(self.known_there(), 1)
        leaves = next(one for one in automations() if one.body["name"].startswith("Who disconnected"))
        schedule._for_each(leaves, 0, {"for_each": leaves.triggers[0]["for_each"], "slot": 1}, values(leaves.group, fresh=True), datetime.now(timezone.utc), True)
        self.until(lambda: self.known_there() == 0, "the Brain still has Boris as a user there")

    def known_there(self):
        """How many users of the service the Brain knows a person by, where only its Automations look"""
        return self.here.owner.execute("SELECT count(*) FROM node u JOIN node g ON g.id = u.stands WHERE u.kind = 'VexaUser' AND u.ended IS NULL AND g.body::json->>'name' = 'Vexa users'").fetchone()[0]

    def does_one(self, mine, title, meeting, shared):
        """Boris' own agent takes this job, may not write what it read where Nora reads it, and finishes."""
        job = self.job(self.boris, title)["id"]
        def does(tool, **inputs): self.assertNotIn("reason", mine.calls(tool, **inputs), (title, tool))
        def at_it(tool, **inputs):
            does("open", node=job)                           # these Tools change what the chat opened last
            does(tool, open_rev=self.boris.reads(job).body["rev"], **inputs)
        at_it("took_job", taken_by="Claude")
        does("open", node=self.nodes(self.boris, "CalendarEvent")[0]["id"])
        does("read_transcript", transcript=self.nodes(self.boris, "Transcript")[0]["id"], after=0)
        no = mine.calls("write", ops=[{"op": "add_fact", "node": shared, "source": "made-up", "body": {"kind": "note", "text": SAID}}])
        self.assertIn("reason", no)
        at_it("reached", said="Read it")
        if title == WHAT_CAME: does("recap_meeting", **self.recap(self.boris))
        else: does("met_in_meeting", meeting=meeting, person=self.boris.account)
        does("did_step", job=job, text="Wrote it")
        at_it("finish_job", said="It is written")


if __name__ == "__main__": unittest.main()
