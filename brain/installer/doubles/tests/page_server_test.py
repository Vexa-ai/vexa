"""The page's stand-in brain answers a record with its links both ways, as the core does."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from doubles.page_server import door                                     # noqa: E402

PARTS = {"base": {"release.json": {"package": "Base", "sidebar": []}}}
CASE = {"records": {"acme": {"kind": "Company", "name": "Acme"}, "bo": {"kind": "Person", "name": "Bo"},
                    "weekly": {"kind": "Meeting", "name": "Weekly"}},
        "links": [["bo", 102, "acme"], ["bo", 105, "weekly"]]}


class PageServer(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), door(PARTS, CASE, ui=None))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.get("/api/auth/signin/example?callbackUrl=/v1/whoami")

    def get(self, path):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.server.server_port, path)) as answer:
            return answer.read()

    def test_a_record_is_answered_with_its_links_both_ways(self):
        got = json.loads(self.get("/v1/node/bo"))
        self.assertEqual(json.loads(got["body"])["name"], "Bo")
        self.assertEqual(sorted((one["dir"], one["kind"], one["id"]) for one in got["links"]), [("out", 102, "acme"), ("out", 105, "weekly")])
        got = json.loads(self.get("/v1/node/acme"))
        self.assertEqual([(one["dir"], one["kind"], one["id"]) for one in got["links"]], [("in", 102, "bo")])

    def test_a_record_that_is_not_there_is_not_found(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get("/v1/node/nobody")
        self.assertEqual(error.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
