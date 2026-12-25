"""A GET of one bare path segment (/<a-z0-9, then a-z0-9->, 1-40 characters) that no route, root file or
declared path serves answers what / answers: the same status, bytes and headers (but the per-request X-Request-Id, Server-Timing
and Date). Anything else unknown stays 404: two segments, a dot, an upper-case letter, 41 characters, a query / does not read.
Routes and files always win. Offline: H on a free port in this process, seed() and get_bytes() stand-ins, no database.
  python3 core/tests/api/server/test_root_segment.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import bytes as records_bytes
from core.api.records import settings
from core.api.server import app
from core.api.server import handler
from core.api.server import web_paths
import hashlib
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import http.client, importlib.abc, importlib.machinery, os, sys, threading, types


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # as test_host.py: server.py loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

C = client.Checks()
HOME, FILE = "00000000-0000-0000-0000-0000000000b1", "00000000-0000-0000-0000-0000000000b2"
BYTES = {HOME: b"<!doctype html><title>home</title>" + b"x" * 2000, FILE: b"a root file named like a segment"}
ROOTF = {"/": HOME, "/robots": FILE}
PATHS = {"/about": FILE}
settings.seed = lambda: {"shell": ROOTF, "paths": PATHS}
records_bytes.get_bytes = lambda caller, nid: ("text/html; charset=utf-8", BYTES[str(nid)], None)
web_paths.WEBAPP_ORIGIN = "https://web.example.org"

srv = app.Server(("127.0.0.1", 0), handler.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]
VARY = ("x-request-id", "server-timing", "date")


def get(path, method="GET", headers=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    c.request(method, path, headers=headers or {})
    r = c.getresponse(); b = r.read(); c.close()
    return r.status, b, sorted((k.lower(), v) for k, v in r.getheaders() if k.lower() not in VARY)


root = get("/")
C.add("/ answers the home bytes (the stand-in)", root[0] == 200 and root[1] == BYTES[HOME], root[:2])
for segment in ("/partner", "/a", "/0-partner-9", "/" + "a" * 40, "/x-"):
    got = get(segment)
    C.add("a segment answers what / answers, byte for byte, same headers: " + segment[:12], got == root, (got[0], got[2], root[2]))
gz = {"Accept-Encoding": "gzip"}
C.add("...gzip too: the same compressed bytes and headers", get("/partner", headers=gz) == get("/", headers=gz))
etag = dict(root[2]).get("etag")
C.add("...the same ETag revalidates to 304, as /", etag and get("/partner", headers={"If-None-Match": etag}) == get("/", headers={"If-None-Match": etag})
      and get("/", headers={"If-None-Match": etag})[0] == 304)
h = hashlib.sha256(BYTES[HOME]).hexdigest()[:16]
C.add("...with the query / reads (?v=<sha256 prefix>): / 's immutable answer", get("/partner?v=" + h) == get("/?v=" + h)
      and "immutable" in dict(get("/partner?v=" + h)[2]).get("cache-control", ""))
head_segment, head_root = get("/partner", "HEAD"), get("/", "HEAD")
C.add("HEAD of a segment answers what HEAD / answers", head_segment == head_root, (head_segment, head_root))

for bad, why in (("/partner/x", "two segments"), ("/partner/", "a trailing slash (two segments)"), ("/partner.html", "a dot"),
                 ("/Partner", "an upper-case letter"), ("/" + "a" * 41, "41 characters"), ("/-partner", "a leading hyphen"),
                 ("/part_ner", "an underscore"), ("/part%41", "a percent-encoded character"), ("/partner?x=1", "a query / does not read"),
                 ("/partner?v=1&utm=a", "a query key beyond what / reads"), ("/partner?x", "a bare query key")):
    got = get(bad)
    C.add("stays 404: " + why, got[0] == 404 and got[1] != BYTES[HOME], got[:2])
C.add("a POST of a segment is not served as / (GET or HEAD only)", get("/partner", "POST")[0] == 404, get("/partner", "POST")[:2])

hz = get("/healthz")
C.add("a core route still wins (/healthz answers itself)", hz[0] == 200 and b'"ok": true' in hz[1], hz[:2])
C.add("a root file named like a segment still wins (its own bytes)", get("/robots")[1] == BYTES[FILE], get("/robots")[:2])
pr = get("/about")
C.add("a declared path named like a segment still wins (302 to the webapp origin)",
      pr[0] == 302 and dict(pr[2]).get("location") == "https://web.example.org/about", pr)
C.add("/v1 is the versioned API, not a segment", get("/v1")[1] != BYTES[HOME], get("/v1")[:2])
C.add("one_segment itself: GET or HEAD, one segment, only ?v", web_paths.one_segment("GET", "/ab", "") and web_paths.one_segment("HEAD", "/ab", "v=1")
      and not web_paths.one_segment("PUT", "/ab", "") and not web_paths.one_segment("GET", "/", "") and not web_paths.one_segment("GET", "/ab", "v=1&w=2"))

ROOTF.pop("/")
PATHS["/"] = FILE
r2 = get("/")
C.add("no root file / : a segment answers what / answers then too (the declared path's 302)", r2[0] == 302 and get("/partner") == r2, (r2, get("/partner")))
robots = ROOTF.pop("/robots")
r3 = get("/")
C.add("no root file at all and / declared: / still answers the declared path's 302", r3[0] == 302 and dict(r3[2]).get("location") == "https://web.example.org/", r3)
ROOTF["/robots"] = robots
PATHS.pop("/")
C.add("nothing serves / : a segment is 404, as / is", get("/")[0] == 404 and get("/partner")[0] == 404)
srv.shutdown()
C.done("root_segment_test")
