"""The confirm origin (confirm.py, server.C, core/sql/34-confirm.sql): start-up refusals, then the whole flow over HTTP
against a brain-api this test starts itself, with a fake Google token door on loopback (BRAIN_GOOGLE_TEST=1), like test_signin.py.
  BRAIN_DSN="host=127.0.0.1 port=<stand pg> dbname=brain user=core_app password=spike" BRAIN_SIGNER_KEY=results/api-keys/signer.key \
  BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python core/tests/api/signin/test_confirm.py
Needs a stand database at schema step 24 (core/api/stand-up.sh db). (slices 3, 4, 5 and part of 11)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.api.server import routes
from core.api.signin import config
from core.api.signin import confirm
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, hashlib, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time, urllib.parse

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")
op = keys.fid(1)


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = op


stand_in(FakeServer)
if not hasattr(FakeServer, "erased"): FakeServer.erased = staticmethod(lambda p: False)   # no tombstone offline
TMP = tempfile.mkdtemp(prefix="confirm-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
BASE = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_GOOGLE_ALLOW": "operator@example.com,ana@example.com",
        "BRAIN_GOOGLE_HD": "example.com", "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": op, "PANEL_ORIGIN": "https://brain.example.com"}
SC = config.configure(BASE)


CKF = os.path.join(TMP, "confirm.key"); open(CKF, "wb").write(os.urandom(32))
SKF = os.path.join(TMP, "session.key"); open(SKF, "wb").write(open(CKF, "rb").read())


def conf(**kw):
    e = {"CONFIRM_ORIGIN": "https://confirm.brain.example.com", "CONFIRM_PORT": "18650", "CONFIRM_SESSION_KEY_FILE": CKF}; e.update({k: v for k, v in kw.items() if v is not None})
    for k in [k for k, v in kw.items() if v is None]: e.pop(k, None)
    try: return confirm.configure(kw.pop("_scfg", SC), e)
    except SystemExit as x: return "refused: " + str(x)


# ---- 1. start-up and the tables ---------------------------------------------------------------------------------------------------
C.add("off: no CONFIRM_ORIGIN -> None", confirm.configure(SC, {}) is None)
C.add("production shape starts, its own cookie and keys", isinstance(conf(), dict) and conf()["session_cookie"] == "__Host-brain-confirm"
      and conf()["k_session"] != SC["k_session"] and conf()["gen"] != SC["gen"])
C.add("refused without Google sign-in", isinstance(confirm.configure(None, {"CONFIRM_ORIGIN": "https://confirm.brain.example.com", "CONFIRM_PORT": "1"}) if False else conf(_scfg=None), str))
for name, kw in [("port without origin", {"CONFIRM_ORIGIN": None}), ("same origin as the main one", {"CONFIRM_ORIGIN": "https://brain.example.com"}),
                 ("same host, another port", {"CONFIRM_ORIGIN": "https://brain.example.com:8443"}), ("http outside loopback", {"CONFIRM_ORIGIN": "http://confirm.brain.example.com"}),
                 ("a path", {"CONFIRM_ORIGIN": "https://confirm.brain.example.com/x"}), ("userinfo", {"CONFIRM_ORIGIN": "https://a@confirm.brain.example.com"}),
                 ("no own key file outside loopback", {"CONFIRM_SESSION_KEY_FILE": None}),
                 ("own key file is the main session key", {"BRAIN_SESSION_KEY_FILE": SKF}),
                 ("no port", {"CONFIRM_PORT": None}), ("the API's port", {"CONFIRM_PORT": "18640"}), ("not a number", {"CONFIRM_PORT": "x"})]:
    r = conf(**kw); C.add("start refused: " + name, isinstance(r, str), r)
paths = lambda rows: [p for r in rows for p in r.paths]
C.add("/v1/confirm is served on the confirm origin only (not in V1, ROUTES or WROUTES)", "/v1/confirm" in paths(routes.CROUTES)
      and not any(d.call == "confirm" for d in routes.V1) and "/v1/confirm" not in paths(routes.ROUTES) + paths(routes.WROUTES))
C.add("the confirm origin serves nothing of the main origin (no main-origin rows, /mcp, /v1 prefix)", not any(p in [r.paths[0] for r in routes.ROUTES[:4]] + ["/mcp", "/v1/"] for p in paths(routes.CROUTES)))
src = open(confirm.__file__).read()
other = [f for f in [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(BRAIN, "core", "api")) for f in fs if f.endswith(".py")] if f != confirm.__file__ and not f.endswith("request/transaction.py") and ("'core.via'" in open(f).read() or "through_confirm" in open(f).read())]
C.add("core.via is asked for in one place only (confirm.press)", src.count("transaction.through_confirm(") == 1 and not other, other)

if not os.environ.get("BRAIN_DSN"):
    print("no BRAIN_DSN: the HTTP flow did not run (offline part only; not a pass of the flow)")
    C.done("confirm (offline)")


# ---- 2. the flow over HTTP -----------------------------------------------------------------------------------------------------
def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


GPORT, APORT, CPORT = free(), free(), free()
ORIGIN, CORIGIN = "http://127.0.0.1:%d" % APORT, "http://localhost:%d" % CPORT
CID = BASE["BRAIN_GOOGLE_CLIENT_ID"]
NEXT = []


class Google(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"]))
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GPORT), Google).serve_forever, daemon=True).start()
env = dict(os.environ, API_PORT=str(APORT), BRAIN_OPERATOR=op, BRAIN_GOOGLE_CLIENT_ID=CID, BRAIN_GOOGLE_SECRET_FILE=SECRET,
           BRAIN_GOOGLE_ALLOW="operator@example.com,ana@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0",
           CONFIRM_ORIGIN=CORIGIN, CONFIRM_PORT=str(CPORT))
env.pop("DEV_MOCK_SIGNIN", None)
log = open(os.path.join(TMP, "api.log"), "w")
proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=log, stderr=subprocess.STDOUT)
for port in (APORT, CPORT):
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError: time.sleep(0.1)


def req(port, m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


A = lambda *a, **k: req(APORT, *a, **k)
K = lambda *a, **k: req(CPORT, *a, **k)
hget = lambda hs, name: [v for k, v in hs if k.lower() == name.lower()]
jar = lambda hs: {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}


def claims(nonce, **kw):
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": "g-operator", "email": "operator@example.com", "email_verified": True, "hd": "example.com",
         "nonce": nonce, "exp": int(time.time()) + 600}
    c.update(kw); return {k: v for k, v in c.items() if v is not None}


def sign_in(port, cb, state_name, sess_name, **kw):
    st, _, hs = req(port, "GET", "/api/auth/signin/google?callbackUrl=" + urllib.parse.quote(cb, safe=""))
    loc = hget(hs, "Location"); q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc[0]).query)) if loc else {}
    NEXT[:] = [claims(q.get("nonce", ""), **kw)]
    s, _, hs2 = req(port, "GET", "/api/auth/callback/google?state=%s&code=c0de" % urllib.parse.quote(q.get("state", "")), {"Cookie": "%s=%s" % (state_name, jar(hs).get(state_name, ""))})
    return st, q, s, hget(hs2, "Location"), jar(hs2).get(sess_name)


key = caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"])
TOK = lambda who=op, agent=None: "Bearer " + (caller_tokens.issue(key, who, 600, agent=agent) if agent else caller_tokens.issue(key, who, 600))
J = lambda tok, extra=None: dict({"Authorization": tok, "Content-Type": "application/json"}, **(extra or {}))
TYPE = {"kind": "Type", "name": "Request", "answer": {"open": "open", "to": "answered", "choices_by": "ask_kind",
        "choices": {"decision": ["Yes", "No"], "design OK": ["Approve"]}, "approves": "approves", "approves_for": ["design OK"],
        "hash_field": "text", "unblocks": "for", "unblocks_link": 106}}


def mk(body, key_=None):
    b = {"body": body}
    if key_: b["key"] = key_
    st, j, _ = A("POST", "/v1/node", J(TOK()), json.dumps(b)); return j["id"] if st in (200, 201) else (st, j)


# whoever signs in is a person and never the operator: the operator makes these records and lets him work on them
def lend(i, kind="change", who=None): A("POST", "/v1/link", J(TOK()), json.dumps({"src": who or HIM, "dst": i, "kind": kind}))


def person(**kw): return A("GET", "/v1/whoami", {"Cookie": "brain-session=" + (sign_in(APORT, "/", "brain-signin", "brain-session", **kw)[4] or "")})[1]["caller"]


def request(ask_kind="decision", approves=None):
    card = mk({"kind": "Card", "name": "a card waiting"})
    body = {"kind": "Request", "name": "Do the thing?", "n": 99, "ask_kind": ask_kind, "status": "open", "ask": "say yes", "for": card}
    if approves: body["approves"] = approves
    rid = mk(body)
    for i in (card, rid): lend(i)
    A("POST", "/v1/link", J(TOK()), json.dumps({"src": card, "dst": rid, "kind": 106}))
    return rid, card


def node(i):
    st, j, _ = A("GET", "/v1/node/%s?facts_limit=50" % i, J(TOK())); return j


def form(**f): return urllib.parse.urlencode({"type_rev": node(keys.key_id(op, "type:Request"))["rev"], **f})


FH = lambda ck, **x: dict({"Cookie": ck, "Content-Type": "application/x-www-form-urlencoded", "Origin": CORIGIN, "Sec-Fetch-Site": "same-origin"}, **x)
records = lambda i: [f for f in node(i)["facts"] if f["source"] == "confirm"]

try:
    tid = mk(TYPE, "type:Request")
    C.add("setup: the Type at the operator's seed key", tid == keys.key_id(op, "type:Request"), tid)
    HIM = person(); lend(tid, "see", "00000000-0000-0000-0000-000000000001")
    C.add("setup: he is no operator", HIM != op, HIM)
    rid, card = request()
    # sign-in on the confirm origin
    st, j, hs = K("GET", "/r/%s?choice=Yes" % rid)
    C.add("signed out: the view sends to this origin's sign-in, with the request as callback", st == 303 and hget(hs, "Location")[0].startswith(CORIGIN + "/api/auth/signin/google?callbackUrl=%2Fr%2F" + rid), hget(hs, "Location"))
    C.add("own answers: CSP default-src none, frame-ancestors none, no script, X-Frame-Options DENY",
          "default-src 'none'" in " ".join(hget(hs, "Content-Security-Policy")) and "frame-ancestors 'none'" in " ".join(hget(hs, "Content-Security-Policy"))
          and "script-src" not in " ".join(hget(hs, "Content-Security-Policy")) and hget(hs, "X-Frame-Options") == ["DENY"])
    C.add("sign-in start refuses a callback that is not a request view", K("GET", "/api/auth/signin/google?callbackUrl=%2Fx")[0] == 400)
    st, q, s, loc, cck = sign_in(CPORT, "/r/%s?choice=Yes" % rid, "brain-confirm-signin", "brain-confirm")
    C.add("sign-in: Google redirect URI is the confirm origin's own", q.get("redirect_uri") == CORIGIN + "/api/auth/callback/google", q.get("redirect_uri"))
    C.add("sign-in: lands back on the request view with its own cookie", s == 302 and loc == [CORIGIN + "/r/%s?choice=Yes" % rid] and cck, (s, loc))
    CK = "brain-confirm=" + (cck or "")
    _, _, _, _, pck = sign_in(APORT, "/", "brain-signin", "brain-session")
    PK = "brain-session=" + (pck or "")
    C.add("the confirm cookie is not a way in on the main origin (401)", A("GET", "/v1/whoami", {"Cookie": CK})[0] == 401)
    C.add("the main cookie is not a way in on the confirm origin (sent to sign-in)", K("GET", "/r/" + rid, {"Cookie": PK})[0] == 303)
    C.add("the main cookie's value under the confirm cookie's name: not signed in", K("GET", "/r/" + rid, {"Cookie": "brain-confirm=" + (pck or "")})[0] == 303)
    C.add("the stand's dev cookie on the confirm origin: not signed in", K("GET", "/r/" + rid, {"Cookie": "vx_dev_session=" + TOK()[7:]})[0] == 303)
    st, html_, hs = K("GET", "/r/%s?choice=Yes" % rid, {"Cookie": CK})
    C.add("signed in: the view shows the question, the preselected answer and one form per choice, and no script",
          st == 200 and "Do the thing?" in html_ and "Answer: <b>Yes</b>" in html_ and html_.count("action='/v1/confirm'") == 2 and "<script" not in html_.lower(), (st, str(html_)[:300]))
    C.add("an unlisted ?choice is not preselected", "Answer:" not in K("GET", "/r/%s?choice=Maybe" % rid, {"Cookie": CK})[1])
    rev = node(rid)["rev"]
    good = form(request=rid, rev=rev, choice="yes")
    # the door refuses every other way in
    for name, h in [("bearer as him, no claim", {"Authorization": TOK(), "Content-Type": "application/x-www-form-urlencoded", "Origin": CORIGIN, "Sec-Fetch-Site": "same-origin"}),
                    ("bearer with claim browser", {"Authorization": TOK(agent="browser"), "Content-Type": "application/x-www-form-urlencoded", "Origin": CORIGIN, "Sec-Fetch-Site": "same-origin"}),
                    ("the confirm cookie plus a bearer", FH(CK, Authorization=TOK())),
                    ("the main cookie", FH(PK)), ("no Origin", {k: v for k, v in FH(CK).items() if k != "Origin"}),
                    ("Origin of the main origin", FH(CK, Origin=ORIGIN)), ("Origin null", FH(CK, Origin="null")),
                    ("Sec-Fetch-Site cross-site", FH(CK, **{"Sec-Fetch-Site": "cross-site"})), ("Sec-Fetch-Site same-site", FH(CK, **{"Sec-Fetch-Site": "same-site"})),
                    ("no Sec-Fetch-Site", {k: v for k, v in FH(CK).items() if k != "Sec-Fetch-Site"}),
                    ("a forged cookie", FH("brain-confirm=" + (cck or "x")[:-3] + "AAA"))]:
        st, j, _ = K("POST", "/v1/confirm", h, good)
        C.add("door refuses: " + name + " (403)", st == 403, (st, str(j)[:120]))
    C.add("POST /v1/confirm on the main origin with a bearer: no such call", A("POST", "/v1/confirm", J(TOK()), "{}")[0] == 404)
    C.add("POST /v1/confirm on the main origin with the main cookie: no such call", A("POST", "/v1/confirm", {"Cookie": PK, "Origin": ORIGIN, "Content-Type": "application/json"}, "{}")[0] == 404)
    C.add("a JSON body: 415", K("POST", "/v1/confirm", FH(CK, **{"Content-Type": "application/json"}), json.dumps({"request": rid, "rev": rev, "choice": "Yes"}))[0] == 415)
    C.add("an unlisted choice: refused", K("POST", "/v1/confirm", FH(CK), form(request=rid, rev=rev, choice="Maybe"))[0] == 400)
    C.add("a stale revision: refused", K("POST", "/v1/confirm", FH(CK), form(request=rid, rev=rev - 1, choice="Yes"))[0] == 409)
    C.add("nothing written by the refusals", records(rid) == [] and node(rid)["rev"] == rev)
    # forgeries through the ordinary doors
    st, j, _ = A("POST", "/v1/fact", J(TOK()), json.dumps({"node": rid, "body": {"op": "confirm", "choice": "Yes"}, "source": "confirm"}))
    C.add("as him: a fact with source confirm is refused", st == 403, (st, j))
    st, j, _ = A("POST", "/v1/batch", J(TOK()), json.dumps({"ops": [{"op": "fact", "node": rid, "body": {"op": "confirm"}, "source": "Confirm"}]}))
    C.add("as him: a look-alike source in a batch is refused", st == 403, (st, j))
    C.add("the forgeries left no record", records(rid) == [])
    # the press
    st, j, hs = K("POST", "/v1/confirm", FH(CK), good)
    C.add("the press: 303 back to the view", st == 303 and hget(hs, "Location") == [CORIGIN + "/r/%s?done=1" % rid], (st, j, hget(hs, "Location")))
    n = node(rid); b = json.loads(n["body"]); rec = records(rid)
    C.add("one confirm record, by him, from typed values", len(rec) == 1 and rec[0]["by"] == HIM and rec[0]["body"] ==
          {"op": "confirm", "choice": "Yes", "request_rev": rev, "approves_node": None, "approves_rev": None, "approves_sha256": None,
           "type_node": tid, "type_rev": node(tid)["rev"], "via": "confirm"}, rec)
    C.add("the closing edit: status answered, answer via confirm, at the next revision", n["rev"] == rev + 1 and b["status"] == "answered"
          and b["answer"]["choice"] == "Yes" and b["answer"]["via"] == "confirm" and b["answer"]["by"] == HIM, b)
    C.add("one fact on the card it unblocks", any(f["source"] == "confirm door" and f["body"].get("request") == rid for f in node(card)["facts"]))
    st, html_, _ = K("GET", "/r/%s?done=1" % rid, {"Cookie": CK})
    C.add("the view now says answered by your press, with no buttons", "Answered by your press" in html_ and "action='/v1/confirm'" not in html_)
    C.add("a second press: refused (no longer open)", K("POST", "/v1/confirm", FH(CK), form(request=rid, rev=rev + 1, choice="No"))[0] == 409 and len(records(rid)) == 1)
    # an as-him status edit with no press is honest on the view
    r2, _ = request(); n2 = node(r2); b2 = json.loads(n2["body"]); b2["status"] = "answered"
    A("PUT", "/v1/node/" + r2, J(TOK()), json.dumps({"body": b2, "rev": n2["rev"]}))
    C.add("an as-him status edit: the view says no press recorded", "no press recorded" in K("GET", "/r/" + r2, {"Cookie": CK})[1] and records(r2) == [])
    # an approval: bound to the approved node's text
    doc = mk({"kind": "Document", "name": "the design", "text": "v1 text"}); lend(doc)
    sha = hashlib.sha256(b"v1 text").hexdigest()
    r3, _ = request("design OK", {"node": doc, "rev": 1, "sha256": sha}); rev3 = node(r3)["rev"]
    st, html_, _ = K("GET", "/r/" + r3, {"Cookie": CK})
    dn = node(doc); bsha = hashlib.sha256(dn["body"].encode()).hexdigest()
    C.add("an approval view shows the exact text he approves and binds the whole body", "the design" in html_ and "v1 text" in html_ and bsha in html_)
    C.add("an approval press without what he saw: refused", K("POST", "/v1/confirm", FH(CK), form(request=r3, rev=rev3, choice="Approve"))[0] == 409)
    d = node(doc); A("PUT", "/v1/node/" + doc, J(TOK()), json.dumps({"body": {"kind": "Document", "name": "the design", "text": "v2 text"}, "rev": d["rev"]}))
    C.add("the approved text changed: refused", K("POST", "/v1/confirm", FH(CK), form(request=r3, rev=rev3, choice="Approve", approves_rev=dn["rev"], approves_body_sha256=bsha))[0] == 409 and records(r3) == [])
    d = node(doc); A("PUT", "/v1/node/" + doc, J(TOK()), json.dumps({"body": {"kind": "Document", "name": "the design", "text": "v1 text"}, "rev": d["rev"]}))
    C.add("text back but at a new revision: refused (binds the core revision he saw)", K("POST", "/v1/confirm", FH(CK), form(request=r3, rev=rev3, choice="Approve", approves_rev=dn["rev"], approves_body_sha256=bsha))[0] == 409)
    r3b, _ = request("design OK", {"node": doc, "sha256": sha}); dn = node(doc); bsha = hashlib.sha256(dn["body"].encode()).hexdigest()
    st, _, _ = K("POST", "/v1/confirm", FH(CK), form(request=r3b, rev=node(r3b)["rev"], choice="Approve", approves_rev=dn["rev"], approves_body_sha256=bsha))
    rec = records(r3b)
    C.add("the approval press makes a record naming the node, its revision and its body's sha", st == 303 and len(rec) == 1 and rec[0]["body"]["approves_node"] == doc
          and rec[0]["body"]["approves_rev"] == dn["rev"] and rec[0]["body"]["approves_sha256"] == bsha, (st, rec))
    C.add("too many form fields: 400", K("POST", "/v1/confirm", FH(CK), "&".join("a%d=1" % i for i in range(20)))[0] == 400)
    r4, _ = request("design OK")
    C.add("an approval that names nothing to approve: the view refuses", K("GET", "/r/" + r4, {"Cookie": CK})[0] == 409)
    # another admitted person who may not change it
    _, _, _, _, ack = sign_in(CPORT, "/r/" + rid, "brain-confirm-signin", "brain-confirm", email="ana@example.com", sub="g-ana")
    r5, _ = request(); rv5 = node(r5)["rev"]
    st, j, _ = K("POST", "/v1/confirm", FH("brain-confirm=" + (ack or "")), form(request=r5, rev=rv5, choice="Yes"))
    C.add("another person who cannot see it: refused, nothing written", st in (403, 404) and records(r5) == [], (st, str(j)[:120]))
    # she answers what is hers, and only that
    api = lambda who, m, path, body=None: A(m, path, J(TOK(who)), json.dumps(body) if body is not None else None)
    ana, trev = person(email="ana@example.com", sub="g-ana"), node(tid)["rev"]
    hers = lambda: api(ana, "POST", "/v1/node", {"body": {"kind": "Request", "name": "Hers?", "ask_kind": "decision", "status": "open", "ask": "say yes"}})[1]
    of = lambda i: api(ana, "GET", "/v1/node/%s?facts_limit=50" % i)[1]; made = lambda i: [f for f in of(i)["facts"] if f["source"] == "confirm"]
    ACK = "brain-confirm=" + (ack or ""); r6 = hers()["id"]
    C.add("setup: she is no operator and may not change the Type", ana != op and api(ana, "POST", "/v1/node/" + tid, {"rev": trev, "body": TYPE})[0] in (403, 404, 405))
    C.add("the view shows her own request with its answers", "action='/v1/confirm'" in str(K("GET", "/r/" + r6, {"Cookie": ACK})[1]))
    C.add("another revision of her own request than it is at: refused", K("POST", "/v1/confirm", FH(ACK), form(request=r6, rev=of(r6)["rev"] + 1, choice="Yes"))[0] == 409 and made(r6) == [])
    C.add("what an answer is changed since she opened the page, or is not said: refused", {K("POST", "/v1/confirm", FH(ACK), form(request=r6, rev=of(r6)["rev"], choice="Yes", type_rev=x))[0] for x in (trev - 1, trev + 1, "")} == {409} and made(r6) == [])
    C.add("the page's form says at which revision of the Type it was drawn", "name=type_rev value='%s'" % trev in str(K("GET", "/r/" + r6, {"Cookie": ACK})[1]))
    st, j, _ = K("POST", "/v1/confirm", FH(ACK), form(request=r6, rev=of(r6)["rev"], choice="Yes")); rec = made(r6)
    C.add("she answers it by a press, and the record is hers", st == 303 and len(rec) == 1 and rec[0]["by"] == ana and rec[0]["body"]["type_rev"] == trev, (st, str(j)[-160:], rec))
    C.add("her second press: refused, still one record", K("POST", "/v1/confirm", FH(ACK), form(request=r6, rev=of(r6)["rev"], choice="No"))[0] == 409 and len(made(r6)) == 1)
    r7, _ = request(); lend(r7, "see", ana); rv7 = node(r7)["rev"]
    st, j, _ = K("POST", "/v1/confirm", FH(ACK), form(request=r7, rev=rv7, choice="Yes"))
    C.add("a request she sees and may not change: refused, nothing written", api(ana, "GET", "/v1/node/" + r7)[0] == 200 and st in (403, 404, 409) and records(r7) == [] and node(r7)["rev"] == rv7, (st, str(j)[-160:]))
    # another's press is not called hers, and what she may only see is not hers to approve
    lend(rid, "change", ana); lend(card, "see", ana); seen = str(K("GET", "/r/" + rid, {"Cookie": ACK})[1])
    C.add("an answer another person gave is said to be theirs", "Answered by" in seen and "Answered by your press" not in seen, seen[-400:])
    lend(doc, "see", ana); r8 = mk({"kind": "Request", "name": "OK?", "ask_kind": "design OK", "status": "open", "ask": "the design", "approves": {"node": doc, "sha256": sha}}); lend(r8, "change", ana); dn = node(doc); bsha = hashlib.sha256(dn["body"].encode()).hexdigest()
    seen = str(K("GET", "/r/" + r8, {"Cookie": ACK})[1])
    C.add("what she may see and not change: no buttons, and why", "not yours to approve" in seen and "action='/v1/confirm'" not in seen, seen[-400:])
    st, j, _ = K("POST", "/v1/confirm", FH(ACK), form(request=r8, rev=node(r8)["rev"], choice="Approve", approves_rev=dn["rev"], approves_body_sha256=bsha))
    C.add("and her press on it is refused, nothing written", st == 403 and records(r8) == [], (st, str(j)[-160:]))
    C.add("her presses left the Type as it was", node(tid)["rev"] == trev)
    # sign-out
    C.add("sign-out without Origin: 403", K("POST", "/api/auth/signout", {"Cookie": CK, "Content-Length": "0"})[0] == 403)
    st, _, hs = K("POST", "/api/auth/signout", {"Cookie": CK, "Origin": CORIGIN, "Sec-Fetch-Site": "same-origin", "Content-Length": "0"})
    C.add("sign-out: cookie dropped; the old cookie no longer signs in", st == 200 and any(v.startswith("brain-confirm=;") for v in hget(hs, "Set-Cookie"))
          and K("GET", "/r/" + rid, {"Cookie": CK})[0] == 303)
    C.add("nothing else is served on the confirm origin", K("GET", "/x")[0] == 404 and K("GET", "/v1/whoami", {"Authorization": TOK()})[0] == 404
          and K("POST", "/mcp", {"Authorization": TOK()}, "{}")[0] == 404)
finally:
    proc.terminate(); proc.wait(5); log.close()
C.done("confirm")
