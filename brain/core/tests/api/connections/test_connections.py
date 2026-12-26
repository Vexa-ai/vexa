"""The core stands in for the signed-in person at the credential broker (the connections): start-up refusals,
the pure checks, then the doors over HTTP against a brain-api this test starts itself and a REAL credential broker (Vexa's
credential-broker image) that the caller started on loopback with the same role keys.
  BRAIN_DSN=... BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_PUBKEY=results/api-keys/signer.pub \
  BROKER_URL=http://127.0.0.1:<port> BROKER_KEYS=<dir with human.key, sensors.key> .venv/bin/python core/tests/api/connections/test_connections.py
The broker runs with BROKER_KEYS' human and sensors keys, a placeholder Google client (its consent URL is built, its token exchange
is refused by Google) and VEXA_CONNECTIONS_PRODUCT_REDIRECT=https://brain.example.com/api/auth/callback/google. Without BRAIN_DSN and
BROKER_URL only the offline part runs (and it says so: not a pass of the flow)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker as connections_broker
from core.api.connections import calls as connections_calls
from core.api.connections import feed
from core.api.connections import grants as connections_grants
from core.api.connections import hooks
from core.api.connections import names
from core.api.connections import press as connections_press
from core.api.connections import reader as connections_reader
from core.api.records import keys
from core.api.request import caller_tokens
from core.api.signin import admit
from core.api.signin import binding
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session as signin_session
from core.api.connections import assertion
from core.api.records import kinds
import inspect
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time, urllib.parse

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = keys.fid(1)


import types
stand_in(FakeServer)


def as_declared(vals):
    """this test still states what is declared as the old settings values; this is what landing them gives: account.new:<key>
    (the first entry of a key), account.first_grant, account.grant:<provider>, connect:<name>, sensor:<name>, press.server"""
    d = {}
    na = vals.get("new_account")
    for e in (na.get("entries") if isinstance(na, dict) and isinstance(na.get("entries"), list) else []):
        if isinstance(e, dict) and isinstance(e.get("key"), str) and "account.new:" + e["key"] not in d:
            d["account.new:" + e["key"]] = {k: e[k] for k in ("body", "rights") if k in e}
    if vals.get("first_grant") is not None: d["account.first_grant"] = vals["first_grant"]
    for p, g in (vals.get("account_grants") or {}).items() if isinstance(vals.get("account_grants"), dict) else ():
        d["account.grant:" + p] = g
    for n, x in (vals.get("connect") or {}).items() if isinstance(vals.get("connect"), dict) else ():
        d["connect:" + n] = x
    for n in vals.get("sensors") if isinstance(vals.get("sensors"), list) else ():
        if isinstance(n, str): d["sensor:" + n] = True
    if vals.get("server_presses") is not None: d["press.server"] = vals["server_presses"]
    return d


def _vals(): return (FakeServer.settings() or {}).get("values") or {}
FakeServer.declared = staticmethod(lambda: as_declared(_vals()))                       # server.declared (core_declarations())
FakeServer.core_setting = staticmethod(lambda k: _vals().get(k) if k in ("worker_on", "broker_identity") else None)   # server.core_setting
NOT_BROKER = set()                                             # ids core_broker_ok refuses (the stand checks it on a real core: 75_declarations)
connections_calls.broker_ok = connections_calls.broker_ok_now = lambda b: b not in NOT_BROKER
if not hasattr(FakeServer, "erased"): FakeServer.erased = staticmethod(lambda p: False)   # no tombstone offline
if not hasattr(FakeServer, "AGENT"): FakeServer.AGENT = types.SimpleNamespace(v=None, limited=None); stand_in(FakeServer)   # door_session marks an open person
if not hasattr(FakeServer, "long_lived"): FakeServer.long_lived = staticmethod(lambda: None); FakeServer.unheld = staticmethod(lambda h: None)   # C3b: a feed gives up the request bound
TMP = tempfile.mkdtemp(prefix="connections-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
G = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_GOOGLE_ALLOW": "operator@example.com",
     "BRAIN_GOOGLE_HD": "example.com", "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": keys.fid(1), "PANEL_ORIGIN": "https://brain.example.com"}
config.CFG = config.configure(G)
KH, KS = os.path.join(TMP, "h.key"), os.path.join(TMP, "s.key")
open(KH, "w").write(os.urandom(32).hex() + "\n"); open(KS, "w").write(os.urandom(32).hex())
OK = {"BRAIN_BROKER": "http://brain-broker:8100", "BRAIN_BROKER_HUMAN_KEY_FILE": KH, "BRAIN_BROKER_SENSORS_KEY_FILE": KS}


def conf(**kw):
    e = dict(OK); e.update({k: v for k, v in kw.items() if v is not None})
    for k in [k for k, v in kw.items() if v is None]: e.pop(k, None)
    try: return connections_calls.configure(e)
    except SystemExit as x: return "refused: " + str(x)


# ---- 1. start-up -----------------------------------------------------------------------------------------------------------------
C.add("off: no BRAIN_BROKER -> None", connections_calls.configure({}) is None)
C.add("off but a key file set -> refused", str(conf(BRAIN_BROKER=None)).startswith("refused"))
for bad in ("brain-broker:8100", "http://brain-broker:8100/x", "ftp://b", "http://u@b:1", "http://b?x=1"):
    C.add("refused BRAIN_BROKER %r" % bad, str(conf(BRAIN_BROKER=bad)).startswith("refused"))
C.add("refused: no human key", str(conf(BRAIN_BROKER_HUMAN_KEY_FILE=None)).startswith("refused"))
short = os.path.join(TMP, "short"); open(short, "w").write("abc")
C.add("refused: a short key", str(conf(BRAIN_BROKER_SENSORS_KEY_FILE=short)).startswith("refused"))
pub = os.path.join(TMP, "pub"); open(pub, "wb").write(b"fixture-human-key-not-a-deployment-secret-0001")
C.add("refused: a published fixture key", str(conf(BRAIN_BROKER_HUMAN_KEY_FILE=pub)).startswith("refused"))
C.add("refused: one key for both roles", str(conf(BRAIN_BROKER_SENSORS_KEY_FILE=KH)).startswith("refused"))
sv = config.CFG; config.CFG = None
C.add("refused: connections without Google sign-in", str(conf()).startswith("refused"))
config.CFG = sv
cfg = conf()
C.add("on: keys read (stripped), cookie __Host- on https", isinstance(cfg, dict) and cfg["keys"]["human"] == open(KH).read().strip().encode()
      and cfg["cookie"] == "__Host-brain-connect")
# ---- 2. pure ------------------------------------------------------------------------------------------------------------------
c32 = "a" * 32
for (m, p), want in {("GET", "/api/connections"): ("/api/connections", "human"), ("POST", "/api/connections/setup"): ("/api/setup", "human"),
                     ("POST", "/api/connections/%s/authorize" % c32): ("/api/connections/%s/authorize" % c32, "human"),
                     ("POST", "/api/connections/grants/g-1/revoke"): ("/api/sensor-grants/g-1/revoke", "human"),
                     ("POST", "/api/connections/calendar-changes"): ("/api/internal/sensor/calendar-changes", "sensors"),
                     ("POST", "/api/connections/hooks"): ("/api/hooks", "human"),
                     ("POST", "/api/connections/hooks/hk_%s/revoke" % c32): ("/api/hooks/hk_%s/revoke" % c32, "human"),
                     ("POST", "/api/connections/hook-events"): ("/api/internal/sensor/hook-events", "sensors")}.items():
    C.add("door %s %s" % (m, p), connections_calls.door_of(m, p) == want, connections_calls.door_of(m, p))
for m, p in (("GET", "/api/connections/setup"), ("POST", "/api/connections/../x"), ("POST", "/api/connections/ABC/authorize"),
             ("POST", "/api/connections/%s/read" % c32), ("POST", "/api/connections/%s/call" % c32), ("GET", "/api/connections/x/y/z"),
             ("POST", "/api/connections/%s/authorize/x" % c32), ("DELETE", "/api/connections"),
             ("GET", "/api/connections/hooks"), ("POST", "/api/connections/hooks/hk_%s" % c32), ("POST", "/api/connections/hooks/hk_ABC/revoke"),
             ("POST", "/api/connections/hooks/%s/revoke" % c32), ("GET", "/api/connections/hook-events")):
    C.add("no door %s %s" % (m, p), connections_calls.door_of(m, p) is None)
_ss = ("p", "s", "a@b", "")
_u = config.AUTH_URL + "?state=vxc_abc&prompt=%s"
C.add("consent refused unless Google prompts", connections_press.consent(cfg, _ss, {"authorize_url": _u % "select_account"}, False) is None)
C.add("consent kept when prompt has consent", connections_press.consent(cfg, _ss, {"authorize_url": _u % "select_account%20consent"}, False) is not None)
C.add("a group's actor at the broker is in its own namespace (never a bare uuid, as a person's is)",
      connections_calls.GROUP == "group:" and not __import__("re").fullmatch(names.UUID, connections_calls.GROUP + keys.fid(1)))
C.add("the group doors are the hooks' three, and only them", hooks.HOOK_MAKE == "/api/hooks" and hooks.HOOK_READ ==
      "/api/internal/sensor/hook-events" and __import__("re").fullmatch(hooks.HOOK_REVOKE, "/api/hooks/hk_%s/revoke" % c32)
      and not __import__("re").fullmatch(hooks.HOOK_REVOKE, "/api/sensor-grants/%s/revoke" % c32))
C.add("the press doors name nothing: a declared name only", connections_press.PRESS.fullmatch("/api/connections/anything/connect") is not None
      and connections_press.PRESS.fullmatch("/api/connections/../connect") is None)
for (m, p) in (("POST", "/api/connections/setup"), ("POST", "/api/connections/grants"), ("POST", "/api/connections/hooks")):
    C.add("a named human door is never the sensor door: %s" % p, connections_calls.door_of(m, p)[1] == "human")
C.add("state from Google's consent URL", connections_calls.state_of(config.AUTH_URL + "?state=vxc_abc&x=1") == "vxc_abc")
for u in ("https://evil.example/?state=vxc_a", config.AUTH_URL + "?state=abc", config.AUTH_URL + "?state=vxc_a&state=vxc_b", None):
    C.add("no state from %r" % (u,), connections_calls.state_of(u) is None)
C.add("is_connect: vxc_ state", connections_calls.is_connect({"state": ["vxc_x"]}) and not connections_calls.is_connect({"state": ["abc"]})
      and not connections_calls.is_connect({"state": ["vxc_a", "vxc_b"]}))
# ---- 2b. the declared presses through answer(), offline --------------------------------------------------
# GET /api/connections/<name>/connect driven through connections.answer exactly as server.H.connect hands it over, against an
# in-process stand-in that VERIFIES each call with the role's key (BA.verify). It fails when answer() stops recognising a declared
# press (25214327 matched the path against another door's pattern: every declared press answered 404).
import io
BA = assertion
SEEN2, ROLE = [], connections_calls.door_of("GET", "/api/connections")[1]      # the role the signed-in person's doors sign as


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        raw = s.rfile.read(int(s.headers.get("Content-Length") or 0))
        try: cl = BA.verify(s.headers.get(BA.HEADER) or "", key_for=lambda r: {ROLE: cfg["keys"][ROLE]}[r], method="POST", path=s.path, body=raw)
        except Exception as e: return s.out(401, {"detail": type(e).__name__})
        SEEN2.append((cl["role"], cl["actor"], s.path, json.loads(raw or b"{}")))
        if s.path == "/api/setup": return s.out(200, {"connection_id": c32})
        if s.path == "/api/connections/%s/authorize" % c32: return s.out(200, {"authorize_url": _u % "consent"})
        if s.path == "/api/hooks": return s.out(200, {"hook_id": "hk_" + "b" * 32, "secret": "c" * 64})
        s.out(404, {"detail": "no such call"})
    def out(s, st, obj):
        b = json.dumps(obj).encode()
        s.send_response(st); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


stub = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=stub.serve_forever, daemon=True).start()
cfg = conf(**{next(iter(OK)): "http://127.0.0.1:%d" % stub.server_port})
HSPEC = {"format": "t-v1", "signature_header": "x-signature", "id_field": "id"}
DECLARED = {"docs": {"do": "setup", "provider": "google", "title": "Connect", "text": "Connect it.", "label": "Docs"},
            "events": {"do": "hook", "scheme": "hmac", "spec": HSPEC, "title": "Events", "text": "Make it.", "label": "Events",
                       "page": {"h1": "Made", "lead": "Paste these.", "after": "Then save."}},
            "broken": {"do": "setup", "title": "x", "text": "x", "label": "x"}}
FakeServer.settings = classmethod(lambda cls: {"values": {"connect": DECLARED}})
SCF = config.CFG
PSN = "5e55e0a1-0000-4000-8000-00000000c0de"   # step 72: the signed-in person is a person; nobody signs in as the install root fid(1)
COOKIE = "%s=%s" % (SCF["session_cookie"], sealed_values.seal(SCF["k_session"], {"g": SCF["gen"], "p": PSN, "e": G["BRAIN_GOOGLE_OPERATOR"], "hd": G["BRAIN_GOOGLE_HD"],
                                                                   "x": int(time.time()) + 3600, "s": "sess-offline", "m": "a"}))
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin", "Sec-Fetch-User": "?1"}


class Heads(dict):
    """request headers as the doors read them: get, get_all, keys"""
    def get_all(s, k): return [s[k]] if k in s else None


class Req:
    """a request as server.H hands it to a door; send() records the FIRST answer (what went out first) and, like H.send, returns nothing"""
    def __init__(s, m, path, headers=None):
        s.command, s.path, s.rfile, s.close_connection, s.headers = m, path, io.BytesIO(b""), False, Heads(headers or {})
        s.status = s.obj = s.raw = None; s.hdrs = []; s.sends = 0
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        s.sends += 1
        if s.sends == 1: s.status, s.obj, s.raw, s.hdrs = status, obj, raw, list(headers)
    def hdr(s, k): return next((v for n, v in s.hdrs if n.lower() == k.lower()), None)


def door(m, path, headers=None):
    h = Req(m, path, headers); sv = connections_calls.CFG; connections_calls.CFG = cfg
    try: connections_press.answer(h, m, path.partition("?")[0], {})
    finally: connections_calls.CFG = sv
    return h


h = door("GET", "/api/connections/docs/connect", dict(NAV, Cookie=COOKIE))
C.add("answer(): a declared setup press, pressed on this site by the signed-in person -> 302 to Google's consent, the consent cookie set",
      h.status == 302 and h.hdr("Location") == _u % "consent" and cfg["cookie"] in (h.hdr("Set-Cookie") or ""), (h.status, h.obj))
C.add("…through two verified calls as the person: setup with the declared provider and label, then authorize",
      [(r, a, p) for r, a, p, _ in SEEN2] == [(ROLE, PSN, "/api/setup"), (ROLE, PSN, "/api/connections/%s/authorize" % c32)]
      and SEEN2[0][3] == {"provider": "google", "label": "Docs"}, SEEN2)
n = len(SEEN2)
h = door("GET", "/api/connections/events/connect", dict(NAV, Cookie=COOKIE))
C.add("answer(): a declared hook press -> 200, the hook's URL and secret shown once, one verified call",
      h.status == 200 and b"/hooks/hk_" + b"b" * 32 in (h.raw or b"") and b"c" * 64 in (h.raw or b"") and len(SEEN2) == n + 1 and SEEN2[-1][2] == "/api/hooks"
      and SEEN2[-1][3] == {"label": "Events", "scheme": "hmac", "spec": HSPEC}, (h.status, h.obj))
n = len(SEEN2)
h = door("GET", "/api/connections/docs/connect", {"Cookie": COOKIE, "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none"})
C.add("answer(): the same link followed from elsewhere -> this site's own press view first (200, a link back here)",
      h.status == 200 and b"href='/api/connections/docs/connect'" in (h.raw or b""), (h.status, h.obj))
C.add("…and nothing is called after that view, one answer only (security triage 26 Nov: the press-link check returned h.send's None)",
      len(SEEN2) == n and h.sends == 1, (len(SEEN2) - n, h.sends))
h = door("GET", "/api/connections/docs/connect", NAV)
C.add("answer(): pressed signed out -> 401, nothing called", h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
h = door("GET", "/api/connections/docs/connect", dict(NAV, Authorization="Bearer x.y"))
C.add("answer(): a token never presses (403), nothing called", h.status == 403 and len(SEEN2) == n, (h.status, h.obj))
for nm in ("docs", "events"):
    h = door("GET", "/api/connections/%s/connect" % nm, dict(NAV, Authorization="Bearer x.y", Cookie=COOKIE))
    C.add("answer(): a token WITH the session cookie never presses either (%s: 403, nothing called, one answer)" % nm,
          h.status == 403 and len(SEEN2) == n and h.sends == 1, (h.status, len(SEEN2) - n, h.sends))
C.add("answer(): POST to a declared press -> 405", door("POST", "/api/connections/docs/connect", dict(NAV, Cookie=COOKIE)).status == 405)
C.add("answer(): an undeclared or malformed press -> 404, nothing called", door("GET", "/api/connections/nothing/connect", dict(NAV, Cookie=COOKIE)).status == 404
      and door("GET", "/api/connections/broken/connect", dict(NAV, Cookie=COOKIE)).status == 404 and len(SEEN2) == n)

# ---- 2b'. an open person's own connect: the press, /api/setup and /authorize (anyone signed in) -------------------
# The same press and the same two person doors, taken with an open sign-in session (door_session), through the stand-in that verifies
# each call. Only that person's own connections: connect, list, disconnect, delete (grants and hooks stay the allow-list's).
_sv_open = (config.CFG, connections_calls.CFG)
config.CFG = config.configure(dict(G, BRAIN_OPEN_SIGNIN="1"))
cfg_o = conf(**{next(iter(OK)): "http://127.0.0.1:%d" % stub.server_port})
connections_calls.CFG = cfg_o
OPEN_P, OTHER_P = keys.fid(41), keys.fid(42)
def _open_cookie(pid, sess, addr="carol@gmail.com", sub="g-carol"):
    c = config.CFG
    return "%s=%s" % (c["session_cookie"], sealed_values.seal(c["k_session"], {"g": c["gen"], "p": pid, "e": addr, "u": sub, "x": int(time.time()) + 3600, "s": sess, "m": "c"}))
OC = _open_cookie(OPEN_P, "sess-open")
n = len(SEEN2)
h = Req("GET", "/api/connections/docs/connect", dict(NAV, Cookie=OC)); connections_press.answer(h, "GET", "/api/connections/docs/connect", {})
ck = [v for k, v in h.hdrs if k == "Set-Cookie"]
C.add("answer(): an open-sign-in person's setup press -> 302 to Google's consent, bound to this return (o: true)",
      h.status == 302 and h.hdr("Location") == _u % "consent" and ck and sealed_values.unseal(cfg_o["k"], ck[0].split("=", 1)[1].split(";")[0]).get("o") is True
      and sealed_values.unseal(cfg_o["k"], ck[0].split("=", 1)[1].split(";")[0]).get("grant") is True, (h.status, h.obj))
C.add("…through two verified calls as that person, never as another: setup, then authorize",
      [(r, a, p) for r, a, p, _ in SEEN2[n:]] == [(ROLE, OPEN_P, "/api/setup"), (ROLE, OPEN_P, "/api/connections/%s/authorize" % c32)], SEEN2[n:])
n = len(SEEN2)
h = Req("GET", "/api/connections/docs/connect", dict(NAV)); connections_press.answer(h, "GET", "/api/connections/docs/connect", {})
C.add("answer(): an anonymous press -> 401, nothing called", h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
h = Req("GET", "/api/connections/docs/connect", dict(NAV, Cookie=OC, Authorization="Bearer x.y")); connections_press.answer(h, "GET", "/api/connections/docs/connect", {})
C.add("answer(): an open person's press with a token -> 403, nothing called", h.status == 403 and len(SEEN2) == n, (h.status, h.obj))
# the person doors, POST with this site's Origin
class _P(Req):
    def __init__(s, path, headers, body=b"{}"):
        super().__init__("POST", path, dict(headers, **{"Content-Length": str(len(body)), "Origin": config.CFG["origin"]})); s.rfile = io.BytesIO(body)
for door_path, want in (("/api/connections/setup", "/api/setup"), ("/api/connections/%s/authorize" % c32, "/api/connections/%s/authorize" % c32)):
    n = len(SEEN2)
    body = json.dumps({"provider": "google", "label": "x", "owner": OTHER_P}).encode() if want == "/api/setup" else json.dumps({"owner": OTHER_P}).encode()
    h = _P(door_path, {"Cookie": OC}, body); connections_press.answer(h, "POST", door_path, {})
    C.add("answer(): an open person's POST %s -> 200, one call, as that person (a body's owner never names another)" % door_path,
          h.status == 200 and [(a, p) for _, a, p, _ in SEEN2[n:]] == [(OPEN_P, want)], (h.status, h.obj, SEEN2[n:]))
    if want == "/api/setup":
        C.add("…its setup names the declared label only, and no owner (a pending setup per provider, not per label)", SEEN2[-1][3] == {"provider": "google", "label": "Docs"}, SEEN2[-1])
    n = len(SEEN2)
    h = _P(door_path, {}, body); connections_press.answer(h, "POST", door_path, {})
    C.add("answer(): an anonymous POST %s -> 401, nothing called" % door_path, h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
    h = _P(door_path, {"Cookie": OC, "Authorization": "Bearer x.y"}, body); connections_press.answer(h, "POST", door_path, {})
    C.add("answer(): a token on POST %s -> 403, nothing called" % door_path, h.status == 403 and len(SEEN2) == n, (h.status, h.obj))
# a write may name the person its page was loaded for: held against the session's person, and never sent on
for door_path, body in (("/api/connections/setup", {"provider": "google", "label": "x"}), ("/api/connections/%s/authorize" % c32, {})):
    n = len(SEEN2)
    h = _P(door_path, {"Cookie": OC}, json.dumps(dict(body, expect=OPEN_P)).encode()); connections_press.answer(h, "POST", door_path, {})
    C.add("answer(): POST %s from a page loaded for this person -> 200, and the far side is not sent the field" % door_path,
          h.status == 200 and len(SEEN2) == n + 1 and "expect" not in SEEN2[-1][3], (h.status, h.obj, SEEN2[n:]))
    n = len(SEEN2)
    try: connections_press.answer(_P(door_path, {"Cookie": OC}, json.dumps(dict(body, expect=OTHER_P)).encode()), "POST", door_path, {}); why = None
    except FakeServer.Fail as f: why = (f.status, f.extra.get("reason"))
    C.add("answer(): POST %s from a page loaded for somebody else -> 409 session_changed, nothing called" % door_path,
          why == (409, "session_changed") and len(SEEN2) == n, (why, SEEN2[n:]))
# one person cannot touch another's connection: the actor is the session's person, whoever's connection id is named; the far side
# (which keeps the owner) refuses the rest, and nothing is bound for the refused
_c_o, connections_calls.call = connections_calls.call, lambda cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20: (SEEN2.append((role, actor, path, {})), (404, {"detail": "no such connection"}))[1]
n = len(SEEN2)
h = _P("/api/connections/%s/authorize" % ("e" * 32), {"Cookie": _open_cookie(OTHER_P, "sess-other", "dave@gmail.com", "g-dave")}); connections_press.answer(h, "POST", "/api/connections/%s/authorize" % ("e" * 32), {})
C.add("answer(): another person's connection id: sent as the caller (never as its owner), the refusal passes, no consent cookie",
      h.status == 404 and [(a) for _, a, _, _ in SEEN2[n:]] == [OTHER_P] and not [v for k, v in h.hdrs if k == "Set-Cookie"], (h.status, h.obj, SEEN2[n:]))
connections_calls.call = _c_o
# list, disconnect and delete: an open person's own, as that person at the far side (which keeps each connection by its owner)
_sv_call = connections_calls.call
def _own_call(rows):
    def f(cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20):
        SEEN2.append((role, actor, path, {}))
        return 200, rows(actor, path)
    return f
BOOK = {OPEN_P: [{"id": c32, "provider": "google_calendar", "status": "ready"}], OTHER_P: [{"id": "f" * 32, "provider": "google_calendar", "status": "ready"}]}
_own_rows = lambda actor, path: {"connections": BOOK.get(actor, [])} if path == "/api/connections" else {"connection_id": path.split("/")[3], "status": "done"}
connections_calls.call = _own_call(_own_rows)
n = len(SEEN2)
h = Req("GET", "/api/connections", dict(NAV, Cookie=OC, Accept="application/json")); connections_press.answer(h, "GET", "/api/connections", {})
C.add("answer(): an open person lists their own connections: 200, one call, as that person, only theirs",
      h.status == 200 and [(r, a, p) for r, a, p, _ in SEEN2[n:]] == [(ROLE, OPEN_P, "/api/connections")] and h.obj == {"connections": BOOK[OPEN_P]}, (h.status, h.obj, SEEN2[n:]))
h = Req("GET", "/api/connections", dict(NAV, Cookie=_open_cookie(OTHER_P, "sess-other", "dave@gmail.com", "g-dave"), Accept="application/json")); connections_press.answer(h, "GET", "/api/connections", {})
C.add("answer(): another open person lists theirs, never the first's", h.status == 200 and h.obj == {"connections": BOOK[OTHER_P]}, (h.status, h.obj))
for act in ("disconnect", "delete"):
    pth = "/api/connections/%s/%s" % (c32, act)
    n = len(SEEN2)
    h = _P(pth, {"Cookie": OC}); connections_press.answer(h, "POST", pth, {})
    C.add("answer(): an open person's POST %s -> 200, one call, as that person" % pth, h.status == 200 and [(a, p) for _, a, p, _ in SEEN2[n:]] == [(OPEN_P, pth)], (h.status, h.obj, SEEN2[n:]))
    n = len(SEEN2)
    h = _P(pth, {"Cookie": OC, "Authorization": "Bearer x.y"}); connections_press.answer(h, "POST", pth, {})
    C.add("answer(): a token on POST %s -> 403, nothing called" % pth, h.status == 403 and len(SEEN2) == n, (h.status, h.obj))
    h = _P(pth, {}); connections_press.answer(h, "POST", pth, {})
    C.add("answer(): an anonymous POST %s -> 401, nothing called" % pth, h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
    h = _P(pth, {"Cookie": OC}); h.headers["Origin"] = "https://evil.example"
    try: connections_press.answer(h, "POST", pth, {}); got = h.status
    except Exception as e_: got = e_.args[0] if e_.args else None      # the sign-in check raises its 403 (S.Fail); the server turns it into the answer
    C.add("answer(): another site's Origin on POST %s -> 403, nothing called" % pth, got == 403 and len(SEEN2) == n, got)
    connections_calls.call = lambda cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20: (SEEN2.append((role, actor, path, {})), (404, {"detail": "Connection not found"}))[1]
    n = len(SEEN2)
    po = "/api/connections/%s/%s" % ("e" * 32, act)
    h = _P(po, {"Cookie": OC}); connections_press.answer(h, "POST", po, {})
    C.add("answer(): %s of another person's connection id: sent as the caller (never its owner), the far side's 404 passes" % act,
          h.status == 404 and [a for _, a, _, _ in SEEN2[n:]] == [OPEN_P], (h.status, h.obj, SEEN2[n:]))
    connections_calls.call = _own_call(_own_rows)
n = len(SEEN2)
h = Req("GET", "/api/connections", dict(NAV, Accept="application/json")); connections_press.answer(h, "GET", "/api/connections", {})
C.add("answer(): an anonymous list -> 401, nothing called", h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
h = Req("GET", "/api/connections", dict(NAV, Cookie=OC, Authorization="Bearer x.y")); connections_press.answer(h, "GET", "/api/connections", {})
C.add("answer(): a token on the list -> 403, nothing called", h.status == 403 and len(SEEN2) == n, (h.status, h.obj))
connections_calls.call = _sv_call
# the doors an open person still does not get
for m_, pth in (("GET", "/api/connections/grants"), ("POST", "/api/connections/hooks")):
    n = len(SEEN2)
    h = _P(pth, {"Cookie": OC}); h.command = m_; connections_press.answer(h, m_, pth, {})
    C.add("answer(): an open person on %s %s -> 401, nothing called (allow-list only)" % (m_, pth), h.status == 401 and len(SEEN2) == n, (h.status, h.obj))
config.CFG, connections_calls.CFG = _sv_open

# ---- 2c. the press-link refusals over a raw socket (security triage 26 Nov) ----------------------------------------------------
# Each refusal and the press view itself, driven through a real BaseHTTPRequestHandler whose send() writes the answer to the socket
# and returns nothing, as server.H.send does. Read until the server closes; count the status lines. Before the fix the doors went on
# after the answer: a call out (setup, or a hook made without the press) and a SECOND response after the first one's body.
import re as _re


class RawH(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        b = raw if raw is not None else json.dumps(obj, default=str).encode()
        s.send_response(status); s.send_header("Content-Type", ctype); s.send_header("Content-Length", str(len(b)))
        for k, v in headers: s.send_header(k, v)
        s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        sv = connections_calls.CFG; connections_calls.CFG = cfg
        try: connections_press.answer(s, "GET", s.path.partition("?")[0], {})
        finally: connections_calls.CFG = sv
        s.close_connection = True


raw_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RawH)
threading.Thread(target=raw_srv.serve_forever, daemon=True).start()


def raw_get(path, headers):
    x = socket.create_connection(("127.0.0.1", raw_srv.server_port), timeout=5)
    x.sendall(("GET %s HTTP/1.1\r\nHost: brain.example.com\r\n%s\r\n" % (path, "".join("%s: %s\r\n" % kv for kv in headers.items()))).encode())
    got = b""
    while True:
        try: c = x.recv(65536)
        except socket.timeout: break
        if not c: break
        got += c
    x.close()
    st, rest = [], got                     # walk the bytes as a client on a kept-alive connection would: head, Content-Length, next
    while rest:
        head, sep, rest = rest.partition(b"\r\n\r\n")
        m = _re.match(rb"HTTP/1\.[01] (\d{3}) ", head)
        if not sep or not m: st.append(b"junk"); break
        st.append(m.group(1))
        cl = _re.search(rb"(?im)^content-length: *(\d+)", head)
        rest = rest[int(cl.group(1)) if cl else len(rest):]
    return got, st


CORS = {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty", "Sec-Fetch-Site": "same-site"}
SAME_SITE_NAV = dict(NAV, **{"Sec-Fetch-Site": "same-site"})
NO_PRESS = dict(NAV); NO_PRESS.pop("Sec-Fetch-User")
CASES = (("a token plus the session cookie", dict(NAV, Authorization="Bearer x.y"), b"403"),
         ("a CORS fetch from a sibling site", CORS, b"403"),
         ("a same-site navigation (another *.example.com site) without the press: the press view", SAME_SITE_NAV, b"200"),
         ("a typed or native-app link (Sec-Fetch-Site none): the press view", dict(NAV, **{"Sec-Fetch-Site": "none"}), b"200"),
         ("a same-origin navigation the person did not make (no Sec-Fetch-User): the press view", NO_PRESS, b"200"))
for nm in ("docs", "events"):
    for why, hs, want in CASES:
        n = len(SEEN2)
        got, st = raw_get("/api/connections/%s/connect" % nm, dict(hs, Cookie=COOKIE))
        calls = SEEN2[n:]
        C.add("raw socket, %s press, %s -> %s: ZERO calls out, ZERO hooks, EXACTLY ONE response" % (nm, why, want.decode()),
              st == [want] and not calls and not any(c[2] == "/api/hooks" for c in calls) and b"c" * 64 not in got,
              (st, [c[2] for c in calls]))
n = len(SEEN2)
got, st = raw_get("/api/connections/events/connect", dict(NAV, Cookie=COOKIE))
C.add("raw socket, the press itself (same-origin, the person's own navigation) -> one 200 and one hook made", st == [b"200"] and
      [c[2] for c in SEEN2[n:]] == ["/api/hooks"] and b"c" * 64 in got, (st, [c[2] for c in SEEN2[n:]]))
raw_srv.shutdown()
n = len(SEEN2)
FakeServer.settings = classmethod(lambda cls: {})
C.add("answer(): nothing declared -> 404", door("GET", "/api/connections/docs/connect", dict(NAV, Cookie=COOKIE)).status == 404 and len(SEEN2) == n)
stub.shutdown()
cfg = conf()
# ---- 2d. the binding read (binding.py): a service user's record about the person ---------------------
SV = "vexa"     # a service name, as the settings will name it: the core's code names none
import uuid as _uuid
PA, OPR, STRANGER = str(_uuid.uuid4()), str(_uuid.uuid4()), str(_uuid.uuid4())
ROWS, TARGETS, QUERIED, WROTE = [], [], [], []
class _Cur:
    def execute(s, sql, p): QUERIED.append((sql, p)); s.sql = sql; return s
    def fetchall(s): return list(TARGETS) if s.sql == binding.SQL_TARGETS else list(ROWS)
    def __enter__(s): return s
    def __exit__(s, *a): return False
def _tx(caller): QUERIED.append(("as", caller)); return _Cur()
OPV = str(_uuid.uuid4())   # the operator: S.vouches it, and since its records count for nothing here
FakeServer.tx = staticmethod(_tx); FakeServer.vouches = staticmethod(lambda by: str(by) in (OPR, OPV))
_fg_saved = connections_grants.first_grant
connections_grants.first_grant = lambda: {"connection": "vexa-meetings", "automation": OPR, "days": 30, "broker": STRANGER}   # OPR: the identity first_grant names
FakeServer.write = staticmethod(lambda caller, ops: WROTE.append((caller, ops)) or [{}])
def link_kind(me, k):      # this stand-in answers the about link's number
    if k == 'about': return 131
    raise FakeServer.Fail(400, 'unknown')
kinds.link_kind = link_kind
def rec(uid="7", node_by=None, link_by=None, nid=None, **more):
    return (nid or str(_uuid.uuid4()), json.dumps({"kind": "Record", binding.field(SV): uid, **more}), node_by or OPR, link_by or OPR)
ROWS[:] = [rec("7")]
C.add("binding: one record about the person -> its user id", connections_calls.bound_user(PA, SV) == ("one", "7"))
C.add("binding: read as the person, by the about link's number, the person as the link's end",
      QUERIED[0] == ("as", PA) and QUERIED[1][1] == (PA, 131, '"%s"' % binding.field(SV)) and "l.dst = %s AND l.kind = %s" in QUERIED[1][0]
      and "core_may_see(n.id)" in QUERIED[1][0])
A7 = rec("7"); ROWS[:] = [A7]; TARGETS[:] = [(PA, OPR), (STRANGER, OPR)]
C.add("binding: one user for two persons (the record is about another person too, by a trusted link) -> shared", connections_calls.bound_user(PA, SV) == ("shared", None))
C.add("binding: the second read queries that record's links of the same kind, as the record's trusted writer",
      QUERIED[-1] == (binding.SQL_TARGETS, (A7[0], 131)) and QUERIED[-2] == ("as", OPR), QUERIED[-2:])
TARGETS[:] = [(PA, OPR), (STRANGER, STRANGER)]
C.add("binding: an untrusted link to another person does not lock the owner out", connections_calls.bound_user(PA, SV) == ("one", "7"))
TARGETS[:] = [(PA, OPR)] * binding.LIMIT; C.add("binding: a full read of link targets is refused", connections_calls.bound_user(PA, SV) == ("shared", None))
TARGETS[:] = []
ROWS[:] = []; C.add("binding: none -> none", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7"), rec("8")]; C.add("binding: two -> many (refused, no choice made)", connections_calls.bound_user(PA, SV) == ("many", None))
ROWS[:] = [rec("7"), rec("7")]; C.add("binding: two records naming the same user are still two", connections_calls.bound_user(PA, SV) == ("many", None))
ROWS[:] = [rec("7", node_by=PA)]; C.add("binding: a record the person wrote is not counted", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7", link_by=PA)]; C.add("binding: a link the person wrote is not counted", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7"), rec("9", node_by=STRANGER, link_by=STRANGER)]
C.add("binding: a stranger's record and link neither bind nor lock out", connections_calls.bound_user(PA, SV) == ("one", "7"))
for bad in ("0", True, None, "7 ", "x", 1.5, ["7"]):
    ROWS[:] = [rec(bad)]; C.add("binding: refused user id %r" % (bad,), connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec(8)]; C.add("binding: an integer user id is read", connections_calls.bound_user(PA, SV) == ("one", "8"))
ROWS[:] = [(str(_uuid.uuid4()), "not json %s" % binding.field(SV), OPR, OPR), (str(_uuid.uuid4()), json.dumps({"kind": "Other", "text": '"%s"' % binding.field(SV)}), OPR, OPR)]
C.add("binding: a body that only mentions the field is not a record", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7")] * binding.LIMIT; C.add("binding: a full read is refused, never cut to one", connections_calls.bound_user(PA, SV) == ("many", None))
ROWS[:] = [rec("7", person=PA)]; C.add("binding (named): a record naming this person counts", connections_calls.bound_user(PA, SV, named=True) == ("one", "7"))
ROWS[:] = [rec("7", person=STRANGER)]; C.add("binding (named): a record from the trusted writer naming another person does not count", connections_calls.bound_user(PA, SV, named=True) == ("none", None))
ROWS[:] = [rec("7")]; C.add("binding (named): a record naming nobody does not count", connections_calls.bound_user(PA, SV, named=True) == ("none", None))
ROWS[:] = [rec("7", person=PA, node_by=OPV)]; C.add("binding (named): a record the operator wrote, naming this person, does not count", connections_calls.bound_user(PA, SV, named=True) == ("none", None))
ROWS[:] = [rec("7", person=PA, node_by=PA)]; C.add("binding (named): a record the Person wrote does not count", connections_calls.bound_user(PA, SV, named=True) == ("none", None))
ROWS[:] = [rec("7", node_by=OPV, link_by=OPV)]; C.add("binding: a record and link the operator wrote are not counted (only first_grant's identity)", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7", node_by=OPV)]; C.add("binding: a record the operator last wrote is not counted, even with the named identity's link", connections_calls.bound_user(PA, SV) == ("none", None))
ROWS[:] = [rec("7", link_by=OPV)]; C.add("binding: a link the operator wrote is not counted", connections_calls.bound_user(PA, SV) == ("none", None))
A8 = rec("7"); ROWS[:] = [A8]; TARGETS[:] = [(PA, OPR), (STRANGER, OPV)]
C.add("binding: an operator's link to another person does not lock the owner out", connections_calls.bound_user(PA, SV) == ("one", "7")); TARGETS[:] = []
connections_grants.first_grant = lambda: None; ROWS[:] = [rec("7")]
C.add("binding: no first_grant on this deployment -> nobody is trusted -> none", connections_calls.bound_user(PA, SV) == ("none", None))
connections_grants.first_grant = lambda: {"connection": "vexa-meetings", "automation": OPR, "days": 30, "broker": STRANGER}
# no code path builds an id from a person id or a user id (the shared design's item 3): the door's two files name no key maker at all
for fn in ("connections/calls.py", "signin/binding.py"):
    src = open(os.path.join(HERE, fn)).read()
    code = "\n".join(l.split("#")[0] for l in _re.sub(r'"""[\s\S]*?"""', "", src).splitlines())
    hits = [w for w in ("seedkeys", "key_id(", "sid(", "core_key_id", "core_node_key", "core_space_key", "core_node_space_key", '"account:', "'account:") if w in code]
    C.add("%s builds no key (no seedkeys, key_id, sid, core_*key*, record-kind prefix)" % fn, not hits, hits)
ROWS[:] = [rec(8)]
connections_grants.first_grant = _fg_saved
# ---- 2e. sign-in: what a new account gets, the Grant, its connect at sign-in, the press (steps 1a, 1, 2, 2b) -------
import uuid as _u6
OP6, DECL, BROKER6, GID6, PERSON6 = keys.fid(1), str(_u6.uuid4()), str(_u6.uuid4()), str(_u6.uuid4()), str(_u6.uuid4())
MEMBER6 = str(_u6.uuid4())   # a second member of the operator's group
NOT_BROKER.update((OP6, MEMBER6))   # core_broker_ok: never the operator, never a member of its group
AUTO6 = str(_u6.uuid4())
MGRP6 = str(_u6.uuid4())   # the declared Group, by its id
GOOD = [{"key": "meetings", "body": {"kind": "Collection", "name": "Meetings"}, "rights": [{"group": MGRP6, "kind": "change"}]},
        {"key": "transcripts", "body": {"kind": "Collection", "name": "Transcripts"}, "rights": [{"group": MGRP6, "kind": "change"}]}]
NODE6 = {"body": json.dumps({"kind": "Declaration", "entries": GOOD}), "by": OP6}
VALS6 = {"new_account": {"entries": GOOD}, "first_grant": {"connection": "vexa-meetings", "automation": AUTO6, "days": 30}, "broker_identity": BROKER6}
FACTS6, SEEN6 = [], []


class _C6:
    def execute(s, sql, p=()):
        s.sql, s.p = sql, p; SEEN6.append((sql.split()[1] if sql.split() else "", p)); return s
    def fetchone(s):
        if "core_operator_member" in s.sql: return (OP6, s.p[0] in (OP6, MEMBER6))   # the operator's group, as the core answers
        if "core_operator" in s.sql: return (OP6,)
        if "body::text, by FROM node" in s.sql: return (NODE6["body"], NODE6["by"]) if s.p[0] == DECL and NODE6["body"] is not None else None
        if "SELECT 1 FROM node" in s.sql: return (1,) if s.p[0] == GID6 else None
        return None
    def fetchall(s): return [(x,) for x in FACTS6] if "FROM fact" in s.sql else []
    def __enter__(s): return s
    def __exit__(s, *a): return False


_saved6 = {k: getattr(FakeServer, k, None) for k in ("tx", "vouches", "settings", "ALL")}
FakeServer.tx = staticmethod(lambda caller: _C6()); FakeServer.ALL = "00000000-0000-0000-0000-000000000001"; stand_in(FakeServer)
FakeServer.vouches = staticmethod(lambda by: str(by) == OP6)
FakeServer.settings = staticmethod(lambda: {"values": dict(VALS6)})
n6 = len(SEEN6); na = connections_grants.new_account()
C.add("1a new_account: the entries of the settings value itself, two well-formed", [e["key"] for e in na] == ["meetings", "transcripts"]
      and na[0]["rights"] == [{"group": MGRP6, "kind": "change"}], na)
C.add("1a new_account: no second node is read", len(SEEN6) == n6, SEEN6[n6:])
def na_with(v):
    FakeServer.settings = staticmethod(lambda: {"values": dict(VALS6, new_account=v)}); return connections_grants.new_account()
for name, v in (("no settings value", None), ("a node id (the old form)", DECL), ("no entries", {}), ("entries not a list", {"entries": {"a": 1}})):
    C.add("1a new_account: %s -> nothing" % name, na_with(v) == ())
FakeServer.settings = staticmethod(lambda: {"values": {}}); C.add("1a new_account: no values -> nothing", connections_grants.new_account() == ())
def _boom6(): raise RuntimeError("settings")
FakeServer.settings = staticmethod(_boom6); C.add("1a new_account: settings that fail to read -> nothing", connections_grants.new_account() == ())
NINE6 = {"entries": [dict(GOOD[0], key="k%d" % i) for i in range(9)]}
C.add("1a new_account: no cap -> every entry, nine and fifty", len(na_with(NINE6)) == 9 and len(na_with({"entries": [dict(GOOD[0], key="k%d" % i) for i in range(50)]})) == 50)
BAD = [{"key": "Meetings", "body": {"kind": "C"}, "rights": []}, {"key": "a:b", "body": {"kind": "C"}, "rights": []},
       {"key": "x", "body": {"no": "kind"}, "rights": []}, {"key": "y", "body": {"kind": "C"}, "rights": [{"group": "g", "kind": "own"}]},
       {"key": "z", "body": {"kind": "C"}, "rights": [{"group": "Bad Group", "kind": "see"}]}, {"key": "w", "body": {"kind": "C"}},
       {"key": "v", "body": {"kind": "C", "t": "x" * 5000}, "rights": []}, {"key": "u", "body": {"kind": "C"}, "rights": [{"group": "g", "kind": "see"}] * 5},
       {"key": "meetings", "body": {"kind": "Dup"}, "rights": []}, "not an object"]
got = []
for part in (BAD[:7], BAD[7:]):       # the bad ones in two, each beside the good one
    got.append(na_with({"entries": GOOD[:1] + part}))
got = got[0] if got[0] == got[1] else got
C.add("1a new_account: each malformed entry is left out, the good one kept", [e["key"] for e in got] == ["meetings"] and got[0]["body"]["kind"] == "Collection", [e["key"] for e in got])
# the declarations themselves. account.right joins the account.new entry it names; one whose key is not declared writes nothing
OG6 = str(_u6.uuid4()); _dsaved = FakeServer.declared
FakeServer.declared = staticmethod(lambda: {"account.new:meetings": {"body": {"kind": "Collection"}, "rights": [{"group": MGRP6, "kind": "change"}]},
                                            "account.right:meetings:" + OG6: {"kind": "see"}, "account.right:notes:" + OG6: {"kind": "change"}})
na = connections_grants.new_account()
C.add("account.right: another setup's group joins the account.new entry it names",
      na == ({"key": "meetings", "body": {"kind": "Collection"}, "rights": [{"group": MGRP6, "kind": "change"}, {"group": OG6, "kind": "see"}], "in": []},), na)
C.add("account.right with a missing account.new key: no entry for it, nothing written", [e["key"] for e in na] == ["meetings"], na)
FakeServer.declared = staticmethod(lambda: {"account.new:meetings": {"body": {"kind": "Collection"}, "rights": [{"group": "meetings:group", "kind": "change"}]}})
C.add("account.new: a group named by a key, not an id, is left out", connections_grants.new_account() == ())
FakeServer.declared = staticmethod(lambda: {"account.right:meetings:" + OG6: {"kind": "see"}})
C.add("nothing but an account.right declared: nothing", connections_grants.new_account() == ())
# step 67: account.new may carry "in": [<collection id>, ...] (at most RIGHTS_MAX), judged by the core (in_judged, core_account_in_why)
COL6, COL6b, NOTC6 = str(_u6.uuid4()), str(_u6.uuid4()), str(_u6.uuid4())
JUDGED = []
_judge = connections_grants.in_judged
def _fake_judge(es):   # the core's answer, as core_account_in_why gives it with no person: a non-Collection target is refused
    JUDGED.append(es)
    return tuple(dict(e, **{"in": [t for t in e["in"] if t != NOTC6]}) for e in es)
connections_grants.in_judged = _fake_judge
def na_in(v): FakeServer.declared = staticmethod(lambda: {"account.new:things": dict({"body": {"kind": "Collection"}, "rights": [{"group": MGRP6, "kind": "change"}]}, **v)}); return connections_grants.new_account()
C.add("67 in: a well-formed list of collection ids is carried on the entry, in order", na_in({"in": [COL6, COL6b]}) == ({"key": "things", "body": {"kind": "Collection"},
      "rights": [{"group": MGRP6, "kind": "change"}], "in": [COL6, COL6b]},), na_in({"in": [COL6, COL6b]}))
C.add("67 in: absent -> [] and the entry as before", na_in({})[0]["in"] == [] and na_in({})[0]["rights"] == [{"group": MGRP6, "kind": "change"}])
C.add("67 in: [] -> []", na_in({"in": []})[0]["in"] == [])
C.add("67 in: the same id twice is one", na_in({"in": [COL6, COL6]})[0]["in"] == [COL6])
C.add("67 in: the cap (RIGHTS_MAX) is allowed", len(na_in({"in": [str(_u6.uuid4()) for _ in range(connections_grants.RIGHTS_MAX)]})[0]["in"]) == connections_grants.RIGHTS_MAX)
for name, v in (("over the cap", [str(_u6.uuid4()) for _ in range(connections_grants.RIGHTS_MAX + 1)]), ("not a list", COL6), ("a key, not an id", ["people:scope"]),
                ("an id in capitals", [COL6.upper()]), ("a number", [5]), ("an object", [{"id": COL6}]), ("null", None)):
    C.add("67 in malformed (%s): the entry is left out, as a malformed right" % name, na_in({"in": v}) == ())
FakeServer.declared = staticmethod(lambda: {"account.new:things": {"body": {"kind": "Collection"}, "rights": [], "in": [COL6], "extra": 1}})
C.add("67 a key beyond {body, rights, in}: left out, as today", connections_grants.new_account() == ())
C.add("67 in: a target the core refuses (here: not a Collection) is left out, the rest of the entry stands",
      na_in({"in": [NOTC6, COL6]})[0]["in"] == [COL6] and na_in({"in": [NOTC6]})[0]["rights"] == [{"group": MGRP6, "kind": "change"}])
connections_grants.in_judged = _judge
C.add("67 in_judged: no target, no read (entries returned as they are)", connections_grants.in_judged(({"key": "k", "in": []},)) == ({"key": "k", "in": []},))
C.add("67 in_judged: the core cannot be read -> every target left out, fail closed", connections_grants.in_judged(({"key": "k", "in": [COL6]},)) == ({"key": "k", "in": []},))
class _Cur:
    def __init__(s, r): s.r = r
    def fetchone(s): return s.r
class _Tx:
    def __init__(s, ans): s.ans, s.sent = ans, []
    def transaction(s):
        import contextlib; return contextlib.nullcontext()
    def execute(s, q, a=None):
        s.sent.append((q, a)); return _Cur((s.ans.pop(0),))
tc = _Tx(["filed", "there", "a holder outside the declared rights"])
C.add("67 file_in: one core_account_in a target, as the Person; only 'filed' counts", connections_grants.file_in(tc, "p1", {"key": "k", "in": ["t1", "t2", "t3"]}) == 1
      and [a for _, a in tc.sent] == [("p1", "k", "t1"), ("p1", "k", "t2"), ("p1", "k", "t3")] and all("core_account_in(" in q for q, _ in tc.sent), tc.sent)
class _Boom(_Tx):
    def execute(s, q, a=None): raise RuntimeError("no function")
C.add("67 file_in: a fault is logged and nothing raised (the account's node and rights stand)", connections_grants.file_in(_Boom([]), "p1", {"key": "k", "in": ["t1"]}) == 0)
C.add("67 file_in: no in, nothing sent", connections_grants.file_in(_Tx([]), "p1", {"key": "k", "in": []}) == 0)
FakeServer.declared = _dsaved
NODE6["body"] = json.dumps({"entries": GOOD})
fg = connections_grants.first_grant()
C.add("1 first_grant: connection, automation, days and the broker's identity", fg == {"connection": "vexa-meetings", "automation": AUTO6, "days": 30, "broker": BROKER6}, fg)
for name, patch in (("no entry", {"first_grant": None}), ("days 0", {"first_grant": dict(VALS6["first_grant"], days=0)}),
                    ("days over a year", {"first_grant": dict(VALS6["first_grant"], days=400)}),
                    ("days as text", {"first_grant": dict(VALS6["first_grant"], days="30")}),
                    ("an automation that is not an id", {"first_grant": dict(VALS6["first_grant"], automation="meeting-from-hook")}),
                    ("a connection with a space", {"first_grant": dict(VALS6["first_grant"], connection="vexa meetings")}),
                    ("no broker identity", {"broker_identity": None}), ("the broker is the operator", {"broker_identity": OP6}),
                    ("the broker is a member of the operator's group", {"broker_identity": MEMBER6})):
    FakeServer.settings = staticmethod(lambda p=patch: {"values": dict(VALS6, **p)})
    C.add("1 first_grant: %s -> None (nothing written)" % name, connections_grants.first_grant() is None)
FakeServer.settings = staticmethod(lambda: {"values": dict(VALS6)})
# step 2: identity only, and the connect right after sign-in
ID_URL = config.AUTH_URL + "?state=vxc_s1&scope=openid%20email&client_id=x&login_hint=a%40b"
for u, want in ((ID_URL, True), (config.AUTH_URL + "?state=vxc_s1&scope=openid", True),
                (config.AUTH_URL + "?state=vxc_s1&scope=openid%20https://www.googleapis.com/auth/gmail.readonly", False),
                (config.AUTH_URL + "?state=vxc_s1&scope=openid&access_type=offline", False), (config.AUTH_URL + "?state=vxc_s1", False),
                (config.AUTH_URL + "?state=vxc_s1&scope=openid&scope=email", False), ("https://evil.example/o?scope=openid&state=vxc_s1", False)):
    C.add("2 identity_only %s -> %s" % (u[len(config.AUTH_URL):][:70], want), connections_grants.identity_only(u) is want)
CALLS6, ANS6 = [], [(200, {"authorize_url": ID_URL})]
_call6 = connections_calls.call
connections_calls.call = lambda cfg, role, actor, session, m, path, body=b"", key=None, timeout=20: (CALLS6.append((role, actor, session, m, path, json.loads(body or b"{}"), timeout)), ANS6[0])[1]
_cfg6 = connections_calls.CFG; connections_calls.CFG = cfg
SS6 = (PERSON6, "sess-6", "carol@gmail.com", "")
try:
    go = connections_grants.sign_in_next(SS6, GID6)
    C.add("2 sign_in_next: a Grant with no `active` -> Google's address and the binding cookie", go is not None and go[0] == ID_URL and go[1][0] == "Set-Cookie"
          and cfg["cookie"] in go[1][1], go)
    C.add("2 sign_in_next: one call, as the person, their new session, the Grant's authorize, their address, a short wait",
          CALLS6 == [("human", PERSON6, "sess-6", "POST", "/api/broker-grants/%s/authorize" % GID6, {}, connections_grants.SIGNIN_BROKER_S)], CALLS6)
    ck = sealed_values.unseal(cfg["k"], go[1][1].split("=", 1)[1].split(";")[0])
    C.add("2 the binding cookie: this person, this session, the state's hash, no setup grant, not open", ck and ck["p"] == PERSON6 and ck["s"] == "sess-6"
          and ck["grant"] is False and "o" not in ck, ck)
    go = connections_grants.sign_in_next(SS6, GID6, ("g-sub-c",))
    ck = sealed_values.unseal(cfg["k"], go[1][1].split("=", 1)[1].split(";")[0])
    C.add("2 an open person's binding cookie carries its subject, for this one return", ck.get("o") is True and ck.get("u") == "g-sub-c", ck)
    for name, facts in (("active", ["active"]), ("revoked", ["revoked"]), ("expired", ["expired"])):
        FACTS6[:] = facts; n = len(CALLS6)
        C.add("2 sign_in_next: a Grant %s by the broker -> the panel, nothing sent" % name, connections_grants.sign_in_next(SS6, GID6) is None and len(CALLS6) == n)
    FACTS6[:] = []; n = len(CALLS6)
    C.add("2 sign_in_next: no Grant seen -> the panel, nothing sent", connections_grants.sign_in_next(SS6, str(_u6.uuid4())) is None and len(CALLS6) == n)
    for name, ans in (("does not answer", (502, {"error": "the credential broker did not answer"})), ("refuses", (403, {"detail": "no"})),
                      ("answers another site", (200, {"authorize_url": "https://evil.example/?state=vxc_s1&scope=openid"})),
                      ("asks Google for more than identity", (200, {"authorize_url": config.AUTH_URL + "?state=vxc_s1&scope=openid%20https://mail.google.com/"})),
                      ("answers no state", (200, {"authorize_url": config.AUTH_URL + "?scope=openid"})), ("answers junk", (200, ["x"]))):
        ANS6[0] = ans
        C.add("2 sign_in_next: a broker that %s -> the panel (sign-in still completes)" % name, connections_grants.sign_in_next(SS6, GID6) is None)
    ANS6[0] = (200, {"authorize_url": ID_URL})
    connections_calls.CFG = None; C.add("2 sign_in_next: connections off -> None", connections_grants.sign_in_next(SS6, GID6) is None); connections_calls.CFG = cfg
    FakeServer.settings = staticmethod(lambda: {"values": {}})
    n = len(CALLS6); C.add("2 sign_in_next: no settings entry -> None, nothing sent", connections_grants.sign_in_next(SS6, GID6) is None and len(CALLS6) == n)
    FakeServer.settings = staticmethod(lambda: {"values": dict(VALS6)})
    # the return: an open person is admitted only for a return this core started, while open sign-in admits them
    sc6 = config.configure(dict(G, BRAIN_OPEN_SIGNIN="1"))
    C.add("2 opened_ok: a started open return, open sign-in on", connections_calls.opened_ok(sc6, {"o": True, "e": "carol@gmail.com", "u": "g"}) is True)
    C.add("2 opened_ok: not started here -> refused", not connections_calls.opened_ok(sc6, {"e": "carol@gmail.com", "u": "g"}))
    C.add("2 opened_ok: open sign-in off -> refused", not connections_calls.opened_ok(config.CFG, {"o": True, "e": "carol@gmail.com", "u": "g"}))
    C.add("2 opened_ok: one of our own domains -> refused", not connections_calls.opened_ok(sc6, {"o": True, "e": "eve@example.com", "u": "g"}))
finally:
    connections_calls.call, connections_calls.CFG = _call6, _cfg6
# step 2b: the press's door
GP = "/api/connections/broker-grants/%s/connect" % GID6
C.add("2b door: a Grant's connect -> the broker's authorize, as the person", connections_calls.door_of("POST", GP) == ("/api/broker-grants/%s/authorize" % GID6, "human"))
for m, p in (("GET", GP), ("POST", "/api/connections/broker-grants/not-an-id/connect"), ("POST", "/api/connections/broker-grants/%s" % GID6),
             ("POST", GP + "/x"), ("POST", "/api/broker-grants/%s/authorize" % GID6), ("POST", "/api/connections/broker-grants/%s/connect" % GID6.upper())):
    C.add("2b no door %s %s" % (m, p), (connections_calls.door_of(m, p) or (None, None))[1] != "human" and (connections_calls.door_of(m, p) or (None, None))[0] != "/api/broker-grants/%s/authorize" % GID6.upper().lower() or connections_calls.door_of(m, p) is None, connections_calls.door_of(m, p))
C.add("2b the open person's session is taken on this one human door only", [d for d in connections_calls.DOORS if d[3] == "human" and connections_calls.GRANT_CONNECT.fullmatch(d[2].format(GID6))]
      == [d for d in connections_calls.DOORS if "broker-grants" in d[1]] and len([d for d in connections_calls.DOORS if "broker-grants" in d[1]]) == 1)


class _H6:
    def __init__(s, headers, body=b"", path=GP):
        import io
        s.headers = Heads6(dict(headers, **{"Content-Length": str(len(body))})); s.rfile = io.BytesIO(body); s.path = path; s.command = "POST"
        s.close_connection = False; s.sent = None
    def send(s, st, obj=None, headers=(), **k): s.sent = (st, obj, list(headers))


class Heads6(dict):
    def get_all(s, k): return [s[k]] if k in s else None


SENT6 = []
real6 = (connections_calls.call, connections_calls.door_session, connections_calls.the_session, signin_session.same_site_write, signin_session.strict, connections_calls.CFG)
connections_calls.call = lambda cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20: (SENT6.append((role, actor, session, path)), (200, {"authorize_url": config.AUTH_URL + "?state=vxc_p&prompt=consent&scope=openid"}))[1]
connections_calls.door_session = lambda h: (PERSON6, "sess-o", "carol@gmail.com", "", ("g-c",)) if h.headers.get("X-Open") else ((keys.fid(2), "sess-a", "ana@example.com", "example.com", None) if h.headers.get("X-List") else None)
connections_calls.the_session = lambda h: (keys.fid(2), "sess-a", "ana@example.com", "example.com") if h.headers.get("X-List") else None
signin_session.same_site_write = lambda c, h: h.headers.get("Origin") == "https://brain.example.com"
signin_session.strict = lambda h: None
connections_calls.CFG = cfg
O6 = {"Origin": "https://brain.example.com"}
try:
    h = _H6(dict(O6, **{"X-Open": "1"})); connections_press.answer(h, "POST", GP, {})
    ck = [v for k, v in h.sent[2] if k == "Set-Cookie"]
    C.add("2b an open person's press -> 200 with Google's address, bound to their browser for this one return",
          h.sent[0] == 200 and SENT6[-1] == ("human", PERSON6, "sess-o", "/api/broker-grants/%s/authorize" % GID6) and ck
          and sealed_values.unseal(cfg["k"], ck[0].split("=", 1)[1].split(";")[0]).get("o") is True, (h.sent, SENT6[-1:]))
    n = len(SENT6)
    h = _H6(dict(O6, **{"X-Open": "1", "Authorization": "Bearer x"})); connections_press.answer(h, "POST", GP, {})
    C.add("2b a token is refused (403), nothing sent", h.sent[0] == 403 and len(SENT6) == n, h.sent)
    h = _H6(dict(O6)); connections_press.answer(h, "POST", GP, {})
    C.add("2b signed out -> 401, nothing sent", h.sent[0] == 401 and len(SENT6) == n, h.sent)
    h = _H6({"X-Open": "1", "Origin": "https://evil.example"}); connections_press.answer(h, "POST", GP, {})
    C.add("2b another site's Origin -> 403, nothing sent", h.sent[0] == 403 and len(SENT6) == n, h.sent)
    h = _H6(dict(O6, **{"X-Open": "1"}), path="/api/connections/grants"); connections_press.answer(h, "POST", "/api/connections/grants", {})
    C.add("2b an open person's session gets in on no other human door (401)", h.sent[0] == 401 and len(SENT6) == n, h.sent)
    connections_calls.call = lambda cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20: (SENT6.append((role, actor, session, path)), (200, {"authorize_url": config.AUTH_URL + "?state=vxc_p&scope=openid"}))[1]
    h = _H6(dict(O6, **{"X-Open": "1"})); connections_press.answer(h, "POST", GP, {})
    C.add("2b a press whose address does not make Google show its screen -> 502, nothing bound", h.sent[0] == 502 and not [v for k, v in h.sent[2] if k == "Set-Cookie"], h.sent)
    connections_calls.call = lambda cfg_, role, actor, session, m, path, data=b"", key=None, timeout=20: (SENT6.append((role, actor, session, path)), (403, {"detail": "the grant is not yours"}))[1]
    h = _H6(dict(O6, **{"X-List": "1"})); connections_press.answer(h, "POST", GP, {})
    C.add("2b another person's Grant: the broker refuses, nothing bound", h.sent[0] == 403 and not [v for k, v in h.sent[2] if k == "Set-Cookie"], h.sent)
finally:
    connections_calls.call, connections_calls.door_session, connections_calls.the_session, signin_session.same_site_write, signin_session.strict, connections_calls.CFG = real6
for k, v in _saved6.items():
    if v is None and hasattr(FakeServer, k): delattr(FakeServer, k)
    elif v is not None: setattr(FakeServer, k, v)
# ---- 2f. sign-in steps 4, 5, 6: the door for a named Connection (the owner's own request; a reader's check; the held feed) --------
import threading as _th7, time as _t7, io as _io7, uuid as _u7
OWN7, READ7, OTHER7, WR7, MG7, OP7 = [str(_u7.uuid4()) for _ in range(6)]
TID7, AUTO7, BRK7 = [str(_u7.uuid4()) for _ in range(3)]
GRP7 = keys.key_id(OWN7, "account-group:" + OWN7); COLL7 = keys.space_key_id(GRP7, "items")       # the owner's own account group and Collection
GRP7B = keys.key_id(OTHER7, "account-group:" + OTHER7)
VALS7 = {"first_grant": {"connection": "svc-a", "automation": AUTO7, "days": 30, "service": "svc", "kind": "Item", "writers": MG7,
                         "reader_calls": {"lines": {"ref": "ref"}}, "collection": "items"}, "broker_identity": BRK7}
W7 = {"tbody": {"kind": "Item", "connection": "svc-a", "svc_user": "42", "ref": "r1"}, "tby": WR7, "see": {OWN7, READ7}, "filed": [(COLL7, WR7)],
      "chg": [MG7, GRP7], "groups": {GRP7: ({"kind": "Group", "name": "Account"}, OWN7), MG7: ({"kind": "Group"}, OP7)},
      "members": {GRP7: [OWN7], GRP7B: [OTHER7]}, "holds": {(WR7, MG7)}, "bound": {OWN7: ("one", "42")}}
class _C7:
    def __init__(s, who): s.who = who
    def execute(s, sql, p=()):
        w = W7; s.r = []
        if "SELECT body, by::text FROM node" in sql and p[0] == TID7: s.r = [(json.dumps(w["tbody"]), w["tby"])] if s.who in w["see"] else []
        elif "kind = 5 AND by" in sql: s.r = [(c,) for c, b in w["filed"] if b == p[1]] if s.who == w["tby"] else []
        elif "kind = 3 AND (until" in sql: s.r = [(g,) for g in w["chg"]]
        elif "SELECT body, by::text FROM node" in sql: s.r = [(json.dumps(w["groups"][p[0]][0]), w["groups"][p[0]][1])] if p[0] in w["groups"] and s.who == OP7 else []
        elif "FROM closure" in sql: s.r = [(m,) for m in sorted(w["members"].get(p[0], []))] if s.who in w["members"].get(p[0], []) else []
        elif "core_operator_member" in sql: s.r = [(OP7, p[0] == OP7)]   # the broker is no member of the operator's group
        return s
    def fetchone(s): return s.r[0] if s.r else None
    def fetchall(s): return list(s.r)
    def __enter__(s): return s
    def __exit__(s, *a): return False
real7 = (getattr(FakeServer, "tx", None), getattr(FakeServer, "holds", None), getattr(FakeServer, "settings", None), connections_calls.bound_user,
         connections_calls._operator, connections_calls.door_session, signin_session.same_site_write, connections_broker.door_request, connections_broker.door_stream)
FakeServer.tx = staticmethod(lambda who: _C7(who)); FakeServer.holds = staticmethod(lambda by, g: (by, g) in W7["holds"])
FakeServer.settings = staticmethod(lambda: {"values": json.loads(json.dumps(VALS7))})
BOUNDQ7, REFUSED7 = [], []
connections_calls.bound_user = lambda p, svc, named=False: (BOUNDQ7.append((p, named)), W7["bound"].get(p, ("none", None)))[1]; connections_calls._operator = lambda: OP7
real7b = connections_calls.record_refusal; connections_calls.record_refusal = lambda p, why: REFUSED7.append((p, why)) or True
REQS7, STREAMS7 = [], []
connections_broker.door_request = lambda person, conn, call, args, auto, brk, press=None, by=None: (REQS7.append((person, conn, call, args, auto, brk)), PRESS7.append((press, by)), (200, {"status": "ok", "answer": {"n": 1}}))[2]
PRESS7 = []
try:
    d7 = connections_reader.door_settings()
    C.add("4 door settings: service, kind, writers and reader calls beside first_grant's", d7 and d7["kind"] == "Item" and d7["writers"] == MG7 and d7["reader_calls"] == {"lines": {"ref": "ref"}}, d7)
    for name, patch in (("no kind", {"kind": None}), ("writers not an id", {"writers": "meetings:group"}), ("a reader call with a space", {"reader_calls": {"a b": {"ref": "ref"}}}),
                        ("seventeen reader calls", {"reader_calls": {"c%d" % i: {"ref": "ref"} for i in range(17)}}),
                        ("reader calls as a list of names (no binding)", {"reader_calls": ["lines"]}),
                        ("a reader call that binds nothing (a list over all the owner has)", {"reader_calls": {"lines": {}}}),
                        ("a binding to a field with a dot", {"reader_calls": {"lines": {"ref": "a.b"}}}),
                        ("nine bindings", {"reader_calls": {"lines": {"a%d" % i: "f" for i in range(9)}}}), ("no service", {"service": None}),
                        ("no collection", {"collection": None}), ("a collection key with a colon", {"collection": "a:b"})):
        v = json.loads(json.dumps(VALS7)); v["first_grant"].update(patch)
        FakeServer.settings = staticmethod(lambda v=v: {"values": v})
        C.add("4 door settings: %s -> none (the door answers no such path)" % name, connections_reader.door_settings() is None)
    FakeServer.settings = staticmethod(lambda: {"values": json.loads(json.dumps(VALS7))})
    C.add("4 the owner: the Person whose account group holds change where the writer filed it, and whose record names its user",
          connections_reader.node_owner(READ7, TID7, d7) == (OWN7, "42") and BOUNDQ7[-1] == (OWN7, True), connections_reader.node_owner(READ7, TID7, d7))
    C.add("4 a reader who may not see it: none", connections_reader.node_owner(OTHER7, TID7, d7)[0] is None)
    W7["tby"] = OWN7; C.add("4 a node the owner wrote themselves (or edited: its current revision is theirs): none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["tby"] = WR7
    W7["tbody"]["kind"] = "Note"; C.add("4 another kind: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["tbody"]["kind"] = "Item"
    W7["tbody"]["connection"] = "svc-b"; C.add("4 another connection: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["tbody"]["connection"] = "svc-a"
    W7["bound"][OWN7] = ("one", "43"); C.add("4 the owner's record names another user: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None)
    W7["bound"][OWN7] = ("none", None); C.add("4 the owner has no counted record: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["bound"][OWN7] = ("one", "42")
    W7["filed"].append((str(_u7.uuid4()), WR7)); C.add("4 filed in two Collections by its writer: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["filed"].pop()
    W7["members"][GRP7] = []; C.add("4 the group's writer is not its member: none", connections_reader.node_owner(OWN7, TID7, d7)[0] is None); W7["members"][GRP7] = [OWN7]
    # condition (a): only the Group whose own key space the Collection sits in; a second group given change never resolves
    W7["groups"][GRP7B] = ({"kind": "Group"}, OTHER7); W7["chg"].append(GRP7B); W7["bound"][OTHER7] = ("one", "42")
    C.add("4 (a) a second group given change on the Collection, its Person's record naming the user: still the Collection's own account group",
          connections_reader.node_owner(READ7, TID7, d7) == (OWN7, "42"), connections_reader.node_owner(READ7, TID7, d7))
    W7["chg"].remove(GRP7)
    C.add("4 (a) with only that second group (and the writers' group) holding change: not found, never the second group",
          connections_reader.node_owner(READ7, TID7, d7) == (None, "none"), connections_reader.node_owner(READ7, TID7, d7))
    W7["groups"][MG7] = ({"kind": "Group"}, OWN7)
    C.add("4 (a) the writers' group never resolves, whoever wrote it", connections_reader.node_owner(READ7, TID7, d7)[0] is None)
    W7["groups"][MG7] = ({"kind": "Group"}, OP7); W7["chg"] = [MG7, GRP7]; W7["bound"].pop(OTHER7)
    W7["groups"][GRP7] = ({"kind": "Group"}, OTHER7)
    C.add("4 (a) a group at the owner's key whose writer is someone else: not found", connections_reader.node_owner(READ7, TID7, d7)[0] is None)
    W7["groups"][GRP7] = ({"kind": "Group", "name": "Account"}, OWN7)
    # condition (c): exactly one, or not found, recorded
    W7["members"][GRP7] = sorted([OWN7, OTHER7])
    C.add("4 (c) a second member in the account group: not found (many)", connections_reader.node_owner(READ7, TID7, d7) == (None, "many"))
    W7["members"][GRP7] = [OWN7]
    W7["filed"].append((str(_u7.uuid4()), WR7))
    C.add("4 (c) two filings by the writer: not found (many)", connections_reader.node_owner(READ7, TID7, d7) == (None, "many")); W7["filed"].pop()
    W7["filed"].append((str(_u7.uuid4()), OP7))
    C.add("4 a filing by anyone but the writing identity is ignored", connections_reader.node_owner(READ7, TID7, d7) == (OWN7, "42")); W7["filed"].pop()
    W7["bound"][OWN7] = ("many", None)
    C.add("4 (c) two records: not found (many)", connections_reader.node_owner(READ7, TID7, d7) == (None, "many")); W7["bound"][OWN7] = ("one", "42")
    connections_calls.door_session = lambda h: ((OWN7, "s", "o@x", "", None) if h.headers.get("X-Own") else (READ7, "s", "r@x", "", ("g",)) if h.headers.get("X-Read")
                                          else (OTHER7, "s", "x@x", "", None) if h.headers.get("X-Other") else None)
    signin_session.same_site_write = lambda cfg_, h: h.headers.get("Origin") == "https://brain.example.com"
    O7 = {"Origin": "https://brain.example.com"}
    def d7h(hd, body, path="/api/connections/svc-a"):
        h = _H6(dict(hd), json.dumps(body).encode(), path=path); h.command = "POST"; connections_press.answer(h, "POST", path, {}); return h.sent
    # the broker.v1 key unset or a missing file: the door answers the fixed refusal (409), nothing crashes
    _dr7, _dg7 = connections_broker.door_request, connections_broker.door_grant
    connections_broker.door_request = real7[7]; connections_broker.door_grant = lambda person, conn, auto, brk, call=None: (str(_u7.uuid4()), None)
    os.environ["BRAIN_BROKER_URL"] = "http://127.0.0.1:9"
    for name, val in (("unset", None), ("a missing file", "/nonexistent/broker.key")):
        if val is None: os.environ.pop("BRAIN_BROKER_SIGNING_KEY", None)
        else: os.environ["BRAIN_BROKER_SIGNING_KEY"] = val
        s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "start"})
        C.add("5 broker key %s: the door answers 409 «the core has no broker signing key», no crash" % name,
              s7 and s7[0] == 409 and s7[1].get("reason") == "the core has no broker signing key", s7)
    os.environ.pop("BRAIN_BROKER_SIGNING_KEY", None); os.environ.pop("BRAIN_BROKER_URL", None)
    connections_broker.door_request, connections_broker.door_grant = _dr7, _dg7
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "start", "args": {"x": 1}})
    C.add("5 the owner's own call: one broker.v1 request as them, under their Grant (worker.door_request)", s7[0] == 200 and REQS7[n:] == [(OWN7, "svc-a", "start", {"x": 1}, AUTO7, BRK7)], (s7, REQS7[n:]))
    PK7 = "3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f"
    n = len(PRESS7); s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "start", "args": {"x": 1}, "press": PK7.upper()})
    C.add("5 a press id rides to worker.door_request (lower case) with the signed-in caller", s7[0] == 200 and PRESS7[n:] == [(PK7, OWN7)], (s7, PRESS7[n:]))
    n = len(PRESS7); s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "start"})
    C.add("5 no press: none passed (a fresh request id each time)", s7[0] == 200 and PRESS7[n:] == [(None, OWN7)], (s7, PRESS7[n:]))
    for bad in ("x", 7, "3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6", ["3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f"]):
        n = len(REQS7); s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "start", "press": bad})
        C.add("5 a press that is not a uuid (%r): 400, nothing sent" % (bad,), s7[0] == 400 and len(REQS7) == n, s7)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7})
    C.add("4 an open reader who may see it, a reader's call: sent as its owner, its args the node's own (ref r1)",
          s7[0] == 200 and REQS7[n:] and REQS7[n][0] == OWN7 and REQS7[n][3] == {"ref": "r1"}, (s7, REQS7[n:]))
    # a reader's call is bound to the one node it may see
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7, "args": {"ref": "r1"}})
    C.add("4 HIGH a reader sending exactly its node's own args: sent, those args", s7[0] == 200 and REQS7[n:] and REQS7[n][3] == {"ref": "r1"}, (s7, REQS7[n:]))
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7, "args": {"ref": "r2"}})
    C.add("4 HIGH a reader of one node wanting another's (ref r2): not found, zero calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7, "args": {"ref": "r1", "limit": 500}})
    C.add("4 HIGH a reader adding an arg its node does not bind: not found, zero calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "list", "node": TID7})
    C.add("4 HIGH a reader's list call (one the settings do not bind): not found, zero calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "list", "node": TID7, "args": {"ref": "r1"}})
    C.add("4 HIGH a list call with the node's own args: still not a reader's call, not found", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); W7["tbody"].pop("ref"); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7}); W7["tbody"]["ref"] = "r1"
    C.add("4 HIGH a node whose body lacks the bound field: not found, zero calls (never an unbound call)", s7[0] == 404 and len(REQS7) == n, s7)
    C.add("4 HIGH reader_args: a value of another type (1 for \"1\") or a boolean is refused",
          connections_reader.reader_args({"ref": "1"}, {"ref": "ref"}, {"ref": 1}) is None and connections_reader.reader_args({"ref": True}, {"ref": "ref"}, {}) is None
          and connections_reader.reader_args({"ref": 7}, {"ref": "ref"}, {"ref": 7}) == {"ref": 7}, None)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "list", "args": {"limit": 5}})
    C.add("4 HIGH the owner's own calls stay free (a list on all they have)", s7[0] == 200 and REQS7[n:] == [(OWN7, "svc-a", "list", {"limit": 5}, AUTO7, BRK7)], (s7, REQS7[n:]))
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "start", "node": TID7})
    C.add("4 a reader may make only the reader's calls: not found, zero calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); s7 = d7h(dict(O7, **{"X-Other": "1"}), {"call": "lines", "node": TID7})
    C.add("4 a second customer: not found, zero upstream calls", s7[0] == 404 and len(REQS7) == n, s7)
    n, nr = len(REQS7), len(REFUSED7); W7["members"][GRP7] = sorted([OWN7, OTHER7]); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7}); W7["members"][GRP7] = [OWN7]
    C.add("4 (c) an ambiguous owner at the door: not found, zero broker calls, a refusal recorded on the reader",
          s7[0] == 404 and len(REQS7) == n and REFUSED7[nr:] == [(READ7, "many")], (s7, REFUSED7[nr:]))
    n = len(REQS7); W7["bound"][OWN7] = ("none", None); s7 = d7h(dict(O7, **{"X-Read": "1"}), {"call": "lines", "node": TID7}); W7["bound"][OWN7] = ("one", "42")
    C.add("4 (b) the owner's record not counted (written by the operator, the Person or another automation): not found, zero broker calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7); W7["tby"] = OWN7; s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "lines", "node": TID7}); W7["tby"] = WR7
    C.add("4 a node its owner edited: not found, zero upstream calls", s7[0] == 404 and len(REQS7) == n, s7)
    n = len(REQS7)
    for name, hd, body, want in (("no session", O7, {"call": "lines"}, 401), ("a token", dict(O7, Authorization="Bearer x"), {"call": "lines"}, 401),
                                 ("another site's Origin", {"X-Own": "1", "Origin": "https://evil.example"}, {"call": "lines"}, 403),
                                 ("a body with more", dict(O7, **{"X-Own": "1"}), {"call": "lines", "user_id": "42"}, 400),
                                 ("a call that is not a name", dict(O7, **{"X-Own": "1"}), {"call": "A B"}, 400)):
        if name == "a token": connections_calls.door_session = (lambda real: (lambda h: None if h.headers.get("Authorization") else real(h)))(connections_calls.door_session)
        s7 = d7h(hd, body); C.add("4 %s -> %d, nothing sent" % (name, want), s7[0] == want and len(REQS7) == n, s7)
    s7 = d7h(dict(O7, **{"X-Own": "1"}), {"call": "lines"}, path="/api/connections/svc-b")
    C.add("4 a connection the settings do not name: not this door", len(REQS7) == n and (s7 is None or s7[0] != 200), s7)
    # step 6: one upstream for all readers; a reader whose right ended is dropped; the last one ends the call
    class _Up:
        def __init__(s): s.q, s.closed, s.ev = [], False, _th7.Event()
        def __iter__(s):
            while not s.closed:
                if s.q: yield s.q.pop(0)
                else: _t7.sleep(0.01)
        def close(s): s.closed = True
    UPS = []
    def _ds(person, conn, call, args, auto, brk, after=None):
        u = _Up(); UPS.append(u); STREAMS7.append((person, call, args, after)); return 200, u
    connections_broker.door_stream = _ds
    feed.FEED_RECHECK_S = 0.3
    class _SH:
        def __init__(s, who):
            s.headers = Heads6({"X-" + who: "1", "Origin": "https://brain.example.com", "Content-Length": "0"}); s.out = _io7.BytesIO(); s.wfile = s
            s.close_connection = False; s.st = None; s.sent = None; s.path = "/api/connections/svc-a/stream"; s.command = "POST"
        def write(s, b): s.out.write(b)
        def flush(s): pass
        def send_response(s, st): s.st = st
        def send_header(s, *a): pass
        def end_headers(s): pass
        def send(s, st, obj=None, headers=(), **k): s.sent = (st, obj)
    def reader(who, args=None):
        h = _SH(who); body = json.dumps(dict({"call": "lines", "node": TID7}, **({"args": args} if args is not None else {}))).encode()
        h.headers["Content-Length"] = str(len(body)); h.rfile = _io7.BytesIO(body)
        t = _th7.Thread(target=connections_press.answer, args=(h, "POST", h.path, {}), daemon=True); t.start(); return h, t
    rs = [reader("Read") for _ in range(50)]
    _t7.sleep(0.5)
    C.add("6 fifty readers on one node: one upstream stream call, as its owner, its args the node's own", len(UPS) == 1 and STREAMS7[0][0] == OWN7 and STREAMS7[0][2] == {"ref": "r1"}, (len(UPS), STREAMS7[:1]))
    h, t = reader("Read", {"ref": "r2"}); t.join(2)
    C.add("6 HIGH a reader of one node opening another's live feed (ref r2): not found, no upstream call", h.sent and h.sent[0] == 404 and len(UPS) == 1, h.sent)
    UPS[0].q.append(json.dumps({"mark": 1, "line": "hello"}).encode() + b"\n"); _t7.sleep(0.3)
    C.add("6 a line reaches every reader as {mark, line}", all(b'"line":"hello"' in h.out.getvalue() for h, _ in rs), [h.out.getvalue()[:60] for h, _ in rs[:2]])
    W7["see"].discard(READ7); _t7.sleep(1.0)
    C.add("6 the readers' right ended: dropped within the re-check, and the last one leaving ends the upstream call",
          all(not t.is_alive() for _, t in rs) and UPS[0].closed and not feed.FEEDS, ([t.is_alive() for _, t in rs[:3]], UPS[0].closed))
    W7["see"].add(READ7)
    h, t = reader("Other"); t.join(2)
    C.add("6 a second customer's stream: not found, no upstream call", h.sent and h.sent[0] == 404 and len(UPS) == 1, h.sent)
finally:
    connections_calls.record_refusal = real7b
    (tx7, holds7, set7, connections_calls.bound_user, connections_calls._operator, connections_calls.door_session, signin_session.same_site_write, connections_broker.door_request, connections_broker.door_stream) = real7
    for k, v in (("tx", tx7), ("holds", holds7), ("settings", set7)):
        if v is None and hasattr(FakeServer, k): delattr(FakeServer, k)
        elif v is not None: setattr(FakeServer, k, v)
# ---- 8. the calendar integration: declared hook presses with a scheme and a spec; the person's account Grant at the Google callback ----
_vals0 = getattr(FakeServer, "settings", None)
def with_settings(vals):
    FakeServer.settings = classmethod(lambda cls: {"values": vals})
HS = {"format": "t-v1", "signature_header": "x-signature", "id_field": "id"}
TS = {"token_header": "x-t", "id_headers": ["x-id"], "keep_headers": []}
PG = {"h1": "Made", "lead": "Paste these.", "after": "Then save."}
def hookpress(**kw): return dict({"do": "hook", "title": "T", "text": "X", "label": "L", "page": PG}, **kw)
with_settings({"connect": {"ok-hmac": hookpress(scheme="hmac", spec=HS), "ok-token": hookpress(scheme="token", spec=TS), "old-word": hookpress(scheme="legacy", spec=HS),
               "vexa-word": hookpress(scheme="vexa", spec=HS), "generic": hookpress(scheme="generic"), "no-spec": hookpress(scheme="hmac"), "spec-text": hookpress(scheme="hmac", spec="x"),
               "spec-list": hookpress(scheme="token", spec=[1]), "no-scheme": hookpress(spec=HS), "no-page": {"do": "hook", "title": "T", "text": "X", "label": "L", "scheme": "hmac", "spec": HS},
               "page-long": hookpress(scheme="hmac", spec=HS, page=dict(PG, h1="x" * 401))}})
pr = connections_press.presses()
C.add("calendar: a declared hook press with scheme hmac or token and a spec is a press", set(pr) == {"ok-hmac", "ok-token"}, sorted(pr))
C.add("calendar: the old scheme words, a scheme with no spec, a spec that is no object, no scheme, no page or a long page are no press",
      all(k not in pr for k in ("old-word", "vexa-word", "generic", "no-spec", "spec-text", "spec-list", "no-scheme", "no-page", "page-long")), sorted(pr))
C.add("calendar: the press keeps its spec as declared", pr["ok-hmac"]["spec"] == HS and pr["ok-token"]["spec"] == TS)

OPR, BRK2, AUT = keys.fid(1), keys.fid(7), "88888888-8888-4888-8888-888888888888"
GOOD = {"connection": "google-calendar", "automation": AUT, "days": 365}
def ag(entry=GOOD, broker=BRK2, provider="google_calendar", more=None):
    vals = {"account_grants": dict({provider: entry}, **(more or {})), "broker_identity": broker}
    with_settings(vals); return connections_grants.account_grant(provider)
C.add("calendar: account_grant is the provider's declared entry and the broker's identity", ag() == dict(GOOD, broker=BRK2), ag())
with_settings({"account_grants": {"other": GOOD}, "broker_identity": BRK2})
C.add("calendar: account_grant is None for a provider that is not declared", connections_grants.account_grant("google_calendar") is None)
for name, args in (("an entry that is no object", dict(entry="x")),
                   ("a connection name that is no name", dict(entry=dict(GOOD, connection="Bad Name"))), ("an automation that is no uuid", dict(entry=dict(GOOD, automation="nope"))),
                   ("days 0", dict(entry=dict(GOOD, days=0))), ("days 366", dict(entry=dict(GOOD, days=366))), ("days a bool", dict(entry=dict(GOOD, days=True))),
                   ("days a string", dict(entry=dict(GOOD, days="30"))), ("no broker identity", dict(broker=None)), ("a broker identity that is no uuid", dict(broker="x"))):
    C.add("calendar: account_grant is None for %s" % name, ag(**args) is None, ag(**args))
with_settings({"account_grants": "x", "broker_identity": BRK2}); C.add("calendar: account_grant is None when account_grants is no object", connections_grants.account_grant("google_calendar") is None)
with_settings({}); C.add("calendar: account_grant is None with no settings values", connections_grants.account_grant("google_calendar") is None)
C.add("calendar: days 1 and 365 are the bounds that pass", ag(entry=dict(GOOD, days=1)) is not None and ag(entry=dict(GOOD, days=365)) is not None)

PERS, SESS, ACCT, GID7 = keys.fid(9), "sess-1", "a" * 32, "99999999-9999-4999-8999-999999999990"
WRITES, CALLS = [], []
class WFail(FakeServer.Fail): pass
def mk_write(result=None, exc=None):
    def w(caller, ops, pre=None, post=None):
        WRITES.append((caller, ops))
        if exc: raise exc
        return result if result is not None else [{"id": GID7, "rev": 1}]
    return w
def mk_call(st=200, a=None, exc=None):
    def c(cfg, role, actor, session, method, path, body=b"", key=None, timeout=20):
        CALLS.append((role, actor, session, method, path, json.loads(body) if body else None))
        if exc: raise exc
        return st, (a if a is not None else {"grant": GID7, "state": "active"})
    return c
_w0, _c0, _op0 = getattr(FakeServer, "write", None), connections_calls.call, connections_calls._operator; connections_calls._operator = lambda: OPR
def agw(w=None, c=None, grants=True, entry=GOOD):
    WRITES.clear(); CALLS.clear()
    FakeServer.write = staticmethod(w or mk_write()); connections_calls.call = c or mk_call()
    if grants: ag(entry)
    else: with_settings({})
    return connections_grants.account_grant_write({}, PERS, SESS, "google_calendar", ACCT)
C.add("calendar: a provider that feeds no automation: True, nothing written, the broker not called", agw(grants=False) is True and not WRITES and not CALLS, (WRITES, CALLS))
ok = agw()
C.add("calendar: the Grant is written once, as the person, at their own key grant:<connection>:<automation>", ok is True and len(WRITES) == 1 and WRITES[0][0] == PERS
      and WRITES[0][1][0]["op"] == "node" and WRITES[0][1][0]["key"] == "grant:google-calendar:%s" % AUT, WRITES)
b0 = WRITES[0][1][0]["body"]
C.add("calendar: the Grant names the connection, the person and the automation, and expires in the declared days",
      b0["kind"] == "Grant" and b0["connection"] == "google-calendar" and b0["person"] == PERS and b0["automation"] == AUT
      and abs(time.mktime(time.strptime(b0["expires"], "%Y-%m-%dT%H:%M:%SZ")) - time.mktime(time.gmtime(time.time() + 365 * 86400)) ) < 5, b0)
C.add("calendar: the broker may change it (it writes `active`), the operator may see it, nobody else is linked",
      WRITES[0][1][1:] == [{"op": "link", "src": BRK2, "dst": "t", "kind": "change"}, {"op": "link", "src": OPR, "dst": "t", "kind": "see"}] and WRITES[0][1][0]["as"] == "t", WRITES[0][1])
C.add("calendar: then one call to the broker as the person (role human, their session): POST /api/connections/<account>/grant {grant: the id the write answered}",
      CALLS == [("human", PERS, SESS, "POST", "/api/connections/%s/grant" % ACCT, {"grant": GID7})], CALLS)
C.add("calendar: the Grant id comes from the write's answer, no id is derived here", "key_id" not in inspect.getsource(connections_grants.account_grant_write))
C.add("calendar: a repeat of the same key (an earlier account's Grant) answers existing, and that id is used",
      agw(w=mk_write([{"id": GID7, "rev": 4, "existing": True}])) is True and CALLS[0][5] == {"grant": GID7})
C.add("calendar: the write refused: False, the broker never called", agw(w=mk_write(exc=FakeServer.Fail(403, "no"))) is False and not CALLS)
C.add("calendar: the write answering nothing usable: False, the broker never called", agw(w=mk_write([])) is False and not CALLS)
C.add("calendar: the broker refusing the Grant (409): False", agw(c=mk_call(409, {"reason": "grant_void"})) is False)
C.add("calendar: the broker answering 200 but not active: False", agw(c=mk_call(200, {"grant": GID7, "state": "pending"})) is False and agw(c=mk_call(200, "x")) is False)
C.add("calendar: the broker unreachable: False, never raised", agw(c=mk_call(exc=OSError("down"))) is False)
GMAIL = ["gmail.history.list", "gmail.messages.list", "gmail.messages.get"]
def _raises(f):
    try: f()
    except ValueError: return True
    return False
C.add("mail: account_grant carries the calls the declaration names", ag(entry=dict(GOOD, calls=GMAIL)) == dict(GOOD, calls=GMAIL, broker=BRK2),
      ag(entry=dict(GOOD, calls=GMAIL)))
for name, bad in (("no list", "gmail.messages.get"), ("an empty list", []), ("33 calls", ["c%d" % i for i in range(33)]),
                  ("a call named twice", ["a.b", "a.b"]), ("a name that is no call name", ["Gmail Get"]), ("a number", [1])):
    C.add("mail: declared calls as %s are marked refused, and no Grant is written, never a wider one" % name,
          ag(entry=dict(GOOD, calls=bad)) == dict(GOOD, broker=BRK2, calls_refused=True)
          and agw(entry=dict(GOOD, calls=bad)) is False and not WRITES and not CALLS, (ag(entry=dict(GOOD, calls=bad)), WRITES, CALLS))
ok = agw(entry=dict(GOOD, calls=GMAIL))
C.add("mail: the Grant written holds exactly the declared calls, so the broker answers only those", ok is True and WRITES[0][1][0]["body"].get("calls") == GMAIL, WRITES)
C.add("mail: and is otherwise the Grant written without them", {k: v for k, v in WRITES[0][1][0]["body"].items() if k not in ("calls", "expires")}
      == {k: v for k, v in b0.items() if k != "expires"} and WRITES[0][1][1:] == [{"op": "link", "src": BRK2, "dst": "t", "kind": "change"}, {"op": "link", "src": OPR, "dst": "t", "kind": "see"}], WRITES)
agw()
C.add("calendar: with no calls declared the Grant names none, and so narrows nothing", "calls" not in WRITES[0][1][0]["body"], WRITES)
_now0 = connections_grants.grant_now
EXISTING = mk_write([{"id": GID7, "rev": 4, "existing": True}])
for name, held, entry, edit in (
        ("a Grant written before the declaration named calls is narrowed to them", {"kind": "Grant"}, dict(GOOD, calls=GMAIL), {"set": {"calls": GMAIL}}),
        ("a Grant narrowed to other calls takes the declared ones", {"kind": "Grant", "calls": ["gmail.messages.get"]}, dict(GOOD, calls=GMAIL), {"set": {"calls": GMAIL}}),
        ("a narrowed Grant whose declaration names no calls any more allows what a new Grant would", {"kind": "Grant", "calls": GMAIL}, GOOD, {"unset": ["calls"]})):
    connections_grants.grant_now = lambda p, g, held=held: (held, 5)
    ok = agw(w=EXISTING, entry=entry)
    C.add("existing: " + name + ", as the person, at its revision", ok is True and len(WRITES) == 2 and WRITES[1][0] == PERS
          and WRITES[1][1] == [dict({"op": "edit", "id": GID7, "rev": 5}, **edit)], WRITES)
for name, held, entry in (("already the declared calls", {"kind": "Grant", "calls": GMAIL}, dict(GOOD, calls=GMAIL)),
                          ("none declared and none held", {"kind": "Grant"}, GOOD)):
    connections_grants.grant_now = lambda p, g, held=held: (held, 5)
    C.add("existing: a Grant with %s is left as it is" % name, agw(w=EXISTING, entry=entry) is True and len(WRITES) == 1, WRITES)
# at sign-in (no consent to an account just now) a Grant is only narrowed: a declaration that would let it do more waits for a consent
EXISTING_W = [{"id": GID7, "rev": 4, "existing": True}]
for name, held, want, edit in (
        ("a Grant with no calls is narrowed to the declared ones", {"kind": "Grant"}, GMAIL, {"set": {"calls": GMAIL}}),
        ("a Grant is narrowed to fewer of its calls", {"kind": "Grant", "calls": GMAIL}, GMAIL[:1], {"set": {"calls": GMAIL[:1]}}),
        ("a declaration that names no calls any more does not widen a narrowed Grant", {"kind": "Grant", "calls": GMAIL}, None, None),
        ("a declaration that adds a call does not widen a narrowed Grant", {"kind": "Grant", "calls": GMAIL[:1]}, GMAIL, None),
        ("a declaration that names other calls does not change a narrowed Grant", {"kind": "Grant", "calls": GMAIL[:1]}, ["gmail.labels.list"], None)):
    connections_grants.grant_now = lambda p, g, held=held: (held, 5)
    WRITES.clear(); FakeServer.write = staticmethod(mk_write())
    d = dict(GOOD, broker=BRK2, **({"calls": want} if want else {}))
    got = connections_grants.calls_as_declared(PERS, EXISTING_W, d)
    C.add("sign-in: " + name, got is bool(edit) and WRITES == ([(PERS, [dict({"op": "edit", "id": GID7, "rev": 5}, **edit)])] if edit else []), (got, WRITES))
connections_grants.grant_now = lambda p, g: None
C.add("existing: a Grant the person cannot read is not edited", agw(w=EXISTING, entry=dict(GOOD, calls=GMAIL)) is True and len(WRITES) == 1, WRITES)
connections_grants.grant_now = _now0
with_settings({"first_grant": dict(GOOD, calls=["meetings.list"]), "broker_identity": BRK2})
C.add("sign-in: first_grant carries the calls account.first_grant names", connections_grants.first_grant() == dict(GOOD, calls=["meetings.list"], broker=BRK2),
      connections_grants.first_grant())
with_settings({"first_grant": dict(GOOD, calls="meetings.list"), "broker_identity": BRK2})
C.add("sign-in: first_grant with calls in a wrong form still names the connection, the identity and the broker (binding goes on), "
      "and no Grant body is made of it", connections_grants.first_grant() == dict(GOOD, broker=BRK2, calls_refused=True)
      and inspect.signature(connections_grants.grant_body) and _raises(lambda: connections_grants.grant_body(connections_grants.first_grant(), PERS, "x")))
with_settings({"first_grant": dict(GOOD, calls=["meetings.list"]), "broker_identity": BRK2})
C.add("sign-in: the body every Grant writer writes carries them", connections_grants.grant_body(connections_grants.first_grant(), PERS, "2027-01-01T00:00:00Z")
      == {"kind": "Grant", "connection": "google-calendar", "person": PERS, "automation": AUT, "expires": "2027-01-01T00:00:00Z", "calls": ["meetings.list"]})
FakeServer.write = _w0 if _w0 is not None else FakeServer.__dict__.get("write")
if _w0 is None: del FakeServer.write
connections_calls.call = _c0; connections_calls._operator = _op0
if _vals0 is not None: FakeServer.settings = _vals0

if not (os.environ.get("BRAIN_DSN") and os.environ.get("BROKER_URL")):
    print("NOTE: no BRAIN_DSN/BROKER_URL: offline part only, NOT a pass of the flow")
    C.done("connections (offline)")
print("connections (offline) %d/%d" % (sum(1 for _, o in C.rows if o), len(C.rows)), flush=True)

# ---- 3. the doors over HTTP, a real broker ------------------------------------------------------------------------------------
def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


op = keys.fid(1)
GPORT, APORT = free(), free()
ORIGIN = "http://127.0.0.1:%d" % APORT
CID = G["BRAIN_GOOGLE_CLIENT_ID"]
NEXT = []


class Google(http.server.BaseHTTPRequestHandler):      # the sign-in's token door only (the broker talks to Google itself)
    def log_message(s, *a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"]))
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GPORT), Google).serve_forever, daemon=True).start()
K = os.environ["BROKER_KEYS"]
env = dict(os.environ, API_PORT=str(APORT), BRAIN_OPERATOR=op, BRAIN_GOOGLE_CLIENT_ID=CID, BRAIN_GOOGLE_SECRET_FILE=SECRET,
           BRAIN_GOOGLE_ALLOW="operator@example.com,holder@example.com,member@example.com,stranger@example.com,erin@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0",
           BRAIN_BROKER=os.environ["BROKER_URL"], BRAIN_BROKER_HUMAN_KEY_FILE=os.path.join(K, "human.key"),
           BRAIN_BROKER_SENSORS_KEY_FILE=os.path.join(K, "sensors.key"))
env.pop("DEV_MOCK_SIGNIN", None)
log = open(os.path.join(TMP, "api.log"), "w")
proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=log, stderr=subprocess.STDOUT)
for _ in range(100):
    try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
    except OSError: time.sleep(0.1)


def req(m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=30)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def hget(hs, name): return [v for k, v in hs if k.lower() == name.lower()]
def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}


def sign_in(addr="operator@example.com", sub="g-operator"):
    _, _, hs = req("GET", "/api/auth/signin/google")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(hget(hs, "Location")[0]).query)); sc = jar(hs)["brain-signin"]
    NEXT[:] = [{"iss": "https://accounts.google.com", "aud": CID, "sub": sub, "email": addr, "email_verified": True,
                "hd": "example.com", "nonce": q["nonce"], "exp": int(time.time()) + 600}]
    s, _, hs = req("GET", "/api/auth/callback/google?state=%s&code=c0de" % urllib.parse.quote(q["state"]), {"Cookie": "brain-signin=" + sc})
    return s, jar(hs).get("brain-session")


try:
    s, sess = sign_in()
    C.add("signed in (the sign-in callback still works beside connections)", s == 302 and sess, s)
    CK = {"Cookie": "brain-session=" + sess}
    W = dict(CK, **{"Content-Type": "application/json", "Origin": ORIGIN})
    tok = caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 600)
    st, j, _ = req("GET", "/api/connections", CK)
    C.add("list, session: the real broker accepts the core's human assertion (200)", st == 200 and isinstance(j.get("connections"), list), (st, j))
    C.add("list, no session: 401", req("GET", "/api/connections")[0] == 401)
    C.add("list, a bearer token: 403 (the person's own, never a token)", req("GET", "/api/connections", {"Authorization": "Bearer " + tok})[0] == 403)
    C.add("list, a query: 404 (one spelling)", req("GET", "/api/connections?x=1", CK)[0] == 404)
    C.add("an unmapped broker route: 404", req("POST", "/api/connections/%s/read" % c32, W, "{}")[0] == 404)
    sb = json.dumps({"provider": "google_calendar", "label": "Calendar"})
    C.add("setup, no Origin: 403", req("POST", "/api/connections/setup", dict(CK, **{"Content-Type": "application/json"}), sb)[0] == 403)
    C.add("setup, another provider: 400", req("POST", "/api/connections/setup", W, json.dumps({"provider": "google_email", "label": "x"}))[0] == 400)
    st, j, _ = req("POST", "/api/connections/setup", W, sb)
    cid = j.get("connection_id") if isinstance(j, dict) else None
    C.add("setup: the broker made a calendar connection, awaiting the person", st == 200 and cid and j.get("status") == "awaiting_user", (st, j))
    st, j, hs = req("POST", "/api/connections/%s/authorize" % cid, W, "{}")
    url = j.get("authorize_url") if isinstance(j, dict) else ""
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url or "").query))
    C.add("authorize: Google's consent URL, calendar read scope, the one callback", st == 200 and url.startswith(config.AUTH_URL + "?")
          and "calendar.events.readonly" in q.get("scope", "") and q.get("redirect_uri") == "https://brain.example.com/api/auth/callback/google"
          and q.get("state", "").startswith("vxc_"), (st, j))
    cc = jar(hs).get("brain-connect")
    C.add("authorize: a Lax connect cookie, 600 s, HttpOnly", cc and any(v.startswith("brain-connect=") and "SameSite=Lax" in v and "Max-Age=600" in v
          and "HttpOnly" in v for v in hget(hs, "Set-Cookie")))
    state = q.get("state", "")
    cb = "/api/auth/callback/google?state=%s&code=4/fake-code" % urllib.parse.quote(state)
    st, j, _ = req("GET", cb)
    C.add("callback, no connect cookie: refused here (403), nothing forwarded", st == 403 and "Not connected" in str(j))
    st, j, _ = req("GET", "/api/auth/callback/google?state=vxc_other&code=x", {"Cookie": "brain-connect=" + cc})
    C.add("callback, another state: 403", st == 403)
    st, j, _ = req("GET", cb, {"Cookie": "brain-connect=" + cc[:-3] + "AAA"})
    C.add("callback, a forged cookie: 403", st == 403)
    st, j, _ = req("GET", cb, {"Cookie": "brain-connect=" + cc})
    C.add("callback: forwarded as the person; Google refuses the placeholder client, so 403 «Not connected» (broker log: exchange_refused)",
          st == 403 and "Not connected" in str(j), (st, j))
    st, j, _ = req("GET", cb, {"Cookie": "brain-connect=" + cc})
    C.add("callback: a connect state is used once (403, not forwarded again)", st == 403)
    st, j, _ = req("GET", "/api/connections", CK)
    row = next((r for r in (j.get("connections") or []) if r.get("id") == cid), {}) if isinstance(j, dict) else {}
    C.add("the connection is still awaiting the person (nothing stored)", st == 200 and row.get("id") == cid and row.get("status") == "awaiting_user", (st, j))
    # his one click: GET /api/connections/calendar/connect
    CON = "/api/connections/calendar/connect"
    NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin", "Sec-Fetch-User": "?1"}
    st, j, _ = req("GET", CON, NAV)
    C.add("connect link, signed out: 401, nothing set up", st == 401 and "Sign in first" in str(j), st)
    C.add("connect link, no Sec-Fetch (not a navigation): 403", req("GET", CON, CK)[0] == 403)
    def _conns(j): return sorted((c.get("id"), c.get("status")) for c in (j or {}).get("connections", [])) if isinstance(j, dict) else j
    req("GET", "/api/connections", CK)   # the broker's list itself may add a pending setup on a fresh state: read it settled
    before = _conns(req("GET", "/api/connections", CK)[1])
    # anything but his same-origin press: this origin's press page, nothing set up (a chat, an email, a native app, typed, a
    # sandboxed brain page, another *.example.com page, a script-started navigation without a user activation)
    for name, over in (("same-site", {"Sec-Fetch-Site": "same-site"}), ("cross-site", {"Sec-Fetch-Site": "cross-site"}),
                       ("typed or a native app", {"Sec-Fetch-Site": "none"}), ("same-origin without a user press", {"Sec-Fetch-User": None})):
        hd = dict(CK, **NAV); hd.update(over); hd = {k: v for k, v in hd.items() if v is not None}
        st, j, hs = req("GET", CON, hd)
        C.add("connect link, %s: 200 the press page (a same-origin link to itself), never framed, no cookie set" % name,
              st == 200 and "href='%s'" % CON in str(j) and hget(hs, "X-Frame-Options") == ["DENY"]
              and "frame-ancestors 'none'" in (hget(hs, "Content-Security-Policy") or [""])[0]
              and hget(hs, "Cross-Origin-Opener-Policy") == ["same-origin"] and not hget(hs, "Set-Cookie"), (st, str(j)[:80]))
    st, j, hs = req("GET", CON, dict(NAV, **{"Sec-Fetch-Site": "cross-site"}))
    C.add("connect link, signed out from elsewhere: the press page, no cookie", st == 200 and not hget(hs, "Set-Cookie"), st)
    st, j, _ = req("GET", "/api/connections", CK)
    C.add("a press page set nothing up (the connections are as before)", st == 200 and _conns(j) == before, (st, _conns(j), before))
    # only a document load, never an iframe, a prefetch or a prerender
    for name, over in (("an iframe", {"Sec-Fetch-Dest": "iframe"}), ("a prefetch", {"Sec-Purpose": "prefetch"}),
                       ("a prerender", {"Sec-Purpose": "prefetch;prerender"}), ("a legacy prefetch", {"Purpose": "prefetch"})):
        C.add("connect link as %s: 403, nothing set up" % name, req("GET", CON, {**CK, **NAV, **over})[0] == 403)
    st, j, _ = req("GET", "/api/connections", CK)
    C.add("refused loads set nothing up", st == 200 and _conns(j) == before, (st, _conns(j), before))
    # meetings.1: his Vexa meetings' webhook (an hmac-scheme hook at the broker), the same press rule
    MEET = "/api/connections/meetings/connect"
    st, j, hs = req("GET", MEET, dict(CK, **{**NAV, "Sec-Fetch-Site": "cross-site"}))
    C.add("meetings link from elsewhere: the press page (a same-origin link to itself), no hook made", st == 200 and "href='%s'" % MEET in str(j)
          and "Connect your Vexa meetings" in str(j) and not hget(hs, "Set-Cookie"), (st, str(j)[:80]))
    st, j, _ = req("GET", MEET, NAV)
    C.add("meetings link signed out: 401", st == 401, st)
    C.add("meetings link as a prefetch: 403", req("GET", MEET, {**CK, **NAV, "Sec-Purpose": "prefetch"})[0] == 403)
    C.add("meetings link fetched (cors): 403", req("GET", MEET, {**CK, **NAV, "Sec-Fetch-Mode": "cors"})[0] == 403)
    C.add("meetings link as an iframe: 403", req("GET", MEET, {**CK, **NAV, "Sec-Fetch-Dest": "iframe"})[0] == 403)
    st, j, hs = req("GET", MEET, {k: v for k, v in {**CK, **NAV}.items() if k != "Sec-Fetch-User"})
    C.add("meetings link same-origin without a user press: the press page, no hook", st == 200 and "href='%s'" % MEET in str(j), st)
    if os.environ.get("BROKER_HOOKS"):            # a broker with routes_hooks (credential-broker)
        st, j, hs = req("GET", MEET, dict(CK, **NAV))
        import re as _re
        m1 = _re.search(r"/hooks/(hk_[0-9a-f]{32})</code>", str(j)); s1 = _re.search(r"<code>([0-9a-f]{64})</code>", str(j))
        C.add("meetings link, the person's press: 200 the hook URL and its secret once, never cached, framed, referred or kept by an opener",
              st == 200 and m1 and s1 and "<details>" in str(j) and hget(hs, "Cache-Control") == ["no-store"]
              and hget(hs, "X-Frame-Options") == ["DENY"] and "frame-ancestors 'none'" in (hget(hs, "Content-Security-Policy") or [""])[0]
              and hget(hs, "Referrer-Policy") == ["no-referrer"] and hget(hs, "Cross-Origin-Opener-Policy") == ["same-origin"]
              and not hget(hs, "Set-Cookie"), (st, str(j)[:120]))
        st2, j2, _ = req("GET", MEET, dict(CK, **NAV))
        m2 = _re.search(r"/hooks/(hk_[0-9a-f]{32})</code>", str(j2))
        C.add("a second press makes a second hook (a lost secret: press again)", st2 == 200 and m2 and m1 and m2.group(1) != m1.group(1), st2)
        if m1:
            st, j, _ = req("POST", "/api/connections/hook-events", {**CK, "Origin": ORIGIN, "Content-Type": "application/json"},
                           json.dumps({"hook_id": m1.group(1)}))
            C.add("his hook's events, read as him: 200, none yet", st == 200 and isinstance(j, dict) and j.get("items") == [], (st, j))
        n = 0                                     # press until the broker's cap (20 live hooks per person) refuses
        while n < 25:
            st, j, _ = req("GET", MEET, dict(CK, **NAV)); n += 1
            if st != 200: break
        C.add("meetings link at the broker's cap: 409 with its own words, never «try again»",
              n <= 19 and st == 409 and "most webhooks" in str(j) and "try again" not in str(j), (n, st, str(j)[:120]))
        # ---- a GROUP's hooks (automations cannot sign in; no operator-owned hooks) ----------------
        import hashlib as _hl, hmac as _hm, uuid as _uu, datetime as _dt
        def T(sub): return caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), sub, 600)
        def jr(m, path, body, t=None, hd=None):
            h = {"Content-Type": "application/json"}
            if t: h["Authorization"] = "Bearer " + t
            h.update(hd or {})
            return req(m, path, h, json.dumps(body))
        def person(name):
            # a test person who signs in (their node is made at sign-in): id, a token for /v1, status, the session's cookie
            s_, ss_ = sign_in(name + "@example.com", "g-" + name)
            pid = admit.person_of(config.CFG, name + "@example.com", "g-" + name, op)
            return pid, T(pid), (201 if s_ == 302 and ss_ else s_), {"Cookie": "brain-session=" + str(ss_)}
        HOOKS = "/api/connections/hooks"
        def make(t, owner, scheme="hmac", **kw):
            b = {"label": "group", "scheme": scheme, "spec": {"format": "sha256-ts", "signature_header": "x-webhook-signature", "timestamp_header": "x-webhook-timestamp", "id_field": "event_id"}, **kw}
            if owner is not None: b["owner"] = owner
            if isinstance(t, dict): return jr("POST", HOOKS, b, None, dict(t, Origin=ORIGIN))   # a session (its cookie), from this site
            return jr("POST", HOOKS, b, t)
        def events(t, owner, hid, hd=None):
            b = {"hook_id": hid}
            if owner is not None: b["owner"] = owner
            return jr("POST", "/api/connections/hook-events", b, t, hd)
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "Team"}}, tok)
        G = j.get("id") if isinstance(j, dict) else None
        holder, th, s1, SH = person("holder"); member, tm, s2, SM = person("member"); stranger, tx_, s3, SX = person("stranger")
        C.add("group setup: the operator made a Group; three people exist", st in (200, 201) and G and {s1, s2, s3} <= {200, 201}, (st, j, s1, s2, s3))
        st = jr("POST", "/v1/link", {"src": holder, "dst": G, "kind": "change"}, tok)[0]
        C.add("group setup: the operator lets the holder change the group", st == 201, st)
        until = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=1)).isoformat()
        jr("POST", "/v1/fact", {"node": member, "source": "consent", "body": {"consent": "member", "group": G, "until": until}}, tm)
        st = jr("POST", "/v1/link", {"src": member, "dst": G, "kind": "member"}, tok)[0]
        C.add("group setup: the member joined the group (with their consent)", st == 201, st)
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Note", "name": "not a group"}}, tok); NOTE = j.get("id")
        # (a) it widens nothing
        C.add("(a) a stranger's token cannot make a hook for a group it cannot change: 403", make(SX, G)[0] == 403)
        C.add("(a) a member who cannot change the group cannot make one: 403", make(SM, G)[0] == 403)
        C.add("(a) a person cannot make a hook owned by themselves through the group door (not a Group): 403", make(SX, stranger)[0] == 403)
        C.add("(a) the operator cannot make a group hook for a node that is not a Group: 403", make(CK, NOTE)[0] == 403)
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "mine"}}, tx_); OWN = j.get("id")
        C.add("(a) a stranger's own Group (they hold change, as every creator): no hook from it, 403", OWN and make(SX, OWN)[0] == 403, (st, j))
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Note"}}, tx_); RK = j.get("id")
        st2 = jr("PUT", "/v1/node/%s" % RK, {"body": {"kind": "Group"}, "rev": 1}, tx_)[0]
        C.add("(a) a node re-kinded to Group by a person: no hook from it, 403", st2 == 200 and make(SX, RK)[0] == 403, (st, st2))
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "op-made, then edited"}}, tok); OE = j.get("id")
        jr("POST", "/v1/link", {"src": holder, "dst": OE, "kind": "change"}, tok)
        st2 = jr("PUT", "/v1/node/%s" % OE, {"body": {"kind": "Group", "name": "edited by the holder"}, "rev": 1}, th)[0]
        C.add("(a) an operator Group last written by someone else no longer qualifies: 403", st2 == 200 and make(SH, OE)[0] == 403, st2)
        C.add("(a) a worker token (agent claim) cannot make a group hook, even the operator's: 403",
              make(caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 600, agent="worker"), G)[0] == 403)
        C.add("(a) an empty Authorization header with the session cookie still needs this site's Origin: 403",
              req("POST", HOOKS, dict(CK, **{"Content-Type": "application/json", "Authorization": ""}),
                  json.dumps({"label": "x", "scheme": "hmac", "spec": HSPEC, "owner": G}))[0] == 403)
        C.add("(a) a token with no agent claim cannot make a group hook, the operator's or a change holder's: 403",
              make(tok, G)[0] == 403 and make(th, G)[0] == 403)
        st, j, _ = jr("POST", HOOKS, {"label": "x", "scheme": "nope", "spec": HSPEC, "owner": G}, None, dict(CK, Origin=ORIGIN))
        C.add("a body the broker refuses (422) is answered in fixed words", st == 422 and "nope" not in json.dumps(j), (st, j))
        st, j, _ = jr("POST", HOOKS, {"label": "x", "scheme": "hmac", "spec": HSPEC, "secret": "   ", "owner": G}, None, dict(CK, Origin=ORIGIN))
        C.add("a refused secret is answered in the same fixed words", st == 422 and j == {"error": "the broker refused the request body (label, scheme or secret)"}, (st, j))
        C.add("(a) a token without an owner still makes no hook (the person's door is the session's only): 403", make(tok, None)[0] == 403)
        C.add("(a) an owner that is not a node id: 400", make(tok, "group:" + G)[0] == 400 and make(tok, 7)[0] == 400)
        C.add("(a) no caller at all: 401", req("POST", HOOKS, {"Content-Type": "application/json"}, json.dumps({"label": "x", "scheme": "hmac", "spec": HSPEC, "owner": G}))[0] == 401)
        C.add("(a) a forged token: 401", make(tok[:-4] + "AAAA", G)[0] == 401)
        C.add("(a) the session, without this site's Origin: 403", req("POST", HOOKS, dict(CK, **{"Content-Type": "application/json"}),
              json.dumps({"label": "x", "scheme": "hmac", "spec": HSPEC, "owner": G}))[0] == 403)
        # made by a change holder and by the operator; the secret is answered once, to the caller only
        st, j, _ = make(SH, G)
        hid, sec = (j.get("hook_id"), j.get("secret")) if isinstance(j, dict) else (None, None)
        C.add("the holder of change makes the group's vexa hook: 200, its id and its generated secret, answered once",
              st == 200 and _re.fullmatch(r"hk_[0-9a-f]{32}", hid or "") and _re.fullmatch(r"[0-9a-f]{64}", sec or "") and "owner" not in j, (st, j))
        st, j, _ = make(CK, G, "vexa", secret="set_test_group_hook_fixture_secret")
        C.add("the operator makes a group hook with a set secret: 200, the secret never answered back",
              st == 200 and isinstance(j, dict) and "secret" not in j and "set_test_group" not in json.dumps(j), (st, j))
        st, j, _ = jr("POST", HOOKS, {"label": "x", "scheme": "hmac", "spec": HSPEC, "owner": G}, None, dict(CK, Origin=ORIGIN))
        C.add("the operator's own session (with this site's Origin) makes one too: 200", st == 200, (st, j))
        # (d) who reads the group's hook events
        st, j, _ = events(tm, G, hid)
        C.add("(d) a member reads the group hook's events: 200, none yet", st == 200 and isinstance(j, dict) and j.get("items") == [], (st, j))
        C.add("(d) a stranger cannot read them: 403", events(tx_, G, hid)[0] == 403)
        C.add("(d) a holder of change who is no member cannot read them: 403", events(th, G, hid)[0] == 403)
        st, j, _ = events(tm, None, hid)
        C.add("(d) the member without the owner reads only their own hooks: the group's is not one (404)", st == 404, (st, j))
        st, j, _ = events(tok, None, hid)
        C.add("(d) the operator, who made one, does not own it: as itself, 404", st == 404, (st, j))
        if m1:
            C.add("(d) a member of a group cannot name a person as the owner to read their hooks: 403",
                  events(tm, op, m1.group(1))[0] == 403)
            C.add("(d) a group's door never reaches a person's hook: its owner's group door is 404 there",
                  jr("POST", "/api/connections/hooks/%s/revoke" % m1.group(1), {"owner": G}, th)[0] == 404)
        # a signed event to the group's hook arrives once, and its member reads it
        burl = os.environ["BROKER_URL"]
        def deliver(eid):
            raw = json.dumps({"event_id": eid, "event_type": "x.done", "data": {"n": 1}}).encode(); ts = str(int(time.time()))
            sig = "sha256=" + _hm.new(sec.encode(), ts.encode() + b"." + raw, _hl.sha256).hexdigest()
            u = urllib.parse.urlsplit(burl); c = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
            c.request("POST", "/hooks/" + hid, body=raw, headers={"Content-Type": "application/json", "X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts})
            r = c.getresponse(); r.read(); c.close(); return r.status
        if sec and hid:
            d1, d2 = deliver("evt-group-1"), deliver("evt-group-1")
            st, j, _ = events(tm, G, hid)
            C.add("a signed event to the group's hook arrives as one event; a resend writes nothing; the member reads it",
                  d1 == 200 and d2 == 200 and st == 200 and [i.get("event_id") for i in j.get("items", [])] == ["evt-group-1"], (d1, d2, st, j))
        # revoke: as today, the owner's; for a group, the operator or a change holder
        C.add("revoke: a stranger cannot revoke the group's hook: 403", jr("POST", "/api/connections/hooks/%s/revoke" % hid, {"owner": G}, tx_)[0] == 403)
        C.add("revoke: a member who cannot change the group cannot: 403", jr("POST", "/api/connections/hooks/%s/revoke" % hid, {"owner": G}, tm)[0] == 403)
        C.add("revoke: the operator's session without an owner does not reach the group's hook: 404",
              req("POST", "/api/connections/hooks/%s/revoke" % hid, dict(CK, **{"Content-Type": "application/json", "Origin": ORIGIN}), "{}")[0] == 404)
        st, j, _ = jr("POST", "/api/connections/hooks/%s/revoke" % hid, {"owner": G}, th)
        C.add("revoke: the holder of change revokes it: 200", st == 200 and isinstance(j, dict) and j.get("hook_id") == hid, (st, j))
        C.add("after revoke its events are gone for the member too: 404", events(tm, G, hid)[0] == 404)
        # a group re-kinded after its hooks were made: still revocable by the operator (any kind), never stranded
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "re-kinded later"}}, tok); RG = j.get("id")
        st, j, _ = make(CK, RG); rh = j.get("hook_id") if isinstance(j, dict) else None
        jr("PUT", "/v1/node/%s" % RG, {"body": {"kind": "Note"}, "rev": 1}, tok)
        st2, j2, _ = jr("POST", "/api/connections/hooks/%s/revoke" % rh, {"owner": RG}, tok)
        C.add("revoke: a group re-kinded after its hook was made: the operator still revokes it (200)", st == 200 and st2 == 200, (st, st2, j2))
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "for a worker revoke"}}, tok); WG = j.get("id")
        st, j, _ = make(CK, WG); wh = j.get("hook_id") if isinstance(j, dict) else None
        st2 = jr("POST", "/api/connections/hooks/%s/revoke" % wh, {"owner": WG},
                 caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 600, agent="worker"))[0]
        C.add("revoke: the operator's worker token may revoke (it only narrows): 200", st == 200 and st2 == 200, (st, st2))
        # (b) the cap: 20 live hooks per owner, the group counting as the owner (3 made, 1 revoked: 2 live)
        n, st = 0, 200
        while n < 25:
            st, j, _ = make(SH, G); n += 1
            if st != 200: break
        C.add("(b) the group's own cap: 18 more make 20 live, the next is 409 with its own words", n == 19 and st == 409
              and "most webhooks" in str(j), (n, st, j))
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "Other"}}, tok); G2 = j.get("id")
        st, j, _ = make(CK, G2)
        C.add("(b) another group's cap is its own: a hook for it still made (200)", st == 200, (st, j))
        jr("DELETE", "/v1/link", {"src": holder, "dst": G, "kind": "change"}, tok)
        C.add("(a) a holder whose change ended can no longer make one: 403", make(SH, G)[0] == 403)
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "short grant"}}, tok); SG = j.get("id")
        soon = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=3)).isoformat()
        stl = jr("POST", "/v1/link", {"src": holder, "dst": SG, "kind": "change", "until": soon}, tok)[0]
        before = make(SH, SG)[0]; time.sleep(4)
        C.add("(a) a change grant past its end time no longer makes one: 200 while live, then 403", stl == 201 and before == 200 and make(SH, SG)[0] == 403, (stl, before))
        # ---- erase: no group webhook outlives its group or its maker ------------------------
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as _E
        from cryptography.hazmat.primitives import serialization as _SER
        erin, te, s4, SE = person("erin")
        kdir = os.path.join(os.path.dirname(os.environ["BRAIN_PUBKEY"]), "persons"); os.makedirs(kdir, exist_ok=True)
        ke = _E.generate()
        with open(os.path.join(kdir, erin + ".pub"), "wb") as f:
            f.write(ke.public_key().public_bytes(_SER.Encoding.PEM, _SER.PublicFormat.SubjectPublicKeyInfo))
        def deliver2(h_, s_, eid):
            raw = json.dumps({"event_id": eid, "event_type": "x.done", "data": {"n": 1}}).encode(); ts = str(int(time.time()))
            sig = "sha256=" + _hm.new(s_.encode(), ts.encode() + b"." + raw, _hl.sha256).hexdigest()
            u = urllib.parse.urlsplit(burl); c = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
            c.request("POST", "/hooks/" + h_, body=raw, headers={"Content-Type": "application/json", "X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts})
            r = c.getresponse(); r.read(); c.close(); return r.status
        def hk(r):
            st_, j_, _ = r; return (j_.get("hook_id"), j_.get("secret")) if st_ == 200 and isinstance(j_, dict) else (None, None)
        # EG: an operator Group whose change the operator handed to erin alone (it ended its own): erin's erase removes it
        st, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "erin's"}}, tok); EG = j.get("id") if isinstance(j, dict) else None
        stl = jr("POST", "/v1/link", {"src": erin, "dst": EG, "kind": "change"}, tok)[0]
        st2 = jr("DELETE", "/v1/link", {"src": op, "dst": EG, "kind": "change"}, tok)[0] if stl == 201 else stl
        # KG: the operator's Group, erin holds change on it too: it outlives her erase
        st3, j, _ = jr("POST", "/v1/node", {"body": {"kind": "Group", "name": "kept"}}, tok); KG = j.get("id") if isinstance(j, dict) else None
        st4 = jr("POST", "/v1/link", {"src": erin, "dst": KG, "kind": "change"}, tok)[0]
        eh, es = hk(make(SE, EG)); kh, ks = hk(make(SE, KG)); oh, os_ = hk(make(CK, KG))
        C.add("erase setup: erin made a hook on her group and one on the operator's, the operator one on its own",
              s4 == 201 and st in (200, 201) and st2 == 200 and st4 == 201 and eh and kh and oh, (s4, st, st2, st3, st4, eh, kh, oh))
        if eh and kh and oh:
            C.add("erase setup: all three hooks take a signed event (200)",
                  (deliver2(eh, es, "e-1"), deliver2(kh, ks, "e-1"), deliver2(oh, os_, "e-1")) == (200, 200, 200))
            content = json.dumps({"v": 1, "act": "erase", "who": erin, "nonce": str(_uu.uuid4()), "exp": int(time.time()) + 600})
            sig = base64.urlsafe_b64encode(ke.sign(content.encode())).rstrip(b"=").decode()
            st, j, _ = jr("POST", "/v1/erase", {"content": content, "signer": erin, "sig": sig}, te)
            C.add("erase: erin's own signed erase runs (200) and takes her group with her (404)",
                  st == 200 and req("GET", "/v1/node/%s" % EG, {"Authorization": "Bearer " + tok})[0] == 404, (st, j))
            C.add("erase: the erased group's hook is revoked: a signed event to it is refused (404)", deliver2(eh, es, "e-2") == 404)
            C.add("erase: the hook erin made on a group that outlives her is revoked too (404)", deliver2(kh, ks, "e-2") == 404)
            C.add("erase: the operator's hook on that group is untouched (200)", deliver2(oh, os_, "e-2") == 200)
            C.add("erase: the surviving group's hook is still revocable by the operator (200)",
                  jr("POST", "/api/connections/hooks/%s/revoke" % oh, {"owner": KG}, tok)[0] == 200)
        with open(os.path.join(TMP, "api.log")) as f: logged = f.read()
        C.add("no secret in the API's log", sec and sec not in logged and "set_test_group_hook_fixture_secret" not in logged)
    else:
        print("NOTE: no BROKER_HOOKS: the meetings press against a hooks broker did not run")
    C.add("connect link fetched (cors), not navigated: 403", req("GET", CON, dict(CK, **{"Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"}))[0] == 403)
    C.add("connect link, a bearer token: 403", req("GET", CON, {"Authorization": "Bearer " + tok})[0] == 403)
    C.add("connect link, POST: 405", req("POST", CON, W, "{}")[0] == 405)
    C.add("connect link, a query: 404", req("GET", CON + "?x=1", CK)[0] == 404)
    st, j, hs = req("GET", CON, dict(CK, **NAV))
    loc = (hget(hs, "Location") or [""])[0]; lq = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))
    c2 = jar(hs).get("brain-connect")
    C.add("connect link, signed in: 302 straight to Google's consent (calendar read, the one callback, a broker state)", st == 302
          and loc.startswith(config.AUTH_URL + "?") and "calendar.events.readonly" in lq.get("scope", "")
          and lq.get("redirect_uri") == "https://brain.example.com/api/auth/callback/google" and lq.get("state", "").startswith("vxc_"), (st, loc[:80]))
    C.add("connect link: a Lax connect cookie", c2 and any(v.startswith("brain-connect=") and "SameSite=Lax" in v for v in hget(hs, "Set-Cookie")))
    st, j, _ = req("GET", "/api/auth/callback/google?state=%s&code=4/fake" % urllib.parse.quote(lq.get("state", "")), {"Cookie": "brain-connect=" + (c2 or "")})
    C.add("connect link's callback: forwarded as the person (Google refuses the placeholder client: 403, no grant tried)", st == 403, st)
    # signed out between consent and callback: refused here, nothing forwarded (the runner counts the broker's
    # exchange_refused lines: exactly 2, the two forwarded callbacks above)
    s3, sess3 = sign_in()
    CK3 = {"Cookie": "brain-session=" + (sess3 or "")}
    st, j, hs = req("GET", CON, dict(CK3, **NAV))
    lq3 = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit((hget(hs, "Location") or [""])[0]).query)); c3 = jar(hs).get("brain-connect")
    so = req("POST", "/api/auth/signout", dict(CK3, Origin=ORIGIN, **{"Content-Length": "0"}))[0]
    st, j, _ = req("GET", "/api/auth/callback/google?state=%s&code=4/fake" % urllib.parse.quote(lq3.get("state", "")), {"Cookie": "brain-connect=" + (c3 or "")})
    C.add("signed out before Google's redirect: the consent is refused here (403)", s3 == 302 and so == 200 and c3 and st == 403, (s3, so, st))
    # NOT covered here: the grant after a real consent (needs Google); witnessed in production (he connects, the brain reads)
    st, j, _ = req("GET", "/api/connections/grants", CK)
    C.add("grants, session: 200, none", st == 200 and j == {"grants": []}, (st, j))
    st, j, _ = req("POST", "/api/connections/grants", W, json.dumps({"days": 30}))
    C.add("grant without a ready calendar: the broker's 409", st == 409, (st, j))
    st, j, _ = req("POST", "/api/connections/calendar-changes", {"Authorization": "Bearer " + tok, "Content-Type": "application/json"}, "{}")
    C.add("calendar-changes, the operator's token: the broker accepts the sensors assertion (409 no ready calendar)", st == 409, (st, j))
    other = keys.fid(2)
    st, j, _ = req("POST", "/api/connections/calendar-changes", {"Authorization": "Bearer " + tok, "Content-Type": "application/json"},
                   json.dumps({"owner": other}))
    C.add("calendar-changes naming another owner: read as the caller anyway (409, never the other's 403)", st == 409, (st, j))
    C.add("calendar-changes, no caller: 401", req("POST", "/api/connections/calendar-changes", {"Content-Type": "application/json"}, "{}")[0] == 401)
    st, j, _ = req("POST", "/api/connections/calendar-changes", W, "{}")
    C.add("calendar-changes, the session: its own (409)", st == 409, (st, j))
finally:
    proc.terminate(); proc.wait(5); log.close()
C.done("connections")
