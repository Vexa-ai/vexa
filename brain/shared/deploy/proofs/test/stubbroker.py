#!/usr/bin/env python3
"""shared/deploy/proofs/test/stubbroker.py · STAND ONLY: a broker that follows broker.v1 (shared/contracts/broker.v1) and calls nothing outside.
It holds the core's public key only, checks each request's Ed25519 signature over the exact body bytes and its sent_at (60 s),
answers only declared connections and calls, keeps ok and refused answers per request_id (the same id gets the same answer and
the "service" is not called again), never keeps failed ones, and counts how often each request_id reached its "service".

  BROKER_CORE_PUB=<core pub PEM> BROKER_PORT=8099 python shared/deploy/proofs/test/stubbroker.py
  GET /calls -> {request_id: times the service was called}; GET /seen -> the last 200 requests as received

Declared (all fixed data):
  clock.items   auth none     -> {"items": [{"id": "a", "n": "1", "at": "2026-11-24T10:00:00+01:00"}, {"id": "b", "n": "x"}], "next": "c<k>"}
                                 where k = 1 + the number of earlier calls whose args carried a cursor
  flaky.get     auth none     -> failed (503, retry_after 1) the first time a request_id is seen, ok {"v": 1} after
  people.read   auth person   -> ok {"who": <as>} when as and grant are given, else refused
  shop.charge   not declared: a money call is never declared (refused like any other undeclared call)
"""
import base64, datetime, json, os, sys, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from core.api.language import check as A
from cryptography.hazmat.primitives import serialization

PUB = serialization.load_pem_public_key(open(os.environ["BROKER_CORE_PUB"], "rb").read())
KEPT, CALLS, SEEN, LK = {}, {}, [], threading.Lock()
DECLARED = {("clock", "items"): "none", ("flaky", "get"): "none", ("people", "read"): "person"}


def answer(req):
    k = (req["connection"], req["call"])
    if k not in DECLARED: return {"status": "refused", "reason": "%s.%s is not declared" % k}
    if DECLARED[k] == "none" and req["as"] is not None: return {"status": "refused", "reason": "a public connection takes no person"}
    if DECLARED[k] == "person" and (req["as"] is None or "grant" not in req): return {"status": "refused", "reason": "no grant for this person"}
    with LK: n = CALLS.get(req["request_id"], 0); CALLS[req["request_id"]] = n + 1
    if k == ("clock", "items"):
        with LK: c = 1 + sum(1 for r in SEEN if r.get("connection") == "clock" and "cursor" in (r.get("args") or {}))
        return {"status": "ok", "answer": {"items": [{"id": "a", "n": "1", "at": "2026-11-24T10:00:00+01:00"}, {"id": "b", "n": "x"}], "next": "c%d" % c}}
    if k == ("flaky", "get"):
        return {"status": "failed", "reason": "the service answered 503", "retry_after": 1} if n == 0 else {"status": "ok", "answer": {"v": 1}}
    return {"status": "ok", "answer": {"who": req["as"]}}


class H(BaseHTTPRequestHandler):
    def log_message(s, *a): pass

    def send(s, st, b):
        raw = json.dumps(b).encode(); s.send_response(st); s.send_header("Content-Type", "application/json")
        s.send_header("Content-Length", str(len(raw))); s.end_headers(); s.wfile.write(raw)

    def do_GET(s):
        with LK:
            if s.path == "/calls": return s.send(200, dict(CALLS))
            if s.path == "/seen": return s.send(200, SEEN[-200:])
        s.send(404, {"error": "no"})

    def do_POST(s):
        if s.path != "/request": return s.send(404, {"error": "no"})
        raw = s.rfile.read(int(s.headers.get("Content-Length") or 0))
        sig = (s.headers.get("Brain-Signature") or "")
        try:
            assert sig.startswith("ed25519=")
            b = sig[8:]; PUB.verify(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)), raw)
            req = json.loads(raw)
        except Exception: return s.send(401, {"error": "bad signature"})
        why = A.check_request(req)
        if why: return s.send(400, {"error": why})
        t = datetime.datetime.fromisoformat(req["sent_at"].replace("Z", "+00:00"))
        if abs((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()) > 60: return s.send(401, {"error": "sent_at is off"})
        with LK:
            SEEN.append(req)
            kept = KEPT.get(req["request_id"])
        if kept: return s.send(200, kept)
        a = dict(answer(req), v=1, request_id=req["request_id"])
        if a["status"] != "failed":
            with LK: KEPT[req["request_id"]] = a
        s.send(200, a)


if __name__ == "__main__":
    ThreadingHTTPServer((os.environ.get("BROKER_BIND", "127.0.0.1"), int(os.environ.get("BROKER_PORT", "8099"))), H).serve_forever()
