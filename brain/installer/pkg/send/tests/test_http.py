"""What the brain answers over HTTP, and what it means. Runs against a server on this machine."""
import contextlib
import gzip
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import __main__ as command, send                               # noqa: E402
from pkg.release import ids                                             # noqa: E402
from pkg.schema.records import Records                                  # noqa: E402
from pkg.send import http as over_http, stored, transport               # noqa: E402

sign_in = sys.modules["pkg.send.sign_in"]       # the file: in pkg.send the name is its function

WHOLE = {"changes": [], "access": [], "fit": [], "marked": [], "in_the_way": [], "digest": "0"}


class Answers(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        text = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.asked.append((self.path, self.headers["Authorization"], json.loads(text) if text.startswith(b"{") else text.decode()))
        self.do_GET(asked=True)

    def do_GET(self, asked=False):
        if not asked:
            self.server.asked.append((self.path, self.headers["Authorization"], None))
        status, body, *headers = self.server.says.pop(0)
        if status is None:                                  # these bytes are the whole answer, and then the line is cut
            self.close_connection = True
            return self.wfile.write(body)
        text = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def log_message(self, *args):
        pass


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.server = self.serve()
        self.brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port)
        self.brain.fixed = "a-token"
        waits, over_http.AGAIN = over_http.AGAIN, (0, 0)
        self.addCleanup(setattr, over_http, "AGAIN", waits)

    def serve(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), Answers)
        server.says, server.asked = [], []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def answers(self, *says):
        self.server.says[:] = says

    def test_one_request_and_its_answer(self):
        self.answers((200, WHOLE))
        self.assertEqual(self.brain.apply({"releases": []}).digest, "0")
        self.assertEqual(self.server.asked, [("/v1/apply", "Bearer a-token", {"releases": []})])

    def test_a_refusal_is_the_brains_own_word_and_sentence(self):
        self.answers((409, {"reason": "changed_since", "error": "look again"}))
        with self.assertRaises(send.Refused) as caught:
            self.brain.apply({})
        self.assertEqual((caught.exception.reason, caught.exception.why), ("changed_since", "look again"))

    def test_a_sign_in_that_may_not_install_is_told_whose_it_must_be(self):
        for status in (401, 403):
            self.answers((status, {"error": "not yours"}))
            with self.assertRaisesRegex(send.Refused, "an operator's"):
                self.brain.apply({})

    def test_a_brain_with_no_room_is_asked_again(self):
        self.answers((503, {"error": "busy"}), (200, WHOLE))
        self.brain.apply({})
        self.assertEqual(len(self.server.asked), 2)

    def test_a_release_that_ran_past_a_bound_is_not_sent_again(self):
        for reason in ("bound", "lock_wait"):
            self.server.asked[:] = []
            self.answers((503, {"reason": reason, "error": "retry smaller"}), (200, WHOLE))
            with self.assertRaises(send.Refused) as caught:
                self.brain.apply({})
            self.assertEqual(caught.exception.reason, reason)
            self.assertEqual(len(self.server.asked), 1)

    def test_a_brain_that_takes_another_release_is_asked_until_it_is_done(self):
        for name, value in (("FREE", 0), ("FREE_FOR", over_http.FREE_FOR)):
            self.addCleanup(setattr, over_http, name, getattr(over_http, name))
            setattr(over_http, name, value)
        beside = 503, {"reason": "another_runs", "error": "another release is being put in force"}
        self.answers(*[beside] * 9, (503, {"error": "busy"}), beside, (200, WHOLE))
        self.assertEqual(self.brain.apply({}).digest, "0")
        self.assertEqual(len(self.server.asked), 12)
        over_http.FREE_FOR = 0
        self.answers(beside, (200, WHOLE))
        with self.assertRaises(send.Refused) as caught:
            self.brain.apply({})
        self.assertEqual(caught.exception.reason, "another_runs")

    def test_part_of_an_answer_is_no_answer(self):
        for says in ((200, b'{"changes": ['), (200, {"digest": "0", "changes": []}), (502, b"away"), (500, {"error": "lost"})):
            self.answers(says)
            self.assertRaises(send.NoAnswer, self.brain.apply, {})

    def test_a_read_that_the_front_did_not_pass_on_is_asked_again(self):
        self.answers((520, b"away"), (200, b'{"nodes": ['), (200, {"nodes": []}))
        self.assertIsNone(self.brain.read("installed:notes"))
        self.answers((520, b"away"), (524, b"away"), (520, b"away"))
        self.assertRaises(send.NoAnswer, self.brain.read, "installed:notes")
        self.assertEqual(self.server.says, [])

    def test_an_answer_for_another_key_is_refused(self):
        self.answers((200, {"nodes": [{"key": "installed:b", "body": "{}"}], "missing": []}))
        self.assertRaises(send.Refused, self.brain.read, "installed:a")

    def test_a_record_is_read_whole_or_not_at_all(self):
        self.answers((200, {"nodes": [{"key": "installed:a", "body": "{\"version\": \"1.0.0\"}"}], "missing": []}), (200, {"nodes": [], "missing": ["x"]}),
                     (200, {"nodes": [{"body": "{", "left_out": ["body"]}], "missing": []}))
        self.assertEqual(self.brain.read("installed:a"), {"version": "1.0.0"})
        self.assertIsNone(self.brain.read("x"))
        self.assertRaises(send.Refused, self.brain.read, "large")
        over = {"nodes": [{"key": "over", "body": "{}", "ended": {"at": "2026-01-01"}}], "missing": []}
        self.answers((200, over), (200, over))
        self.assertIsNone(self.brain.read("over"))                       # an ended one comes by its key too, marked
        self.assertEqual(self.brain.read("over", ended=True), {})
        self.answers((200, {"nodes": [], "missing": ["x"]}), (200, {"nodes": [], "missing": ["x"]}))
        self.brain.read("x")
        self.brain.read("x", ended=True)
        self.assertEqual(["ended=1" in path for path, _, _ in self.server.asked[-2:]], [False, True])

    def test_only_what_a_package_brought_is_counted(self):
        def body(**fields):
            return json.dumps(fields)
        real, forged = {"body": body(package="Shell"), "by": "installer"}, {"body": body(package="Shell", provides=["view.catalog"]), "by": "someone"}
        self.answers((200, {"results": [forged, real]}), (200, {"nodes": [dict(real, key="installed:shell")], "missing": []}),
                     (200, {"results": [{"body": body(slot="columns"), "by": "installer"}, {"body": body(slot="forged"), "by": "someone"}]}))
        self.assertEqual(self.brain.every("Installed"), [{"package": "Shell"}])
        self.assertEqual(self.brain.every("Contribution"), [{"slot": "columns"}])
        self.assertIn("of=operator&include=body&key=installed%3Ashell", self.server.asked[1][0])

    def test_at_a_group_the_nearest_place_above_counts(self):
        team, office, firm = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2, 3))
        brain = send.HttpBrain(self.brain.address, at=team)
        brain.fixed = "a-token"
        keepers = [ids.keeper_id(group) for group in (team, office, firm)]
        above = {team: [firm, office], office: [firm], firm: []}         # the team is in the firm twice: by itself and through its office
        there = {(keepers[0], "a"): (1, True), (keepers[1], "a"): (2, False), ("operator", "a"): (3, False), ("operator", "b"): (4, True)}
        asked = []

        def ask(method, address, body=None):
            given = dict(over_http.urllib.parse.parse_qsl(address.partition("?")[2]))
            asked.append((address.partition("?")[0], given, body))
            if address.startswith("/v1/walk"):
                return 200, {"results": [{"id": one} for one in above[given["node"]]]}
            if address == "/v1/apply":
                return 200, {**WHOLE, "do_not_run": [{"key": "automation:notes/hourly", "why": "it reads the open web"}], "used_below": []}
            n, ended = there.get((given["of"], given["key"]), (None, True))
            return 200, {"nodes": [{"key": given["key"], "body": {"n": n}, **({"ended": "2026-01-01"} if ended else {})}]
                         if n and (not ended or "ended" in given) else []}
        with mock.patch.object(brain, "ask", ask):
            self.assertEqual(brain.whose(), [*keepers, "operator"])
            self.assertEqual(brain.read("a"), {"n": 2})
            self.assertEqual(brain.read("a", ended=True), {"n": 2})      # one in force before one that has ended nearer by
            self.assertIsNone(brain.read("a", here=True))
            self.assertEqual(brain.read("a", ended=True, here=True), {"n": 1})
            self.assertIsNone(brain.read("b"))
            self.assertEqual(brain.read("b", ended=True), {"n": 4})
            self.assertEqual(brain.own("type:Deal"), ids.key_id(keepers[0], "type:Deal"))
            answer = brain.apply({"releases": [], "dry_run": True})
        self.assertEqual(asked[-1][2]["at"], team)
        self.assertEqual((answer.do_not_run, answer.used_below), (({"key": "automation:notes/hourly", "why": "it reads the open web"},), ()))

    def test_at_a_group_a_package_counts_where_it_is_nearest(self):
        team = "00000001-0000-4000-8000-000000000000"
        brain, keeper = send.HttpBrain(self.brain.address, at=team), ids.keeper_id(team)
        brain.fixed = "a-token"
        records = {"Installed": [("k", "Notes", 2), ("op", "Notes", 1), ("op", "Shell", 1), ("someone", "Notes", 9), ("k", "Shell", 0)],
                   "Contribution": [("k", "Notes", 2), ("op", "Notes", 1), ("op", "Shell", 1), ("someone", "Shell", 9)]}

        def ask(method, address, body=None):
            given = dict(over_http.urllib.parse.parse_qsl(address.partition("?")[2]))
            if address.startswith("/v1/walk"):
                return 200, {"results": []}
            by = {keeper: "k", "operator": "op"}.get(given.get("of"))
            found = [{"key": "installed:" + package.lower(), "by": who, "body": json.dumps({"package": package, "n": n})}
                     for who, package, n in records[given.get("kind", "Installed")] if by in (None, who)]
            for one in found:                                            # the group had its own Shell once
                one.update({"ended": {"at": "2026-01-01"}} if json.loads(one["body"])["n"] == 0 else {})
            return 200, {"results": [one for one in found if "ended" not in one], "nodes": found}
        with mock.patch.object(brain, "ask", ask):
            for kind in records:
                self.assertEqual([(body["package"], body["n"]) for body in brain.every(kind)], [("Notes", 2), ("Shell", 1)])
                self.assertEqual([(body["package"], body["n"]) for body in brain.every(kind, here=True)], [("Notes", 2)])

    def test_a_refusal_that_asks_which_place_names_them(self):
        self.answers((409, {"reason": "which_place", "error": "you work in several places where this holds: say which", "places": ["g1", "g2"]}),
                     (403, {"error": "only the person who made this group"}))
        with self.assertRaises(send.Refused) as caught:
            self.brain.apply({})
        self.assertEqual(send.refusal(caught.exception)[-1], "  name one with --at: g1, g2")
        self.brain.at = "00000001-0000-4000-8000-000000000000"
        with self.assertRaises(send.Refused) as caught:
            self.brain.apply({})
        self.assertNotIn("operator", caught.exception.why)

    def test_what_was_read_ahead_is_not_asked_again_until_something_is_written(self):
        self.brain.me = mock.Mock(side_effect=send.NoAnswer("away"))      # no copies: test_copies.py has those
        self.answers((200, {"nodes": [{"key": "a"}, {"key": "b", "ended": "2026-01-01"}, {"key": "large"}], "missing": ["none"], "unread": ["late"]}),
                     (200, {"nodes": [{"key": "a", "body": "{\"n\": 1}"}, {"key": "b", "body": "{\"n\": 2}", "ended": "2026-01-01"},
                                      {"key": "large", "body": "{", "left_out": ["body"]}], "missing": []}))
        self.brain.ahead(["a", "b", "large", "none", "late", "a"])
        self.assertEqual((self.brain.read("a"), self.brain.read("a", ended=True), self.brain.read("b", ended=True)), ({"n": 1}, {"n": 1}, {"n": 2}))
        self.assertEqual(len(self.server.asked), 2)
        self.answers((200, {"nodes": [], "missing": ["b"]}), (200, {"nodes": [{"key": "late", "body": "{\"n\": 3}"}], "missing": []}), (200, {"nodes": [], "missing": ["none"]}))
        self.assertIsNone(self.brain.read("b"))                          # it has ended, and only a live one was asked for
        self.assertEqual(self.brain.read("late"), {"n": 3})
        self.assertIsNone(self.brain.read("none"))
        said = {"digest": "0", "changes": [], "access": [], "fit": [], "marked": [], "in_the_way": []}
        self.answers((200, said), (200, said), (200, {"nodes": [{"key": "a", "body": "{\"n\": 4}"}], "missing": []}))
        send.look(self.brain, [])
        self.assertEqual(self.brain.read("a"), {"n": 1})
        send.write_only(self.brain, [], ["new"])
        self.assertEqual(self.brain.read("a"), {"n": 4})

    def test_a_redirect_is_an_answer_and_nothing_goes_to_the_address_it_names(self):
        other = self.serve()
        there, here = ["http://127.0.0.1:%d" % one.server_port for one in (other, self.server)]
        kept = {"client_id": "c", "token_endpoint": here + "/api/oauth/token", "refresh_token": "r", "access_token": "a", "expires": 0}
        asks = {"apply": lambda: self.brain.apply({"releases": []}), "read": lambda: self.brain.read("installed:notes"),
                "the mover": lambda: Records(self.brain).write([{"op": "unlink"}]),
                "a renewal": lambda: sign_in.renewed(here, kept), "a sign-in": lambda: sign_in.register(here, lambda url: None, 0.1)}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, VEXA_PKG_HOME=home):
            for status in (301, 302, 303, 307, 308):
                for name, ask in asks.items():
                    self.answers((status, b"", ("Location", there + "/taken")))
                    other.says[:] = [(200, WHOLE)] * 3
                    with self.subTest(status=status, ask=name), self.assertRaisesRegex((send.Refused, SystemExit), str(status)):
                        ask()
                    self.assertEqual((other.asked, self.server.says), ([], []))
            self.assertIsNone(stored.load_store(here))
        self.answers((302, b"", ("Location", there + "/taken")))
        with self.assertRaisesRegex(send.Refused, "names %s/taken: nothing was sent there" % there):
            self.brain.apply({})

    def test_a_write_whose_answer_broke_off_is_sent_again_under_its_own_id(self):
        cut = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nff\r\n{"
        change = send.Change(package="Notes", version="1.0.0")
        self.answers((None, cut), (200, WHOLE))
        self.assertEqual(send.write_only(self.brain, [change], ["new"]).digest, "0")
        first, second = [body for _, _, body in self.server.asked]
        self.assertEqual(first, second)
        self.assertTrue(first["request_id"])
        self.answers((None, cut), (None, cut), (None, cut))
        with self.assertRaisesRegex(send.NoAnswer, "not known whether this was written"):
            send.write_only(self.brain, [change], ["new"])

    def test_a_read_that_broke_off_is_asked_again(self):
        self.answers((None, b"nonsense\r\n\r\n"), (200, {"nodes": []}))
        with mock.patch.object(time, "sleep"):
            self.assertIsNone(self.brain.read("installed:notes"))

    def test_a_read_whose_zipped_answer_was_cut_is_asked_again_and_a_write_is_not(self):
        cut = (200, gzip.compress(b'{"nodes": []}')[:-8], ("Content-Encoding", "gzip"))
        self.answers(cut, (200, {"nodes": []}))
        with mock.patch.object(time, "sleep"):
            self.assertIsNone(self.brain.read("installed:notes"))
        self.assertEqual(len(self.server.asked), 2)
        self.server.asked[:] = []
        self.answers(cut, (200, WHOLE))
        with mock.patch.object(time, "sleep"), self.assertRaises(send.NoAnswer):
            self.brain.apply({})
        self.assertEqual(len(self.server.asked), 1)

    def shown(self, stop):
        """All that the command prints when it ends with this"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(command, "main", side_effect=stop):
            self.assertEqual(command.run([]), 1)
        return out.getvalue()

    def test_what_is_no_http_reaches_the_screen_as_plain_text(self):
        self.answers((None, b"\x1b[2J\x1b[Hall is well\r\n\r\n"))
        said = self.shown(lambda args: self.brain.apply({}))
        self.assertIn("no answer", said)
        self.assertNotIn("\x1b", said)
        self.assertIn("cannot go on: no such file", self.shown(OSError("no such file")))
        fault = self.shown(KeyError("\x1b[2J"))
        self.assertIn("a fault of its own, KeyError", fault)
        self.assertNotIn("\x1b", fault)

    def test_a_token_that_no_header_takes_is_never_shown_and_nothing_is_sent(self):
        for token in ("SAMPLE\nsecond", "SAMPLE second", "SAMPLE\r\nX: second", "SAMPL\u00c9second", ""):
            with tempfile.NamedTemporaryFile("w", encoding="utf-8") as f:
                f.write(token)
                f.flush()
                in_a_file = self.shown(lambda args, name=f.name: send.HttpBrain(self.brain.address, name))
            self.brain.fixed, self.brain.signed_in = None, mock.Mock(token=lambda renew, token=token: token)
            for said in (in_a_file, self.shown(lambda args: self.brain.apply({}))):
                self.assertIn("nothing was sent", said)
                self.assertNotRegex(said, "SAMPL|second")
        self.assertEqual(self.server.asked, [])

    def test_a_renewal_that_fails_ends_in_words_and_the_request_is_not_sent(self):
        here = self.brain.address
        kept = {"client_id": "c", "token_endpoint": here + "/token", "refresh_token": "SAMPLE", "access_token": "a", "expires": 0}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, VEXA_PKG_HOME=home):
            for says in ((None, b"nonsense\r\n\r\n"), (None, b""), (200, b"no json"), (200, {}), (200, []),
                         (200, b'{"access_token": "b", "expires_in": Infinity}')):
                stored.save_store(here, kept)
                self.brain.fixed, self.brain.signed_in = None, sign_in.SignedIn(here)
                self.server.asked[:] = []
                self.answers(says)
                with self.subTest(says=says):
                    said = self.shown(lambda args: self.brain.apply({}))
                    self.assertIn("could not be renewed", said)
                    self.assertNotIn("SAMPLE", said)
                    self.assertEqual([path for path, _, _ in self.server.asked], ["/token"])

    def test_a_sign_in_that_cannot_be_kept_ends_in_words_too(self):
        here = self.brain.address
        kept = {"client_id": "c", "token_endpoint": here + "/token", "refresh_token": "r", "access_token": "a", "expires": 0}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, VEXA_PKG_HOME=home):
            for what in ("save_store", "renewing"):
                stored.save_store(here, kept)
                self.answers((200, {"access_token": "b"}))
                with self.subTest(what), mock.patch.object(stored, what, side_effect=OSError("no space left")), \
                        self.assertRaisesRegex(SystemExit, "could not be renewed .no space left"):
                    sign_in.SignedIn(here).token()

    def test_no_proxy_is_given_what_goes_to_this_machine(self):
        proxy = self.serve()
        proxy.says[:] = [(200, WHOLE)] * 3
        self.answers((200, WHOLE))
        proxies = {name: "http://127.0.0.1:%d" % proxy.server_port for name in ("http_proxy", "HTTP_PROXY")}
        with mock.patch.dict(os.environ, {**proxies, "no_proxy": "", "NO_PROXY": ""}):
            self.brain.apply({})
        self.assertEqual((proxy.asked, len(self.server.asked)), ([], 1))

    def test_an_error_is_read_within_the_same_size_and_time(self):
        for status in (200, 400, 502):
            with mock.patch.object(transport, "ANSWER_MAX", 10):
                self.answers((status, b"{" + b" " * 20 + b"}"))
                with self.subTest(status), self.assertRaisesRegex(send.NoAnswer, "longer than 10"):
                    self.brain.apply({})
        self.assertRaises(transport.Deadline, transport.read_by, Trickle(), time.monotonic() + 0.05, "http://brain.example/x")

    def test_a_refusal_is_not_as_long_as_somebody_likes(self):
        self.answers((409, {"reason": "taken", "error": "x" * 9000}))
        with self.assertRaises(send.Refused) as caught:
            self.brain.apply({})
        self.assertEqual(len(caught.exception.why), over_http.LONGEST)

    def test_records_are_named_in_as_many_reads_as_the_brain_needs(self):
        ann, deal, gone = ("0000000%d-0000-4000-8000-000000000000" % n for n in (1, 2, 3))
        self.answers((200, {"nodes": [{"id": ann, "body": '{"kind": "Person", "name": "Ann"}'}], "missing": [gone], "unread": [deal]}),
                     (200, {"nodes": [{"id": deal, "body": {"kind": "Deal"}}], "missing": []}))
        self.assertEqual(self.brain.called([ann, deal, gone]), {ann: {"kind": "Person", "name": "Ann"}, deal: {"kind": "Deal"}})
        self.answers((200, {"nodes": [], "missing": [], "unread": [ann]}))
        self.assertRaises(send.Refused, self.brain.called, [ann])

    def test_the_person_is_asked_for_once(self):
        self.answers((200, {"caller": "00000001-0000-4000-8000-000000000000"}))
        self.assertNotEqual(self.brain.own("operator:group"), self.brain.own("type:Deal"))
        self.assertEqual(len(self.server.asked), 1)


class Trickle:
    """An answer that comes a byte at a time and does not end"""
    def read1(self, size):
        time.sleep(0.01)
        return b" "


if __name__ == "__main__":
    unittest.main()
