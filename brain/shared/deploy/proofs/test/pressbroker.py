#!/usr/bin/env python3
"""shared/deploy/proofs/test/pressbroker.py · STAND ONLY: the broker side of a server press (core/api/connections/calls.py "server presses"). It
VERIFIES every call with the vendored credential-broker.v1 verifier (core/api/broker_assertion.verify) and the one role key it
holds, keeps ONE answer per request id (the id is the call's idempotency key: a repeat gets the first answer and makes nothing
new), and counts both: how often each request id was delivered, and how often something was made for it. Calls nothing outside.

  PRESS_ROLE=<role> PRESS_KEY_FILE=<the role key> BROKER_PORT=8099 python shared/deploy/proofs/test/pressbroker.py
  GET /calls -> {"delivered": {request: times}, "made": {request: times}, "seen": [{role, actor, path, body, browser}], "refused": n}
"""
import json, os, sys, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from core.api.connections import assertion as BA

ROLE = os.environ["PRESS_ROLE"]
KEY = BA.load_key(os.environ["PRESS_KEY_FILE"])
HOST = os.environ.get("PRESS_HOST", "checkout.example.com")
KEPT, DELIVERED, MADE, SEEN, REFUSED, LK = {}, {}, {}, [], [0], threading.Lock()


def key_for(role):
    if role != ROLE: raise KeyError(role)          # this broker holds one role's key: any other role is refused
    return KEY


class B(BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def out(s, st, obj):
        raw = json.dumps(obj).encode()
        s.send_response(st); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(raw))); s.end_headers(); s.wfile.write(raw)
    def do_GET(s):
        if s.path != "/calls": return s.out(404, {"error": "no such path"})
        with LK: return s.out(200, {"delivered": dict(DELIVERED), "made": dict(MADE), "seen": SEEN[-200:], "refused": REFUSED[0]})
    def do_POST(s):
        body = s.rfile.read(int(s.headers.get("Content-Length") or 0))
        try: claims = BA.verify(s.headers.get(BA.HEADER) or "", key_for=key_for, method="POST", path=s.path, body=body)
        except Exception as e:
            with LK: REFUSED[0] += 1
            return s.out(401, {"detail": "refused %s" % type(e).__name__})
        b = json.loads(body); rid = b.get("request")
        with LK:
            SEEN.append({"role": claims["role"], "actor": claims["actor"], "path": s.path, "body": b,
                         "browser": [k for k in ("Origin", "Sec-Fetch-Site", "Cookie") if s.headers.get(k) is not None]})
            DELIVERED[rid] = DELIVERED.get(rid, 0) + 1
            if rid not in KEPT:
                MADE[rid] = MADE.get(rid, 0) + 1
                KEPT[rid] = {"state": "created", "url": "https://%s/c/%d" % (HOST, len(KEPT))}
            return s.out(200, KEPT[rid])


if __name__ == "__main__":
    ThreadingHTTPServer((os.environ.get("BROKER_BIND", "127.0.0.1"), int(os.environ.get("BROKER_PORT", "8099"))), B).serve_forever()
