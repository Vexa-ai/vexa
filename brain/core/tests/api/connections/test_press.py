"""The server presses (the connections "server presses", GET/POST /press/<name>, seam 2),
offline: no database, no image. The core's data layer is a stand-in (FakeServer: the link rows a person may see, who holds the
declared group, keyed node writes as core_node_key makes them); the broker is a loopback HTTP server that VERIFIES each call with the
credential-broker.v1 verifier (broker_assertion.verify) and the declared role's key, and remembers each request's answer as the
broker's money routes do (one answer per request id). Every refusal is driven through connections.press with real request headers.
  python3 core/tests/api/connections/test_press.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import assertion
from core.api.connections import calls
from core.api.connections import connect_checks
from core.api.records import keys
from core.api.signin import config
from core.api.signin import sealed_values
from core.tests import client
from core.tests.api.stand_in import stand_in
import email.message, hashlib, http.server, io, json, os, sys, tempfile, threading, time
import re as _re
from core.api.signin import ended as signin_ended
SIGNED_OUT = set()
signin_ended.ended = lambda s: not s or s in SIGNED_OUT   # sign-outs as the database would answer them, kept here

C = client.Checks()
A, B, MALLORY, GROUP, BILLER = keys.fid(9101), keys.fid(9102), keys.fid(9103), keys.fid(9104), keys.fid(9105)
ACC_A, ACC_B, FAKE = keys.fid(9201), keys.fid(9202), keys.fid(9203)
ORIGIN = "https://brain.example.com"
HOSTS = ["checkout.example.com", "portal.example.com"]


class FakeServer:
    """the server module as connections.py and signin.py use it, over in-memory rows"""
    class Fail(Exception):
        def __init__(s, status, msg, **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = keys.fid(1)
    AGENT = threading.local()
    SETTINGS = {}
    LINKS = []          # (src, kind, dst, by)
    NODES = {}          # id -> (by, body)
    SEES = {}           # person -> ids it may see
    MEMBERS = {BILLER}  # who holds the declared group (S.holds)
    KEYED = {}          # (writer, key) -> id
    WRITES = []

    @classmethod
    def settings(cls): return cls.SETTINGS

    @classmethod
    def declared(cls):                  # what landing the test's settings gives (press.server)
        v = (cls.SETTINGS or {}).get("values") or {}
        return {"press.server": v["server_presses"]} if v.get("server_presses") is not None else {}

    @classmethod
    def holds(cls, by, grp): return grp == GROUP and by in cls.MEMBERS

    @classmethod
    def tx(cls, me):
        class Cur:
            def execute(s, sql, args):
                dst, kind = args
                s.rows = [(src, by, cls.NODES[src][0], cls.NODES[src][1]) for (src, k, d, by) in cls.LINKS
                          if d == dst and k == kind and src in cls.SEES.get(me, ()) and src in cls.NODES]
                return s
            def fetchall(s): return s.rows
        class Tx:
            def __enter__(s): return Cur()
            def __exit__(s, *a): return False
        return Tx()

    @classmethod
    def write(cls, me, ops):
        assert len(ops) == 1 and ops[0]["op"] == "node" and ops[0].get("key")
        k = (me, ops[0]["key"])
        if k in cls.KEYED: return [{"id": cls.KEYED[k], "rev": 1, "existing": True}]
        nid = hashlib.sha256(repr(k).encode()).hexdigest()[:32]
        nid = "%s-%s-%s-%s-%s" % (nid[:8], nid[8:12], nid[12:16], nid[16:20], nid[20:])
        cls.KEYED[k] = nid; cls.NODES[nid] = (me, json.dumps(ops[0]["body"])); cls.WRITES.append((me, ops[0]["key"], ops[0]["body"]))
        return [{"id": nid, "rev": 1}]


stand_in(FakeServer)
if not hasattr(FakeServer, "erased"): FakeServer.erased = staticmethod(lambda p: False)   # no tombstone offline
TMP = tempfile.mkdtemp(prefix="press-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
G = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET,
     "BRAIN_GOOGLE_ALLOW": "operator@example.com,ann@example.com,bob@example.com,mal@example.com", "BRAIN_GOOGLE_HD": "example.com",
     "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": keys.fid(1), "PANEL_ORIGIN": ORIGIN}
config.CFG = SC = config.configure(G)
KH, KS, KP = (os.path.join(TMP, n) for n in ("h.key", "s.key", "p.key"))
for k in (KH, KS, KP): open(k, "w").write(os.urandom(32).hex() + "\n")


def conf(**kw):
    e = {"BRAIN_BROKER": "http://127.0.0.1:1", "BRAIN_BROKER_HUMAN_KEY_FILE": KH, "BRAIN_BROKER_SENSORS_KEY_FILE": KS, "BRAIN_BROKER_PRESS_KEY_FILE": KP}
    e.update({k: v for k, v in kw.items() if v is not None})
    for k in [k for k, v in kw.items() if v is None]: e.pop(k, None)
    try: return calls.configure(e)
    except SystemExit as x: return "refused: " + str(x)


# ---- 1. the role and the key ----------------------------------------------------------------------------------------------------
C.add("the core's signer knows role billing, for an installation that verifies the press with a service of its own", "billing" in assertion.ROLES)
code_of = lambda path: open(path).read().split("from __future__", 1)[1]              # all but the opening text, which says how the two differ
own = code_of(assertion.__file__); its = code_of(os.path.abspath(assertion.__file__ + "/../../../../../broker/contracts/credential-broker.v1/assertion.py"))
C.add("the core's signer is the contract's code, with the last role and its fixture key added and nothing else",
      own.replace(', "%s")' % assertion.ROLES[-1], ")", 1).replace('    b"fixture-%s-key-not-a-deployment-secret-01",\n' % assertion.ROLES[-1], "", 1) == its != own)
C.add("billing's published fixture key is refused", b"fixture-billing-key-not-a-deployment-secret-01" in assertion.PUBLISHED_KEYS)
cfg = conf()
C.add("on: the press key read (stripped), the token key derived", isinstance(cfg, dict) and cfg["keys"]["press"] == open(KP).read().strip().encode()
      and len(cfg["k_token"]) == 32 and cfg["k_token"] != cfg["k"])
C.add("no press key: no server presses (the key is absent)", "press" not in conf(BRAIN_BROKER_PRESS_KEY_FILE=None)["keys"])
C.add("refused: the press key set without BRAIN_BROKER", str(conf(BRAIN_BROKER=None, BRAIN_BROKER_HUMAN_KEY_FILE=None, BRAIN_BROKER_SENSORS_KEY_FILE=None)).startswith("refused"))
C.add("refused: the press key is the human key", str(conf(BRAIN_BROKER_PRESS_KEY_FILE=KH)).startswith("refused"))
C.add("refused: the press key is the sensors key", str(conf(BRAIN_BROKER_PRESS_KEY_FILE=KS)).startswith("refused"))
short = os.path.join(TMP, "short"); open(short, "w").write("abc")
C.add("refused: a short press key", str(conf(BRAIN_BROKER_PRESS_KEY_FILE=short)).startswith("refused"))
pub = os.path.join(TMP, "pub"); open(pub, "wb").write(b"fixture-billing-key-not-a-deployment-secret-01")
C.add("refused: a published fixture key as the press key", str(conf(BRAIN_BROKER_PRESS_KEY_FILE=pub)).startswith("refused"))

# ---- 2. a loopback broker that verifies every call ----------------------------------------------------------------------------------
SEEN, ANSWERS, NEXT = [], {}, []


class Broker(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        body = s.rfile.read(int(s.headers.get("Content-Length") or 0))
        try:
            claims = assertion.verify(s.headers.get(assertion.HEADER) or "", key_for=lambda r: KEYS[r], method="POST", path=s.path, body=body)
        except assertion.AssertionRefused as e:
            return s.out(401, {"detail": "refused " + e.kind})
        b = json.loads(body)
        SEEN.append({"role": claims["role"], "actor": claims["actor"], "path": s.path, "body": b,
                     "origin": s.headers.get("Origin"), "site": s.headers.get("Sec-Fetch-Site"), "identity": s.headers.get("X-Vexa-Identity")})
        if NEXT: return s.out(*NEXT.pop(0))
        if b["request"] not in ANSWERS:          # one answer per request id, as money_requests keeps it
            ANSWERS[b["request"]] = {"call": s.path.rsplit("/", 1)[1], "account": b["account"], "money": True, "state": "created",
                                     "object": "cs_test_%d" % len(ANSWERS), "url": "https://checkout.example.com/c/%d" % len(ANSWERS)}
        s.out(200, ANSWERS[b["request"]])
    def out(s, st, obj):
        raw = json.dumps(obj).encode()
        s.send_response(st); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(raw))); s.end_headers(); s.wfile.write(raw)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Broker)
threading.Thread(target=srv.serve_forever, daemon=True).start()
KEYS = {"billing": open(KP).read().strip().encode()}       # the broker holds the billing key only: any other role is refused
calls.CFG = cfg = conf(BRAIN_BROKER="http://127.0.0.1:%d" % srv.server_address[1])

DECL = {"role": "billing", "group": GROUP, "link": 121, "kind": "BillingAccount", "request": "PressRequest", "key": "press", "target": "account",
        "hosts": HOSTS, "presses": {
            "topup": {"call": "/api/internal/money/checkout-topup", "title": "Add funds", "text": "Continue on the hosted page.", "label": "Continue",
                      "number": {"field": "amount_cents", "min": 1000, "max": 100000}},
            "individual": {"call": "/api/internal/money/checkout-plan", "title": "Individual", "text": "Subscribe on the hosted page.",
                           "label": "Continue", "fixed": {"plan": "individual"}},
            "portal": {"call": "/api/internal/money/portal", "title": "Manage", "text": "Card and invoices.", "label": "Continue"},
            "evil": {"call": "/api/internal/../hooks", "title": "x", "text": "x", "label": "x"}}}
FakeServer.SETTINGS = {"values": {"server_presses": DECL}}
# A's account: linked to A by the billing group, written by it. B's account: the same for B. Mallory made a node of the same kind and
# linked it to herself (not the group): never a target. A may also see B's account (a share): still never A's target.
FakeServer.NODES.update({ACC_A: (BILLER, json.dumps({"kind": "BillingAccount"})), ACC_B: (BILLER, json.dumps({"kind": "BillingAccount"})),
                         FAKE: (MALLORY, json.dumps({"kind": "BillingAccount"}))})
FakeServer.LINKS += [(ACC_A, 121, A, BILLER), (ACC_B, 121, B, BILLER), (FAKE, 121, MALLORY, MALLORY), (ACC_B, 121, MALLORY, MALLORY)]
FakeServer.SEES.update({A: {ACC_A, ACC_B}, B: {ACC_B}, MALLORY: {FAKE, ACC_B}})


def cookie(person, email_, sid):
    v = sealed_values.seal(SC["k_session"], {"g": SC["gen"], "p": person, "e": email_, "hd": "example.com", "x": int(time.time()) + 3600, "s": sid, "m": "a"})
    return "%s=%s" % (SC["session_cookie"], v)


CA, CB, CM = cookie(A, "ann@example.com", "sess-a"), cookie(B, "bob@example.com", "sess-b"), cookie(MALLORY, "mal@example.com", "sess-m")


class H:
    """a request as server.H hands it to a door: headers, path, body; send() records the answer"""
    def __init__(s, m, path, headers=None, body=b""):
        s.command, s.path, s.rfile, s.close_connection = m, path, io.BytesIO(body), False
        s.headers = email.message.Message()
        for k, v in (headers or {}).items(): s.headers[k] = v
        if body: s.headers["Content-Length"] = str(len(body))
        s.status = s.obj = s.raw = None; s.hdrs = []; s.rooted = False
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        s.status, s.obj, s.raw, s.hdrs = status, obj, raw, list(headers)
    def at_root(s, m, p, q): s.rooted = True; s.status = "root"
    def hdr(s, k): return next((v for n, v in s.hdrs if n.lower() == k.lower()), None)


def go(m, path, cookie_=None, origin=ORIGIN, site="same-origin", accept="application/json", form=None, auth=None, extra=None):
    hs = {}
    if cookie_: hs["Cookie"] = cookie_
    if origin: hs["Origin"] = origin
    if site: hs["Sec-Fetch-Site"] = site
    if accept: hs["Accept"] = accept
    if auth: hs["Authorization"] = auth
    hs.update(extra or {})
    if form and "nonce" not in form: form = dict(form, nonce=N0)      # one intent unless the check names another (or none: nonce=None)
    if form: form = {k: v for k, v in form.items() if v is not None}
    body = "&".join("%s=%s" % kv for kv in form.items()).encode() if form is not None else b""
    if body: hs["Content-Type"] = "application/x-www-form-urlencoded"
    h = H(m, path, hs, body)
    p, _, qs = path.partition("?")
    FakeServer.AGENT.v = FakeServer.AGENT.limited = None
    connect_checks.press(h, m, p, __import__("urllib.parse").parse.parse_qs(qs))
    return h


N0, N1 = "0" * 31 + "a", "0" * 31 + "b"      # two intents


def token(c):
    h = go("GET", "/press/topup", c, origin=None)
    return (h.obj or {}).get("token")


# ---- 3. declared or not ------------------------------------------------------------------------------------------------------------
d = connect_checks.server_presses()
C.add("declaration read: three presses, the malformed call left out", d and sorted(d["presses"]) == ["individual", "portal", "topup"])
for bad in ({"role": "human"}, {"role": "sensors"}, {"role": "nobody"}, {"link": 3}, {"group": "x"}, {"hosts": []}, {"hosts": ["https://x.example"]},
            {"target": "request"}, {"window": 5}):
    FakeServer.SETTINGS = {"values": {"server_presses": dict(DECL, **bad)}}
    C.add("declaration refused whole: %s" % json.dumps(bad), connect_checks.server_presses() is None)
FakeServer.SETTINGS = {"values": {}}
C.add("not declared: /press/topup answers as before (the path map)", go("GET", "/press/topup", CA).rooted and go("POST", "/press/topup", CA, form={}).rooted)
FakeServer.SETTINGS = {"values": {"server_presses": DECL}}
C.add("an undeclared name answers as before", go("GET", "/press/nothing", CA).rooted and go("GET", "/press/evil", CA).rooted)
C.add("a nested path answers as before", go("GET", "/press/topup/x", CA).rooted)
sv = calls.CFG; calls.CFG = conf(BRAIN_BROKER="http://127.0.0.1:%d" % srv.server_address[1], BRAIN_BROKER_PRESS_KEY_FILE=None)
C.add("no press key: answers as before", go("GET", "/press/topup", CA).rooted)
calls.CFG = sv

# ---- 4. the page and the token ----------------------------------------------------------------------------------------------------
h = go("GET", "/press/topup?number=2500", CA, origin=None, accept="text/html")
pg = (h.raw or b"").decode()
C.add("GET: the press form (200, a form posting here, the token, the number), and nothing written", h.status == 200 and "method=post action='/press/topup'" in pg
      and connect_checks.press_token(cfg, "sess-a") in pg and "value=2500" in pg and not FakeServer.WRITES and not SEEN, h.status)
csp = h.hdr("Content-Security-Policy") or ""
C.add("the form runs no script, is never framed, and its form may go here or to a declared host only",
      "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "form-action 'self' https://checkout.example.com https://portal.example.com" in csp
      and "script" not in csp and h.hdr("X-Frame-Options") == "DENY")
h = go("GET", "/press/topup", None, origin=None, accept="text/html")
C.add("GET signed out: a sign-in link back to the press, no token", h.status == 401 and "callbackUrl=%2Fpress%2Ftopup" in h.raw.decode() and "token" not in h.raw.decode())
hj = go("GET", "/press/topup", CA, origin=None).obj or {}
C.add("token for this site's script (same-origin fetch), with a fresh nonce and nothing else", sorted(hj) == ["nonce", "token"]
      and hj["token"] == connect_checks.press_token(cfg, "sess-a") and _re.fullmatch(connect_checks.NONCE, hj["nonce"]) is not None)
nn = [_re.search(r"<input type=hidden name=nonce value='([0-9a-f]{32})'>", go("GET", "/press/topup", CA, origin=None, accept="text/html").raw.decode()) for _ in range(2)]
C.add("the form carries a nonce, another one on each load (and the script's fetch another again)", all(nn) and len({nn[0].group(1), nn[1].group(1), hj["nonce"]}) == 3)
C.add("no token for a cross-site fetch", go("GET", "/press/topup", CA, origin=None, site="cross-site").status == 403)
C.add("no token for a same-site sibling (another subdomain)", go("GET", "/press/topup", CA, origin=None, site="same-site").status == 403)
C.add("no token signed out", go("GET", "/press/topup", None, origin=None).status == 401)
C.add("the tokens of two sign-ins differ", token(CA) != token(CB) and token(CA) == token(CA))
C.add("GET with another query refused", go("GET", "/press/topup?target=%s" % ACC_B, CA, origin=None).status == 400)

# ---- 5. same origin, the session, the token -----------------------------------------------------------------------------------------
TA = token(CA)
ok_form = {"token": TA, "number": "2000"}
SEEN.clear()
for what, kw in (("no Origin", {"origin": None}), ("another Origin", {"origin": "https://evil.example"}), ("Origin null", {"origin": "null"}),
                 ("a sibling subdomain's Origin", {"origin": "https://x.brain.example.com"}), ("Sec-Fetch-Site cross-site", {"site": "cross-site"}),
                 ("Sec-Fetch-Site same-site", {"site": "same-site"}), ("no Sec-Fetch-Site", {"site": None})):
    h = go("POST", "/press/topup", CA, form=ok_form, **kw)
    C.add("same-origin refusal: %s -> 403, nothing written or called" % what, h.status == 403 and not FakeServer.WRITES and not SEEN, h.status)
h = go("POST", "/press/topup", CA, form=ok_form, auth="Bearer x.y")
C.add("a bearer token never presses (403)", h.status == 403 and not SEEN)
h = go("POST", "/press/topup", None, form=ok_form)
C.add("signed out: 401", h.status == 401 and not SEEN)
for what, f in (("no token", {"number": "2000"}), ("a wrong token", {"token": "0" * 64, "number": "2000"}),
                ("another person's token (B's with A's session)", {"token": token(CB), "number": "2000"}),
                ("an empty token", {"token": "", "number": "2000"})):
    h = go("POST", "/press/topup", CA, form=f)
    C.add("CSRF: %s -> 403, nothing written or called" % what, h.status == 403 and not FakeServer.WRITES and not SEEN, (h.status, h.obj))
for what, f in (("an account field (a target named by the request)", dict(ok_form, account=ACC_B)), ("a repeated number", None),
                ("number under the minimum", dict(ok_form, number="999")), ("number over the maximum", dict(ok_form, number="100001")),
                ("number not a whole number", dict(ok_form, number="20.5")), ("no number", {"token": TA})):
    if f is None:
        h = H("POST", "/press/topup", {"Cookie": CA, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "Accept": "application/json"},
              ("token=%s&nonce=%s&number=2000&number=3000" % (TA, N0)).encode()); connect_checks.press(h, "POST", "/press/topup", {})
    else: h = go("POST", "/press/topup", CA, form=f)
    C.add("form refused: %s -> 400, nothing called" % what, h.status == 400 and not SEEN, (h.status, h.obj))
for what, f in (("no nonce", dict(ok_form, nonce=None)), ("a nonce that is not 32 hex", dict(ok_form, nonce="abc")), ("an empty nonce", dict(ok_form, nonce="")),
                ("a nonce with other characters", dict(ok_form, nonce="Z" * 32))):
    h = go("POST", "/press/topup", CA, form=f)
    C.add("form refused: %s -> 400, nothing written or called" % what, h.status == 400 and not FakeServer.WRITES and not SEEN, (h.status, h.obj))
C.add("a POST with a query refused", go("POST", "/press/topup?x=1", CA, form=ok_form).status == 400 and not SEEN)
C.add("a press without a number takes none", go("POST", "/press/portal", CA, form={"token": TA, "number": "2000"}).status == 400 and not SEEN)

# ---- 6. the press: role billing, the person's own target only, one request per press ------------------------------------------------
h = go("POST", "/press/topup", CA, form=ok_form)
s1 = SEEN[-1] if SEEN else {}
C.add("press: 200 with the hosted address only", h.status == 200 and h.obj == {"url": "https://checkout.example.com/c/0"}, (h.status, h.obj))
C.add("signed as role billing with the press key (verified at the broker), actor the presser", s1.get("role") == "billing" and s1.get("actor") == A)
C.add("server to server: no Origin, no Sec-Fetch-Site, no identity header at the broker", s1.get("origin") is None and s1.get("site") is None and s1.get("identity") is None)
C.add("the declared call, with exactly account, request and amount_cents", s1.get("path") == "/api/internal/money/checkout-topup"
      and sorted(s1.get("body", {})) == ["account", "amount_cents", "request"] and s1["body"]["amount_cents"] == 2000)
C.add("A's press names A's account, resolved through the link (never B's, though A may see B's)", s1.get("body", {}).get("account") == ACC_A)
C.add("one node per press, written by A at its key; its id is the request", len(FakeServer.WRITES) == 1 and FakeServer.WRITES[0][0] == A
      and FakeServer.WRITES[0][1].startswith("press:%s:topup:2000:" % ACC_A) and FakeServer.KEYED[(A, FakeServer.WRITES[0][1])] == s1["body"]["request"])
h2 = go("POST", "/press/topup", CA, form=ok_form)
C.add("double press: the same node, the same request id, the same hosted address (one session)", h2.obj == h.obj and len(FakeServer.WRITES) == 1
      and SEEN[-1]["body"]["request"] == s1["body"]["request"] and len(ANSWERS) == 1)
C.add("the nonce is in the node's key and body", FakeServer.WRITES[0][1].endswith(":" + N0) and FakeServer.WRITES[0][2].get("nonce") == N0)
hn = go("POST", "/press/topup", CA, form=dict(ok_form, nonce=N1))
C.add("a new intent (another nonce, the same number, the same window) is a new node, a new request and its own answer, never the first one's",
      hn.status == 200 and len(FakeServer.WRITES) == 2 and SEEN[-1]["body"]["request"] != s1["body"]["request"] and hn.obj != h.obj and len(ANSWERS) == 2, (hn.status, hn.obj))
hn2 = go("POST", "/press/topup", CA, form=dict(ok_form, nonce=N1)); h2b = go("POST", "/press/topup", CA, form=ok_form)
C.add("each intent stays idempotent: redelivering either finds its own node and its own answer", hn2.obj == hn.obj and h2b.obj == h.obj
      and len(FakeServer.WRITES) == 2 and len(ANSWERS) == 2)
FakeServer.WRITES.pop()          # the checks below count from the first intent's node alone
h3 = go("POST", "/press/topup", CA, form=dict(ok_form, number="3000"))
C.add("another amount is another request", len(FakeServer.WRITES) == 2 and SEEN[-1]["body"]["request"] != s1["body"]["request"] and h3.obj != h.obj)
d = connect_checks.server_presses()
C.add("the window: the same press in the next window is a new node", connect_checks.request_of(A, d, "topup", ACC_A, 2000, N0, now=time.time() + 600)
      != s1["body"]["request"])
h = go("POST", "/press/topup", CB, form={"token": token(CB), "number": "2000"})
C.add("B's press names B's account", h.status == 200 and SEEN[-1]["body"]["account"] == ACC_B and SEEN[-1]["actor"] == B)
n = len(SEEN)
h = go("POST", "/press/topup", CM, form={"token": token(CM), "number": "2000"})
C.add("A cannot press for B: a link Mallory made to B's account, and her own node of that kind, are never targets (404, nothing called)",
      h.status == 404 and h.obj == {"status": "refused", "code": "not_linked"} and len(SEEN) == n, (h.status, h.obj))
FakeServer.MEMBERS.add(MALLORY)
FakeServer.NODES[FAKE] = (BILLER, FakeServer.NODES[FAKE][1])
h = go("POST", "/press/topup", CM, form={"token": token(CM), "number": "2000"})
C.add("two nodes linked by the group: refused, nothing called (never a first match)", h.status == 409 and h.obj["code"] == "linked_twice" and len(SEEN) == n)
FakeServer.MEMBERS.discard(MALLORY)
h = go("POST", "/press/individual", CA, form={"token": TA})
C.add("a fixed field is the declaration's: plan individual", h.status == 200 and SEEN[-1]["body"] == {"account": ACC_A, "plan": "individual", "request": SEEN[-1]["body"]["request"]}
      and SEEN[-1]["path"] == "/api/internal/money/checkout-plan")

# ---- 6b. the press as a browser does it: the form as served, then its own POST -------------------------------------
# A browser's form POST carries the Origin its document's Referrer-Policy leaves it: under no-referrer that is the string "null" (Fetch,
# "serializing a request origin"; Chromium, seen on the confirm door), under any other policy the document's own origin. So the
# Origin is derived here from the policy the form was really served with, never injected.
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
def browser_origin(policy): return "null" if (policy or "").strip().lower() == "no-referrer" else ORIGIN
def browser_press(name, c, number=None):
    """GET the form as a navigation, read its hidden token and its policy, submit the form the way the browser would"""
    g = go("GET", "/press/" + name, c, origin=None, site="none", accept=BROWSER_ACCEPT)
    doc = (g.raw or b"").decode()
    tk = _re.search(r"<input type=hidden name=token value='([0-9a-f]{64})'>", doc)
    act = _re.search(r"<form method=post action='([^']+)'>", doc)
    nc = _re.search(r"<input type=hidden name=nonce value='([0-9a-f]{32})'>", doc)
    if g.status != 200 or not tk or not act or not nc: return g, None
    form = {"token": tk.group(1), "nonce": nc.group(1)}
    if number is not None: form["number"] = str(number)
    return g, go("POST", act.group(1), c, origin=browser_origin(g.hdr("Referrer-Policy")), site="same-origin", accept=BROWSER_ACCEPT, form=form,
                 extra={"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-User": "?1"})
n = len(SEEN)
g, h = browser_press("portal", CA)
C.add("the form is served with Referrer-Policy same-origin (under no-referrer its own POST would carry Origin: null)",
      g.hdr("Referrer-Policy") == "same-origin" and b"no-referrer" not in (g.raw or b""), g.hdr("Referrer-Policy"))
C.add("a browser's press of the served form goes through: 303 to the declared host, one call out",
      h is not None and h.status == 303 and (h.hdr("Location") or "").startswith("https://checkout.example.com/") and len(SEEN) == n + 1,
      (h and h.status, h and h.obj))
C.add("the answer after the press keeps the same policy", h is not None and h.hdr("Referrer-Policy") == "same-origin")
g, h = browser_press("topup", CA, number=4000)
C.add("a browser's press with a number goes through", h is not None and h.status == 303 and SEEN[-1]["body"].get(DECL["presses"]["topup"]["number"]["field"]) == 4000, (h and h.status, h and h.obj))
C.add("the derivation is real: a form served under no-referrer would post Origin null", browser_origin("no-referrer") == "null" and browser_origin("same-origin") == ORIGIN)
n = len(SEEN); w = len(FakeServer.WRITES)
tk = _re.search(r"name=token value='([0-9a-f]{64})'", go("GET", "/press/portal", CA, origin=None, site="none", accept=BROWSER_ACCEPT).raw.decode()).group(1)
for what, kw in (("another site's form (its Origin, cross-site)", {"origin": "https://evil.example", "site": "cross-site"}),
                 ("an opaque origin (a frame with no origin of its own, or a no-referrer document: Origin null)", {"origin": "null", "site": "cross-site"}),
                 ("Origin null even when marked same-origin", {"origin": "null", "site": "same-origin"})):
    h = go("POST", "/press/portal", CA, accept=BROWSER_ACCEPT, form={"token": tk}, **kw)
    C.add("cross-site press with the person's real token refused: %s -> 403, nothing written or called" % what,
          h.status == 403 and len(SEEN) == n and len(FakeServer.WRITES) == w, h.status)

# ---- 7. what comes back --------------------------------------------------------------------------------------------------------
h = go("POST", "/press/portal", CA, form={"token": TA}, accept="text/html")
C.add("the form gets a 303 to the hosted address", h.status == 303 and (h.hdr("Location") or "").startswith("https://checkout.example.com/"))
for what, ans, want in (("an address on an undeclared host", (200, {"state": "created", "url": "https://evil.example/x"}), 502),
                        ("an http address", (200, {"state": "created", "url": "http://checkout.example.com/x"}), 502),
                        ("an address with a user", (200, {"state": "created", "url": "https://u@checkout.example.com/x"}), 502),
                        ("a host that only ends like a declared one", (200, {"state": "created", "url": "https://checkout.example.com.evil.example/x"}), 502)):
    NEXT.append(ans)
    h = go("POST", "/press/portal", CA, form={"token": TA})
    C.add("refused: %s -> %d, no address passed on" % (what, want), h.status == want and "url" not in (h.obj or {}), (h.status, h.obj))
NEXT.append((200, {"state": "already_on_plan", "object": "sub_1", "secret": "sk_test_x"}))
h = go("POST", "/press/individual", CA, form={"token": TA})
C.add("a state is passed on alone (nothing else of the answer)", h.status == 200 and h.obj == {"status": "already_on_plan"})
NEXT.append((409, {"detail": "This account has no customer yet; key sk_test_x", "reason": "money_refused", "code": "not_bound"}))
h = go("POST", "/press/portal", CA, form={"token": TA})
C.add("a broker refusal passes its code only, never its words", h.status == 409 and h.obj == {"status": "refused", "code": "not_bound"})
KEYS["billing"] = os.urandom(32)        # the broker holds another key: the signature is refused there
h = go("POST", "/press/portal", CA, form={"token": TA})
C.add("a refused signature at the broker is a 502, never a pass", h.status == 502 and "url" not in h.obj)
C.done("press (offline)")
