"""Copies of what the brain gave: an install reads the same with them, without them, and with bad ones. A server on this machine."""
import concurrent.futures
import http.server
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import send                                                    # noqa: E402
from pkg.send import copies as kept                                     # noqa: E402

sign_in = sys.modules["pkg.send.sign_in"]       # the file: in pkg.send the name is its function
ANN, BOB = ("0000000%d-0000-4000-8000-000000000000" % n for n in (1, 2))
KEYS = ["release:Notes@1.0.0", "release:Starter@2.0.0", "type:Note", "type:none"]


class Holds(http.server.BaseHTTPRequestHandler):
    """A brain that holds records at keys, and says how many bodies it gave"""
    def do_GET(self):
        path, _, query = self.path.partition("?")
        asked = urllib.parse.parse_qs(query)
        here = self.server
        here.paths.append(path)
        if path == "/v1/whoami":
            status, body = (200, {"caller": here.caller}) if here.caller else (403, {"error": "no", "reason": "not_allowed"})
        elif path == "/v1/find":
            status, body = 200, {"results": [dict(one, left_out=[{"name": "body"}]) if key in here.cut else one for key, one in here.records.items() if json.loads(one["body"]).get("kind") == asked["kind"][0]]}
        elif path == "/v1/walk":
            status, body = 200, {"results": []}                 # the group is in no other
        else:
            whole, records = asked["include"] == ["body"], here.records if asked["of"] == ["operator"] else here.of_group
            nodes = [dict(records[key], key=key) for key in asked["key"] if key in records]
            for node in nodes:
                if not whole:
                    del node["body"]
                elif node["key"] in here.cut:
                    node.update(body=node["body"][:5], left_out=[{"name": "body"}])
                else:
                    here.gave.append(node["key"])
            status, body = 200, {"nodes": nodes, "missing": [key for key in asked["key"] if key not in records]}
        text = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def log_message(self, *args):
        pass


