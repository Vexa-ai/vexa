"""What counts as a person's own yes: on our page, by hand, by the one it was drawn for, for what it said."""

import unittest

from core.api.signin import login, pressed
from core.api.signin.tests.stand_in import MAIN, SignIn, request


class APress(SignIn):
    def setUp(self):
        super().setUp()
        self.came = login.let_in(MAIN, self.proved())
        field = pressed.form_field(MAIN, self.came.login, "connect", {"sum": 7}, self.now + 60)
        self.page = field.split("value='")[1].split("'")[0]

    def press(self, came=None, page=None, door="connect", **headers):
        return pressed.pressed_here(MAIN, request("POST", cookies=(came or self.came).cookies, form={pressed.FIELD: page or self.page}, **headers), door)

    def test_theirs(self): self.assertEqual(self.press().what, {"sum": 7})

    def test_not_by_hand_or_not_ours(self):
        for headers in ({"sec-fetch-site": "cross-site"}, {"sec-fetch-mode": "cors"}, {"authorization": "Bearer key"}):
            with self.subTest(headers): self.refused("not_pressed", lambda: self.press(**headers))
        self.refused("not_pressed", lambda: self.press(page="made up"))
        self.refused("not_pressed", lambda: self.press(door="confirm"))         # a yes to one thing is none to another
        self.later(61)
        self.refused("not_pressed", self.press)

    def test_the_page_was_drawn_for_another_login(self):
        self.refused("start_again", self.press, login.let_in(MAIN, self.proved()))


if __name__ == "__main__": unittest.main()
