"""Somebody from outside writes into a person's calendar: nothing begins by it until the person presses, and what they pressed stands. On a real Brain with the
real Packages; Google and the service of the bots are stand-ins. BRAIN_PACKAGES names the folder with the Packages."""
import os
import time
import unittest
from datetime import datetime, timedelta

import a_planned_meeting as planned
from a_new_person import PACKAGES
from a_planned_meeting import WHO_COMES, at
from core.tests import brain

ROMAN, ALL = "roman@outside.example", ("soon", "refused", "let")


@unittest.skipUnless(os.path.isdir(PACKAGES[0]), "BRAIN_PACKAGES names no folder with the Packages")
class AnInvitation(unittest.TestCase):
    setUp, connects, tells = planned.APlannedMeeting.setUp, planned.APlannedMeeting.connects, planned.APlannedMeeting.tells
    nodes, job, until = planned.APlannedMeeting.nodes, planned.APlannedMeeting.job, planned.APlannedMeeting.until

    def invites(self, *events):
        """(its name, what Nora answered, when it begins, whether it has a link, and its title and how it stands where those are not the usual)"""
        def ends(begins): return (datetime.fromisoformat(begins.replace("Z", "+00:00")) + timedelta(minutes=30)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self.calendar.answers = {"calendar.watch": {"id": "a", "expiration": "1"}, "calendar.events": {"items": [{
            "id": id, "status": (more[1:] or ("confirmed",))[0], "updated": at(0), "summary": (more or (id,))[0], "start": {"dateTime": begins}, "end": {"dateTime": ends(begins)},
            "organizer": {"email": ROMAN}, "creator": {"email": ROMAN},
            "attendees": [{"email": brain.address_of("nora"), "self": True, "responseStatus": answer}, {"email": ROMAN, "displayName": "Roman Example"}],
            **({"conferenceData": {"conferenceId": "abc-defg-" + id, "entryPoints": [{"uri": "https://meet.google.com/abc-defg-" + id}]}} if link else {})}
            for id, answer, begins, link, *more in events]}}

    def meetings(self): return {node["body"]["title"]: node for node in self.nodes(self.nora, "Meeting")}
    def says(self, field, *titles): there = self.meetings(); return [there[one]["body"].get(field) if one in there else None for one in titles]
    def jobs(self): return [one for one in self.nodes(self.nora, "AgentJob") if one["body"]["title"] in (WHO_COMES, "Get ready")]
    def begun(self, title):
        """the jobs about this meeting"""
        id = self.meetings()[title]["id"]
        return sorted(one["body"]["title"] for one in self.jobs() if one["body"].get("asked") and id in str(self.nora.ask("GET", "/v1/walk?kind=about&node=" + one["id"]).body))
    def presses(self, title, join):
        def once():
            id = self.meetings()[title]["id"]
            return self.nora.ask("POST", "/v1/tool", {"name": "let_bot_join", "inputs": {"meeting": id, "rev": self.nora.reads(id).body["rev"], "join": join}}).status == 200
        self.until(once, "the press was not taken: " + title)

    def google_tells(self, number):
        self.tells("google-calendar", "told-%d" % number, {"event_type": "hook", "person": self.nora.account, "x_goog_resource_state": "exists", "at": at(0)})

    def test_it_is_no_order_and_a_press_stands(self):
        soon, later = at(2), at(300)
        self.bots.answers = {"bots": {"meetings": []}, "webhook.get": {}, "webhook.set": {"webhook_url": "https://brain.example/hook"},
                             "bot.start": {"id": 1, "status": "requested", "native_meeting_id": "x"}}
        self.invites(("soon", "needsAction", soon, True), ("refused", "accepted", later, True), ("let", "needsAction", later, True))
        self.connects(self.nora, "vexa-meetings", 71); self.connects(self.nora, "google-calendar", brain.address_of("nora"))
        self.until(lambda: self.says("bots_join", *ALL) == ["no"] * 3, "the three are not planned")
        self.assertEqual(self.says("invitation", *ALL), ["unanswered", "answered", "unanswered"])
        # Vexa comes to all with a link
        chosen = self.nodes(self.nora, "VexaComesTo")[0]["id"]
        done = self.nora.write({"op": "edit", "id": chosen, "rev": self.nora.reads(chosen).body["rev"], "change": {"fields": {"meetings": "all"}}})
        self.assertEqual(done.status, 200, done.body)
        self.until(lambda: self.says("bots_join", *ALL) == ["no", "yes", "no"] and self.says("invitation", *ALL) == ["waits", "answered", "waits"],
                   "what they chose is not heard: %s" % self.says("invitation", *ALL))
        self.until(lambda: WHO_COMES in self.begun("refused"), "nobody is asked who comes to the one that was accepted")
        self.assertEqual([self.begun(one) for one in ("soon", "let")], [[], []])
        self.presses("refused", "no"); self.presses("let", "yes")
        self.until(lambda: WHO_COMES in self.begun("let"), "it is not asked who comes to the one they let Vexa come to")
        # the guest takes the link out, and puts it back at another time
        for number, link, when in ((1, False, later), (2, True, at(400))):
            self.invites(("soon", "needsAction", soon, True), ("refused", "accepted", when, link), ("let", "needsAction", when, link))
            time.sleep(3)
            self.google_tells(number)
            self.until(lambda link=link, when=when: all((url != "") == link for url in self.says("meeting_url", "refused", "let")) and [one[:19] for one in self.says("started_at", "refused", "let")] == [when[:19]] * 2,
                       "what changed did not come: %d, %s" % (number, self.says("started_at", *ALL)))
            time.sleep(10)          # what follows from it is through
            self.assertEqual(self.says("bots_join", "refused", "let"), ["no", "yes"])
        # the guest gives them another title, and then calls the one off that Vexa was let come to
        named = {"refused": "A new name", "let": "Another name"}
        for number, stands in ((3, "confirmed"), (4, "cancelled")):
            self.invites(("soon", "needsAction", soon, True), ("refused", "accepted", when, True, named["refused"]), ("let", "needsAction", when, True, named["let"], stands))
            time.sleep(3); self.google_tells(number)
            self.until(lambda stands=stands: self.says("bots_join", *named.values())[0] is not None and (stands == "confirmed" or self.says("status", named["let"]) != ["scheduled"]), "what changed did not come: %d" % number)
            time.sleep(10)
            self.assertEqual(self.says("bots_join", named["refused"]), ["no"])
            if stands == "confirmed": self.assertEqual(self.says("bots_join", named["let"]), ["yes"])
            else: self.assertNotIn(named["let"], self.meetings())
        # the one that nobody answered begins
        while at(0) < soon: time.sleep(1)
        time.sleep(10)
        self.assertEqual([said for said in self.bots.asked if said["call"] == "bot.start"], [])
        self.assertEqual(self.says("bots_join", "soon"), ["no"])
        self.assertEqual(self.begun("soon"), [])


if __name__ == "__main__": unittest.main()
