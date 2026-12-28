"""A person signs in once, in the browser; the token renews itself, stays in a file only its owner reads, and goes to that brain alone.
Runs against a server on this machine (which other addresses are refused: pkg/tests/origin_test.py)."""
import base64
import concurrent.futures
import contextlib
import hashlib
import http.server
import io
import itertools
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import send                                                    # noqa: E402
from pkg.send import request as address, stored, transport                         # noqa: E402


class SignIns(http.server.BaseHTTPRequestHandler):
    """The brain's own OAuth: a client is registered, a code goes to its loopback address, and only who holds the verifier trades it"""
    def answer(self, status, body=None, **headers):
        text = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        asked = dict(urllib.parse.parse_qsl(url.query))
        here = "http://127.0.0.1:%d/api/oauth" % self.server.server_port
        if url.path == "/agent":
            return self.answer(200, {"agent": self.headers["User-Agent"]})
        if url.path != "/api/oauth/authorize":
            return self.answer(200, {"authorization_endpoint": here + "/authorize", "token_endpoint": here + "/token", "registration_endpoint": here + "/register"})
        self.server.challenge = asked["code_challenge"] if asked["code_challenge_method"] == "S256" else None
        state = self.server.state or asked["state"]
        return self.answer(302, Location=asked["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "a-code", "state": state}))

    def do_POST(self):
        text = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if self.path.endswith("/register"):
            return self.answer(201, {"client_id": "client-%d" % next(self.server.clients)})
        asked = dict(urllib.parse.parse_qsl(text))
        proof = base64.urlsafe_b64encode(hashlib.sha256(asked.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
        if asked["grant_type"] == "authorization_code" and (asked["code"], proof) == ("a-code", self.server.challenge):
            return self.answer(200, {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600})
        if asked.get("refresh_token") == "refresh-1":
            return self.answer(200, {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600})
        return self.answer(400, {"error": "invalid_grant", "error_description": "it was used"})

    def log_message(self, *args):
        pass


class Browser:
    def open(self, url):
        threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()


class SignIn(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SignIns)
        self.server.state = self.server.challenge = None
        self.server.clients = itertools.count(1)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.brain = "http://127.0.0.1:%d" % self.server.server_port
        home = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, VEXA_PKG_HOME=home.name)
        env.start()
        for end in (home.cleanup, env.stop, self.server.server_close, self.server.shutdown):
            self.addCleanup(end)

    def signed_in(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            self.assertEqual(send.sign_in(self.brain, Browser(), timeout=10), self.brain)
        return said.getvalue()

    def test_a_sign_in_is_kept_for_its_owner_alone_and_never_printed(self):
        said = self.signed_in()
        path = stored.store_path(self.brain)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(stored.load_store(self.brain)["refresh_token"], "refresh-1")
        self.assertNotRegex(said, "access-|refresh-")

    def test_a_token_lasts_until_it_runs_out_and_is_then_renewed_once(self):
        self.signed_in()
        self.assertEqual(send.SignedIn(self.brain).token(), "access-1")
        stored.save_store(self.brain, dict(stored.load_store(self.brain), expires=0))
        self.assertEqual([send.SignedIn(self.brain).token() for _ in range(2)], ["access-2", "access-2"])
        self.assertEqual(stored.load_store(self.brain)["refresh_token"], "refresh-2")

    def test_many_that_renew_at_once_share_one_renewal(self):
        self.signed_in()
        stored.save_store(self.brain, dict(stored.load_store(self.brain), expires=0))
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            self.assertEqual(set(pool.map(lambda _: send.SignedIn(self.brain).token(), range(12))), {"access-2"})
        self.assertEqual([name for name in os.listdir(stored.home()) if name.endswith(".tmp")], [])

    def test_one_run_goes_on_as_the_person_it_began_as(self):
        self.signed_in()
        run = send.SignedIn(self.brain)
        self.assertEqual(run.token(), "access-1")
        stored.save_store(self.brain, dict(stored.load_store(self.brain), access_token="access-9", client_id="somebody-else"))
        self.assertEqual(run.token(), "access-1")                       # the one read at first
        with self.assertRaisesRegex(SystemExit, "goes on as nobody else"):
            run.token(renew=True)
        self.assertEqual(stored.load_store(self.brain)["access_token"], "access-9")

    def test_what_another_run_of_the_same_sign_in_renewed_is_taken(self):
        self.signed_in()
        first, second = send.SignedIn(self.brain), send.SignedIn(self.brain)
        self.assertEqual([first.token(), second.token()], ["access-1"] * 2)
        self.assertEqual([first.token(renew=True), second.token(renew=True)], ["access-2"] * 2)     # refresh-1 is good once

    def test_a_token_in_a_file_that_others_may_read_is_not_sent(self):
        path = os.path.join(os.environ["VEXA_PKG_HOME"], "a-token")
        with open(path, "w") as f:
            f.write("a-token\n")
        for mode in (0o644, 0o640, 0o602):
            os.chmod(path, mode)
            with self.assertRaisesRegex(SystemExit, "chmod 600"):
                send.HttpBrain(self.brain, path)
        os.chmod(path, 0o600)
        self.assertEqual(send.HttpBrain(self.brain, path).fixed, "a-token")

    def test_a_sign_in_that_has_ended_says_so(self):
        self.signed_in()
        stored.save_store(self.brain, dict(stored.load_store(self.brain), refresh_token="spent"))
        with self.assertRaisesRegex(SystemExit, "has ended .it was used."):
            send.SignedIn(self.brain).token(renew=True)

    def test_an_answer_to_someone_elses_question_is_refused(self):
        self.server.state = "another"
        with self.assertRaisesRegex(SystemExit, "another state"):
            self.signed_in()
        self.assertFalse(os.path.exists(stored.store_path(self.brain)))

    def test_an_answer_that_is_no_sign_in_answer_ends_in_words_naming_it(self):
        here = self.brain + "/api/oauth"
        metadata = json.dumps({"authorization_endpoint": here + "/authorize", "token_endpoint": here + "/token",
                               "registration_endpoint": here + "/register"}).encode()
        for answers, which in (([(200, {}, b"<html>a front page</html>")], "authorization-server metadata"),
                               ([(200, {}, b"[]")], "authorization-server metadata"),
                               ([(200, {}, metadata), (201, {}, b"{}")], "registration answer")):
            with mock.patch.object(transport, "http", side_effect=answers):
                with self.assertRaisesRegex(SystemExit, "^the sign-in to %s stopped: the brain's %s lacks a part" % (self.brain, which)):
                    send.sign_in(self.brain, Browser(), timeout=10)

    def test_a_token_answer_that_lacks_a_part_ends_in_words(self):
        for tokens in ({"access_token": "a"}, {"access_token": "a", "refresh_token": "r", "expires_in": "soon"},
                       {"access_token": "a", "refresh_token": "r", "expires_in": 1e400}):
            real = transport.http

            def answered(method, url, *args, **kwargs):
                if url.endswith("/token"):
                    return 200, {}, json.dumps(tokens).encode()
                return real(method, url, *args, **kwargs)
            with mock.patch.object(transport, "http", side_effect=answered):
                with self.assertRaisesRegex(SystemExit, "^the sign-in to %s stopped: the brain's token answer" % self.brain):
                    self.signed_in()

    def test_a_request_that_found_no_free_place_ends_in_words(self):
        self.signed_in()
        full = transport.NotSent("not sent: no free place for a request by its deadline")
        with mock.patch.object(transport, "http", side_effect=full):
            with self.assertRaisesRegex(SystemExit, "could not be renewed .not sent"):
                send.SignedIn(self.brain).token(renew=True)
            with self.assertRaisesRegex(SystemExit, "^the sign-in to %s stopped: not sent" % self.brain):
                send.sign_in(self.brain, Browser(), timeout=10)

    def test_a_front_that_refuses_a_librarys_name_is_given_our_own(self):
        _, _, body = transport.http("GET", self.brain + "/agent")
        self.assertEqual(json.loads(body)["agent"], transport.USER_AGENT)


class Addresses(unittest.TestCase):
    def test_an_address_is_https_or_this_machine(self):
        for given, origin in (("https://brain.example/", "https://brain.example"), ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
                              ("http://localhost:8080", "http://localhost:8080")):
            self.assertEqual(address.origin_of(given, "--brain"), origin)
        for given in ("https://me:secret@brain.example", "https://brain.example@other.example", "http://brain.example", "ftp://brain.example", "brain.example"):
            with self.assertRaisesRegex(SystemExit, "--brain"):
                address.origin_of(given, "--brain")


if __name__ == "__main__":
    unittest.main()
