"""An Automation acts for a person only by what that person gave, and for no longer."""

from datetime import datetime, timedelta
from unittest import mock

from core.api.connections import ask, connect, grant
from core.api.connections.tests.stand_in import ANNA, BORIS, CALENDAR, DECLARED, NOTES, TEAM, Connections, at, by_hand, tomorrow
from core.api.request.forms import BROKER, Caller

AUTOMATION = Caller(NOTES, "worker", automation={"automation": NOTES, "rev": 1, "depth": 1})
NUMBER = "66666666-6666-4666-8666-666666666666"


class AGrant(Connections):
    def test_it_says_what_it_covers(self):
        id = self.granted()
        for given in (grant.grant_of(by_hand(), ANNA, CALENDAR), grant.grant_of(AUTOMATION, ANNA, CALENDAR)):
            self.assertEqual((given["id"], given["calls"], given["state"]), (id, ["events.list"], "active"))
        self.refused("not_found", grant.grant_of, by_hand(BORIS), ANNA, CALENDAR)

    def test_one_without_a_list_covers_nothing(self):
        id = self.granted()
        del self.brain.nodes[id]["body"]["calls"]
        self.assertEqual(grant.grant_of(by_hand(), ANNA, CALENDAR)["calls"], [])

    def test_only_by_ones_own_hand(self):
        for through in ("program", "job", "worker"): self.refused("not_allowed", grant.give, Caller(ANNA, through), CALENDAR, tomorrow())

    def test_the_broker_alone_reads_it(self):
        given = grant.give(by_hand(), CALENDAR, tomorrow())
        self.assertEqual(self.who_reads(given["id"]), {BROKER: None})
        self.assertNotIn(ANNA, self.brain.nodes)                    # nobody was let in to her own Node for it

    def test_a_longer_one_takes_the_place_of_the_first(self):
        first = grant.give(by_hand(), CALENDAR, tomorrow())["id"]
        self.assertNotEqual(self.granted(), first)
        self.assertTrue(self.brain.nodes[first]["ended"])

    def test_the_longest_one_is_not_too_long_for_a_clock_that_is_a_little_behind(self):
        given = grant.give(by_hand(), CALENDAR, connect.start(by_hand(), CALENDAR)["until"])
        self.assertLess(datetime.fromisoformat(given["until"]), at(90 * 86400) - timedelta(seconds=30))

    def test_when_the_package_names_another_automation_a_new_one_is_made(self):
        first, other = self.granted(), {**DECLARED, "account.grant:calendar": {**DECLARED["account.grant:calendar"], "automation": TEAM}}
        with mock.patch("core.api.nodes.in_force.declared", lambda: other): second = grant.give(by_hand(), CALENDAR, tomorrow())
        self.assertEqual(second["automation"], TEAM)
        self.assertTrue(self.brain.nodes[first]["ended"])

    def test_it_counts_only_while_its_person_sees_the_connection(self):
        id = self.granted()
        self.brain.hidden.add((ANNA, CALENDAR))
        self.assertIsNone(grant.grant_of(AUTOMATION, ANNA, CALENDAR))
        self.brain.hidden.clear()
        self.assertEqual(grant.grant_of(AUTOMATION, ANNA, CALENDAR)["id"], id)

    def test_an_automation_asks_only_while_it_lives(self):
        self.broker.says["/request"] = lambda said: (200, {"v": 1, "request_id": said["request_id"], "status": "ok", "answer": {"items": []}})
        asked = lambda: ask.ask(AUTOMATION._replace(acts_for=ANNA), CALENDAR, "events.list", {}, NUMBER)
        self.refused("connect_first", asked)
        id = self.granted()
        self.assertEqual(asked(), {"items": []})
        self.assertEqual((self.broker.asked[-1][1]["as"], self.broker.asked[-1][1]["grant"]), (ANNA, id))
        self.assertFalse(grant.end_grants(by_hand(BORIS), "calendar"))      # whoever asks ends only what is theirs
        self.assertTrue(grant.end_grants(by_hand(), "calendar"))
        self.refused("connect_first", asked)
        self.assertEqual(len(self.broker.asked), 1)

    def test_who_does_not_see_the_grant_gets_nothing_by_it(self):
        """A job for Sales: everybody there sees the Connection, and Anna's Grant stands in Anna's own Group."""
        self.brain.says_no.add((ANNA, "see", self.granted()))
        self.refused("connect_first", ask.ask, Caller(ANNA, "job"), CALENDAR, "events.list", {}, NUMBER)
        self.assertEqual(self.broker.asked, [])
