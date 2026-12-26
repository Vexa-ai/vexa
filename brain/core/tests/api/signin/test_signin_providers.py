"""Several sign-in providers side by side (BRAIN_SIGNIN_PROVIDERS: provider.added, signin.every): two added ones
beside the declared one, and none, where every answer and stored value is the declared one's alone. Offline: no database, no brain-api;
a stand-in server module and a fake token door on loopback.
  python3 core/tests/api/signin/test_signin_providers.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import press
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import owned_people
from core.api.signin import pair
from core.api.signin import pair_pages
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.signin import step_up
from core.api.signin import accounts_for_tests
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, contextlib, http.client, http.server, io, json, os, socket, sys, tempfile, threading, time, urllib.parse, uuid

C = client.Checks()
OP = "018bcfe5-6801-7382-8dcc-509a6f75849b"
WRITES, INVITES, RECORDS = [], {"addresses": [], "subjects": []}, {}


class Rows:
    """what a transaction reads: the invite list and the sign-in records; no person has a node yet"""
    def __init__(s, caller): s.row = None
    def execute(s, sql, args=()):
        k = args[0] if args else None
        s.row = (json.dumps(dict(INVITES, kind="Invites")), OP) if k == sid("signin:invited") else (json.dumps(RECORDS[k]), OP) if k in RECORDS else \
            (True,) if "core_operator_member" in sql else None
        return s
    def fetchone(s): return s.row
    def fetchall(s): return []


def sid(k): return str(uuid.uuid5(uuid.NAMESPACE_URL, k))


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class Existing(Exception): pass
    class seedkeys:
        OPERATOR = OP
        sid = staticmethod(sid)
        @staticmethod
        def key_id(p, k): return sid(p + k)
    class AGENT: limited = None
    NODE_BUDGET = "nodes"
    @staticmethod
    def erased(p): return False
    @staticmethod
    def op_writer(by): return by == OP
    @staticmethod
    def write(caller, ops, **kw): WRITES.append((caller, ops)); return [{}]
    @staticmethod
    @contextlib.contextmanager
    def tx(caller): yield Rows(caller)


stand_in(FakeServer)
TMP = tempfile.mkdtemp(prefix="providers-test-")


def secret(name):
    f = os.path.join(TMP, name)
    with open(f, "w") as o: o.write("value-of-%s\n" % name)
    return f


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


ORIGIN = "http://127.0.0.1:%d" % free()
CID = "declared-client"
BASE = {"BRAIN_GOOGLE_CLIENT_ID": CID, "BRAIN_GOOGLE_SECRET_FILE": secret("declared"), "BRAIN_GOOGLE_ALLOW": "ana@own.example", "BRAIN_GOOGLE_HD": "own.example",
        "PANEL_ORIGIN": ORIGIN}
ACME = {"id": "acme", "name": "Acme ID", "issuer": "https://id.acme.example", "auth_url": "https://id.acme.example/authorize",
        "token_url": "https://id.acme.example/token", "client_id": "acme-client", "secret_file": secret("acme"), "domains": ["acme.example"], "domain_claim": "org"}
BETA = {"id": "beta", "name": "Beta", "issuer": "https://beta.example/realm", "auth_url": "https://beta.example/realm/auth",
        "token_url": "https://beta.example/realm/token", "client_id": "beta-client", "secret_file": secret("beta")}


def conf(env, *ps):
    try: return config.configure(dict(env, **({"BRAIN_SIGNIN_PROVIDERS": json.dumps(ps)} if ps else {})))
    except SystemExit as x: return "refused: " + str(x)


class H:
    def __init__(s, method, target, cookie=None, origin=None):
        s.command, s.path, s.close_connection = method, target, False
        raw = "".join("%s: %s\r\n" % kv for kv in (("Cookie", cookie), ("Origin", origin)) if kv[1]) + "\r\n"
        s.headers = http.client.parse_headers(io.BytesIO(raw.encode())); s.rfile, s.out = io.BytesIO(b""), None
    def send(s, status, body=None, raw=None, ctype=None, headers=None): s.out = (status, body if raw is None else raw, headers or [])


def call(method, target, cookie=None):
    h = H(method, target, cookie); u = urllib.parse.urlsplit(target)
    session.answer(h, method, u.path, urllib.parse.parse_qs(u.query, keep_blank_values=True))
    return h.out


def hget(hs, name): return [v for k, v in hs if k.lower() == name.lower()]
def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}


# ---- a fake token door: it answers the claims given, and keeps what it was sent -------------------------------------------------------
NEXT, SEEN = [], []


class Door(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        SEEN.append((s.path, dict(urllib.parse.parse_qsl(s.rfile.read(int(s.headers["Content-Length"])).decode()))))
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(NEXT.pop(0)).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


TPORT = free()
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", TPORT), Door).serve_forever, daemon=True).start()


def wired(cfg):
    """the settings with every token door on the fake one, each at its own path"""
    cfg["token_url"] = "http://127.0.0.1:%d/google" % TPORT
    for i, v in cfg["added"].items(): v["token_url"] = "http://127.0.0.1:%d/%s" % (TPORT, i)
    return cfg


WHO = {"google": {"iss": "https://accounts.google.com", "aud": CID, "sub": "42", "email": "ana@own.example", "hd": "own.example"},
       "acme": {"iss": ACME["issuer"], "aud": "acme-client", "sub": "42", "email": "ana@acme.example", "org": "acme.example"},
       "beta": {"iss": BETA["issuer"], "aud": "beta-client", "sub": "42", "email": "ana@home.example"}}


def begin(cfg, pid, more=""):
    config.CFG = cfg
    st, body, hs = call("GET", "/api/auth/signin/%s%s" % (pid, more))
    if st != 302: return None, body
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(hget(hs, "Location")[0]).query)), jar(hs)[cfg["state_cookie"]]


def finish(cfg, pid, q, ck, **kw):
    """-> (status, page or body, the session's sealed fields, the raw cookie, codes exchanged)"""
    c = dict({"email_verified": True, "nonce": q["nonce"], "exp": int(time.time()) + 600}, **WHO[pid]); c.update(kw)
    NEXT[:] = [{k: v for k, v in c.items() if v is not None}]; n = len(SEEN)
    admit.RATE.clear()
    st, body, hs = call("GET", "/api/auth/callback/%s?state=%s&code=c0de" % (pid, q["state"]), "%s=%s" % (cfg["state_cookie"], ck))
    raw = jar(hs).get(cfg["session_cookie"])
    return st, body, sealed_values.unseal(cfg["k_session"], raw or ""), raw, len(SEEN) - n


def flow(cfg, pid, **kw): return finish(cfg, pid, *begin(cfg, pid), **kw)


# ---- 1. none added: the declared provider alone, value for value -------------------------------------------------------------------------
one = wired(conf(BASE))
st, body, hs = (setattr(config, "CFG", one), call("GET", "/api/auth/providers"))[1]
C.add("none added: the list names the declared provider alone", list(body) == ["google"] and one["added"] == {}, body)
q, ck = begin(one, "google")
C.add("none added: the state seals the fields it had, in their order", list(sealed_values.unseal(one["k_state"], ck)) == ["g", "s", "v", "n", "cb", "t"])
st, _, s, raw, _ = finish(one, "google", q, ck)
C.add("none added: the session seals the fields it had, in their order", st == 302 and list(s) == ["g", "p", "e", "hd", "m", "x", "s"], s)
C.add("none added: the person's id is the subject's, as before", s["p"] == str(uuid.uuid5(config.PERSON_NS, OP + ":42")))
opened = wired(conf(dict(BASE, BRAIN_OPEN_SIGNIN="1")))
st, _, s, _, _ = flow(opened, "google", email="zoe@home.example", hd=None)
C.add("none added: an open person's session and id, as before", list(s) == ["g", "p", "e", "hd", "m", "x", "s", "u"]
      and s["p"] == str(uuid.uuid5(config.PERSON_NS, "open:%s:42" % OP)), s)
C.add("none added: owner_seal keeps the fields it had", list(owned_people.owner_seal("s", s)) == ["k", "p", "s", "g", "m", "x"])
C.add("none added: no other sign-in path is served", not any(config.added_path("/api/auth/%s/%s" % (d, x)) for d in ("signin", "callback") for x in ("acme", "google", "own")))
for empty in ("", " ", "[]"): C.add("an empty list adds nobody: %r" % empty, conf(dict(BASE, BRAIN_SIGNIN_PROVIDERS=empty))["added"] == {})

# ---- 2. two added beside it: each its own doors, client, secret, scope and person ---------------------------------------------------------
two = wired(conf(dict(BASE, BRAIN_OPEN_SIGNIN="1"), ACME, BETA))
config.CFG = two
st, body, _ = call("GET", "/api/auth/providers")
C.add("the list names all three, the declared one first", list(body) == ["google", "acme", "beta"] and body["acme"] == {"id": "acme", "name": "Acme ID", "type": "oauth",
      "signinUrl": ORIGIN + "/api/auth/signin/acme", "callbackUrl": ORIGIN + "/api/auth/callback/acme"}, body)
C.add("their paths are served", all(config.added_path("/api/auth/%s/%s" % (d, x)) for d in ("signin", "callback") for x in ("acme", "beta"))
      and not config.added_path("/api/auth/signin/gamma") and not config.added_path("/api/auth/signin/google"))
st, _, hs = call("GET", "/api/auth/signin/acme"); loc = hget(hs, "Location")[0]
C.add("acme: its own auth door, client and callback, PKCE S256, no domain hint", loc.startswith("https://id.acme.example/authorize?client_id=acme-client&") and
      "callback%2Facme" in loc and "code_challenge_method=S256" in loc and "hd=" not in loc, loc)
people = {}
for pid in ("google", "acme", "beta"):
    st, body, s, raw, hits = flow(two, pid)
    people[pid] = (s, raw)
    sent = SEEN[-1]
    C.add("%s signs in at its own token door, with its own client and secret" % pid, st == 302 and s and hits == 1 and sent[0] == "/" + pid
          and sent[1]["client_id"] == WHO[pid]["aud"] and sent[1]["client_secret"] == "value-of-%s" % pid.replace("google", "declared")
          and sent[1]["redirect_uri"] == ORIGIN + "/api/auth/callback/" + pid, (st, body, sent))
    C.add("%s: its session is live, for its person" % pid, session.session_value(two, raw) == s["p"])
C.add("one subject at three issuers is three people", len({s["p"] for s, _ in people.values()}) == 3)
C.add("an added provider's person is open, and its session names the provider", people["acme"][0]["m"] == "c" and people["acme"][0]["i"] == "acme https://id.acme.example"
      and "i" not in people["google"][0])
a, b = (flow(two, x, email="same@acme.example", org="acme.example")[2] for x in ("acme", "beta"))
C.add("one address at two issuers is two people", a["p"] != b["p"] and a["e"] == b["e"])
C.add("the same person comes back to the same id", flow(two, "acme", email="new@acme.example")[2]["p"] == people["acme"][0]["p"])
config.CFG = two
ids = [admit.open_id(OP, "42"), admit.person_of(two, "", "42", OP), admit.open_id(OP, "42", ACME["issuer"]), admit.open_id(OP, "42", BETA["issuer"]),
       admit.open_id(OP, ACME["issuer"] + " 42"), accounts_for_tests.test_id(OP, "x", "42"), admit.open_id(OP, "test:x:42", ACME["issuer"])]
C.add("no id of one issuer is another's, whatever the subject says", len(set(ids)) == len(ids), ids)

# ---- 3. what is refused: another provider's state, token, session -------------------------------------------------------------------------
for start, back in (("acme", "beta"), ("acme", "google"), ("google", "acme")):
    q, ck = begin(two, start)
    st, _, s, _, hits = finish(two, back, q, ck)
    C.add("a sign-in begun at %s does not end at %s (no code exchanged)" % (start, back), st == 403 and not s and hits == 0, st)
for name, kw in (("another issuer", {"iss": BETA["issuer"]}), ("the declared provider's issuer", {"iss": "https://accounts.google.com"}), ("another client", {"aud": "beta-client"}),
                 ("another nonce", {"nonce": "x"}), ("no nonce", {"nonce": None}), ("an expired token", {"exp": int(time.time()) - 61}), ("a subject too long", {"sub": "9" * 256}),
                 ("an address not verified", {"email_verified": None}), ("an address outside its domains", {"email": "ana@home.example"}),
                 ("an address in a subdomain", {"email": "ana@x.acme.example"}), ("no domain claim", {"org": None}), ("another domain in the claim", {"org": "home.example"})):
    st, body, s, _, _ = flow(two, "acme", **kw)
    C.add("acme refuses " + name, st == 403 and not s, (st, body))
st, body, s, _, _ = flow(two, "beta", email="ana@own.example")
C.add("no added provider without domains admits an address of our own domains", st == 403 and not s, body)
s, raw = people["acme"]
left = wired(conf(dict(BASE, BRAIN_OPEN_SIGNIN="1"), BETA)); moved = wired(conf(dict(BASE, BRAIN_OPEN_SIGNIN="1"), dict(ACME, issuer="https://other.example"), BETA))
for name, cfg in (("taken off the list", left), ("given another issuer", moved), ("the list empty", opened)):
    sealed = sealed_values.seal(cfg["k_session"], dict(s, g=cfg["gen"]))
    C.add("its session ends with its provider: " + name, session.session_value(cfg, sealed) is None)
sealed = lambda **kw: sealed_values.seal(two["k_session"], dict({k: v for k, v in s.items() if kw.get(k, 1) is not None}, **{k: v for k, v in kw.items() if v is not None}))
C.add("its session is the one read back", session.session_value(two, sealed()) == s["p"])
C.add("a session of an added provider is never an allow-list one", session.session_value(two, sealed(m="a", e="ana@own.example", hd="own.example")) is None)
narrow = wired(conf(BASE, dict(ACME, domains=["else.example"])))
C.add("its session ends when its domains change", session.session_value(narrow, sealed_values.seal(narrow["k_session"], dict(s, g=narrow["gen"]))) is None)

# ---- 4. nothing wider: no step-up, no joining, no word on an address ------------------------------------------------------------------------
q, ck = begin(two, "acme", "?elevate=1")
C.add("elevate=1 at an added provider is a plain sign-in", "prompt" not in q and "el" not in sealed_values.unseal(two["k_state"], ck))
st, _, got, _, _ = finish(two, "acme", q, ck, auth_time=int(time.time()))
C.add("... and gives no step-up", st == 302 and "el" not in got)
real = step_up.open_may_step_up; step_up.open_may_step_up = lambda *a: True
now = int(time.time()); stamp = dict(s, el=now + 300, x=now + two["seconds"])
C.add("a step-up stamp on an added provider's session does not hold", not step_up.elevated(stamp, s["p"]) and step_up.elevated({k: v for k, v in stamp.items() if k != "i"}, s["p"]))
step_up.open_may_step_up = real
q, body = begin(two, "acme", "?attach=1")
C.add("a sign-in of an added provider is not added to a person", q is None and b"cannot be added" in body, body)
INVITES["addresses"] = [s["e"]]
C.add("a person of an added provider approves no sign-in to add", not step_up.kind_ok(s, "c") and not step_up.kind_ok(s, "a")
      and step_up.kind_ok({k: v for k, v in s.items() if k != "i"}, "c"))
RECORDS[sid(credentials.CREDENTIAL + credentials.credential_key(ACME["issuer"], "42"))] = {"kind": "Credential", "person": people["google"][0]["p"], "m": "c"}
C.add("no record sends an added provider's sign-in to another person", flow(two, "acme")[2]["p"] == s["p"])
RECORDS.clear()
facts = lambda: [o["body"] for _, ops in WRITES for o in ops if o["op"] == "fact" and o["body"].get("kind") == "verified_email"]
WRITES.clear(); flow(two, "acme"); none = facts(); flow(two, "google")
C.add("the verified address others act on is the declared provider's word alone", none == [] and [f["email"] for f in facts()] == ["ana@own.example"], (none, facts()))

# ---- 5. the open sign-in modes and the domain rule ----------------------------------------------------------------------------------------
shut = wired(conf(BASE, ACME))
C.add("open sign-in off: a provider with domains still admits them", flow(shut, "acme")[0] == 302 and flow(shut, "google", email="zoe@home.example", hd=None)[0] == 403)
r = conf(BASE, BETA); C.add("open sign-in off: a provider with no domains refuses the start", isinstance(r, str) and "admits nobody" in r, r)
inv = wired(conf(dict(BASE, BRAIN_OPEN_SIGNIN="invited"), ACME, BETA))
INVITES.update(addresses=[], subjects=["42"])
C.add("invited: the declared provider's subject on the list lets in nobody of another issuer", flow(inv, "beta")[0] == 403 and flow(inv, "google", email="zoe@home.example", hd=None)[0] == 302)
INVITES["subjects"] = [BETA["issuer"] + " 42"]
st, _, s2, raw2, _ = flow(inv, "beta")
C.add("invited: a subject is listed with its issuer", st == 302 and flow(inv, "google", email="zoe@home.example", hd=None)[0] == 403)
INVITES["subjects"] = []
C.add("invited: off the list, the session ends", session.session_value(inv, raw2) is None)
C.add("invited: a provider's domains are its own admission", flow(inv, "acme")[0] == 302)

# ---- 6. what is made from a session keeps its provider ---------------------------------------------------------------------------------------
s, raw = people["acme"]; config.CFG = two
o = owned_people.owner_seal("s", s)
C.add("a test token's owner keeps the provider, and ends with it", o["i"] == s["i"] and owned_people.owner_bound(o) and (setattr(config, "CFG", left), not owned_people.owner_bound(dict(o, g=left["gen"])))[1])
config.CFG = two
t = {"x": int(time.time()) + 200}
sess, _ = pair.pair_session(two, t, {"d": {k: s[k] for k in ("p", "e", "hd", "m", "u", "i", "x", "g")}, "at": int(time.time()), "os": s["s"]}, None)
C.add("a browser signed in with a code keeps the provider", sess["i"] == s["i"] and sess["p"] == s["p"])
ds = calls.door_session(H("GET", "/x", "%s=%s" % (two["session_cookie"], raw)))
ck = press.bind({"cookie": "c", "k": b"k" * 32}, ds[:4], "vxc_1", False, ds[4])[1].split(";")[0].split("=", 1)[1]
bound = sealed_values.unseal(b"k" * 32, ck)
C.add("a connection's return keeps the provider, and is admitted only through it", bound["i"] == s["i"] and calls.opened_ok(two, bound) and not calls.opened_ok(left, bound)
      and not calls.opened_ok(opened, bound))
zoe = flow(two, "google", email="zoe@home.example", hd=None)[3]
ds = calls.door_session(H("GET", "/x", "%s=%s" % (two["session_cookie"], zoe)))
C.add("... an open person of the declared provider binds as before", ds[4] == ("42",), ds)
h = H("GET", "/panel/approve"); pair_pages.pair_html(two, h, "GET", {})
C.add("the approve page offers every provider", all(b"/api/auth/signin/%s?" % x in h.out[1] for x in (b"google", b"acme", b"beta")))
h = H("GET", "/panel/approve"); pair_pages.pair_html(one, h, "GET", {})
C.add("... and the declared one alone when none is added", h.out[1].count(b"Sign in with") == 1)

# ---- 7. the list: what refuses the start ------------------------------------------------------------------------------------------------------
for name, ps in (("two with one id", (ACME, dict(BETA, id="acme"))), ("the declared provider's id", (dict(ACME, id="google"),)), ("the id of another callback", (dict(ACME, id="own"),)),
                 ("two with one issuer", (ACME, dict(BETA, issuer=ACME["issuer"]))), ("two issuers apart by a slash or a capital", (ACME, dict(BETA, issuer="https://ID.acme.example/"))),
                 ("the declared provider's issuer", (dict(ACME, issuer="https://accounts.google.com"),)), ("an http issuer", (dict(ACME, issuer="http://id.acme.example"),)),
                 ("an http token door", (dict(ACME, token_url="http://id.acme.example/token"),)), ("an auth door with a query", (dict(ACME, auth_url="https://id.acme.example/a?b=c"),)),
                 ("no secret file", (dict(ACME, secret_file="/nonexistent/x"),)), ("a client secret in the list", (dict(ACME, client_secret="x"),)),
                 ("no client", ({k: v for k, v in ACME.items() if k != "client_id"},)), ("a wildcard domain", (dict(ACME, domains=["*.acme.example"]),)),
                 ("domains not a list", (dict(ACME, domains="acme.example"),)), ("a domain claim with no domains", (dict(ACME, domains=[]),)), ("markup in a name", (dict(ACME, name="<b>"),)),
                 ("a scope without openid", (dict(ACME, scope="email"),)), ("an id with a slash", (dict(ACME, id="a/b"),))):
    r = conf(dict(BASE, BRAIN_OPEN_SIGNIN="1"), *ps); C.add("start refused: " + name, isinstance(r, str) and "BRAIN_SIGNIN_PROVIDERS" in r, r)
for name, raw in (("not JSON", "{"), ("not a list", "{}")):
    r = conf(dict(BASE, BRAIN_SIGNIN_PROVIDERS=raw)); C.add("start refused: " + name, isinstance(r, str) and "BRAIN_SIGNIN_PROVIDERS" in r, r)
r = conf({"PANEL_ORIGIN": ORIGIN}, ACME); C.add("start refused: a list without the declared provider's client", isinstance(r, str) and "BRAIN_SIGNIN_PROVIDERS" in r, r)

# ---- 8. an empty allow-list and no domains of our own: only where sign-in is open by its setting ----------------------------------------------
bare = {k: v for k, v in BASE.items() if k not in ("BRAIN_GOOGLE_ALLOW", "BRAIN_GOOGLE_HD")}
for mode in (None, "", "0", "yes"):
    r = conf(dict(bare, **({} if mode is None else {"BRAIN_OPEN_SIGNIN": mode}))); C.add("empty lists refuse the start with open sign-in %r" % mode, isinstance(r, str), r)
r = conf(dict(BASE, BRAIN_GOOGLE_ALLOW="")); C.add("an empty allow-list alone refuses the start", isinstance(r, str) and "no one could sign in" in r, r)
for mode in ("1", "invited"):
    r = conf(dict(bare, BRAIN_OPEN_SIGNIN=mode)); C.add("empty lists start with open sign-in %r" % mode, isinstance(r, dict) and r["allow"] == r["hd"] == [], r)
r = conf(dict(bare, BRAIN_OPEN_SIGNIN="1", BRAIN_GOOGLE_ALLOW="ana@own.example")); C.add("an allowed address still needs its domain", isinstance(r, str), r)
free_for_all = wired(conf(dict(bare, BRAIN_OPEN_SIGNIN="1")))
st, _, s, _, _ = flow(free_for_all, "google")
C.add("... and everyone is an open person", st == 302 and s["m"] == "c", s)

if __name__ == "__main__":
    C.done("signin providers")
