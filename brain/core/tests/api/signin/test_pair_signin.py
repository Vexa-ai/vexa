"""sign in with a code (the sign-in: /api/auth/instance, /api/auth/pair/*, the approve door): the pure checks, then the
whole flow over HTTP against a brain-api this file starts itself, with a stand-in identity provider on loopback (switched on in env below).
  BRAIN_DSN="host=127.0.0.1 port=<stand pg> dbname=brain user=core_app password=spike" BRAIN_SIGNER_KEY=results/api-keys/signer.key \
  BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python <this file>
Needs a stand database (core/api/stand-up.sh db). Without BRAIN_DSN only the pure checks run (and it says so)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import pair
from core.api.signin import sealed_values
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import base64, http.client, http.server, json, os, re, socket, subprocess, sys, tempfile, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
try: import psycopg
except ImportError: psycopg = None

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")

# ---- 1. pure ----
C.add("norm: dashes, spaces, case", pair.pair_norm(" abcd-ef23 ") == "ABCDEF23")
C.add("norm: wrong length or characters -> None", pair.pair_norm("ABC") is None and pair.pair_norm("ABCD-EF2!") is None and pair.pair_norm(None) is None
      and pair.pair_norm("A" * 40) is None)
C.add("alphabet: no 0 O 1 I", not set("01OI") & set(pair.PAIR_ALPHABET) and len(set(pair.PAIR_ALPHABET)) == 32)

if not os.environ.get("BRAIN_DSN"):
    print("no BRAIN_DSN: the HTTP flow did not run (pure checks only; not a pass of the flow)")
    C.done("pair-signin (offline)")

# ---- 2. the flow over HTTP ----
TMP = tempfile.mkdtemp(prefix="pair-chk-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-chk\n")
op = keys.fid(1)


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


GPORT, APORT = free(), free()
ORIGIN = "http://127.0.0.1:%d" % APORT
CID = "cid.apps.googleusercontent.com"
NEXT = []


class FakeIdp(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"]))
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GPORT), FakeIdp).serve_forever, daemon=True).start()
env = dict(os.environ, API_PORT=str(APORT), BRAIN_OPERATOR=op, BRAIN_GOOGLE_CLIENT_ID=CID, BRAIN_GOOGLE_SECRET_FILE=SECRET,
           BRAIN_GOOGLE_ALLOW="operator@example.com,ana@example.com,bea@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0")
KEYF = os.path.join(TMP, "session.key"); open(KEYF, "wb").write(os.urandom(32))
env.update(BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="pair-chk")   # one key for every replica, as production
env.pop("DEV_MOCK_SIGNIN", None)
env.update(BRAIN_OPEN_SIGNIN="1", BRAIN_PERSON_KEYS=TMP + "/persons")   # an open sign-in (check 6); the erase key (check 11)
proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=open(os.path.join(TMP, "api.log"), "w"), stderr=subprocess.STDOUT)
for _ in range(100):
    try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
    except OSError: time.sleep(0.1)


def req(m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=15)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for k, v in hs if k.lower() == "set-cookie"}
def setc(hs): return [v for k, v in hs if k.lower() == "set-cookie"]


def signed_in(who, sub, q="", whole=False):
    st, _, hs = req("GET", "/api/auth/signin/google" + q)
    loc = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit([v for k, v in hs if k.lower() == "location"][0]).query))
    NEXT[:] = [{"iss": "https://accounts.google.com", "aud": CID, "sub": sub, "email": who, "email_verified": True, "hd": "example.com",
                "nonce": loc["nonce"], "exp": int(time.time()) + 600}]
    _, _, hs2 = req("GET", "/api/auth/callback/google?state=%s&code=c" % urllib.parse.quote(loc["state"]), {"Cookie": "brain-signin=" + jar(hs)["brain-signin"]})
    return jar(hs2) if whole else jar(hs2).get("brain-session")


W = {"Content-Type": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


def start(xff="203.0.113.7", add=None, ck=None):
    st, j, hs = req("POST", "/api/auth/pair/start", dict(W, **{"User-Agent": UA, "X-Forwarded-For": xff}, **({"Cookie": "brain-attach=" + ck} if ck else {})),
                    json.dumps(dict({"next": "/panel/x?y=1"}, **({"attach": True} if add else {}))))
    return st, j, jar(hs).get("brain-pair"), hs


def up2():
    """a second brain-api on the same database: the second replica"""
    port = free()
    p = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=dict(env, API_PORT=str(port)), stdout=open(os.path.join(TMP, "api2.log"), "w"), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p, port


def req2(port, m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15); c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); c.close()
    try: return r.status, json.loads(b)
    except ValueError: return r.status, b


proc2 = None
try:
    st, j, _ = req("GET", "/api/auth/instance")
    C.add("instance: pair on, approve door on this origin, link sign-in off", st == 200 and j.get("pair") is True and j.get("pair_approve") == ORIGIN + "/panel/approve"
          and j.get("email_link") is False, (st, j))
    C.add("instance: POST -> 405", req("POST", "/api/auth/instance", dict(W, **{"Content-Length": "0"}))[0] == 405)
    with psycopg.connect(os.environ["BRAIN_DSN"].replace("user=core_app", "user=spike")) as db:
        n0 = db.execute("SELECT count(*) FROM fact").fetchone()[0]
    st, j, pc, hs = start()
    with psycopg.connect(os.environ["BRAIN_DSN"].replace("user=core_app", "user=spike")) as db:
        n1 = db.execute("SELECT count(*) FROM fact").fetchone()[0]
    C.add("start: a code XXXX-XXXX and its expiry in 5 minutes", st == 200 and re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", j.get("code") or "")
          and abs(j["expires_at"] - time.time() - 300) < 5, (st, j))
    C.add("start: writes nothing", n1 == n0, (n0, n1))
    C.add("start: the new browser's cookie is HttpOnly, Strict, 300 s", any(v.startswith("brain-pair=") and "HttpOnly" in v and "SameSite=Strict" in v and "Max-Age=300" in v for v in setc(hs)))
    C.add("start: another site's Origin -> 403", req("POST", "/api/auth/pair/start", dict(W, Origin="https://evil.example"), "{}")[0] == 403)
    code = j["code"]
    PW = {"Cookie": "brain-pair=" + pc}
    st, j, _ = req("GET", "/api/auth/pair/wait", PW)
    C.add("wait: pending before approval", st == 200 and j == {"status": "pending"}, j)
    C.add("wait: no cookie -> expired", req("GET", "/api/auth/pair/wait")[1] == {"status": "expired"})
    C.add("wait: a forged cookie -> expired", req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + pc[:-3] + "AAA"})[1] == {"status": "expired"})
    st, j, _ = req("POST", "/api/auth/pair/look", W, json.dumps({"code": code}))
    C.add("look: not signed in -> 401 not_authenticated", st == 401 and j.get("error") == "not_authenticated", (st, j))
    ana = signed_in("ana@example.com", "g-ana")
    AW = dict(W, Cookie="brain-session=" + ana)
    st, j, _ = req("POST", "/api/auth/pair/look", AW, json.dumps({"code": code.lower().replace("-", " ")}))
    C.add("look: the code, ana, 12 hours, not approved; nothing claimed about the browser", st == 200 and j.get("code") == code and j.get("account") == "ana@example.com"
          and j.get("browser") is None and j.get("same_network") is None and j.get("approved") is False and j.get("lasts_hours") == 12, (st, j))
    C.add("look: not a code -> 404 not_found", req("POST", "/api/auth/pair/look", AW, json.dumps({"code": "ZZZ"}))[1] == {"error": "not_found"})
    C.add("look: another site's Origin -> 403", req("POST", "/api/auth/pair/look", dict(AW, Origin="https://evil.example"), json.dumps({"code": code}))[0] == 403)
    st, j, _ = req("POST", "/api/auth/pair/approve", AW, json.dumps({"code": code}))
    C.add("approve: by ana -> her own sign-in name", st == 200 and j == {"account": "ana@example.com"}, (st, j))
    st, j, _ = req("POST", "/api/auth/pair/approve", AW, json.dumps({"code": code}))
    C.add("approve: twice -> 409 already_approved", st == 409 and j.get("error") == "already_approved", (st, j))
    proc2, P2 = up2()
    st, j = req2(P2, "GET", "/api/auth/pair/wait", PW)
    C.add("wait on the other replica: approved, to where it was", st == 200 and j.get("status") == "approved" and j.get("url") == ORIGIN + "/panel/x?y=1", (st, j))
    C.add("wait: once only, on either replica", req("GET", "/api/auth/pair/wait", PW)[1] == {"status": "expired"} and req2(P2, "GET", "/api/auth/pair/wait", PW)[1] == {"status": "expired"})
    # a second code, taken on this replica, to read the cookie
    st, j, pcb, _ = start(); req("POST", "/api/auth/pair/approve", AW, json.dumps({"code": j["code"]}))
    st, j, hs = req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + pcb})
    paired = jar(hs).get("brain-session")
    C.add("wait: a session cookie (Strict), the pair cookie dropped", j.get("status") == "approved" and paired
          and any(v.startswith("brain-session=") and "SameSite=Strict" in v for v in setc(hs)) and jar(hs).get("brain-pair") == "", j)
    PK = {"Cookie": "brain-session=" + (paired or "")}
    st, j, _ = req("GET", "/v1/whoami", PK); st2, j2, _ = req("GET", "/v1/whoami", {"Cookie": "brain-session=" + ana})
    C.add("paired: /v1/whoami is ana", st == 200 and st2 == 200 and j.get("caller") == j2.get("caller") and j.get("caller") != op, (st, j.get("caller"), j2.get("caller")))
    st, j, _ = req("POST", "/api/auth/test/new", dict(W, **PK), "")
    C.add("paired: no person made", st in (401, 403), (st, j))
    st, j, _ = req("POST", "/v1/test-account", dict(W, **PK), "{}")
    C.add("paired: gets no key", st in (401, 403, 503), (st, j))
    st, j, pc2, _ = start()
    st, j, _ = req("POST", "/api/auth/pair/approve", dict(W, **PK), json.dumps({"code": j["code"]}))
    C.add("a paired browser cannot approve another code -> 403 paired_browser", st == 403 and j.get("error") == "paired_browser", (st, j))
    # an approval made before a code existed signs nothing in (a typo is not a standing grant)
    cfgT = config.configure(env)
    req("POST", "/api/auth/pair/approve", AW, json.dumps({"code": "WXYZ-2345"}))
    later = sealed_values.seal(pair.k_pair(cfgT), {"g": cfgT["gen"], "h": pair.pair_hash(cfgT, "WXYZ2345"), "w": "w", "x": int(time.time()) + 400, "n": "/panel"})
    C.add("wait: an approval older than the code's own life -> expired, no session", req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + later})[1] == {"status": "expired"})
    # the operator, through the form with no script
    dm = signed_in("operator@example.com", "g-operator")
    st, j, pc3, _ = start(); code3 = j["code"]
    PH = {"Cookie": "brain-session=" + dm, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/x-www-form-urlencoded"}
    st, html, hs = req("GET", "/panel/approve?code=" + code3.replace("-", ""), {"Cookie": "brain-session=" + dm})
    C.add("form: GET, never filled from the link, no script, frames refused, its own Origin kept",
          st == 200 and isinstance(html, str) and code3 not in html and "<script" not in html and any(k.lower() == "x-frame-options" for k, v in hs)
          and ("Referrer-Policy", "same-origin") in hs)
    st, html, _ = req("GET", "/panel/approve")
    C.add("form: not signed in -> offers the sign-in, back to the form", st == 200 and "Sign in here first" in html and "callbackUrl=%2Fpanel%2Fapprove" in html, html[:300] if isinstance(html, str) else html)
    st, html, _ = req("POST", "/panel/approve", PH, urllib.parse.urlencode({"step": "look", "code": code3}))
    C.add("form: look shows the code, who signs in and the warning", st == 200 and "pair-confirm" in html and code3 in html and "operator@example.com" in html
          and "cannot see that browser" in html, html[:400] if isinstance(html, str) else html)
    C.add("form: more than 8 fields -> 400, not 500", req("POST", "/panel/approve", PH, "&".join("f%d=1" % i for i in range(12)))[0] == 400)
    st, html, _ = req("POST", "/panel/approve", dict(PH, Origin="https://evil.example"), urllib.parse.urlencode({"step": "approve", "code": code3}))
    C.add("form: approve from another site -> 403", st == 403)
    st, html, _ = req("POST", "/panel/approve", PH, urllib.parse.urlencode({"step": "approve", "code": code3}))
    C.add("form: approve -> approved", st == 200 and "pair-approved" in html, html[:400] if isinstance(html, str) else html)
    st, j, hs = req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + pc3})
    st, w, _ = req("GET", "/v1/whoami", {"Cookie": "brain-session=" + (jar(hs).get("brain-session") or "")})
    C.add("form-approved browser is the operator", j.get("status") == "approved" and st == 200 and w.get("caller") == op, (j, st, w))
    # the approver signs out on THIS replica: the paired session stops on the OTHER one too
    C.add("before sign-out: the paired session works on the other replica", req2(P2, "GET", "/v1/whoami", PK)[0] == 200)
    req("POST", "/api/auth/signout", dict(W, Cookie="brain-session=" + ana))
    C.add("approver signs out: the paired session stops here", req("GET", "/v1/whoami", PK)[0] == 401)
    time.sleep(pair.PAIR_REVOKE_TTL + 1)
    C.add("approver signs out: and on the other replica within %d s" % pair.PAIR_REVOKE_TTL, req2(P2, "GET", "/v1/whoami", PK)[0] == 401)
    # ---- one person, several sign-ins (checks 1-12); the operator reads what a sign-in wrote through GET /v1/node ----
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as SER
    OB = {"Authorization": "Bearer " + caller_tokens.issue(client.key(), op, 600)}
    R, BEA = os.urandom(4).hex(), "bea@example.com"
    PAIRS = keys.key_id(op, pair.PAIR_KEY)
    def got(nid, q=""): return req("GET", "/v1/node/" + nid + q, OB)
    def body(j):
        b = (j if isinstance(j, dict) else {}).get("body")
        return json.loads(b) if isinstance(b, str) else (b or {})
    def newest(nid):
        st_, j_, _ = got(nid, "?facts_limit=1")
        return ((j_.get("facts") or [{}])[0] if st_ == 200 else {})
    def kb(sub): return credentials.credential_key(config.ISS[0], sub)
    def rec(k): return keys.key_id(op, credentials.CREDENTIAL + k)
    def own(who_, sub): return admit.person_of(cfgT, who_, sub, op)
    def me(sess): return req("GET", "/v1/whoami", {"Cookie": "brain-session=" + (sess or "")})[1].get("caller")
    def adding(who_, sub):
        """browser W, signed in at the issuer as (who_, sub) to add it: its code's answer and its pair cookie"""
        st_, j_, pc_, _ = start(add=True, ck=signed_in(who_, sub, "?attach=1", True).get("brain-attach"))
        return j_, pc_
    def press(sess, code, step="approve"): return req("POST", "/api/auth/pair/" + step, dict(W, Cookie="brain-session=" + sess), json.dumps({"code": code}))
    PA_, B1 = "g-c17-p" + R, "g-c17-b" + R
    ps = signed_in("ana@example.com", PA_); PID = me(ps)
    n0 = newest(PAIRS).get("id")
    ck = signed_in(BEA, B1, "?attach=1", True)
    C.add("c17 1: the attach callback gives a sealed proof and no session, and writes nothing: no node at B's own id, none at identity:B, no record, no new fact on signin:pairs",
          bool(ck.get("brain-attach")) and not ck.get("brain-session") and got(own(BEA, B1))[0] == 404 and got(keys.key_id(op, "identity:" + own(BEA, B1)))[0] == 404
          and got(rec(kb(B1)))[0] == 404 and newest(PAIRS).get("id") == n0, ck)
    st, j, pc, _ = start(add=True, ck=ck.get("brain-attach")); code = j.get("code")
    w0 = newest(PAIRS).get("body") or {}
    C.add("c17 2: W's code is for an add (attach true); its attach-start fact has no @ in its text", st == 200 and j.get("attach") is True
          and w0.get("kind") == "attach-start" and "@" not in json.dumps(w0), (st, j, w0))
    st, lk, _ = press(ps, code, "look")
    C.add("c17 3: P's look: attach is B's, lasts_hours null", st == 200 and lk.get("attach") == BEA and lk.get("lasts_hours") is None, (st, lk))
    st, ap, _ = press(ps, code)
    st, wj, hs = req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + pc})
    ws = jar(hs).get("brain-session"); d = sealed_values.unseal(cfgT["k_session"], ws or "") or {}
    C.add("c17 3: approved; W's session has no pp, names P and B's record", wj.get("status") == "approved" and d.get("p") == PID and not d.get("pp")
          and d.get("k") == kb(B1), (ap, wj, d))
    s3 = signed_in(BEA, B1)
    C.add("c17 4: a plain sign-in as B, in a third browser: its session names P", PID and me(s3) == PID, (me(s3), PID))
    B5 = "g-c17-q" + R; signed_in(BEA, B5); n5 = newest(PAIRS).get("id")
    c5 = signed_in(BEA, B5, "?attach=1", True)
    C.add("c17 5: B a person already: the attach callback refuses, nothing written", not c5.get("brain-attach") and not c5.get("brain-session")
          and got(rec(kb(B5)))[0] == 404 and newest(PAIRS).get("id") == n5, c5)
    j6, _ = adding(BEA, "g-c17-r" + R)
    C.add("c17 6: the operator approving -> 403 attach_operator", press(dm, j6["code"], "look")[:2] == (403, {"error": "attach_operator"}))
    jo, _ = adding("bo@example.org", "g-c17-o" + R)
    C.add("c17 6: an open B and an allow-list P -> 403 attach_kind", press(ps, jo["code"], "look")[:2] == (403, {"error": "attach_kind"}))
    old = sealed_values.seal(cfgT["k_session"], dict(sealed_values.unseal(cfgT["k_session"], ps), x=int(time.time()) + cfgT["seconds"] - 660))
    C.add("c17 6: P's session sealed 11 minutes ago -> 403 fresh_required", press(old, j6["code"], "look")[:2] == (403, {"error": "fresh_required"}))
    # (a paired browser: 403 paired_browser, main's check above; pair_approver refuses it before any code is read)
    B7 = "g-c17-s" + R; j7, pc7 = adding(BEA, B7); press(ps, j7["code"])
    t7 = sealed_values.unseal(pair.k_pair(cfgT), pc7) or {}; t7["a"] = dict(t7.get("a") or {}, k="0" * 64)
    C.add("c17 7: a code's cookie with another k than its approval -> expired, no record",
          req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + sealed_values.seal(pair.k_pair(cfgT), t7)})[1] == {"status": "expired"}
          and got(rec("0" * 64))[0] == 404 and got(rec(kb(B7)))[0] == 404)
    B8 = "g-c17-t" + R; p2 = signed_in("ana@example.com", "g-c17-p2" + R); P2ID = me(p2)
    a1, a2 = adding(BEA, B8), adding(BEA, B8); press(ps, a1[0]["code"]); press(p2, a2[0]["code"])
    EX = ThreadPoolExecutor(2); fs = [EX.submit(req, "GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + a[1]}) for a in (a1, a2)]
    st8 = sorted(f.result()[1].get("status") for f in fs)
    C.add("c17 8: two codes for one B, approved by P1 and P2 at once: one record; the other wait answers expired",
          st8 == ["approved", "expired"] and body(got(rec(kb(B8)))[1]).get("person") in (PID, P2ID), (st8, got(rec(kb(B8)))[:2]))
    PS = {"Cookie": "brain-session=" + ps}
    pb0 = body(req("GET", "/v1/node/" + PID, PS)[1])
    for x, y in (("ana@example.com", PA_), (BEA, B1), ("ana@example.com", PA_), (BEA, B1)): signed_in(x, y)
    vf = [f for f in (got(keys.key_id(op, "identity:" + PID), "?facts_limit=50")[1].get("facts") or []) if f.get("source") == "signin"]
    C.add("c17 9: A, B, A, B: identity:P has 2 facts of source signin (the core's own records not counted), one per k; P's Person node is as A left it",
          len(vf) == 2 and {(f.get("body") or {}).get("k") for f in vf} == {kb(PA_), kb(B1)} and body(req("GET", "/v1/node/" + PID, PS)[1]) == pb0, vf)
    rj = got(rec(kb(B1)))[1]
    st = req("PUT", "/v1/node/" + rec(kb(B1)), dict(OB, **{"Content-Type": "application/json"}), json.dumps({"rev": rj.get("rev"), "set": {"ended": True}}))[0]
    time.sleep(pair.PAIR_REVOKE_TTL + 1)
    s10 = signed_in(BEA, B1)
    C.add("c17 10: the operator sets ended: within 16 s W's session answers 401; B's next plain sign-in is a new person, not P",
          st == 200 and req("GET", "/v1/whoami", {"Cookie": "brain-session=" + (ws or "")})[0] == 401 and me(s10) not in (None, PID), (st, me(s10)))
    p11 = signed_in("ana@example.com", "g-c17-e" + R); P11, B11 = me(p11), "g-c17-f" + R
    j11, pc11 = adding(BEA, B11); press(p11, j11["code"]); req("GET", "/api/auth/pair/wait", {"Cookie": "brain-pair=" + pc11})
    was = me(signed_in(BEA, B11))
    ke = Ed25519PrivateKey.generate(); os.makedirs(TMP + "/persons", exist_ok=True)
    open(TMP + "/persons/" + P11 + ".pub", "wb").write(ke.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    ct = json.dumps({"v": 1, "act": "erase", "who": P11, "nonce": R, "exp": int(time.time()) + 600})
    st = req("POST", "/v1/erase", {"Authorization": "Bearer " + caller_tokens.issue(client.key(), P11, 600), "Content-Type": "application/json"},
             json.dumps({"content": ct, "signer": P11, "sig": base64.urlsafe_b64encode(ke.sign(ct.encode())).rstrip(b"=").decode()}))[0]
    s11 = me(signed_in(BEA, B11))
    C.add("c17 11: P erased: B's record is ignored at once; B's next sign-in starts as a new person", was == P11 and st == 200 and s11 not in (None, P11), (was, st, s11))
    B12 = "g-c17-h" + R
    st = req("POST", "/v1/node", {"Authorization": "Bearer " + caller_tokens.issue(client.key(), P2ID, 600), "Content-Type": "application/json"},
             json.dumps({"key": credentials.CREDENTIAL + kb(B12), "body": {"kind": "Credential", "person": P2ID, "m": "a", "via": "c17", "at": "c17"}}))[0]
    s12 = me(signed_in(BEA, B12))
    C.add("c17 12: a record at that key written by a person, not the operator, is never read: B signs in as its own person", st == 201 and s12 not in (None, P2ID), (st, s12))
    # limit: starts per caller (the socket here; X-Forwarded-For is not trusted)
    sts = [start("192.0.2.%d" % i)[0] for i in range(25)]
    C.add("start: at most 20 a minute per caller, X-Forwarded-For ignored", sts.count(200) <= 20 and sts[-1] == 429, sts)
finally:
    proc.terminate(); proc.wait(5)
    if proc2: proc2.terminate(); proc2.wait(5)
C.done("pair-signin")
