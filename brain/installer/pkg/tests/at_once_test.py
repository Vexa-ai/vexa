"""At most AT_ONCE requests are at the brain at a time, from all threads of a command, and each is counted (pkg/send/transport.py).

A small stand-in answers /v1/find and /v1/nodes, waits LAG_MS (default 80) on each request, and counts the requests open at once.
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import where                                                         # noqa: F401  (makes `import pkg` work)
from pkg.send import HttpBrain, asked, transport                  # noqa: E402

LAG = int(os.environ.get("LAG_MS", "80")) / 1000
failures = 0


def check(what, ok, got=None):
    global failures
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else " %r" % (got,)))
    failures += not ok


class Seen:
    lock = threading.Lock()
    requests = open_now = most_open = 0


class Brain(BaseHTTPRequestHandler):
    def do_GET(self):
        with Seen.lock:
            Seen.requests += 1
            Seen.open_now += 1
            Seen.most_open = max(Seen.most_open, Seen.open_now)
        time.sleep(LAG)
        url = urllib.parse.urlsplit(self.path)
        asked = urllib.parse.parse_qs(url.query)
        if url.path == "/v1/find":
            page = int((asked.get("cursor") or ["0"])[0])
            answer = {"results": [{"id": str(page), "by": "x", "body": "{}"}], **({"cursor": str(page + 1)} if page < 2 else {})}
        else:
            answer = {"nodes": [{"key": key, "body": {"at": key}, "rev": 1} for key in asked.get("key", [])], "missing": []}
        body = json.dumps(answer).encode()
        with Seen.lock:
            Seen.open_now -= 1
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


os.environ["VEXA_PKG_COPIES"] = tempfile.mkdtemp()
server = ThreadingHTTPServer(("127.0.0.1", 0), Brain)
threading.Thread(target=server.serve_forever, daemon=True).start()
brain = HttpBrain("http://127.0.0.1:%d" % server.server_port, token="t")

before = asked()
brain.find("Installed")                                     # three pages, one after another
brain.ahead(["release:p%d@1.0.0" % n for n in range(120)])   # revisions, then bodies, side by side
for n in range(10):
    brain.read("type:t%d" % n)                              # one record at a time
check("no more than AT_ONCE requests are at the brain at once", Seen.most_open <= transport.AT_ONCE, Seen.most_open)
check("each answer is counted", asked()[0] - before[0] == Seen.requests, (asked(), before, Seen.requests))
server.shutdown()
sys.exit(1 if failures else 0)
