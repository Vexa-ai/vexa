"""Nobody comes in who is not let in, nobody comes in as somebody else, and whoever is taken off the list is out."""

import dataclasses
import unittest
from unittest import mock

from core.api.request import a_minute
from core.api.signin import login
from core.api.signin.tests.stand_in import CONFIRM, MAIN, OTHER, SERVICE, SignIn, request


class WhoComesIn(SignIn):
    def comes(self, *who, host=MAIN, **how): return login.let_in(host, self.proved(*who, **how))

    def test_one_of_our_own_comes_in_and_is_the_same_next_time(self):
        first, second = self.comes(), self.comes()
        self.assertTrue(first.new and not second.new)
        self.assertEqual(first.login.account, second.login.account)

    def test_an_address_of_ours_is_not_enough(self):
        """Anybody can open an account with it at a service. The service itself must say whose the domain is."""
        self.set(let_in="everybody")
        with self.subTest("without the word of the service"): self.refused("not_let_in", lambda: self.comes(domain=None))
        with self.subTest("by a service that is not trusted"):
            self.refused("not_let_in", lambda: self.comes(service="other", issuer="https://other.example", trusted=False))

    def test_a_stranger_leaves_nothing_behind(self):
        self.refused("not_let_in", self.comes, "eve@else.example")
        self.assertFalse(self.database.kept.behind or self.database.kept.facts)

    def test_the_invited_and_everybody(self):
        self.set(let_in="invited", invited=["ben@else.example"])
        self.comes("ben@else.example")
        self.refused("not_let_in", self.comes, "eve@else.example")
        self.set(let_in="everybody")
        self.comes("eve@else.example")

    def test_what_waits_for_an_address_goes_only_by_a_trusted_word(self):
        self.database.kept.waits.add("ben@else.example")
        self.refused("not_let_in", lambda: self.comes("ben@else.example", service="other", issuer="https://other.example", trusted=False))
        first = self.comes("ben@else.example")
        self.assertEqual(self.comes("ben@else.example").login.account, first.login.account)     # nothing waits any more, and they still come in

    def test_the_same_address_at_two_services_is_two_people(self):
        self.set(let_in="everybody")
        here = self.comes("ben@else.example")
        there = self.comes("ben@else.example", service="other", issuer="https://other.example", trusted=False)
        self.assertNotEqual(here.login.account, there.login.account)

    def test_whoever_was_erased_comes_back_as_somebody_new(self):
        old = self.comes().login.account
        self.database.kept.ended.add(old)
        self.assertNotEqual(self.comes().login.account, old)

    def test_off_the_list_is_out(self):
        came = self.comes()
        self.assertIsNotNone(login.account_of_login(MAIN, request(cookies=came.cookies)))
        self.set(own_people=[])
        self.assertIsNone(login.account_of_login(MAIN, request(cookies=came.cookies)))

    def test_on_the_confirm_page_only_the_trusted_service_says_who_somebody_is(self):
        """There they are whom they are on the main host, by a login of its own, and out as fast."""
        self.set(let_in="everybody")
        self.refused("not_let_in", lambda: self.comes("ben@else.example", host=CONFIRM, service="other", issuer="https://other.example", trusted=False))
        ben = self.comes("ben@else.example", host=CONFIRM)
        self.assertEqual(ben.login.account, self.comes("ben@else.example").login.account)
        here = request(cookies=ben.cookies, host=CONFIRM)
        self.assertEqual((login.account_of_login(CONFIRM, here).account, login.account_of_login(MAIN, request(cookies=ben.cookies))), (ben.login.account, None))
        self.set(let_in="nobody")
        self.assertIsNone(login.account_of_login(CONFIRM, here))

    def test_what_cannot_be_read_is_not_somebody_new(self):
        self.database.away = True
        self.refused("busy", self.comes)

    def test_the_first_keeper_of_a_new_brain(self):
        """They stand on no list yet, and nobody else gets in."""
        self.set(own_people=[], own_domains=[])
        self.database.first_keeper = "eve@else.example"
        self.refused("not_let_in", self.comes)
        self.comes("eve@else.example")

    def test_onto_the_list_one_keeps_what_one_has_and_off_it_one_does_not(self):
        self.set(own_people=[], own_domains=[], let_in="everybody")
        before = self.comes().login.account
        self.set(own_people=["anna@ours.example"], own_domains=["ours.example"])
        self.assertEqual(self.comes().login.account, before)
        self.set(own_people=[], own_domains=[])
        stranger = self.comes().login.account
        self.assertNotEqual(stranger, before)
        self.assertEqual(self.comes().login.account, stranger)
        self.set(own_people=["anna@ours.example"], own_domains=["ours.example"])
        self.assertEqual(self.comes().login.account, before)

    def test_a_list_written_in_capitals(self):
        self.set(own_people=["Anna@Ours.example"], own_domains=["Ours.example"])
        self.comes()

    def test_a_service_with_domains_sends_only_people_of_these(self):
        self.machine["signin_services"] = (dataclasses.replace(SERVICE, domains=("one.example",)), OTHER)
        self.refused("not_let_in", self.comes)          # even who is on the list
        self.comes("ben@one.example")

    def test_what_a_new_account_gets(self):
        ours = self.comes().login.account
        self.database.kept.waits.add("ben@else.example")
        self.comes("ben@else.example")                  # a guest: only what was shared
        self.assertEqual(self.database.kept.given, [ours])

    def test_too_often(self):
        for _ in range(5): self.comes()
        self.refused("too_often", self.comes)
        self.set(own_people=["anna@ours.example", "ben@ours.example"])
        self.comes("ben@ours.example")

    def test_strangers_do_not_fill_the_place_of_others(self):
        with mock.patch.object(a_minute, "MOST_COUNTED", 2):
            for place in ("1", "2"): a_minute.too_often("code", place, 5)
            self.refused("too_often", a_minute.too_often, "code", "3", 5)
            self.comes()

    def test_one_household_is_one_place(self):
        self.assertEqual(a_minute.place_of("2001:db8::1"), a_minute.place_of("2001:db8::ffff:0:1"))
        self.assertNotEqual(a_minute.place_of("2001:db8::1"), a_minute.place_of("2001:db8:0:1::1"))
        self.assertEqual(a_minute.place_of("::ffff:192.0.2.1"), "192.0.2.1")


if __name__ == "__main__": unittest.main()