class WithCopies(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = os.path.join(folder.name, "pkg")
        there = mock.patch.dict(os.environ, VEXA_PKG_COPIES=self.top)
        there.start()
        self.addCleanup(there.stop)
        self.server = self.serve()
        self.files = "file \u00e9 \ud800 " * 500
        for n, key in enumerate(KEYS[:3]):
            self.file(key, 1, n=n)

    def serve(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Holds)
        server.records, server.of_group, server.gave, server.paths, server.cut, server.caller = {}, {}, [], [], set(), ANN
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def file(self, key, rev, **body):
        self.server.records[key] = {"id": "id of " + key, "rev": rev, "by": ANN, "at": "2026-01-0%d" % rev, "body": json.dumps(dict(body, files=self.files))}

    def reads(self, server=None, at=None):
        """({key: its body} of one run that reads ahead, the keys whose bodies the brain gave for it)"""
        server = server or self.server
        server.gave[:] = []
        brain = send.HttpBrain("http://127.0.0.1:%d" % server.server_port, token="a-token", at=at)
        brain.ahead(KEYS)
        return {key: brain.read(key, ended=True) for key in KEYS}, sorted(server.gave)

    def now(self):
        """What the brain holds"""
        return {key: json.loads(self.server.records[key]["body"]) if key in self.server.records else None for key in KEYS}

    def stored(self):
        return sorted(os.path.join(folder, name) for folder, _, names in os.walk(self.top) for name in names)

    def test_a_second_run_reads_the_same_and_is_given_no_body(self):
        self.assertEqual(self.reads(), (self.now(), KEYS[:3]))
        self.assertEqual(self.reads(), (self.now(), []))

    def test_only_what_changed_is_brought(self):
        self.reads()
        self.file(KEYS[1], 2, n="another")
        self.assertEqual(self.reads(), (self.now(), [KEYS[1]]))
        self.assertEqual(self.reads(), (self.now(), []))

    def test_a_copy_of_the_same_number_but_another_writing_is_not_used(self):
        """a brain put back from a backup counts its revisions again"""
        self.reads()
        for field, other in (("at", "2026-02-02"), ("by", BOB), ("id", "another id")):
            self.file(KEYS[0], 1, n=field)
            self.server.records[KEYS[0]][field] = other
            self.assertEqual(self.reads(), (self.now(), [KEYS[0]]))

    def test_a_damaged_copy_is_brought_again(self):
        self.reads()
        def read_file(path):
            with open(path, "rb") as f:
                return f.read()
        whole = {path: read_file(path) for path in self.stored()}
        first = self.stored()[0]
        for what, bad in (("empty", b""), ("cut", whole[first][:-40]), ("one byte", whole[first][:200] + b"x" + whole[first][201:]),
                          ("no seal", whole[first].partition(b"\n")[2]), ("another's", whole[self.stored()[1]]), ("noise", os.urandom(300))):
            with self.subTest(what):
                with open(first, "wb") as f:
                    f.write(bad)
                read, gave = self.reads()
                self.assertEqual((read, len(gave)), (self.now(), 1))
                self.assertEqual(read_file(first), whole[first])

    def test_a_record_that_came_cut_is_never_kept(self):
        self.server.cut.add(KEYS[0])
        with self.assertRaises(send.Refused):
            self.reads()
        self.assertEqual(len(self.stored()), 2)
        self.server.cut.clear()
        self.assertEqual(self.reads(), (self.now(), [KEYS[0]]))

    def test_a_record_that_is_gone_or_ended_is_so_whatever_was_kept(self):
        self.reads()
        self.server.records[KEYS[1]]["ended"] = {"at": "2026-01-03"}
        del self.server.records[KEYS[0]]
        self.assertEqual(self.reads(), (self.now(), []))
        brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port, token="a-token")
        brain.ahead(KEYS)
        self.assertEqual({key: ended for key, (ended, _) in brain.reads.held.items()}, {("operator", KEYS[1]): True, ("operator", KEYS[2]): False})

    def test_at_a_group_its_own_record_and_everyones_at_one_key_are_two_copies(self):
        self.reads()
        self.server.of_group[KEYS[0]] = {"id": "the group's", "rev": 1, "by": BOB, "at": "2026-01-01", "body": json.dumps({"n": "the group's"})}
        now = {**self.now(), KEYS[0]: {"n": "the group's"}}
        self.assertEqual(self.reads(at=BOB), (now, [KEYS[0]]))
        self.assertEqual(self.reads(at=BOB), (now, []))
        self.assertEqual(self.reads(), (self.now(), []))

    def test_each_person_and_each_brain_has_copies_of_its_own(self):
        self.reads()
        self.server.caller = BOB
        self.assertEqual(self.reads(), (self.now(), KEYS[:3]))
        other = self.serve()
        other.records.update(self.server.records)
        self.assertEqual(self.reads(other), (self.now(), KEYS[:3]))
        self.assertEqual(len(self.stored()), 9)

    def test_who_asks_is_no_path(self):
        for caller in (None, "../../out", "", 7):
            self.server.caller = caller
            self.assertEqual(self.reads(), (self.now(), KEYS[:3]))
        self.assertEqual(self.stored(), [])

    def test_only_this_account_can_read_them_and_one_that_others_can_is_not_used(self):
        self.reads()
        for folder, folders, _ in os.walk(self.top):
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode) & 0o077 if folder == self.top or not folders else 0, 0)
        self.assertEqual({stat.S_IMODE(os.stat(path).st_mode) for path in self.stored()}, {0o600})
        first, second = self.stored()[:2]
        os.chmod(first, 0o644)
        self.assertEqual(len(self.reads()[1]), 1)
        self.assertEqual(stat.S_IMODE(os.stat(first).st_mode), 0o600)
        os.rename(second, second + ".moved")
        os.symlink(second + ".moved", second)
        read, gave = self.reads()
        self.assertEqual((read, len(gave)), (self.now(), 1))

    def test_a_place_that_cannot_be_written_stops_nothing(self):
        with open(self.top, "w"):
            pass
        for _ in range(2):
            self.assertEqual(self.reads(), (self.now(), KEYS[:3]))

    def test_what_nothing_used_for_a_month_goes(self):
        self.reads()
        first, second = self.stored()[:2]
        with open(first + ".1.1.tmp", "w"):
            pass
        old = time.time() - kept.UNUSED - 60
        for path in (first, first + ".1.1.tmp"):
            os.utime(path, (old, old))
        os.utime(second, (old + 3600, old + 3600))
        beside = os.path.join(os.path.dirname(first), "notes.txt")
        with open(beside, "w"):
            pass
        os.utime(beside, (old, old))
        self.assertEqual(len(self.reads()[1]), 1)
        self.assertTrue(os.path.exists(beside))                                  # not a copy: it is somebody else's
        os.remove(beside)
        self.assertEqual(len(self.stored()), 3)
        self.assertGreater(os.stat(second).st_mtime, time.time() - 60)           # its use counts

    def test_nothing_goes_from_a_folder_that_a_link_leads_to(self):
        self.reads()
        folder, elsewhere = os.path.dirname(self.stored()[0]), os.path.join(self.top, "elsewhere")
        os.rename(folder, elsewhere)
        os.symlink(elsewhere, folder)
        for name in os.listdir(elsewhere):
            os.utime(os.path.join(elsewhere, name), (1, 1))
        there = len(os.listdir(elsewhere))
        kept.Copies("http://127.0.0.1:%d" % self.server.server_port, ANN).drop_unused()
        self.assertEqual(len(os.listdir(elsewhere)), there)

    def test_another_brains_and_persons_old_copies_go_too(self):
        other = kept.Copies("https://elsewhere.example", BOB)
        other.put("k", [1, 1, BOB, "t"], "old")
        os.utime(other.path("k"), (1, 1))
        kept.Copies("https://here.example", ANN).drop_unused()
        self.assertFalse(os.path.exists(other.path("k")))

    def test_beyond_the_ceiling_the_least_lately_used_go(self):
        mine = kept.Copies("https://here.example", ANN)
        for at, key in enumerate(("first", "second")):
            mine.put(key, [1, 1, ANN, "t"], "x" * 100)
            os.utime(mine.path(key), (time.time() - 100 + at, time.time() - 100 + at))
        with mock.patch.object(kept, "CEILING", os.path.getsize(mine.path("second"))):
            mine.drop_unused()
        self.assertEqual([os.path.exists(mine.path(key)) for key in ("first", "second")], [False, True])

    def test_what_an_install_asks_in_any_case_is_asked_together_and_once(self):
        self.file("installed:notes", 1, kind="Installed", package="Notes", release="Notes@1.0.0")
        self.file("contribution:a", 1, kind="Contribution", slot="columns")
        for gave in (["installed:notes", KEYS[0]], ["installed:notes"]):       # who is installed is asked anew each time
            self.server.gave[:], self.server.paths[:] = [], []
            brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port, token="a-token")
            installed = brain.every("Installed", leads=lambda body: ["release:" + body["release"], "type:none"], beside=("Contribution",))
            self.assertEqual([body["package"] for body in installed], ["Notes"])
            self.assertEqual(self.server.paths.count("/v1/find"), 2)
            asked = len(self.server.paths)
            self.assertEqual(brain.read(KEYS[0], ended=True), self.now()[KEYS[0]])
            self.assertIsNone(brain.read("type:none", ended=True))
            self.assertEqual([body["slot"] for body in brain.every("Contribution")], ["columns"])
            self.assertEqual((len(self.server.paths), sorted(self.server.gave)), (asked, gave))

    def test_a_list_that_came_cut_stops_only_what_needs_it(self):
        self.file("installed:notes", 1, kind="Installed", package="Notes", release="Notes@1.0.0")
        self.file("contribution:a", 1, kind="Contribution", slot="columns")
        self.server.cut.add("contribution:a")
        brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port, token="a-token")
        installed = brain.every("Installed", leads=lambda body: ["release:" + body["release"]], beside=("Contribution",))
        self.assertEqual([body["package"] for body in installed], ["Notes"])
        with self.assertRaises(send.Refused):
            brain.every("Contribution")

    def test_a_brain_that_does_not_say_who_asks_is_asked_once(self):
        self.server.caller = None
        brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port, token="a-token")
        for key in KEYS[:3]:
            brain.ahead([key])
        self.assertEqual(self.server.paths.count("/v1/whoami"), 1)

    def test_requests_side_by_side_go_as_the_one_person_whose_sign_in_was_read_first(self):
        signed_in, read = sign_in.SignedIn("https://brain.test"), []

        def slowly(origin):
            read.append(origin)
            time.sleep(0.05)
            return {"access_token": "token-%d" % len(read), "expires": time.time() + 900}
        with mock.patch.object(sign_in, "kept", slowly), concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual({one.result() for one in [pool.submit(signed_in.token) for _ in range(8)]}, {"token-1"})
        self.assertEqual(len(read), 1)

    def test_what_is_read_alone_after_that_is_kept_too(self):
        self.file("release:Late@1.0.0", 1, n=5)
        for expected in (["release:Late@1.0.0"], []):
            self.server.gave[:] = []
            brain = send.HttpBrain("http://127.0.0.1:%d" % self.server.server_port, token="a-token")
            if expected:
                brain.ahead(KEYS)
                self.server.gave[:] = []
            else:
                brain.ahead(["release:Late@1.0.0"])
            brain.read("release:Late@1.0.0")
            self.assertEqual(self.server.gave, expected)


if __name__ == "__main__":
    unittest.main()
