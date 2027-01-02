"""A key made on the machine: for whom, and what is refused before one is made."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.api.request.forms import WORKER
from core.api.request.refusal import Refusal
from core.api.server import command
from core.api.server.tests.stand_in import Server
from shared.stand.people import id_of

ANNA, KEY = id_of("Anna"), "00000001-0000-4000-8000-000000000001"


class Command(Server):
    def setUp(self):
        super().setUp()
        self.did, self.into = [], Path(self.enterContext(tempfile.TemporaryDirectory())) / "key"
        for module, name, value in ((command, "_begin", lambda *names, **more: (None, mock.Mock())), (command, "_must", lambda name: "made-up"),
                                    (command, "make_token", lambda account, what, until: self.did.append(("made", account, what["kind"])) or "the-key"),
                                    (command, "take_back", lambda id, until, account: self.did.append(("taken back", account, id))),
                                    (command.sign, "check_signed", lambda text, key: {"id": KEY})):
            self.enterContext(mock.patch.object(module, name, value))

    def run_it(self, *arguments):
        """-> (exit, what stands on the screen)"""
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            try: return command.main(arguments), out.getvalue()
            except SystemExit as no: return no.code, out.getvalue()

    def make(self, account, what): return self.run_it("key", "--for", account, "--what", what, "--days", "1", "--into", str(self.into))

    def test_the_key_goes_into_the_file_only(self):
        self.assertEqual((self.make(ANNA, "machine"), self.into.read_text(), self.into.stat().st_mode & 0o777), ((0, KEY + "\n"), "the-key", 0o600))
        self.assertEqual(self.make(ANNA, "machine")[0], 1)       # one that is there is never written over
        self.assertEqual(self.into.read_text(), "the-key")

    def test_no_key_leaves_no_file(self):
        with mock.patch.object(command, "make_token", side_effect=Refusal(400, "invalid")): self.assertEqual(self.make(ANNA, "broker")[0], 1)
        self.assertFalse(self.into.exists())

    def test_one_for_an_agent_is_nobodys(self):
        new = ("--days", "1", "--into", str(self.into))
        self.assertEqual(self.run_it("key", "--what", "agent", *new)[0], 0)
        self.assertEqual(self.run_it("key", "--take-back", KEY, "--what", "agent")[0], 0)
        self.assertEqual(self.did, [("made", None, "agent"), ("taken back", WORKER, KEY)])
        for more in (("--for", ANNA, "--what", "agent", *new), ("--what", "machine", *new), ("--take-back", KEY, "--what", "agent", *new)):
            with self.subTest(more): self.assertEqual(self.run_it("key", *more)[0], 2)

    def test_taking_back(self):
        self.assertEqual((self.run_it("key", "--take-back", KEY, "--for", ANNA)[0], self.did), (0, [("taken back", ANNA, KEY)]))
        for more in ((), ("--for", ANNA, "--days", "1"), ("--for", ANNA, "--what", "machine", "--days", "1", "--into", "x")):
            with self.subTest(more): self.assertEqual(self.run_it("key", "--take-back", KEY, *more)[0], 2)


if __name__ == "__main__": unittest.main()
