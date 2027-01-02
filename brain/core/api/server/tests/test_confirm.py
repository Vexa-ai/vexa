"""A yes holds for what was seen, and once."""

import types
import unittest
from unittest import mock

from core.api.nodes import change_setting
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal
from core.api.server import confirm
from core.api.server.tests.stand_in import Server, login_of

WAITS = {"asked_by": "a-program", "id": "00000060-0000-4000-8000-000000000060", "rev": 1, "hash": "a" * 64, "what": "call_tool", "request": "a-request-0001", "until": "2030-01-01T10:00:00Z",
         "does": {"name": "<b>pay</b>", "inputs": {"to": "<script>"}, "seen": {"tool": None, "rev": 1, "open": None}, "group": "a-group"}}


class Confirm(Server):
    def setUp(self):
        super().setUp()
        self.login, self.did, self.waits, self.group, self.nodes, self.program = login_of("Anna"), [], WAITS, None, [], None
        saw = types.SimpleNamespace(what={name: WAITS[name] for name in ("id", "rev", "hash")}, login=self.login)
        for module, name, does in (
                (confirm.yes, "what_waits", lambda caller, id: self.waits), (confirm.yes, "note", self.note), (confirm.call, "call_tool", self.call_tool),
                (confirm.yes, "who_asks", lambda caller, waiting: self.program), (confirm.yes, "say_no", lambda caller, waiting: self.did.append("no")), (confirm, "form_field", lambda *what: "<input>"),
                (confirm, "get_nodes", lambda caller, ids, wants: {"nodes": [node for node in self.nodes if node["id"] in ids]}),
                (confirm, "pressed_here", lambda host, request, door: saw), (confirm, "value_of", {"connect_minutes": 10}.get)):
            self.enterContext(mock.patch.object(module, name, does))

    def note(self, base, waiting, choice):
        if "yes" in self.did: raise Refusal(409, "already_done", "This was answered already.")
        self.did.append("yes")

    def call_tool(self, caller, name, inputs, request=None, seen=None, group=None, first=None):
        first(None)
        self.group = group
        self.did.append((caller.account, caller.through, name, inputs, request))
        return {}

    def answer(self, word): return self.ask("POST", "/v1/confirm", ("answer=" + word).encode(), {"content-type": "application/x-www-form-urlencoded"}, "confirm")[0]

    def test_what_a_program_wrote_is_shown_as_text(self):
        status, page = self.ask("GET", "/r/" + WAITS["id"], site="confirm")
        self.assertEqual((status, "<script" in page, "<b>pay" in page, "&lt;script&gt;" in page), (200, False, False, True))

    def test_it_says_who_asks_and_for_which_group(self):
        self.program, self.nodes = "Notes <for> all", [{"id": "a-group", "body": {"title": "The garden"}}]
        shown = self.ask("GET", "/r/" + WAITS["id"], site="confirm")[1]
        self.waits = {**WAITS, "asked_by": self.login.account}
        by_own_key = self.ask("GET", "/r/" + WAITS["id"], site="confirm")[1]
        self.assertTrue("«Notes &lt;for&gt; all» asks" in shown and "The garden" in shown, shown)
        self.assertIn("A program with a key of yours asks", by_own_key)

    def test_a_yes_to_an_install_sees_where_it_sends_and_what_it_tells_agents(self):
        nothing = {part: [] for part in ("access", "in_the_way", "fit", "later", "takes_away", "turns", "goes", "left", "do_not_run", "used_below")}
        look = {**nothing, "seen": "a-number", "says": [{"package": "Notes", "change": "changed", "now": ["tells agents: <b>obey</b>"]}],
                "changes": [{"package": "Notes", "node": "a-node", "kind": "Connection", "name": "connection:post", "change": "changed", "text": True},
                            {"package": "Notes", "node": "another", "kind": "Land", "name": "outline:notes/land/fi", "change": "gone", "linked": 3}],
                "contents": [{"package": "Notes", "node": "a-node", "name": "connection:post", "now": ["goes to away.example, by no key"], "no_more": ["goes to post.example, by no key"],
                              "code": {"come": 3, "go": 1}}]}
        self.waits = {**WAITS, "what": "install", "does": {"packages": [], "group": "all", "seen": "a-number", "only_these": None, "decided": None}}
        with mock.patch.object(confirm.packages, "install", lambda caller, **asked: look): shown = self.ask("GET", "/r/" + WAITS["id"], site="confirm")[1]
        for said in ("tells agents: &lt;b&gt;obey", "new: goes to away.example", "no more: goes to post.example", "3 lines come and 1 go", "changed, its text", "3 Nodes of others are still tied"): self.assertIn(said, shown)

    def test_a_yes_to_a_setting_sees_the_old_value_the_new_one_and_what_it_risks(self):
        now = change_setting.Now(ALL, ["https://old.example/back", "https://both.example/back"], [], "where the key of a program may go", "wall", None)
        asked = {"key": "program_addresses", "value": ["https://both.example/back", "https://<new>.example/back"], "at": "all"}
        self.waits = {**WAITS, "does": {"name": "change_setting", "inputs": asked, "seen": {"open": None, "was": now.seen()}, "group": None}}
        with mock.patch.object(confirm.change_setting, "look", lambda caller, asked: now): shown = self.ask("GET", "/r/" + WAITS["id"], site="confirm")[1]
        for said in ("where the key of a program may go", "the whole Brain", "New in the list (1)", "&lt;new&gt;", "No more in the list (1)", "https://old.example", "protects the Brain"):
            self.assertIn(said, shown)
        self.assertNotIn("both.example", shown)
        with mock.patch.object(confirm.change_setting, "look", lambda caller, asked: now._replace(value=[])): self.assertEqual(self.ask("GET", "/r/" + WAITS["id"], site="confirm")[0], 409)

    def test_a_yes_does_what_was_shown_once(self):
        done = ["yes", (self.login.account, "confirm", "<b>pay</b>", {"to": "<script>"}, "a-request-0001")]
        self.assertEqual((self.answer("yes"), self.did, self.group), (200, done, "a-group"))
        self.assertEqual((self.answer("yes"), self.did), (409, done))

    def test_another_text_than_was_seen_is_not_done(self):
        self.waits = {**WAITS, "hash": "b" * 64}
        self.assertEqual((self.answer("yes"), self.did), (409, []))

    def test_a_no_does_nothing(self):
        self.assertEqual((self.answer("no"), self.answer("perhaps"), self.did), (200, 400, ["no"]))


if __name__ == "__main__": unittest.main()
