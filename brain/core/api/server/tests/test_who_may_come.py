"""Nobody comes to an address that is not for them."""

import json
import re
import unittest
from unittest import mock

from core.api.request.forms import WORKER, Page, Request
from core.api.request.refusal import Refusal
from core.api.server import addresses, at_v1, broker_today, caller
from core.api.server.tests.stand_in import Server, key_of, login_of

NODE = "/v1/node/00000007-0000-4000-8000-000000000007"
WORDS = {"anyone", "browser", "browser by code", "machine", "program", "job", "agent", "installer", "broker"}


def filled(line): return re.sub(r"\{\w+\}", "made-up", line.path)


class WhoMayCome(Server):
    def setUp(self):
        super().setUp()
        self.came, self.database.told["core_declarations"] = [], []
        self.file = Page(b"<script>", "text/html", headers={"Content-Disposition": "attachment"})
        for module, name, given in ((at_v1.read, "get_node", {}), (at_v1.files, "get_bytes", self.file)):
            self.enterContext(mock.patch.object(module, name, lambda caller, id, wants=None, given=given: self.came.append((caller.account, caller.through)) or given))

    def why(self, *asks, **how):
        status, said = self.ask(*asks, **how)
        return status, said.get("reason") or said["error"]          # at the addresses of OAuth in the words of OAuth

    def test_each_address_says_who(self):
        for line in addresses.ADDRESSES + addresses.FOR_BROKER:
            with self.subTest(line.path): self.assertTrue(line.who and set(line.who) <= WORDS)
        with self.assertRaises(SystemExit): addresses._forms([addresses.ADDRESSES[0]._replace(who=())])

    def test_the_key_counts_and_never_the_login_beside_it(self):
        self.login = login_of("Anna")
        self.assertEqual(self.why("GET", NODE, headers={"authorization": "Bearer opens-nothing"}), (401, "sign_in"))
        self.token = key_of("program", "Anna's program")
        self.assertEqual((self.why("GET", NODE), self.came), ((403, "not_here"), []))

    def test_the_brokers_key_opens_its_corner_only_and_only_from_inside(self):
        self.token = key_of("broker", "Anna")
        for address in ("/v1/whoami", "/v1/nodes?ids=" + NODE[-36:], "/v1/setting"):
            with self.subTest(address): self.assertEqual(self.why("GET", address), (404, "not_found"))
        self.assertEqual((self.why("GET", NODE, inside=False), self.came), ((404, "not_found"), []))

    def test_the_broker_says_how_a_grant_or_a_login_stands_in_one_form(self):
        """On which Node, and under which name, the guard of the Facts asks (core/sql/access/tests)."""
        self.token, wrote = key_of("broker", "Anna"), []
        grant = {"id": NODE[-36:], "kind": "Grant", "body": {"kind": "Grant", "connection": "a-connection", "person": self.token.account}}
        self.enterContext(mock.patch.object(broker_today, "get_node", lambda *what: grant))
        self.enterContext(mock.patch.object(broker_today, "write", lambda caller, ops: wrote.append(ops[0]["body"]) or {"results": [{"id": "a-fact"}]}))
        held, stands = {"kind": "held_state", "connection": "a-connection", "state": "expired"}, {"kind": "grant", "state": "active"}
        for status, body, source in ((201, held, "held:/held/state"), (201, stands, "broker:a-connection"), (400, {**held, "state": ["ok"]}, "held:/held/state"),
                                     (400, {**held, "more": 1}, "held:/held/state"), (400, {"kind": "note"}, "held:/held/state")):
            with self.subTest(body=body, source=source):
                self.assertEqual(self.ask("POST", "/v1/fact", {"node": NODE[-36:], "source": source, "body": body})[0], status)
        self.assertEqual(wrote, [held, stands])

    def test_the_broker_reads_the_hosts_of_meetings_under_one_id_only(self):
        base = mock.MagicMock()
        base.__enter__.return_value.execute.return_value = [("that-id",)]
        self.enterContext(mock.patch.object(broker_today, "get_node", mock.Mock(side_effect=Refusal(404, "not_found"))))
        self.enterContext(mock.patch.object(broker_today, "as_caller", lambda caller: base))
        self.enterContext(mock.patch.object(broker_today.in_force, "declared", lambda: {"meeting.hosts": ["meet.example"]}))
        self.token = key_of("broker", "Anna")
        said = self.ask("GET", "/v1/node/that-id")[1]
        self.assertEqual((said["by"], said["vouched"], json.loads(said["body"])["declares"]), (WORKER, True, {"platforms": [{"hosts": ["meet.example"]}]}))
        self.assertEqual(self.ask("GET", "/v1/node/another-id"), (404, {"error": "not found", "id": "another-id"}))

    def test_a_link_of_before_leads_on_and_brings_nothing_along(self):
        for path in ("/approve", "/connect/00000007-0000-4000-8000-000000000007"):
            asked = Request("n", "main", "GET", "main.example", "/panel" + path, {"code": ["ABCD-EFGH"]}, {}, {}, b"", "192.0.2.1", False)
            line, parts = addresses.line_for(asked)
            self.assertEqual(line.function(caller.Asked(asked, parts=parts)).to, path)

    def test_what_is_for_the_inside_is_not_there_from_outside(self):
        for line in addresses.ADDRESSES:
            if line.inside and line.site == "main":
                with self.subTest(line.path): self.assertEqual(self.why(line.methods[0], filled(line), inside=False)[0], 404)

    def test_a_login_by_a_code_does_not_do_what_needs_the_person(self):
        """Nothing behind an address asks it once more: to let another browser in, to add a way in, to let a program in, to give a key."""
        self.login = login_of("Anna", again=True, by_code=True)
        for line in addresses.ADDRESSES:
            if caller.BROWSER in line.who and caller.BY_CODE not in line.who and line.site == "main":
                for method in line.methods:
                    with self.subTest(line.path, method=method): self.assertEqual(self.why(method, filled(line)), (403, "begun_by_code"))

    def test_whoever_is_not_signed_in_reads_a_file_as_nobody(self):
        self.ask("GET", "/v1/bytes/" + NODE[-36:])
        self.assertEqual(self.came, [(None, "nobody")])

    def test_only_a_picture_is_more_than_bytes(self):
        for type, goes_out_as in (("text/html", "application/octet-stream"), ("image/svg+xml", "application/octet-stream"), ("IMAGE/PNG; a=b", "image/png")):
            with self.subTest(type), mock.patch.object(at_v1.files, "get_bytes", lambda caller, id, type=type: self.file._replace(type=type)):
                given = at_v1.get_bytes(caller.Asked(None, parts={"id": "x"}))
                self.assertEqual((given.type, given.headers["Content-Security-Policy"], given.headers["Content-Disposition"]), (goes_out_as, "sandbox", "attachment"))


if __name__ == "__main__": unittest.main()
