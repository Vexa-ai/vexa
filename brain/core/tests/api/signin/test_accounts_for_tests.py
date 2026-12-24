"""Test accounts (signin.test_door): made, entered and left from the owner's own session, over HTTP
against a brain-api this test starts itself with open sign-in and a fake Google token door on loopback (BRAIN_GOOGLE_TEST=1).
  BRAIN_DSN="host=127.0.0.1 port=<stand pg> dbname=brain user=core_app password=spike" BRAIN_SIGNER_KEY=results/api-keys/signer.key \
  BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python core/tests/api/signin/test_accounts_for_tests.py
Needs a stand database (core/api/stand-up.sh db); its fixture's root (fid(1)) is the operator here."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import accounts_for_tests
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import base64, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time, urllib.parse, uuid
import psycopg

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")
op = keys.fid(1)
TMP = tempfile.mkdtemp(prefix="test-accounts-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
KEY = os.path.join(TMP, "session.key"); open(KEY, "wb").write(os.urandom(32))
RUN = uuid.uuid4().hex[:8]


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


GPORT, APORT = free(), free()
ORIGIN = "http://127.0.0.1:%d" % APORT
CID = "cid.apps.googleusercontent.com"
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
           BRAIN_GOOGLE_ALLOW="operator@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0",
           BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_NODES="50", BRAIN_OPEN_RATE_ADDRESS="20", BRAIN_OPEN_RATE_MINUTE="40",
           BRAIN_SESSION_KEY_FILE=KEY, BRAIN_SESSION_EPOCH="t1", BRAIN_PERSON_KEYS=os.path.join(TMP, "persons"))
os.makedirs(os.path.join(TMP, "persons"))
env.pop("DEV_MOCK_SIGNIN", None)
proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=open(os.path.join(TMP, "api.log"), "w"), stderr=subprocess.STDOUT)
for _ in range(150):
    try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
    except OSError: time.sleep(0.1)


def req(m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=15)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def jar(hs):
    return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for k, v in hs if k.lower() == "set-cookie"}


def signed_in(email, sub):
    st, _, hs = req("GET", "/api/auth/signin/google")
    loc = urllib.parse.urlsplit([v for k, v in hs if k.lower() == "location"][0]); q = dict(urllib.parse.parse_qsl(loc.query))
    NEXT[:] = [{"iss": "https://accounts.google.com", "aud": CID, "sub": sub, "email": email, "email_verified": True,
                "nonce": q["nonce"], "exp": int(time.time()) + 600, "name": "Owner " + sub,      # the profile Google sends
                "picture": "https://lh3.googleusercontent.com/a/" + sub}]
    s, _, hs2 = req("GET", "/api/auth/callback/google?state=%s&code=c0de" % urllib.parse.quote(q["state"]), {"Cookie": "brain-signin=" + jar(hs)["brain-signin"]})
    return jar(hs2).get("brain-session")


def post(path, cookie, origin=True):
    h = {"Cookie": cookie, "Content-Length": "0"}
    if origin: h.update({"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
    return req("POST", path, h)


def erase_as(person, cookie):
    """the person's own signed erase, sent with their sign-in cookie (a person key registered for them in the stand-in registry)"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as SER
    k = Ed25519PrivateKey.generate()
    open(os.path.join(TMP, "persons", person + ".pub"), "wb").write(k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    content = json.dumps({"v": 1, "act": "erase", "who": person, "nonce": uuid.uuid4().hex, "exp": int(time.time()) + 600})
    sig = base64.urlsafe_b64encode(k.sign(content.encode())).rstrip(b"=").decode()
    return req("POST", "/v1/erase", {"Cookie": cookie, "Content-Type": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"},
               json.dumps({"content": content, "signer": person, "sig": sig}))


def who(cookie):
    st, j, _ = req("GET", "/v1/whoami", {"Cookie": cookie})
    return j.get("caller") if st == 200 and isinstance(j, dict) else (st, j)


try:
    A = signed_in("ann.%s@gmail.com" % RUN, "g-ann-" + RUN); B = signed_in("bob.%s@gmail.com" % RUN, "g-bob-" + RUN)
    AK, BK = "brain-session=%s" % A, "brain-session=%s" % B
    pa, pb = who(AK), who(BK)
    C.add("setup: two open people signed in through Google", isinstance(pa, str) and isinstance(pb, str) and pa != pb, (pa, pb))

    C.add("new: no session -> 401", post("/api/auth/test/new", "")[0] == 401)
    C.add("new: without this site's Origin -> 403", post("/api/auth/test/new", AK, origin=False)[0] == 403)
    C.add("new: GET -> 405", req("GET", "/api/auth/test/new", {"Cookie": AK})[0] == 405)
    st, j, hs = post("/api/auth/test/new", AK); ck = jar(hs)
    tp = j.get("person") if isinstance(j, dict) else None
    C.add("new: 201, a fresh person, the browser switched into it", st == 201 and tp and tp not in (pa, pb, op), (st, j))
    TK = "brain-session=%s" % ck.get("brain-session", "")
    OK_ = ck.get("brain-owner")
    C.add("new: the owner's own session is stashed (brain-owner = Ann's cookie)", OK_ == A)
    C.add("new: inside, whoami is the test person", who(TK) == tp, who(TK))
    st, n, _ = req("GET", "/v1/node/" + tp, {"Cookie": AK})
    facts = n.get("facts", []) if isinstance(n, dict) else []
    tf = [f for f in facts if isinstance(f.get("body"), dict) and f["body"].get("kind") == "test-account"]
    C.add("new: Ann sees the test person, which carries the test fact naming her as owner, written by the test person",
          st == 200 and len(tf) == 1 and tf[0]["body"].get("owner") == pa and tf[0]["body"].get("test") is True and tf[0].get("by") == tp, (st, tf))
    C.add("new: the entry is recorded on the test person", any(isinstance(f.get("body"), dict) and f["body"].get("kind") == "test-account-entered" and f["by"] == pa for f in facts))
    body_of = lambda n: json.loads(n["body"]) if isinstance(n.get("body"), str) else (n.get("body") or {})
    tb = body_of(n) if isinstance(n, dict) else {}
    st_o, no, _ = req("GET", "/v1/node/" + pa, {"Cookie": AK}); ob = body_of(no) if st_o == 200 else {}
    C.add("profile: the owner's sign-in wrote her name and picture on her own node", ob.get("name", "").startswith("Owner ") and "picture" in ob, ob)
    C.add("profile: the test person has no id token, so no name and no picture, and nothing of the owner's", "name" not in tb and "picture" not in tb, tb)
    C.add("new: Ann may change the test person (its owner)", isinstance(n, dict) and n.get("can_change") is True, n.get("can_change") if isinstance(n, dict) else n)
    C.add("new: Bob cannot see Ann's test person (404)", req("GET", "/v1/node/" + tp, {"Cookie": BK})[0] == 404)
    C.add("no nesting: a test person makes no test person -> 401", post("/api/auth/test/new", TK)[0] == 401)
    C.add("no nesting: a test person switches into nobody -> 401", post("/api/auth/test/switch?person=" + tp, TK)[0] == 401)

    st, j, hs = post("/api/auth/test/back", TK + "; brain-owner=" + (OK_ or "")); ck2 = jar(hs)
    C.add("back: 200, Ann's own session again, the stash cleared", st == 200 and ck2.get("brain-session") == A and ck2.get("brain-owner") == "", (st, ck2))
    C.add("back: whoami is Ann", who("brain-session=%s" % ck2.get("brain-session", "")) == pa)
    C.add("back: with no stash -> 401", post("/api/auth/test/back", TK)[0] == 401)

    st, j, hs = post("/api/auth/test/switch?person=" + tp, AK); ck3 = jar(hs)
    C.add("switch: Ann back into her test person", st == 200 and who("brain-session=%s" % ck3.get("brain-session", "")) == tp, (st, j))
    C.add("switch: Bob into Ann's test person -> 404", post("/api/auth/test/switch?person=" + tp, BK)[0] == 404)
    C.add("switch: Ann into a real person (Bob) -> 404", post("/api/auth/test/switch?person=" + pb, AK)[0] == 404)
    C.add("switch: Ann into the operator -> 404", post("/api/auth/test/switch?person=" + op, AK)[0] == 404)
    C.add("switch: a malformed id -> 400", post("/api/auth/test/switch?person=nope", AK)[0] == 400)
    st, j, hs = post("/api/auth/test/new", BK); tb = j.get("person") if isinstance(j, dict) else None
    C.add("switch: Ann into Bob's test person -> 404", tb and post("/api/auth/test/switch?person=" + tb, AK)[0] == 404, (st, j))
    C.add("two test people of two owners are two people", tb not in (None, tp))
    st, j, hs = post("/api/auth/test/new", AK); tp2 = j.get("person") if isinstance(j, dict) else None
    C.add("new again: a second, different test person for Ann", st == 201 and tp2 not in (None, tp), (st, j))

    # the id recomputes from the owner: a test-account fact copied onto a real person does not make it enterable
    C.add("derivation: tp is test_id(operator, Ann, n) and no other owner's", tf and accounts_for_tests.test_id(op, pa, tf[0]["body"]["n"]) == tp
          and accounts_for_tests.test_id(op, pb, tf[0]["body"]["n"]) != tp)

    # sign-out inside a test account ends the owner's stash too; a test session ends with its owner's session; at most 5
    st, j, hs = post("/api/auth/test/switch?person=" + tp, AK); ckin = jar(hs)
    INK = "brain-session=%s; brain-owner=%s" % (ckin.get("brain-session", ""), ckin.get("brain-owner", ""))
    st, j, hs = post("/api/auth/signout", INK); out = jar(hs)
    C.add("sign-out inside a test account: both cookies cleared", st == 200 and out.get("brain-session") == "" and out.get("brain-owner") == "", (st, out))
    C.add("sign-out inside a test account: the stashed owner session cannot be used to go back -> 401", post("/api/auth/test/back", INK)[0] == 401)
    C.add("sign-out inside a test account: Ann's own session is ended too -> 401", req("GET", "/v1/whoami", {"Cookie": AK})[0] == 401)
    A = signed_in("ann.%s@gmail.com" % RUN, "g-ann-" + RUN); AK = "brain-session=%s" % A
    st, j, hs = post("/api/auth/test/switch?person=" + tp, AK); TIN = "brain-session=%s" % jar(hs).get("brain-session", "")
    C.add("owner bound: inside again after a fresh sign-in", st == 200 and who(TIN) == tp, (st, j))
    post("/api/auth/signout", AK)
    C.add("owner bound: Ann signs out elsewhere, her test session ends -> 401", req("GET", "/v1/whoami", {"Cookie": TIN})[0] == 401)
    Z = signed_in("zed.%s@gmail.com" % RUN, "g-zed-" + RUN); ZK = "brain-session=%s" % Z
    made = [post("/api/auth/test/new", ZK)[0] for _ in range(6)]
    C.add("cap: five test accounts, the sixth refused -> 429", made == [201] * 5 + [429], made)
    # eight makes at once cannot pass the cap (count and claim under one per-owner lock)
    Y = signed_in("yuri.%s@gmail.com" % RUN, "g-yuri-" + RUN); YK = "brain-session=%s" % Y; par = []
    ths = [threading.Thread(target=lambda: par.append(post("/api/auth/test/new", YK)[0])) for _ in range(8)]
    for t in ths: t.start()
    for t in ths: t.join(60)
    py = who(YK)
    with psycopg.connect(os.environ["BRAIN_SU_DSN"]) as dbc:
        nlive = dbc.execute("SELECT count(*) FROM fact WHERE source = 'signin' AND by = node AND body->>'kind' = 'test-account' AND body->>'owner' = %s", (py,)).fetchone()[0]
    C.add("cap under parallel makes: exactly five made, the other three refused 429, five live", sorted(par) == [201] * 5 + [429] * 3 and nlive == 5, (sorted(par), nlive))
    A = signed_in("ann.%s@gmail.com" % RUN, "g-ann-" + RUN); AK = "brain-session=%s" % A
    st, j, hs = post("/api/auth/test/new", AK); tp2 = j.get("person") if isinstance(j, dict) else None

    # (E1) over HTTP: an erase ends the sign-in cookie at once, and the same Google account signs up again as a new, empty person
    st, j, _ = erase_as(tp2, "brain-session=%s" % jar(hs).get("brain-session", ""))
    C.add("erase: Ann's second test person erases itself (its own signature, its cookie)", st == 200, (st, j))
    C.add("erase: Ann cannot switch into an erased test person -> 404", post("/api/auth/test/switch?person=" + tp2, AK)[0] == 404)
    C.add("erase: the erased test person's cookie is refused -> 401", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % jar(hs).get("brain-session", "")})[0] == 401)
    E = signed_in("eve.%s@gmail.com" % RUN, "g-eve-" + RUN); EK = "brain-session=%s" % E; pe = who(EK)
    st, j, _ = req("POST", "/v1/node", {"Cookie": EK, "Content-Type": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"},
                   json.dumps({"body": {"kind": "Note", "text": "eve's note " + RUN}}))
    C.add("erase setup: Eve signed in and wrote a note", isinstance(pe, str) and st == 201, (pe, st, j))
    st, j, _ = erase_as(pe, EK)
    C.add("erase: Eve erases her account", st == 200, (st, j))
    C.add("erase: Eve's still-unexpired cookie is refused at once -> 401", req("GET", "/v1/whoami", {"Cookie": EK})[0] == 401)
    E2 = signed_in("eve.%s@gmail.com" % RUN, "g-eve-" + RUN); E2K = "brain-session=%s" % (E2 or "")
    pe2 = who(E2K)
    C.add("re-sign-up: the same Google account signs in again as a new person", isinstance(pe2, str) and pe2 != pe, (pe, pe2))
    st, w, _ = req("GET", "/v1/whoami", {"Cookie": E2K})
    C.add("re-sign-up: the new account is empty (no note of the old one in its space)",
          st == 200 and not any("eve's note" in json.dumps(x) for x in w.get("space", [])), (st, w.get("space") if isinstance(w, dict) else w))
    C.add("re-sign-up: the new id is the erased one's next generation", pe2 == admit.after_erase.__globals__["uuid"].uuid5(config.PERSON_NS, "%s#2" % pe).__str__())

    # ---- "back" from inside a test account, as a browser sends its cookies (observed 29 Nov on a live deployment: new 201, back 401 3 min later) --
    class Jar:
        """a browser's cookie order (RFC 6265 5.3 step 11.3, 5.4): a re-set cookie keeps its first creation's place, a new one goes last;
        Max-Age=0 removes it"""
        def __init__(s): s.c = {}
        def put(s, k, v): s.c[k] = v                                     # dict order = creation order; a re-set keeps its place
        def take(s, hs):
            for k, v in hs:
                if k.lower() != "set-cookie": continue
                nv, attrs = v.split(";", 1)[0], v.lower()
                n, _, val = nv.partition("=")
                if "max-age=0" in attrs.replace(" ", ""): s.c.pop(n, None)
                else: s.put(n, val)
        def header(s): return "; ".join(k if v is None else "%s=%s" % (k, v) for k, v in s.c.items())   # None: a bare word
    def jreq(jar, m, path, write=True):
        h = {"Cookie": jar.header(), "Content-Length": "0"}
        if write: h.update({"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
        st, j, hs = req(m, path, h); jar.take(hs); return st, j
    for name, other in (("a sibling app's JSON cookie", 'vexa_pref={"theme":"dark"}'), ("a cookie with a space", "theme=dark mode"),
                        ("a quoted cookie", 'q="x'), ("a bare word", "nokey")):
        k = name.split()[-2]
        B_ = signed_in("back-%s.%s@gmail.com" % (k, RUN), "g-back-%s-%s" % (k, RUN)); J = Jar(); J.put("brain-session", B_)
        on, _, ov = other.partition("="); J.put(on, ov if "=" in other else None)
        pb_ = who("brain-session=" + B_)
        st, j = jreq(J, "POST", "/api/auth/test/new")
        reads = [jreq(J, "GET", p_, write=False)[0] for p_ in ("/panel", "/v1/whoami", "/v1/whoami", "/v1/whoami")]
        st_b, j_b = jreq(J, "POST", "/api/auth/test/back")
        C.add("back (%s set before new): new 201, reads inside, then back 200 as the owner, the stash cleared" % name,
              st == 201 and reads[1:] == [200, 200, 200] and st_b == 200 and isinstance(j_b, dict) and j_b.get("person") == pb_
              and J.c.get("brain-session") == B_ and "brain-owner" not in J.c, (st, reads, st_b, j_b))
    J = Jar(); B_ = signed_in("back-dead.%s@gmail.com" % RUN, "g-back-dead-" + RUN); J.put("brain-session", B_)
    jreq(J, "POST", "/api/auth/test/new"); J.c["brain-owner"] = "not-a-seal"
    st_b, j_b = jreq(J, "POST", "/api/auth/test/back")
    C.add("back with no live owner stash: 401, and both cookies are dropped (never stuck inside)", st_b == 401 and not J.c.get("brain-session")
          and "brain-owner" not in J.c, (st_b, J.c))

    # ---- a test person for a subagent (a token) and a one-time enter link, from the owner's own session -----------------
    def v1(m, path, cookie=None, bearer=None, body=None, origin=True):
        h = {"Content-Type": "application/json"}
        if cookie: h["Cookie"] = cookie
        if bearer: h["Authorization"] = "Bearer " + bearer
        if origin: h.update({"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
        return req(m, path, h, json.dumps(body) if body is not None else ("{}" if m == "POST" else None))

    def mcp_call(bearer, name, args=None):
        st, j, _ = req("POST", "/mcp", {"Content-Type": "application/json", "Accept": "application/json", "Authorization": "Bearer " + bearer},
                       json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}))
        r = (j or {}).get("result") or {} if isinstance(j, dict) else {}
        return st, r.get("isError"), r.get("structuredContent")

    P = signed_in("pam.%s@gmail.com" % RUN, "g-pam-" + RUN); PK = "brain-session=%s" % P; pp = who(PK)
    Q = signed_in("quin.%s@gmail.com" % RUN, "g-quin-" + RUN); QK = "brain-session=%s" % Q
    st, j, _ = v1("POST", "/v1/test-account", PK)
    tp5, tt = (j.get("person"), j.get("token")) if isinstance(j, dict) else (None, None)
    C.add("v1 new: 201, a test person and a test token", st == 201 and isinstance(tp5, str) and isinstance(tt, str) and tt.startswith("vxa."), (st, j))
    C.add("v1 new: the token lives at most the owner's session and at most 1 h", isinstance(j.get("expires"), int)
          and j["expires"] <= int(time.time()) + 3600 + 5, j.get("expires"))
    pay = base64.urlsafe_b64decode(tt[4:].split(".")[0] + "===").decode(errors="replace")
    C.add("the token shows no owner address, hd or Google subject: o holds ids only", "pam." not in pay and "g-pam-" not in pay
          and "@" not in pay and set(json.loads(pay).get("o", {})) <= {"k", "p", "s", "g", "m", "x"}, pay[:200])
    C.add("v1 new: the same id rule as the cookie door", tp5 == accounts_for_tests.test_id(op, pp, (signin_fact := [f["body"] for f in req("GET", "/v1/node/" + tp5,
          {"Cookie": PK})[1].get("facts", []) if isinstance(f.get("body"), dict) and f["body"].get("kind") == "test-account"])[0]["n"]), signin_fact)
    st, e, w = mcp_call(tt, "whoami")
    C.add("test token on /mcp: whoami is the test person", st == 200 and not e and isinstance(w, dict) and w.get("caller") == tp5, (st, e, w))
    C.add("whoami is unchanged: no test field (the panel reads the test-account fact)", isinstance(w, dict) and "test" not in w, w)
    st, e, w = mcp_call(tt, "put_node", {"body": {"kind": "Note", "text": "sandbox " + RUN}})
    C.add("test token: writes as the test person (its own budget)", st == 200 and not e and isinstance(w, dict) and w.get("id"), (st, e, w))
    st, j2, _ = req("GET", "/v1/node/" + (w or {}).get("id", "x"), {"Cookie": QK})
    C.add("test token: what it writes is not Quin's to see (404)", st == 404, st)
    r_ = mcp_call(tt, "test_account_new")
    C.add("test token: no further test people (403)", r_[1] is True and "403" in json.dumps(r_[2]) or "own sign-in" in json.dumps(r_[2]), r_)
    C.add("test token: no enter link (403)", mcp_call(tt, "test_account_enter", {"person": tp5})[1] is True)
    C.add("test token on /v1: no test people (403)", v1("POST", "/v1/test-account", bearer=tt, origin=False)[0] == 403)
    C.add("test token on /v1: no list (403)", v1("GET", "/v1/test-accounts", bearer=tt, origin=False)[0] == 403)
    C.add("v1 new: without this site's Origin -> 403", v1("POST", "/v1/test-account", PK, origin=False)[0] == 403)
    C.add("v1 new: no credential -> 401", v1("POST", "/v1/test-account")[0] == 401)
    C.add("v1 new: a forged vxa token -> 401", v1("POST", "/v1/test-account", bearer="vxa.x.y", origin=False)[0] == 401)
    st, j, hs = post("/api/auth/test/switch?person=" + tp5, PK); INSIDE = "brain-session=%s" % jar(hs).get("brain-session", "")
    C.add("inside a test account (its cookie): no test people -> 403", v1("POST", "/v1/test-account", INSIDE)[0] == 403)
    st, j, _ = v1("GET", "/v1/test-accounts", PK)
    C.add("v1 list: Pam's live test people", st == 200 and [a["person"] for a in j.get("accounts", [])] == [tp5], (st, j))
    C.add("v1 list: Quin has none", v1("GET", "/v1/test-accounts", QK)[1].get("accounts") == [])
    st, j, _ = v1("POST", "/v1/test-account", PK, body={"person": tp5})
    C.add("v1 new with person: a fresh token for her own test person, no new person", st == 201 and j.get("person") == tp5 and j.get("token") not in (None, tt)
          and len(v1("GET", "/v1/test-accounts", PK)[1].get("accounts", [])) == 1, (st, j))
    C.add("v1 new with person: Quin cannot get a token for Pam's test person (404)", v1("POST", "/v1/test-account", QK, body={"person": tp5})[0] == 404)
    C.add("v1 new with person: nor for a real person (404)", v1("POST", "/v1/test-account", PK, body={"person": pp})[0] == 404)

    # the enter link
    st, j, _ = v1("POST", "/v1/test-account/%s/enter" % tp5, PK)
    url = j.get("url", "") if isinstance(j, dict) else ""
    C.add("enter: a link on this site, about 2 minutes", st == 200 and url.startswith(ORIGIN + "/api/auth/test/enter?t=") and j["expires"] <= time.time() + 125, (st, j))
    C.add("enter: Quin gets no link for Pam's test person (404)", v1("POST", "/v1/test-account/%s/enter" % tp5, QK)[0] == 404)
    lp = url[len(ORIGIN):]
    st, page, hs = req("GET", lp)
    C.add("enter GET (no cookie, any browser): this site's page with one press, nothing set", st == 200 and "<form method=post>" in str(page) and not jar(hs), (st, str(page)[:80]))
    C.add("enter POST without this site's Origin -> 403", post(lp, PK, origin=False)[0] == 403)
    C.add("enter POST in a browser with no session -> 403", post(lp, "")[0] == 403)
    C.add("enter POST in Quin's browser -> 403", post(lp, QK)[0] == 403)
    st, j, hs = post(lp, PK); ck = jar(hs)
    C.add("enter POST in Pam's browser: 303 to the panel", st == 303 and dict(hs).get("Location") == ORIGIN + "/panel", (st, dict(hs).get("Location")))
    C.add("enter: the browser is inside the test person, Pam's session stashed (as switch)", who("brain-session=%s" % ck.get("brain-session", "")) == tp5
          and ck.get("brain-owner") == P, ck)
    C.add("enter: a second use -> 410", post(lp, PK)[0] == 410)
    C.add("enter: GET after use -> 410", req("GET", lp)[0] == 410)
    C.add("enter: a link not of this site -> 403", post("/api/auth/test/enter?t=abc.def", PK)[0] == 403)
    cfg_ = config.configure({k: v for k, v in env.items()})
    old = sealed_values.seal(accounts_for_tests.k_enter(cfg_), {"g": cfg_["gen"], "o": pp, "p": tp5, "n": "x", "x": int(time.time()) - 1, "j": "old"})
    C.add("enter: an expired link -> 410", post("/api/auth/test/enter?t=" + old, PK)[0] == 410)
    sess = sealed_values.seal(cfg_["k_session"], {"g": cfg_["gen"], "o": pp, "p": tp5, "n": "x", "x": int(time.time()) + 60, "j": "k"})
    C.add("enter: a seal made with the session key is not a link (own key) -> 403", post("/api/auth/test/enter?t=" + sess, PK)[0] == 403)
    st, j, _ = v1("POST", "/v1/test-account/%s/enter" % tp5, PK); lp2 = j.get("url", "")[len(ORIGIN):]
    inside = "brain-session=%s; brain-owner=%s" % (ck.get("brain-session", ""), ck.get("brain-owner", ""))
    C.add("enter: from inside a test account, the stashed owner session redeems it", post(lp2, inside)[0] == 303)

    # the token ends with its owner's credential, and with its test person
    C.add("owner bound: the test token works before", mcp_call(tt, "whoami")[0] == 200)
    post("/api/auth/signout", PK)
    C.add("owner bound: Pam signs out, the test token made from that session -> 401", mcp_call(tt, "whoami")[0] == 401)
    P = signed_in("pam.%s@gmail.com" % RUN, "g-pam-" + RUN); PK = "brain-session=%s" % P
    st, j, _ = v1("POST", "/v1/test-account", PK, body={"person": tp5}); tt2 = j.get("token")
    C.add("after a fresh sign-in: a new token for the same test person works", st == 201 and mcp_call(tt2, "whoami")[2].get("caller") == tp5, (st, j))
    st, j, hs = post("/api/auth/test/switch?person=" + tp5, PK)
    st, j, _ = erase_as(tp5, "brain-session=%s" % jar(hs).get("brain-session", ""))
    C.add("erase: the test person erases itself", st == 200, (st, j))
    C.add("erase: its test token -> 401 at once", mcp_call(tt2, "whoami")[0] == 401)
    C.add("erase: no longer listed", v1("GET", "/v1/test-accounts", PK)[1].get("accounts") == [])
    C.add("cap shared: Zed (5 by the cookie door) gets none from /v1 -> 429", v1("POST", "/v1/test-account", ZK)[0] == 429)

    # a release (a new BRAIN_SESSION_EPOCH) ends every session, and every test token made from one, even one whose
    # sign-out this process never saw (REVOKED starts empty); the MCP generation is unchanged, so only the owner's g refuses it
    st, j, _ = v1("POST", "/v1/test-account", AK)
    tt9 = j.get("token") if isinstance(j, dict) else None
    st9 = mcp_call(tt9, "whoami")[0] if tt9 else None
    C.add("release: before, Ann's session-born test token works", st == 201 and st9 == 200, (st, j, st9))
    proc.terminate(); proc.wait(5)
    proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=dict(env, BRAIN_SESSION_EPOCH="t2"),
                            stdout=open(os.path.join(TMP, "api.log"), "a"), stderr=subprocess.STDOUT)
    for _ in range(150):
        try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
        except OSError: time.sleep(0.1)
    C.add("release: after a new session epoch Ann's session is ended -> 401", req("GET", "/v1/whoami", {"Cookie": AK})[0] == 401)
    C.add("release: and her session-born test token is ended with it -> 401", mcp_call(tt9, "whoami")[0] == 401)

    # what a new account gets (step 1a, connections.new_account): a test person gets each declared entry in its own account group,
    # with the rights the entry names, and no Grant (its connect is slice C). The broker on (a loopback port nothing answers), the
    # operator's settings declaring two entries and a first Grant; settings are read at start, so the API starts again after.
    OPT = {"Authorization": "Bearer " + caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 3600), "Content-Type": "application/json"}
    def opnode(key, body):
        nid = keys.key_id(op, key); st, n, _ = req("GET", "/v1/node/" + nid, OPT)
        st, j, _ = (req("POST", "/v1/node", OPT, json.dumps({"key": key, "body": body})) if st == 404
                    else req("PUT", "/v1/node/" + nid, OPT, json.dumps({"rev": n["rev"], "body": body})))
        assert st in (200, 201), (key, st, j)
        return nid
    # a test person made BEFORE the declaration:
    # entering it again must write its entries, as every real sign-in does (sandbox roll)
    OLD = signed_in("olde.%s@gmail.com" % RUN, "g-olde-" + RUN); OLDK = "brain-session=%s" % OLD
    st, j, _ = post("/api/auth/test/new", OLDK); tpold = j.get("person") if isinstance(j, dict) else None
    C.add("1a old: a test person made while nothing is declared", st == 201 and tpold, (st, j))
    SETK = keys.key_id(op, "operator:settings"); st, s0, _ = req("GET", "/v1/node/" + SETK, OPT)
    b0 = s0.get("body") if st == 200 else None
    b0 = json.loads(b0) if isinstance(b0, str) else dict(b0 or {"kind": "Settings"})
    MGK = "testacct-meetings:group"; opnode(MGK, {"kind": "Group", "name": "Some meetings"})
    BRK = opnode("testacct-broker:identity", {"kind": "Person", "name": "broker stand-in"})
    AUTO = opnode("testacct-auto:identity", {"kind": "Identity", "name": "automation stand-in"})
    DECL = {"entries": [{"key": "meetings", "body": {"kind": "Collection", "name": "Meetings"}, "rights": [{"group": MGK, "kind": "change"}]},
                        {"key": "transcripts", "body": {"kind": "Collection", "name": "Transcripts"}, "rights": [{"group": MGK, "kind": "see"}]}]}
    opnode("operator:settings", dict(b0, values=dict(b0.get("values") or {}, new_account=DECL,
           first_grant={"connection": "vexa-meetings", "automation": AUTO, "days": 30}, broker_identity=BRK)))
    # as production's seeded settings node: "all" sees it (server.settings reads it as "all"; a node made here fresh has no such grant,
    # and then step 1a finds no declaration and writes nothing, which the checks below must catch, not pass)
    st, j, _ = req("POST", "/v1/link", OPT, json.dumps({"src": "00000000-0000-0000-0000-000000000001", "dst": SETK, "kind": "see"}))
    C.add("1a setup: the settings node is seen by «all», as a seeded one", st in (200, 201), (st, j))
    KH, KS = os.path.join(TMP, "h.key"), os.path.join(TMP, "s.key")
    open(KH, "w").write(os.urandom(32).hex()); open(KS, "w").write(os.urandom(32).hex())
    proc.terminate(); proc.wait(5)
    proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=dict(env, BRAIN_SESSION_EPOCH="t2", BRAIN_BROKER="http://127.0.0.1:%d" % free(),
                            BRAIN_BROKER_HUMAN_KEY_FILE=KH, BRAIN_BROKER_SENSORS_KEY_FILE=KS), stdout=open(os.path.join(TMP, "api.log"), "a"), stderr=subprocess.STDOUT)
    for _ in range(150):
        try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
        except OSError: time.sleep(0.1)
    try:
        R = signed_in("rae.%s@gmail.com" % RUN, "g-rae-" + RUN); RK = "brain-session=%s" % R; pr = who(RK)
        rg = keys.key_id(pr, "account-group:" + pr)
        C.add("1a setup: a real sign-up gets its entries and its Grant (the declaration is live)",
              [req("GET", "/v1/node/" + keys.space_key_id(rg, k), {"Cookie": RK})[0] for k in ("meetings", "transcripts")] == [200, 200]
              and req("GET", "/v1/node/" + keys.key_id(pr, "grant:vexa-meetings:" + AUTO), {"Cookie": RK})[0] == 200)
        for door_name, mk in (("cookie door", lambda: post("/api/auth/test/new", RK)), ("/v1", lambda: v1("POST", "/v1/test-account", RK))):
            st, j, hs = mk(); tpx = j.get("person") if isinstance(j, dict) else None
            st2, j2, hs2 = post("/api/auth/test/switch?person=%s" % tpx, RK); TX = "brain-session=%s" % jar(hs2).get("brain-session", "")
            g = keys.key_id(tpx, "account-group:" + tpx)
            got = {k: req("GET", "/v1/node/" + keys.space_key_id(g, k), {"Cookie": TX}) for k in ("meetings", "transcripts")}
            C.add("1a (%s): the test person's account group holds each declared entry (meetings, transcripts)" % door_name,
                  st == 201 and len(got) == len(DECL["entries"]) > 0 and all(r[0] == 200 and json.loads(r[1]["body"]).get("kind") == "Collection" for r in got.values()), (st, {k: r[0] for k, r in got.items()}))
            grants = {x["holder"]: x["kind"] for x in got["meetings"][1].get("grants", [])} if got["meetings"][0] == 200 else {}
            C.add("1a (%s): with the rights the entry names (change for the declared group)" % door_name, grants.get(keys.key_id(op, MGK)) == "change", grants)
            gr = keys.key_id(tpx, "grant:vexa-meetings:" + AUTO)
            with psycopg.connect(os.environ["BRAIN_SU_DSN"]) as dbc:
                ng = dbc.execute("SELECT count(*) FROM node WHERE id = %s OR (by = %s AND body LIKE '%%\"Grant\"%%')", (gr, tpx)).fetchone()[0]
            C.add("1a (%s): and no Grant (its connect is slice C)" % door_name, ng == 0, ng)
        gold = keys.key_id(tpold, "account-group:" + tpold)
        st, j, hs = post("/api/auth/test/switch?person=%s" % tpold, OLDK); TO = "brain-session=%s" % jar(hs).get("brain-session", "")
        got = {k: req("GET", "/v1/node/" + keys.space_key_id(gold, k), {"Cookie": TO})[0] for k in ("meetings", "transcripts")}
        C.add("1a old: switching into a test person made before the declaration writes its entries", st == 200 and got == {"meetings": 200, "transcripts": 200}, (st, got))
        st, j, hs = post("/api/auth/test/switch?person=%s" % tpold, OLDK)
        C.add("1a old: a second switch writes nothing new and still enters", st == 200, (st, j))
        # the one-press delete: owner only, own test person only
        C.add("delete: a GET -> 405", req("GET", "/api/auth/test/delete?person=" + tpold, {"Cookie": OLDK})[0] == 405)
        C.add("delete: a malformed id -> 400", post("/api/auth/test/delete?person=nope", OLDK)[0] == 400)
        C.add("delete: someone else (Rae) deleting Olde's test person -> 404", post("/api/auth/test/delete?person=" + tpold, RK)[0] == 404)
        C.add("delete: a real person (Rae) -> 404", post("/api/auth/test/delete?person=" + pr, OLDK)[0] == 404)
        C.add("delete: the operator -> 404", post("/api/auth/test/delete?person=" + op, OLDK)[0] == 404)
        C.add("delete: from inside a test account (its own session) -> 401", post("/api/auth/test/delete?person=" + tpold, TO)[0] == 401)
        C.add("delete: before, the test person's session works", who(TO) == tpold)
        st, j, _ = post("/api/auth/test/delete?person=" + tpold, OLDK)
        C.add("delete: Olde deletes her own test person in one press -> 200 with the erase receipt", st == 200 and j.get("deleted") is True and (j.get("receipt") or {}).get("op") == "erase", (st, j))
        C.add("delete: its session ends at once -> 401", req("GET", "/v1/whoami", {"Cookie": TO})[0] == 401)
        C.add("delete: no longer listed", tpold not in [x.get("person") for x in (v1("GET", "/v1/test-accounts", OLDK)[1] or {}).get("accounts", [])])
        C.add("delete: a second delete -> 404", post("/api/auth/test/delete?person=" + tpold, OLDK)[0] == 404)
        C.add("delete: Rae is still Rae", who(RK) == pr)
    finally:
        opnode("operator:settings", b0)                                  # the stand's settings as they were
finally:
    proc.terminate(); proc.wait(5)
C.done("test accounts")
