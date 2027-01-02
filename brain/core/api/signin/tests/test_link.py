"""A link lets in once, and only where there is no service to sign in with, but for the made-up people of a trial."""

import unittest

from core.api.signin import admit, link, login
from core.api.signin.tests.stand_in import CONFIRM, MAIN, SERVICE, SignIn, request


class ALink(SignIn):
    def setUp(self):
        super().setUp()
        self.machine["signin_services"] = ()
        text = self.link_of("anna@else.example")
        self.open = lambda method: link.open_link(MAIN, request(method, {"t": text}))

    def link_of(self, address): return link.make_link(MAIN, address)["link"].split("?t=")[1]

    def test_to_look_at_it_does_not_use_it_up_and_a_press_does(self):
        self.open("GET")
        self.assertEqual(self.open("POST").login.address, "anna@else.example")
        self.refused("used_or_late", self.open, "POST")
        self.refused("used_or_late", self.open, "GET")

    def test_who_has_to_wait_a_minute_still_has_the_link(self):
        self.set(let_in="everybody", new_accounts_a_minute=1)
        self.open("POST")
        ben = self.link_of("ben@else.example")
        comes = lambda: link.open_link(MAIN, request("POST", {"t": ben}))
        self.refused("too_often", comes)
        self.later(61)
        self.assertEqual(comes().login.address, "ben@else.example")
        for _ in range(30): self.refused("used_or_late", comes)     # and it is not counted: whoever finds a used one keeps nobody out
        again = self.link_of("ben@else.example")
        self.assertTrue(link.open_link(MAIN, request("POST", {"t": again})).login)

    def test_one_of_the_main_host_opens_nothing_on_the_confirm_page(self):
        """Whoever stole one there could else say yes in the person's name."""
        other = self.link_of("anna@else.example")
        self.refused("used_or_late", link.open_link, CONFIRM, request("POST", {"t": other}, host=CONFIRM))

    def test_late(self):
        self.later(601)
        self.refused("used_or_late", self.open, "POST")

    def test_again_only_the_same_person_goes_on_where_they_were(self):
        self.set(let_in="everybody")
        anna = self.open("POST")
        asked = link.sign_in_again(MAIN, "/?p=settings", anna.login)
        self.assertIn(b"anna@else.example", asked.body)
        comes = lambda address: link.open_link(MAIN, request("POST", {"t": self.link_of(address)}, asked.cookies))
        for address, to in (("anna@else.example", "/?p=settings"), ("ben@else.example", "/")):
            with self.subTest(address):
                came = comes(address)
                self.assertEqual((came.login.address, came.to), (address, to))
                self.assertTrue(any(cookie.startswith("__Host-brain-again=;") for cookie in came.cookies))        # and it does not wait for whoever comes next
        login.sign_out(MAIN, anna.login)
        self.assertEqual(comes("anna@else.example").to, "/")

    def test_again_only_to_a_page_of_ours(self):
        for to in ("https://else.example", "//else.example", "/\\else.example"):
            with self.subTest(to): self.refused("bad_address", link.sign_in_again, MAIN, to, None)

    def test_none_where_there_is_a_service(self):
        self.machine["signin_services"] = (SERVICE,)
        self.refused("not_by_link", link.make_link, MAIN, "anna@else.example")

    def test_beside_a_service_only_a_made_up_person_and_only_where_the_machine_says_so(self):
        """An address of `.test` belongs to nobody. Without the word of the machine nobody comes in by a link, and a login begun by one is over."""
        self.machine.update(signin_services=(SERVICE,), made_up_people=True)
        came = link.open_link(MAIN, request("POST", {"t": self.link_of("ana@example.test")}))
        self.assertTrue(self.goes(came))
        self.assertTrue(admit.person_still_admitted(MAIN, came.login.account))      # so the programs she let in go on too
        for address in ("anna@else.example", "anna@test.example", "anna@example.latest"):
            with self.subTest(address): self.refused("not_by_link", link.make_link, MAIN, address)
        self.refused("not_ours", self.open, "POST")                                 # nor by a link from before the service was there
        kept = self.link_of("ana@example.test")
        self.machine["made_up_people"] = False
        self.later(0)
        self.assertFalse(self.goes(came))
        self.assertFalse(admit.person_still_admitted(MAIN, came.login.account))
        self.refused("not_by_link", link.make_link, MAIN, "ana@example.test")
        self.refused("not_ours", link.open_link, MAIN, request("POST", {"t": kept}))


if __name__ == "__main__": unittest.main()
