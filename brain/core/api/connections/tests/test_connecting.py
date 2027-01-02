"""What does not work leaves nothing behind, one press counts once, and who comes back is who left."""

from unittest import mock

from core.api.connections import broker, connect, described, disconnect, ending, prove
from core.api.connections.tests.stand_in import (ANNA, BORIS, CALENDAR, CONNECTED, CONSENT, ENDED, KEYED, NOW, SAVED, SEEN, SIGN_IN, TEAM,
                                                       Connections, by_hand, tomorrow)
from core.api.request import fault, time_limit
from core.api.request.forms import BROKER
from core.api.request.refusal import Refusal
from core.api.signin.forms import Login, Pressed

THE_KEY, OLDER = "a-made-up-key-of-nobody", "00000000-0000-4000-8000-000000000060"
THE_ACCOUNT = "0a1b2c3d" * 4                 # one that the Broker keeps apart from the Grant
GO_TO = SIGN_IN + "?scope=openid+email&prompt=consent&state=vxc_abcdefgh12345678"
LONG_AGO = by_hand()._replace(fresh=False)     # Anna, who signed in long ago
WAY = (200, {"authorize_url": GO_TO, "connection_id": OLDER})


class Connecting(Connections):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(prove, "group_named", lambda account, group: group and "The team"))
        self.broker.says["/api/own/%s/view" % KEYED] = (200, SEEN)

    def press(self, connection, account=ANNA, once="a-press"):
        login = Login("a-login", account, None, NOW, True, False, None, NOW + 100)
        return Pressed(login, {"connection": connection, "sum": connect.start(by_hand(account), connection)["sum"]}, once, tomorrow())

    def left(self):
        """Anna pressed, and stands at the service."""
        self.broker.says["/api/broker-grants/"] = WAY
        return prove.prove(by_hand(), self.press(CALENDAR), {})

    # ---- one's own key

    def test_a_key_that_works(self):
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, CONNECTED)
        self.assertEqual(prove.prove(by_hand(), self.press(KEYED), {"key": THE_KEY, "group": TEAM}), {"state": "on"})
        self.assertEqual(self.who_reads(KEYED), {BROKER: None, TEAM: None})
        self.assertNotIn(THE_KEY, repr((self.brain.nodes, self.brain.places)))

    def test_a_key_that_does_not_work_leaves_nothing(self):
        for says in ((200, {"status": "no", "title": "A shop", "why": "The shop does not know this key."}),
                     (503, {"status": "failed", "reason": "store_unavailable", "retry_after": 30})):
            self.broker.says["/api/own/%s/connect" % KEYED] = says
            with self.assertRaises(Exception) as said: prove.prove(by_hand(), self.press(KEYED, once=str(says)), {"key": THE_KEY, "group": TEAM})
            self.assertIn(said.exception.why, ("refused", "no_answer"))
            self.assertNotIn(THE_KEY, str(said.exception.say))
            self.assertEqual(self.who_reads(KEYED), {})

    def test_after_a_slow_service_there_is_time_to_write_down_what_happened(self):
        """Else a key that was taken stands with the Broker, and here it says that it is not connected."""
        self.addCleanup(time_limit.begin)
        self.broker.says["/api/own/%s/connect" % KEYED] = lambda said: time_limit.begin(0) or (200, CONNECTED)
        prove.prove(by_hand(), self.press(KEYED), {"key": THE_KEY, "group": None})
        self.assertGreater(time_limit.time_left(), 20)

    def test_what_worked_before_stays_when_a_new_key_does_not(self):
        self.brain.nodes[KEYED]["links"].append((BROKER, "see", None))
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, {"status": "no", "title": "A shop", "why": "No."})
        self.refused("refused", prove.prove, by_hand(), self.press(KEYED), {"key": THE_KEY, "group": None})
        self.assertIn(BROKER, self.who_reads(KEYED))

    def test_a_new_key_takes_the_place_of_the_older_one_and_of_the_group_before(self):
        self.brain.put(OLDER, "Connection", ANNA, service="The shop before", host="Shop.example", key_in="bearer", calls={"orders": {}})
        for id in (OLDER, KEYED): self.brain.nodes[id]["links"].append((BROKER, "see", None))
        self.brain.nodes[KEYED]["tied"] = [(TEAM, "lies_in", "out", ANNA)]
        self.brain.groups = [TEAM]
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, CONNECTED)
        prove.prove(by_hand(), self.press(KEYED), {"key": THE_KEY, "group": None})
        self.assertEqual((self.who_reads(KEYED), self.who_reads(OLDER)), ({BROKER: None}, {}))         # the Broker has one key for one host

    def test_what_still_ends_ends_before_it_is_connected_again(self):
        self.brain.nodes[KEYED]["links"].append((BROKER, "see", None))
        disconnect.disconnect(by_hand(), KEYED)                                                     # the Broker is silent
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, CONNECTED)
        self.refused("no_answer", prove.prove, by_hand(), self.press(KEYED), {"key": THE_KEY, "group": None})
        self.broker.says["/api/own/%s/disconnect" % KEYED] = (200, ENDED)
        self.assertEqual(prove.prove(by_hand(), self.press(KEYED), {"key": THE_KEY, "group": None}), {"state": "on"})
        self.assertEqual(ending.still_ending(), [])
        paths = self.broker.paths()
        self.assertGreater(paths.index("/api/own/%s/connect" % KEYED), paths.index("/api/own/%s/disconnect" % KEYED))
        self.assertIn(BROKER, self.who_reads(KEYED))

    def test_a_key_is_taken_only_from_who_just_signed_in_here(self):
        self.refused("sign_in_again", prove.prove, LONG_AGO, self.press(KEYED), {"key": THE_KEY, "group": None})
        self.assertNotIn("/api/own/%s/connect" % KEYED, self.broker.paths())

    def test_who_has_to_sign_in_again_for_a_key_is_told_before_it_is_typed(self):
        self.enterContext(mock.patch.object(connect, "form_field", lambda *what: ""))
        self.enterContext(mock.patch.object(connect, "groups_to_share_with", lambda account: []))
        self.enterContext(mock.patch.object(connect, "who_am_i", lambda caller: {"keeps_all": False}))
        shown = lambda connection, fresh: connect.page(None, None, by_hand()._replace(fresh=fresh), connection).body.decode()
        self.refused("sign_in_again", shown, KEYED, False)
        self.assertIn("name=key", shown(KEYED, True))
        self.brain.nodes[CALENDAR]["body"]["sign_in"]["own_key"] = {"says": "Make one there."}
        for fresh in (False, True):
            said = shown(CALENDAR, fresh)
            self.assertEqual(("name=key" in said, "again=1" in said, ">Connect</button>" in said), (fresh, not fresh, True))
        self.broker.says["/api/own/%s/view" % KEYED] = (200, {**SEEN, "kept": {"group": None}})
        self.assertIn("again=1", shown(KEYED, False))

    def test_a_kept_key_goes_on_by_one_press_and_does_more_only_after_a_new_sign_in(self):
        self.brain.nodes[KEYED]["links"].append((BROKER, "see", None))
        kept = {**SEEN, "consent": CONSENT, "kept": {"group": None}, "saved": {**SAVED, "stands_still": True}}
        self.broker.says["/api/own/%s/view" % KEYED] = (200, kept)
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, CONNECTED)

        def go(uses, month):
            use = {"what_for": uses, "how_much": {"unit": 5, "month": month}}
            return prove.prove(LONG_AGO, self.press(KEYED, once="%s %s" % (uses, month)), {"key": "", "group": None, "use": use})

        self.assertEqual((go(["chat"], 9), go(["chat"], 8)), ({"state": "on"}, {"state": "on"}))
        self.refused("sign_in_again", go, ["chat"], 10)
        self.refused("sign_in_again", go, ["chat", "web"], 9)

    def test_only_a_keeper_of_the_brain_lets_a_key_pay_for_everybody(self):
        self.broker.says["/api/own/%s/view" % KEYED] = (200, {**SEEN, "consent": CONSENT})
        self.broker.says["/api/own/%s/connect" % KEYED] = (200, CONNECTED)
        proof, sets = {"key": THE_KEY, "group": None, "use": None, "for_all": True}, self.enterContext(mock.patch.object(prove, "set_setting"))
        with mock.patch.object(prove.change_setting, "look", side_effect=Refusal(403, "not_allowed")):
            self.refused("not_allowed", prove.prove, by_hand(), self.press(KEYED), proof)
        sets.assert_not_called()
        with mock.patch.object(prove.change_setting, "look") as look:
            self.assertEqual(prove.prove(by_hand(), self.press(KEYED), proof), {"state": "on"})
        look.assert_called_once_with(mock.ANY, {"key": "paying_key", "at": "all", "value": KEYED})
        sets.assert_called_once_with(mock.ANY, "paying_key", KEYED)

    def test_a_key_in_place_of_the_sign_in(self):
        address = "/api/broker-grants/"
        self.refused("invalid", prove.prove, by_hand(), self.press(CALENDAR), {"key": THE_KEY})
        self.brain.nodes[CALENDAR]["body"]["sign_in"]["own_key"] = {"call": "whose", "account": "user_id", "refused": ["is_admin"], "says": "It may do all that you may."}
        self.refused("sign_in_again", prove.prove, LONG_AGO, self.press(CALENDAR), {"key": THE_KEY})
        self.broker.says[address] = (409, {"detail": "This grant cannot be connected", "reason": "key_too_wide"})
        self.assertIn("administrator", self.refused("refused", prove.prove, by_hand(), self.press(CALENDAR), {"key": THE_KEY}).say)
        self.broker.says[address] = (200, {"status": "connected", "connection_id": OLDER})
        self.assertEqual(prove.prove(by_hand(), self.press(CALENDAR, once="another"), {"key": " %s\n" % THE_KEY}), {"state": "on"})
        self.assertEqual(self.broker.asked[-1][1], {"key": THE_KEY})
        self.assertNotIn(THE_KEY, repr((self.brain.nodes, self.brain.places)))
        self.granted()
        self.refused("refused", prove.prove, by_hand(), self.press(CALENDAR, once="one more"), {"key": THE_KEY})

    # ---- a press

    def test_one_press_counts_once(self):
        self.left()
        self.refused("already_done", self.left)

    def test_what_changed_since_it_was_shown_is_shown_again(self):
        pressed = self.press(CALENDAR)
        self.brain.nodes[CALENDAR]["body"]["host"] = "elsewhere.example"
        self.refused("changed", prove.prove, by_hand(), pressed, {})

    def test_the_way_leads_to_the_service_and_nowhere_else(self):
        for address in ("https://elsewhere.example/?state=vxc_abcdefgh12345678&prompt=consent", SIGN_IN + "?scope=mail&state=vxc_abcdefgh12345678",
                        SIGN_IN + "?prompt=consent"):
            self.broker.says["/api/broker-grants/"] = (200, {"authorize_url": address, "connection_id": OLDER})
            self.refused("refused", prove.prove, by_hand(), self.press(CALENDAR, once=address), {})

    def test_where_each_company_has_an_address_of_its_own_one_says_it(self):
        body = self.brain.nodes[CALENDAR]["body"]
        body |= {"host": "{org}", "credential": {"provider": "their-crm", "oauth2": body.pop("sign_in")}}
        there, leads = "/api/connections/%s/authorize" % THE_ACCOUNT, lambda where: (200, {"authorize_url": GO_TO.replace("signin.example", where)})
        self.broker.says |= {"/api/setup": (200, {"connection_id": THE_ACCOUNT}), there: lambda said: leads(said.get("where", "signin.example"))}
        press = lambda proof, once: prove.prove(by_hand(), self.press(CALENDAR, once=once), proof)
        self.assertTrue(press({}, "none")["go_to"].startswith("https://signin.example/"))
        self.assertTrue(press({"where": " https://Heron.crm.example/home?a=b"}, "copied")["go_to"].startswith("https://heron.crm.example/authorize?"))
        for wrong in ("heron crm", "heron.crm.example:8443", "anna@heron.crm.example"): self.refused("invalid", press, {"where": wrong}, wrong)
        self.broker.says[there] = leads("elsewhere.example")
        self.refused("refused", press, {"where": "heron.crm.example"}, "led elsewhere")
        self.broker.says[there] = (400, {})
        self.refused("invalid", press, {"where": "heron.crm.example"}, "not one of theirs")

    def test_a_service_with_one_address_is_told_no_other(self):
        self.broker.says["/api/broker-grants/"] = WAY
        self.assertTrue(prove.prove(by_hand(), self.press(CALENDAR), {"where": "elsewhere.example"})["go_to"].startswith(SIGN_IN))
        self.assertEqual(self.broker.asked[-1][1], {})

    def test_a_connection_that_could_be_opened_in_two_ways_is_opened_in_none(self):
        """Else one that somebody described could pass for one that a Package brought."""
        self.brain.nodes[KEYED]["body"] |= {"name": "calendar", "auth": "person"}
        self.refused("refused", connect.start, by_hand(), KEYED)

    def test_a_connection_that_does_not_say_where_one_signs_in_leads_nowhere(self):
        del self.brain.nodes[CALENDAR]["body"]["sign_in"]
        self.refused("refused", self.left)

    # ---- the way back

    def test_who_comes_back_is_who_left(self):
        self.broker.says[broker.SIGNED_IN] = (200, {"status": "connected"})
        answer = {"state": "vxc_abcdefgh12345678", "code": "a-code", "keep": self.left()["keep"]}
        self.refused("start_again", connect.came_back, by_hand(BORIS), answer)
        self.refused("start_again", connect.came_back, by_hand(), {**answer, "keep": None})
        self.refused("start_again", connect.came_back, by_hand(), {**answer, "state": "vxc_anotherstate1234"})
        self.assertNotIn("/api/auth/callback", "".join(self.broker.paths()))
        self.assertEqual(connect.came_back(by_hand(), answer)["state"], "on")
        self.refused("start_again", connect.came_back, by_hand(), answer)

    def test_one_comes_back_to_where_one_was_and_never_to_another_site(self):
        drawn = []
        self.enterContext(mock.patch.object(connect, "form_field", lambda host, login, door, what, until: drawn.append(what) or ""))
        for back, kept in (("/?p=start", "/?p=start"), ("//elsewhere.example", None), ("/\\elsewhere.example", None), ("https://elsewhere.example/", None), (None, None)):
            connect.page(None, None, by_hand(), CALENDAR, back)
            self.assertEqual(drawn.pop()["back"], kept)
        self.broker.says["/api/broker-grants/"] = WAY
        for says, back, after in (("no", "/?p=start", "/connect/%s?why=refused&back=%%2F%%3Fp%%3Dstart" % CALENDAR), ("connected", "/?p=start", "/?p=start"),
                                  ("connected", None, "/connect/" + CALENDAR)):
            self.brain.used.clear()
            self.broker.says[broker.SIGNED_IN] = (200, {"status": says})
            pressed = self.press(CALENDAR)
            keep = prove.prove(by_hand(), pressed._replace(what={**pressed.what, "back": back}), {})["keep"]
            self.assertEqual(connect.came_back(by_hand(), {"state": "vxc_abcdefgh12345678", "code": "a-code", "keep": keep})["next"], after)

    def test_whoever_was_refused_is_told_why_and_the_log_too(self):
        lines = []
        self.enterContext(mock.patch.object(fault, "_line", lambda **what: lines.append(what)))
        for says, brought, why, code in (((200, {"status": "refused"}), {"error": "access_denied"}, "said_no", "access_denied"),
                                         ((409, {"reason": "account_mismatch"}), {"code": "a-code"}, "another_account", "account_mismatch"),
                                         ((409, {"reason": "Anna's own words"}), {"code": "a-code"}, "refused", None),
                                         ((503, {}), {"code": "a-code"}, "no_answer", None), (None, {"code": "a-code"}, "no_answer", None)):
            self.brain.used.clear()
            keep = self.left()["keep"]
            self.broker.says.pop(broker.SIGNED_IN, None)
            if says: self.broker.says[broker.SIGNED_IN] = says
            given = connect.came_back(by_hand(), {"state": "vxc_abcdefgh12345678", "keep": keep, **brought})
            with self.subTest(why): self.assertEqual((given["state"], given["next"], lines[-1]["code"]), ("refused", "/connect/%s?why=%s" % (CALENDAR, why), code))
        self.assertNotIn("a-code", repr(lines))
        self.enterContext(mock.patch.object(connect, "form_field", lambda *what: ""))
        self.assertIn("You said no there", connect.page(None, None, by_hand(), CALENDAR, None, "said_no").body.decode())
        self.assertNotIn("anything", connect.page(None, None, by_hand(), CALENDAR, None, "anything").body.decode())

    def test_that_nothing_is_changed_there_is_said_only_where_the_service_lets_nothing_be_changed(self):
        self.enterContext(mock.patch.object(connect, "form_field", lambda *what: ""))
        for scopes, said in ((["a.readonly", "b.readonly"], True), (["a.readonly", "b"], False), ([], False), (None, False)):
            self.brain.nodes[CALENDAR]["body"]["credential"] = {"oauth2": {"scopes": scopes}}
            self.assertEqual("It changes nothing" in connect.page(None, None, by_hand(), CALENDAR).body.decode(), said, scopes)

    def test_somebody_new_goes_on_to_the_page_they_signed_in_for(self):
        self.broker.says |= {"/api/broker-grants/": WAY, broker.SIGNED_IN: (200, {"status": "connected"})}
        with mock.patch.object(connect, "first_declared", lambda: described.declared_for("calendar")): going = connect.first_one(by_hand(), "/?o=a-page")
        self.assertEqual(connect.came_back(by_hand(), {"state": "vxc_abcdefgh12345678", "code": "a-code", "keep": going["keep"]})["next"], "/?o=a-page")

    def test_an_account_that_the_grant_may_not_use_does_not_stay(self):
        body = self.brain.nodes[CALENDAR]["body"]
        body["credential"] = {"provider": "calendar-accounts", "oauth2": body.pop("sign_in")}
        asked, there, not_now = [], "/api/connections/%s/grant" % THE_ACCOUNT, (503, {"detail": "Try again later", "reason": "core_unavailable"})
        self.broker.says |= {"/api/setup": (200, {"connection_id": THE_ACCOUNT}), "/api/connections/%s/authorize" % THE_ACCOUNT: (200, {"authorize_url": GO_TO}),
                             broker.SIGNED_IN: (200, {"status": "connected", "connection_id": THE_ACCOUNT}),
                             "/api/connections/%s/disconnect" % THE_ACCOUNT: (200, {}),
                             there: lambda said: asked.append(said) or (not_now if len(asked) == 1 else (200, {"grant": said["grant"], "state": "active"}))}
        come_back = lambda once: connect.came_back(by_hand(), {"state": "vxc_abcdefgh12345678", "code": "a-code",
                                                               "keep": prove.prove(by_hand(), self.press(CALENDAR, once=once), {})["keep"]})["state"]
        self.assertEqual(come_back("first"), "on")                                                  # asked once more, and it said yes
        self.brain.used.clear()
        self.broker.says[there] = not_now
        self.assertEqual(come_back("second"), "refused")
        self.assertEqual(self.broker.paths()[-1], "/api/connections/%s/disconnect" % THE_ACCOUNT)

    def test_an_answer_to_a_sign_in_is_not_ours(self):
        self.assertIsNone(connect.came_back(by_hand(), {"state": "something-else", "code": "a-code"}))
