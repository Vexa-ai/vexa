"""What a person ends is ended here at once, and is tried at the Broker until it says so."""

from unittest import mock

from core.api.connections import ask, described, disconnect, ending, grant
from core.api.connections.list import connections
from core.api.connections.tests.stand_in import ANNA, CALENDAR, CONSENT, DECLARED, ENDED, KEYED, SAVED, SEEN, Connections, at, by_hand
from core.api.request.forms import BROKER, Caller


class Ending(Connections):
    def answers(self):
        """The Broker is there again."""
        self.broker.says |= {"/api/own/": (200, ENDED), "/api/connections/erase": (200, {})}

    def test_the_grant_ends_though_the_broker_is_silent(self):
        self.brain.nodes[CALENDAR]["body"]["credential"] = {"provider": "one-provider"}
        id = self.granted()
        self.assertEqual(disconnect.disconnect(by_hand(), CALENDAR), {"state": "ending"})
        self.assertTrue(self.brain.nodes[id]["ended"])
        disconnect.go_on_ending()
        self.assertEqual(len(ending.still_ending()), 1)
        self.broker.says["/api/connections"] = (200, {"connections": []})
        disconnect.go_on_ending()
        self.assertEqual(ending.still_ending(), [])

    def test_one_that_ran_out_ends_when_its_person_connects_again_or_disconnects(self):
        """What belongs to it goes only when it has ended: one that is left behind would keep all of that for ever."""
        first = self.granted()
        self.later(91 * 86400)
        self.assertFalse(self.brain.nodes[first]["ended"])
        second = grant.give(by_hand(), CALENDAR, described.as_text(at(180 * 86400)))["id"]
        self.assertEqual([self.brain.nodes[id]["ended"] for id in (first, second)], [True, False])
        self.later(91 * 86400)
        disconnect.disconnect(by_hand(), CALENDAR)
        self.assertTrue(self.brain.nodes[second]["ended"])
        self.assertEqual(connections(by_hand())[0]["why"], None)

    def test_a_sign_in_that_the_service_ended_is_said_so_until_it_is_connected_again(self):
        first = self.granted()
        self.brain.nodes[first]["facts"].append({"by": BROKER, "for": None, "body": {"kind": "grant", "state": "expired"}, "source": "broker"})
        calendar = connections(by_hand())[0]
        self.assertEqual((calendar["state"], calendar["why"]), ("off", "ended_there"))
        no = self.refused("connect_first", ask.ask, by_hand(), CALENDAR, "events.list", {})
        self.assertEqual(no.say, "A calendar has ended the sign-in. Connect again.")
        self.granted()
        self.assertEqual([(one["state"], one["why"]) for one in connections(by_hand())][0], ("on", None))

    def test_a_key_nobody_confirms_is_said_so(self):
        self.granted()
        self.answers()
        self.assertEqual(disconnect.disconnect(by_hand(), CALENDAR), {"state": "ending"})
        self.later(180)
        self.assertEqual(disconnect.disconnect(by_hand(), CALENDAR), {"state": "not_confirmed"})

    def test_an_account_of_another_connection_at_the_same_provider_stays(self):
        self.brain.nodes[CALENDAR]["body"]["credential"] = {"provider": "one-provider"}
        self.granted()
        self.answers()
        self.broker.says |= {"/api/connections": (200, {"connections": [{"id": id, "provider": "one-provider", "label": label, "status": "connected"}
                                                                        for id, label in (("mine", "calendar"), ("other", "mail"))]}),
                             "/api/connections/mine/disconnect": (200, {})}
        both = {**DECLARED, "account.grant:mail": {**DECLARED["account.grant:calendar"], "connection": "mail"}}
        with mock.patch("core.api.nodes.in_force.declared", lambda: both): self.assertEqual(disconnect.disconnect(by_hand(), CALENDAR)["state"], "ended")
        self.assertNotIn("/api/connections/other/disconnect", self.broker.paths())

    def test_an_erase_waits_for_all_of_it(self):
        """Its Account is shut by then: nobody else hears of its Grants, and it asks no service any more."""
        id, erase = self.granted(), Caller(ANNA, "erase")
        lines = disconnect.all_connected(erase)
        self.brain.shut.add(ANNA)
        self.assertEqual(disconnect.close_all(erase, lines), "ending")
        self.assertTrue(self.brain.nodes[id]["ended"])
        self.answers()
        self.later(180)
        self.assertEqual(disconnect.close_all(erase), "not_confirmed")
        self.assertIn("/api/own/%s/disconnect" % KEYED, self.broker.paths())

    def test_after_the_erase_the_brain_asks_alone_and_says_which_is_open(self):
        self.brain.nodes[CALENDAR]["body"]["credential"] = {"provider": "one-provider"}
        self.brain.nodes[KEYED]["body"]["name"] = "Anna at home"
        self.granted()
        erase = Caller(ANNA, "erase")
        lines = disconnect.all_connected(erase)
        self.brain.shut.add(ANNA)
        self.assertEqual(disconnect.close_all(erase, lines), "ending")
        ending.leave_to_the_brain(ANNA)
        still = disconnect.go_on_ending()
        self.assertIn(self.brain.nodes[CALENDAR]["body"]["name"], still)
        self.assertNotIn("Anna at home", still)       # a name its owner gave it may name them
        self.answers()
        self.broker.says["/api/connections"] = (200, {"connections": []})
        self.assertEqual((disconnect.go_on_ending(), ending.still_ending()), ([], []))
        self.assertIn("/api/connections/erase", self.broker.paths())

    def test_an_erase_ends_last_what_no_grant_stands_behind(self):
        """Accounts and addresses for events that only the Broker knows of. One that an end before it made is among them."""
        self.answers()
        self.assertEqual(disconnect.close_all(Caller(ANNA, "erase"), disconnect.all_connected(Caller(ANNA, "erase"))), "ended")
        self.assertEqual(self.broker.paths()[-1], "/api/connections/erase")

    def test_the_list_says_to_what_a_key_to_a_model_was_agreed(self):
        self.brain.nodes[KEYED]["links"].append((BROKER, "see", None))
        seen = {**SEEN, "consent": CONSENT, "saved": {**SAVED, "purpose": "chat_tools", "consent_revision": 7}}
        self.broker.says["/api/own/%s/view" % KEYED] = (200, seen)
        self.assertEqual(connections(by_hand(), agreed=True)[1]["agreed"], {"what_for": ["chat", "chat_tools"], "how_much": {"unit": 5, "month": 9}, "consent": 7, "stands_still": False,
                                                                                 "models": [{"id": "example-model", "name": "An example", "says": "For most work"}]})
        del seen["saved"]["consent_revision"]
        self.assertIsNone(connections(by_hand(), agreed=True)[1]["agreed"]["consent"])

    def test_the_list_says_how_each_stands_though_the_broker_is_silent(self):
        self.assertEqual({one["title"]: one["state"] for one in connections(by_hand())}, {"A calendar": "off", "A shop": "off"})
        self.brain.nodes[KEYED]["links"].append((BROKER, "see", None))
        self.assertEqual([(one["state"], "agreed" in one, one.get("unread")) for one in connections(by_hand(), agreed=True)], [("off", False, None), ("on", False, True)])
        self.granted()
        calendar = connections(by_hand())[0]
        self.assertEqual((calendar["state"], calendar["why"]), ("on", None))
        self.answers()
        self.later(91 * 86400)
        calendar = connections(by_hand())[0]
        self.assertEqual((calendar["state"], calendar["why"]), ("off", "expired"))
