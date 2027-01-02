"""A login is over when it should be, one in use never looks like a fresh one, and what one begun by a code may do is less."""

import unittest

from core.api.signin import code, login, pressed
from core.api.signin.tests.stand_in import CONFIRM, MAIN, SignIn, request

DAY = 86400


class ALogin(SignIn):
    def setUp(self):
        super().setUp()
        self.came = login.let_in(MAIN, self.proved())

    def now_is(self, cookies=None, host=MAIN, **how): return login.account_of_login(host, request(cookies=cookies or self.came.cookies, host=host, **how))

    def by_code(self):
        """Another browser shows a code, and this one says yes."""
        shown = code.start_code(MAIN, request("POST"), "/")
        self.assertEqual(code.wait_for_code(MAIN, request(cookies=shown["cookies"])), {"state": "waiting"})
        code.approve_code(MAIN, self.came.login, shown["code"])
        return shown, code.wait_for_code(MAIN, request(cookies=shown["cookies"]))

    def test_one_in_use_lives_on_and_does_not_look_fresh(self):
        self.assertTrue(pressed.signed_in_again(self.now_is()))
        self.later(20 * DAY)
        used = self.now_is()
        self.assertEqual(used.at, self.came.login.at)
        self.assertFalse(pressed.signed_in_again(used))
        self.set(sign_in_again=False)
        self.assertTrue(pressed.signed_in_again(used))
        self.set(sign_in_again=True)
        self.later(20 * DAY)
        self.assertIsNone(self.now_is())                        # the cookie of before is over
        self.assertIsNotNone(self.now_is([used.renewed]))       # the one that was sent goes on
        self.later(51 * DAY)
        self.assertIsNone(self.now_is([used.renewed]))

    def test_signed_out_is_out_for_whoever_was_let_in_by_it_too(self):
        _, other = self.by_code()
        self.assertEqual(self.now_is(other.cookies).account, self.came.login.account)
        login.sign_out(MAIN, self.came.login)
        self.later(0)
        self.assertIsNone(self.now_is())
        self.assertIsNone(self.now_is(other.cookies))

    def test_one_begun_by_a_code(self):
        shown, other = self.by_code()
        self.set(sign_in_again=False)
        self.assertFalse(pressed.signed_in_again(other.login))
        self.assertEqual(code.wait_for_code(MAIN, request(cookies=shown["cookies"])), {"state": "over"})      # once
        self.refused("no_such_code", code.look_at_code, MAIN, self.came.login, shown["code"])

    def test_one_begun_by_a_code_ends_no_later_than_the_one_that_said_yes(self):
        _, other = self.by_code()
        self.later(20 * DAY)
        self.assertIsNone(self.now_is(other.cookies).renewed)
        self.later(10 * DAY)
        self.assertIsNone(self.now_is(other.cookies))

    def test_of_a_release_that_had_other_fields(self):
        kept = login.to_keep(self.came.login)
        self.assertEqual(login.from_kept(kept), self.came.login)
        self.assertIsNone(login.from_kept({**kept, "more": 1}))
        self.assertIsNone(login.from_kept({name: value for name, value in kept.items() if name != "at"}))
        self.assertIsNone(login.from_kept({**kept, "way": {"service": "house"}}))

    def test_a_code_is_asked_for_on_our_own_page(self):
        self.refused("not_from_here", code.start_code, MAIN, request("POST", origin="https://else.example"), "/")

    def test_the_code_alone_gives_nothing(self):
        code.start_code(MAIN, request("POST"), "/")
        self.assertEqual(code.wait_for_code(MAIN, request()), {"state": "over"})

    def test_a_write_from_another_site(self):
        self.refused("not_from_here", lambda: self.now_is(method="POST", origin="https://else.example"))

    def test_it_opens_nothing_on_the_other_host(self):
        self.assertIsNone(self.now_is(host=CONFIRM))

    def test_an_end_that_cannot_be_read_is_no_yes(self):
        self.now_is()
        login.ENDED.kept.clear()
        self.database.away = True
        self.refused("busy", self.now_is)


if __name__ == "__main__": unittest.main()
