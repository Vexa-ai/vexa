"""Which file an address leads to, on the main host and on a published one: nothing that no Package named."""

import types
import unittest
from unittest import mock

from core.api.request.forms import Page
from core.api.request.refusal import Refusal
from core.api.server import pages, published
from core.api.server.tests.stand_in import SETTINGS, Server, login_of

DECLARED = {"web.shell": {"/panel": "the-panel", "/": "the-front"},
            "web.host:garden.example": {"paths": {"/": "the-garden"}}, "web.host:main.example": {"paths": {"/": "not-this"}}}


class Pages(Server):
    def setUp(self):
        super().setUp()
        self.declared, self.changed_by_another = DECLARED, None
        self.enterContext(mock.patch.object(pages.in_force, "declared", lambda: self.declared))
        for served in (pages, published): self.enterContext(mock.patch.object(served, "get_page_file", self.file_of))
        self.enterContext(mock.patch.object(pages, "account_of_login", lambda host, request: self.login))
        self.login = login_of("Anna")

    def file_of(self, node):
        if node == self.changed_by_another: raise Refusal(404, "not_found", "not served")
        return Page(node.encode(), "text/html", headers={})

    def test_the_main_host(self):
        for address, said in (("/", "the-front"), ("/panel/any/place", "the-panel"), ("/a-word", "the-front")):
            with self.subTest(address): self.assertEqual(self.ask("GET", address), (200, said))
        for address in ("/panel/missing.js", "/two/words"):
            with self.subTest(address): self.assertEqual(self.ask("GET", address)[0], 404)
        self.declared = {}
        self.assertEqual(self.ask("GET", "/panel")[0], 404)

    def test_a_page_asks_who_is_there_and_its_files_do_not(self):
        self.login, self.declared = None, {"web.shell": {"/": "the-front", "/start.js": "a-script"}}
        for address in ("/", "/?o=a-node", "/a-word"):
            with self.subTest(address): self.assertIn("<title>Sign in</title>", self.ask("GET", address)[1])
        self.assertEqual(self.ask("GET", "/start.js"), (200, "a-script"))

    def test_a_page_that_is_not_as_it_was_installed_runs_nowhere(self):
        for page, site, host, status in (("the-panel", "main", None, 404), ("the-garden", "pages", "garden.example", 404)):
            self.changed_by_another = page
            with self.subTest(page): self.assertEqual(self.ask("GET", "/panel" if site == "main" else "/", site=site, host=host)[0], status)

    def test_a_published_host(self):
        for host, address, status in (("garden.example", "/", 200), ("garden.example", "/v1/whoami", 404), ("another.example", "/", 404), ("main.example", "/", 404)):
            with self.subTest(host + address): self.assertEqual(self.ask("GET", address, site="pages", host=host)[0], status)
        for domain, status in (("garden.example", 200), ("another.example", 404), ("main.example", 404)):
            with self.subTest(domain): self.assertEqual(self.ask("GET", "/.well-known/vexa-host?domain=" + domain, site="pages")[0], status)

    def test_pictures_come_from_the_services_people_sign_in_with(self):
        services = tuple(types.SimpleNamespace(picture_host=host) for host in ("pictures.example", None))
        with mock.patch.dict(SETTINGS, {"signin_services": services}): self.assertIn("img-src 'self' data: blob: https://*.pictures.example;", pages._panel_rules())


if __name__ == "__main__": unittest.main()
