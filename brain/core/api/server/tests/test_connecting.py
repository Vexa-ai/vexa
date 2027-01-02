"""Nobody who connects a service ends on a page that leads nowhere."""

import types
import unittest
from unittest import mock

from core.api.request import fault
from core.api.request.refusal import Refusal
from core.api.server import at_api, to_sign_in
from core.api.server.tests.stand_in import Server, login_of

ID = "00000050-0000-4000-8000-000000000050"
FORM = {"content-type": "application/x-www-form-urlencoded", "accept": "text/html"}
WAY = {"id": "house", "name": "Our house", "address": "https://main.example/api/auth/signin/house"}


class Connecting(Server):
    def setUp(self):
        super().setUp()
        self.login = login_of("Anna")
        self.enterContext(mock.patch.object(to_sign_in.provider, "providers", lambda host: [WAY]))
        self.enterContext(mock.patch.object(to_sign_in.provider, "by_link", lambda address: False))

    def test_a_key_needs_a_new_sign_in_and_that_leads_back_to_the_page(self):
        def no(*what): raise Refusal(403, "sign_in_again")
        there = "/api/auth/signin/house?to=%%2Fconnect%%2F%s%%3Fback%%3D%%252Fsettings&amp;again=1" % ID
        self.enterContext(mock.patch.object(at_api.connect, "page", no))
        self.enterContext(mock.patch.object(at_api.prove, "prove", no))
        self.enterContext(mock.patch.object(at_api.pressed, "pressed_here", lambda host, request, door: types.SimpleNamespace(what={"connection": ID, "back": "/settings"})))
        for method, more, body in (("GET", "?back=/settings", None), ("GET", "?back=/settings&again=1", None), ("POST", "", b"key=a-made-up-key")):
            with self.subTest(method + more):
                status, page = self.ask(method, "/connect/" + ID + more, body, FORM)
                self.assertEqual((status, there in page, "a-made-up-key" in page), (200, True, False), page)

    def test_after_a_press_that_was_refused_a_link_leads_back_to_the_page(self):
        self.enterContext(mock.patch.object(at_api.pressed, "pressed_here", mock.Mock(side_effect=Refusal(403, "not_pressed", "Too late."))))
        for referer, to in (("https://main.example/connect/%s?back=%%2F" % ID, "/connect/%s?back=%%2F" % ID), ("https://else.example/x", "https://main.example/"), (None, "https://main.example/")):
            status, page = self.ask("POST", "/connect/" + ID, b"", {**FORM, **({"referer": referer} if referer else {})})
            self.assertEqual((status, "<a href='%s'>" % to in page), (403, True), page)

    def test_whoever_is_signed_in_and_comes_back_without_an_answer_goes_on_and_the_others_may_begin_anew(self):
        for why, login, status in (("start_again", self.login, 303), ("start_again", None, 403), ("no_answer", self.login, 503)):
            self.login = login
            with self.subTest(why + str(status)), mock.patch.object(at_api, "account_of_login", lambda host, request: self.login), \
                    mock.patch.object(at_api.round_trip, "came_back", mock.Mock(side_effect=Refusal(status if status != 303 else 403, why, "No."))), \
                    mock.patch.object(at_api.round_trip, "wanted", lambda host, request: "/a-page"):
                got, page = self.ask("GET", "/api/auth/callback/house?state=a", None, FORM)
                self.assertEqual((got, status == 303 or "<a href='/a-page'>Sign in once more</a>" in page), (status, True), page)
                elsewhere = self.ask("GET", "/api/auth/callback/house?state=a", None, {**FORM, "sec-fetch-site": "cross-site"})[1]
                self.assertEqual("One moment" in elsewhere, why == "start_again")

    def test_the_log_says_why_there_was_no_answer(self):
        def silent(*what):
            try: raise TimeoutError("what a person wrote")
            except OSError as lost: raise Refusal(503, "no_answer", "Try again in a minute.") from lost
        lines = []
        self.enterContext(mock.patch.object(fault, "_line", lambda **what: lines.append(what)))
        self.enterContext(mock.patch.object(at_api.connect, "page", silent))
        status, page = self.ask("GET", "/connect/" + ID, None, FORM)
        self.assertEqual((status, "<a href='/connect/%s'>Try again</a>" % ID in page), (503, True), page)
        self.assertEqual(lines, [{"fault": "connect_page", "sort": "TimeoutError", "code": None, "request": "0123456789abcdef"}])


if __name__ == "__main__": unittest.main()
