"""A write is done once, whatever becomes of its answer. A key goes to the Brain it is for, and nobody else on this machine reads it."""
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from installer import Refused
from installer.send import sign_in
from installer.send.brain import send
from installer.send.bundle import bundle, take_out
from installer.send.http import Brain, Reply

HERE, ELSEWHERE = "https://brain.example", "https://elsewhere.example"


class Loses:
    """A Brain whose first answers do not arrive"""

    def __init__(self, lost): self.lost, self.asked = lost, []

    def ask(self, method, path, body=None, key=None, headers=None, seconds=30):
        self.asked.append(dict(body))
        if len(self.asked) <= self.lost: raise Refused("no_answer", "the Brain gave no whole answer")
        return Reply(200, {}, {"seen": "0" * 64, "changes": []})


class AWrite(unittest.TestCase):
    def setUp(self):
        waits = mock.patch("installer.send.brain.time.sleep")
        waits.start()
        self.addCleanup(waits.stop)

    def test_it_is_asked_again_under_the_same_number(self):
        brain, asked = Loses(1), bundle([take_out("Notes")], only_these=["gone"])
        self.assertEqual(send(asked, brain, "a-key").seen, "0" * 64)
        self.assertEqual(brain.asked, [asked, asked])

    def test_when_no_answer_comes_nobody_is_told_that_nothing_was_written(self):
        with self.assertRaises(Refused) as no: send(bundle([take_out("Notes")], only_these=["gone"]), Loses(99), "a-key")
        self.assertIn("Nobody knows whether it was written", no.exception.why)


class AKey(unittest.TestCase):
    def test_it_is_not_sent_on_to_another_address(self):
        came = []

        class SendsOn(BaseHTTPRequestHandler):
            def do_GET(self):
                came.append(self.path)
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def log_message(self, *said): pass
        server = HTTPServer(("127.0.0.1", 0), SendsOn)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with self.assertRaises(Refused): Brain("http://127.0.0.1:%d" % server.server_port).ask("GET", "/here", key="a-key", seconds=5)
        self.assertEqual(came, ["/here"])

    def test_it_never_goes_where_others_could_read_it(self):
        for address in ("http://brain.example", "https://anna:word@brain.example", "https://brain.example/other"):
            with self.subTest(address), self.assertRaises(Refused): Brain(address)
        self.assertEqual(Brain("http://api:8080", inside=True).address, "http://api:8080")      # beside the API, where the deployment itself says so

    def test_a_sign_in_goes_nowhere_but_to_this_brain(self):
        class NamesAnother:
            address = HERE

            def __init__(self, address): pass

            def ask(self, *asked, **more): return Reply(200, {}, {name: ELSEWHERE + "/ask" for name in ("authorization_endpoint", "registration_endpoint", "token_endpoint")})
        opened = []
        with mock.patch.object(sign_in, "Brain", NamesAnother), self.assertRaises(Refused): sign_in.sign_in(HERE, opened.append, wait=1)
        self.assertEqual(opened, [])

    def test_it_is_kept_for_one_brain_until_it_ends_and_for_one_person(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"VEXA_PKG_HOME": home}):
            sign_in.keep(HERE, "a-key", time.time() + 3600)
            self.assertEqual(sign_in.kept_key(HERE), "a-key")
            self.assertEqual(os.stat(sign_in.file_of(HERE)).st_mode & 0o777, 0o600)
            with self.assertRaises(Refused): sign_in.kept_key(ELSEWHERE)
            sign_in.keep(HERE, "a-key", time.time() + 5)
            with self.assertRaises(Refused): sign_in.kept_key(HERE)

    def test_one_that_others_may_read_is_not_used(self):
        with tempfile.NamedTemporaryFile("w") as file:
            file.write("a-key\n")
            file.flush()
            self.assertEqual(sign_in.key_in(file.name), "a-key")
            os.chmod(file.name, 0o644)
            with self.assertRaises(Refused): sign_in.key_in(file.name)


if __name__ == "__main__": unittest.main()
