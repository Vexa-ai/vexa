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
from pkg.send import HttpBrain, asked, counting, transport                  # noqa: E402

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

with counting() as count:
    brain.find("Installed")                                     # three pages, one after another
    brain.ahead(["release:p%d@1.0.0" % n for n in range(120)])   # revisions, then bodies, side by side
    for n in range(10):
        brain.read("type:t%d" % n)                              # one record at a time
check("no more than AT_ONCE requests are at the brain at once", Seen.most_open <= transport.AT_ONCE, Seen.most_open)
check("each answer is counted", asked(count)[0] == Seen.requests, (asked(count), Seen.requests))
check("a request is counted under the route it was asked for", {route for _, _, route, _ in count} == {"find", "nodes", "whoami"}, {route for _, _, route, _ in count})

counted = len(count)
brain.read("type:later")
check("a closed count is given nothing, and none is kept", (len(count), transport.COUNTS) == (counted, []), (len(count), transport.COUNTS))
with counting() as count:
    transport.http("GET", "http://127.0.0.1:%d/v1/find/a-word-the-server-chose" % server.server_port)
check("what no caller named is a sign-in's, never a part of its address", [route for _, _, route, _ in count] == ["signin"], count)


def with_no_place(free_after, method="GET", timeout=0.2):
    """What a request does while every place is taken for `free_after` seconds: its status, or the name of what it raised"""
    for _ in range(transport.AT_ONCE):
        transport.OPEN_NOW.acquire()
    free = threading.Timer(free_after, lambda: transport.OPEN_NOW.release(transport.AT_ONCE))
    free.start()
    try:
        return transport.http(method, "http://127.0.0.1:%d/v1/find" % server.server_port, timeout=timeout, route="find")[0]
    except Exception as error:
        return type(error).__name__
    finally:
        free.join()


transport.time = type("Quick", (), {"monotonic": time.monotonic, "sleep": staticmethod(lambda seconds: None)})      # no pause between two tries
check("a read that finds no free place is tried again", with_no_place(0.3) == 200)
check("and ends as not sent after three", with_no_place(0.9) == "NotSent")
sent = Seen.requests
check("a write that finds none is not tried again", with_no_place(0.3, "POST") == "NotSent" and Seen.requests == sent, Seen.requests - sent)
LAG = 0.3
check("the wait for a place takes nothing from the time to answer", with_no_place(0.3, timeout=0.4) == 200)
server.shutdown()
sys.exit(1 if failures else 0)
