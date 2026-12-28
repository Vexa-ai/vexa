"""Requests above the pool wait their turn: 40 at once on a pool of 2 are all taken; at the cap (the listener's queue, 256) one more
is answered 503 with Retry-After, while /readyz and the stream are answered; and a request's read has a time bound. No database: the
routes are stand-ins. python3 core/tests/api/server/test_at_work.py"""
import os, sys, threading, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
os.environ["BRAIN_POOL_MAX"] = "2"
from core.api.server import handler

bad = 0
def check(what, ok, got=None):
    global bad
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else "  got %r" % (got,)))
    bad += 0 if ok else 1

gate = threading.Event()
def one(path, sent, routed):
    h = handler.H.__new__(handler.H)
    h.path, h.later, h.close_connection = path, None, False
    h.send = lambda code, body=None, **kw: sent.append((path, code, dict(kw.get("headers") or [])))
    h.route = lambda m: (routed.append(path), gate.wait(15))
    h.held("GET")

CAP = 256
sent, routed = [], []
many = [threading.Thread(target=one, args=("/v1/node/%d" % i, sent, routed)) for i in range(40)]
for x in many: x.start()
time.sleep(0.5)
check("40 at once on a pool of 2 are all taken, none refused", len(routed) == 40 and not sent, (len(routed), sent[:3]))
more = [threading.Thread(target=one, args=("/v1/node/m%d" % i, sent, routed)) for i in range(CAP - 40)]
for x in more: x.start()
time.sleep(1.0)
check("256 at work are all taken", len(routed) == CAP and not sent, (len(routed), sent[:3]))
over = threading.Thread(target=one, args=("/v1/node/over", sent, routed)); over.start(); over.join(2)
check("the one above the cap is answered 503", any(p == "/v1/node/over" and c == 503 for p, c, _ in sent), sent[:3])
check("the 503 says when to come back", any(p == "/v1/node/over" and "Retry-After" in hd for p, c, hd in sent), sent[:3])
check("and it reached no route", "/v1/node/over" not in routed)
for p in ("/readyz", "/v1/stream"):
    t = threading.Thread(target=one, args=(p, sent, routed)); t.start(); time.sleep(0.2)
    check(p + " is answered at the cap", p in routed)
gate.set()
for x in many + more: x.join(5)
time.sleep(0.3)
threading.Thread(target=one, args=("/v1/node/z", [], routed)).start(); time.sleep(0.3)
check("once they are done, a request is taken again", "/v1/node/z" in routed)
check("a request's read has a time bound", isinstance(handler.H.timeout, (int, float)) and handler.H.timeout > 0, handler.H.timeout)
print("at work: %d wrong" % bad); sys.exit(1 if bad else 0)
