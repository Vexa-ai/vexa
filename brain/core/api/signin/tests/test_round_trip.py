"""The answer of a service is taken once, from the browser that left, and "signed in again" is said only of whoever just did."""

import unittest
import uuid

from core.api.request.forms import Caller
from core.api.signin import credentials, login, new_account, round_trip
from core.api.signin.tests.stand_in import MAIN, SignIn

ANNA = {"sub": "anna", "email": "Anna@ours.example", "domain": "ours.example"}


class RoundTrip(SignIn):
    def back(self, asked): return round_trip.came_back(MAIN, "house", asked)

    def test_once(self):
        asked = self.goes_and_comes_back(ANNA)
        proved = self.back(asked)
        self.assertEqual((proved.subject, proved.address, proved.domain), ("anna", "anna@ours.example", "ours.example"))
        self.refused("start_again", self.back, asked)
        self.assertIn("Max-Age=0", proved.cookies[0])           # what went along is not sent with every request from now on

    def test_only_the_browser_that_left(self):
        asked = self.goes_and_comes_back(ANNA)
        self.refused("start_again", self.back, asked._replace(cookies={}))
        self.refused("start_again", self.back, asked._replace(query={**asked.query, "state": ["another"]}))

    def test_an_answer_that_is_not_for_us(self):
        for wrong in ({"nonce": "another"}, {"aud": "another"}, {"iss": "https://else.example"}, {"exp": 1}):
            with self.subTest(wrong): self.refused("start_again", self.back, self.goes_and_comes_back({**ANNA, **wrong}))

    def test_an_address_nobody_confirmed(self):
        self.refused("address_not_confirmed", self.back, self.goes_and_comes_back({**ANNA, "email_verified": False}))

    def test_again_is_only_just_now(self):
        now = login.let_in(MAIN, self.proved()).login
        for says, again in (({"auth_time": self.now}, True), ({"auth_time": self.now - 3600}, False), ({}, True), ({"iat": self.now - 3600}, False)):
            with self.subTest(says): self.assertEqual(self.back(self.goes_and_comes_back({**ANNA, **says}, why="again", login=now)).again, again)
        self.assertFalse(self.back(self.goes_and_comes_back({**ANNA, "auth_time": self.now})).again)       # nobody asked for it

    def test_only_to_a_page_of_ours(self):
        for to in ("https://else.example", "//else.example", "/\\else.example"):
            with self.subTest(to): self.refused("bad_address", round_trip.send_to, MAIN, "house", {"why": "signin", "to": to})


class OneMoreWayIn(SignIn):
    def setUp(self):
        super().setUp()
        self.set(own_people=["anna@ours.example", "ben@ours.example"])
        self.anna = login.let_in(MAIN, self.proved()).login

    def adds(self, who, **how): return credentials.add_signin(MAIN, self.proved(who, **{"why": "add", "asked_by": self.anna, **how}))

    def test_then_it_is_the_same_person(self):
        self.adds("ben@ours.example")
        self.assertEqual(login.let_in(MAIN, self.proved("ben@ours.example")).login.account, self.anna.account)

    def test_the_added_one_does_not_change_how_they_are_shown(self):
        login.let_in(MAIN, self.proved(name="Anna"))
        self.adds("ben@ours.example")
        login.let_in(MAIN, self.proved("ben@ours.example", name="Another", picture="picture"))
        self.assertEqual(self.person, {"name": "Anna", "picture": "picture"})
        self.assertEqual(self.database.core_addresses_of([self.anna.account]), [{"account": self.anna.account, "address": "anna@ours.example"}])

    def test_an_address_somebody_else_proved_is_not_shown_as_theirs(self):
        other = login.let_in(MAIN, self.proved(subject="another", address="anna@ours.example")).login.account
        self.assertNotEqual(other, self.anna.account)
        self.assertEqual(self.database.core_addresses_of([self.anna.account, other]), [{"account": self.anna.account, "address": "anna@ours.example"}])

    def test_taken_away_what_came_by_it_ends(self):
        self.adds("ben@ours.example")
        here, there = login.let_in(MAIN, self.proved()), login.let_in(MAIN, self.proved("ben@ours.example"))
        me = Caller(self.anna.account, "browser", fresh=True)
        added = next(way["way"] for way in credentials.ways_in(me) if way["address"] == "ben@ours.example")
        credentials.end_signin(me, added)
        self.assertEqual((self.goes(here), self.goes(there)), (True, False))
        self.refused("last_way", credentials.end_signin, me, credentials.ways_in(me)[0]["way"])        # the last one stays

    def test_not_somebody_elses(self):
        login.let_in(MAIN, self.proved("ben@ours.example"))
        self.refused("taken", self.adds, "ben@ours.example")

    def test_not_of_another_kind(self):
        self.set(let_in="everybody")
        self.refused("not_by_this_service", self.adds, "ben@else.example")

    def test_only_by_whoever_signed_in_again_themselves(self):
        self.refused("sign_in_again", lambda: self.adds("ben@ours.example", asked_by=self.anna._replace(by_code=True)))
        self.refused("sign_in", lambda: self.adds("ben@ours.example", asked_by=None))
        self.later(601)
        self.refused("sign_in_again", self.adds, "ben@ours.example")


class BeforeTheMove(SignIn):
    def test_they_are_who_they_were(self):
        """The id of an Account of before follows from who they are at the service. A change here takes everybody's things from them."""
        self.machine["ids_from"] = "00000000-0000-0000-0000-0000000000f1"
        came = login.let_in(MAIN, self.proved(subject="1234567890"))
        self.assertEqual(came.login.account, str(uuid.uuid5(new_account.PEOPLE, "00000000-0000-0000-0000-0000000000f1:1234567890")))


if __name__ == "__main__": unittest.main()
