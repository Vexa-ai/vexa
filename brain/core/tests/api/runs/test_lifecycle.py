"""the removal cases that need the real sign-in and doors (the as-built evidence doc,
brain node 6f681363-3c40-8b48-8133-9f5d28cb03eb), over HTTP against a brain-api this file starts itself with open sign-in and a stand-in
identity provider on loopback (switched on in env below), as the doors' own stand check does.
  BRAIN_DSN="host=127.0.0.1 port=<stand pg> dbname=brain user=core_app password=spike" BRAIN_SU_DSN="... user=spike password=spike" \
  BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python <this file>
Needs a stand database (core/api/stand-up.sh db, then seed: the operator's Limits record); its fixture's root (fid(1)) is the operator.
  F2 (-delete half)   a person that put a setup on itself: the one-press delete records the delete first
                         (the sign-in), then core_erase_self is refused and the door answers 503 (the sign-in);
  F3                     after a real sign-up and the person's own erase, identity:<person> with the verified login, and
                         the node cap record, stay (the sign-in);
  F6                     an owner who erases themselves strands their people: no one can enter or delete them;
  F7                     a node a sealed automation put (the worker) can be removed by no one: its identity signs nothing
                         (the server) and nobody else may change it.
Each check states what I1/I2/I3 require; expected to FAIL today. A check that passes is a case that did not reproduce."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys as records_keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import base64, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time, urllib.parse, uuid
import psycopg

C = client.Checks(); numbers = {}
HERE = os.path.join(BRAIN, "core", "api")
op = records_keys.fid(1)
TMP = tempfile.mkdtemp(prefix="lc-api-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-chk\n")
KEY = os.path.join(TMP, "session.key"); open(KEY, "wb").write(os.urandom(32))
RUN = uuid.uuid4().hex[:8]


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
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=30)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def jar(hs):
    return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for k, v in hs if k.lower() == "set-cookie"}


def signed_in(login, sub):
    st, _, hs = req("GET", "/api/auth/signin/google")
    loc = urllib.parse.urlsplit([v for k, v in hs if k.lower() == "location"][0]); q = dict(urllib.parse.parse_qsl(loc.query))
    NEXT[:] = [{"iss": "https://accounts.google.com", "aud": CID, "sub": sub, "email": login, "email_verified": True,
                "nonce": q["nonce"], "exp": int(time.time()) + 600, "name": "Owner " + sub}]
    s, _, hs2 = req("GET", "/api/auth/callback/google?state=%s&code=c0de" % urllib.parse.quote(q["state"]), {"Cookie": "brain-signin=" + jar(hs)["brain-signin"]})
    return jar(hs2).get("brain-session")


def post(path, cookie, body=None):
    h = {"Cookie": cookie, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
    if body is None: h["Content-Length"] = "0"
    else: h["Content-Type"] = "application/json"; body = json.dumps(body)
    return req("POST", path, h, body)


def erase_as(person, cookie):
    """the person's own signed erase, sent with their sign-in cookie (a person key registered for them in the stand-in registry)"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as SER
    k = Ed25519PrivateKey.generate()
    open(os.path.join(TMP, "persons", person + ".pub"), "wb").write(k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    content = json.dumps({"v": 1, "act": "erase", "who": person, "nonce": uuid.uuid4().hex, "exp": int(time.time()) + 600})
    sig = base64.urlsafe_b64encode(k.sign(content.encode())).rstrip(b"=").decode()
    return post("/v1/erase", cookie, {"content": content, "signer": person, "sig": sig})


def who(cookie):
    st, j, _ = req("GET", "/v1/whoami", {"Cookie": cookie})
    return j.get("caller") if st == 200 and isinstance(j, dict) else (st, j)


def db(sql, p=None):
    with psycopg.connect(os.environ["BRAIN_SU_DSN"]) as c:
        return c.execute(sql, p).fetchall()


def is_erased(p): return db("SELECT count(*) FROM fact WHERE node = %s AND source = 'erase' AND body->>'op' = 'erase'", (p,))[0][0] > 0


try:
    # ---------- F2, the-delete half: a person that put a setup on itself
    A = signed_in("ann.%s@example.org" % RUN, "g-ann-" + RUN); AK = "brain-session=%s" % A; pa = who(AK)
    st, j, hs = post("/api/auth/test/new", AK); tp = j.get("person") if isinstance(j, dict) else None
    TK = "brain-session=%s" % jar(hs).get("brain-session", "")
    C.add("setup: Ann signed in and made a person; inside, whoami is that person", isinstance(pa, str) and st == 201 and who(TK) == tp, (pa, st, j))
    st, j, _ = post("/v1/batch", TK, {"ops": [{"op": "node", "as": "s", "body": {"kind": "Setup", "name": "lc tools", "version": 1}},
                                              {"op": "link", "src": tp, "dst": "s", "kind": 110}]})
    C.add("setup: the person puts a setup on itself (how a tool is made: the tool examples file, L58-65)", st == 200, (st, j))
    st_del, j, _ = post("/api/auth/test/delete?person=" + tp, AK); st = st_del
    C.add("F2 (delete): the owner's one-press delete of that person succeeds", st == 200 and isinstance(j, dict) and j.get("deleted") is True,
          "expected 200 deleted, actual %s %s" % (st, j))
    rec = db("SELECT count(*) FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' = 'test-account-deleted' AND body->>'person' = %s", (pa, tp))[0][0]
    er = is_erased(tp)
    C.add("F2 (delete): no delete is recorded for a person that was not erased (no half-delete)", er or rec == 0,
          "expected 0 false records, actual %d delete record(s) on the owner while the person erased=%s" % (rec, er))
    st, j, _ = req("GET", "/v1/test-accounts", {"Cookie": AK})
    listed = tp in [x.get("person") for x in (j or {}).get("accounts", [])] if isinstance(j, dict) else None
    numbers["f2_acct_delete"] = {"delete_status": st_del, "false_records": rec, "erased": er, "still_listed": listed}

    # ---------- F3: a real sign-up, then the person's own erase
    login = "eve.%s@example.org" % RUN
    E = signed_in(login, "g-eve-" + RUN); EK = "brain-session=%s" % E; pe = who(EK)
    keys = {"identity": "identity:" + pe, "node-budget": "node-budget:" + pe} if isinstance(pe, str) else {}
    idn = {k: records_keys.key_id(op, v) for k, v in keys.items()}           # the ids signin.py writes them at (the operator's keys)
    there0 = {k: db("SELECT count(*) FROM node WHERE id = %s", (n,))[0][0] for k, n in idn.items()}
    C.add("setup: Eve signed up; the operator's two records about her were written", isinstance(pe, str) and all(there0.values()) and there0 != {}, there0)
    st, j, _ = erase_as(pe, EK)
    C.add("setup: Eve erases herself", st == 200, (st, j))
    left = sorted(k for k, n in idn.items() if db("SELECT count(*) FROM node WHERE id = %s", (n,))[0][0])
    naming = db("SELECT id::text, left(body, 60) FROM node WHERE id <> %s AND body LIKE %s", (pe, "%" + pe + "%"))
    kept = db("SELECT count(*) FROM fact WHERE body::text LIKE %s", ("%" + login + "%",))[0][0]
    C.add("F3: the operator's records about the erased person are gone (both keys above)", left == [], "expected 0 of 2 left, actual %d left: %s" % (len(left), left))
    C.add("F3: no node still names the erased person", naming == [], "expected 0, actual %d: %s" % (len(naming), naming))
    C.add("F3: the erased person's verified login is not kept", kept == 0, "expected 0 facts, actual %d" % kept)
    numbers["f3"] = {"records_left": left, "nodes_naming": len(naming), "facts_with_login": kept}

    # ---------- F6: an owner who erases themselves
    O = signed_in("olde.%s@example.org" % RUN, "g-olde-" + RUN); OK = "brain-session=%s" % O; po = who(OK)
    st, j, hs = post("/api/auth/test/new", OK); to = j.get("person") if isinstance(j, dict) else None
    C.add("setup: Olde signed in and made a person", isinstance(po, str) and st == 201 and to, (po, st, j))
    held0 = db("SELECT count(*) FROM link WHERE src = %s AND kind = 3 AND until IS NULL", (to,))[0][0]
    st, j, _ = erase_as(po, OK)
    C.add("setup: Olde erases herself", st == 200, (st, j))
    live = db("SELECT count(*) FROM node WHERE id = %s", (to,))[0][0] == 1 and not is_erased(to)
    held = db("SELECT count(*) FROM link WHERE src = %s AND kind = 3 AND until IS NULL", (to,))[0][0]
    grp = db("SELECT count(*) FROM link WHERE src = %s AND kind = 1", (to,))[0][0]
    st_d, _, _ = post("/api/auth/test/delete?person=" + to, OK)
    C.add("F6: the erased owner's person is erased with her, or can still be deleted (I1)", not live or st_d == 200,
          "expected erased (or a working delete), actual live=%s with %d lasting change link(s) and %d membership(s); the owner's delete answers %s"
          % (live, held, grp, st_d))
    numbers["f6"] = {"acct_person_live": live, "change_links_held": held, "memberships": grp, "owner_delete": st_d, "before": held0}

    # ---------- F7: a node a sealed automation put. The state put_copies leaves (worker.py:1264-1265: a target only run_as may change,
    # in no collection), written here as the worker's act() writes it: core_app with the sealed identity as the caller (SETUP).
    SI = records_keys.key_id(op, "automation-identity:lc-f7-" + RUN)
    with psycopg.connect(os.environ["BRAIN_DSN"]) as c:
        c.execute("SELECT set_config('core.caller', %s, true)", (SI,))
        c.execute("SELECT core_node_self(%s)", (json.dumps({"kind": "Identity", "sealed": True, "automation": "lc-f7-" + RUN}),))
        T7 = c.execute("SELECT core_node_new(%s)::text", (json.dumps({"kind": "Thing", "text": "put by a sealed automation"}),)).fetchone()[0]
    bear = lambda who: {"Authorization": "Bearer " + client.token(who), "Content-Type": "application/json"}
    def tried(*a):
        st, j, _ = req(*a); return st, (j.get("error") if isinstance(j, dict) else str(j))[:90]
    tries = {
        "the sealed identity's own bearer": tried("GET", "/v1/whoami", bear(SI)),
        "the sealed identity's erase": tried("POST", "/v1/erase", bear(SI), json.dumps({"content": "{}", "signer": SI, "sig": "x"})),
        "the operator claims change on it": tried("POST", "/v1/link", bear(op), json.dumps({"src": op, "dst": T7, "kind": "change"})),
        "the operator edits it": tried("PUT", "/v1/node/" + T7, bear(op), json.dumps({"body": {"kind": "Thing"}, "rev": 1})),
    }
    there = db("SELECT count(*) FROM node WHERE id = %s", (T7,))[0][0]
    C.add("F7: someone can remove a node a sealed automation put, or take it over to remove it (I1)", any(t[0] in (200, 201) for t in tries.values()),
          "expected one door to accept, actual every door refused %s; the node is there: %s" % (tries, bool(there)))
    numbers["f7"] = {"tries": tries, "node_there": there}
finally:
    proc.terminate()
    try: proc.wait(10)
    except Exception: proc.kill()

print(json.dumps({"numbers": numbers}, default=str))
C.done("F2 delete, F3, F6, F7")
