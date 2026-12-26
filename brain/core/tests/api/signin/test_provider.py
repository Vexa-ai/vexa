"""The sign-in provider as data (signin/provider.py, shared/deploy/signin/<id>.json): goldens of the sign-in's behaviour, recorded on
the code before the provider was split out of it and required byte for byte after, then the declaration's own
refusals and a second, loopback declaration answering on its own /api/auth/callback/<id>. Offline: no database, no brain-api; a stand-in
server module and a fake token door on loopback.
  python3 core/tests/api/signin/test_provider.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.server import outside
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import new_account
from core.api.signin import provider
from core.api.signin import sealed_values
from core.api.signin import session
import secrets
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, http.client, http.server, io, json, os, socket, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, uuid

C = client.Checks()
OP = "018bcfe5-6801-7382-8dcc-509a6f75849b"     # a fixed operator id (the stand fixture's root)
WRITES = []


class FakeServer:
    """stands in for server.py: every write is kept and answered; every transaction fails (so nothing reads a record)"""
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class Existing(Exception): pass
    class seedkeys:
        OPERATOR = OP
        @staticmethod
        def sid(k): return str(uuid.uuid5(uuid.NAMESPACE_URL, k))
        @staticmethod
        def key_id(p, k): return str(uuid.uuid5(uuid.NAMESPACE_URL, p + k))
    NODE_BUDGET = "nodes"
    @staticmethod
    def erased(p): return False
    @staticmethod
    def op_writer(by): return False
    @staticmethod
    def write(caller, ops, **kw): WRITES.append((caller, ops)); return [{}]
    @staticmethod
    def tx(caller): raise RuntimeError("no database here")


stand_in(FakeServer)
TMP = tempfile.mkdtemp(prefix="provider-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
CID = "cid.apps.googleusercontent.com"
PROD = {"BRAIN_GOOGLE_CLIENT_ID": CID, "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_GOOGLE_ALLOW": "operator@example.com,ana@example.com",
        "BRAIN_GOOGLE_HD": "example.com", "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "PANEL_ORIGIN": "https://brain.example.com"}


def conf(env):
    try: return config.configure(env)
    except SystemExit as x: return "refused: " + str(x)


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


# ---- a request as server.H hands it to signin.answer ------------------------------------------------------------------------------
class H:
    def __init__(s, method, target, cookie=None, origin=None):
        s.command, s.path, s.close_connection = method, target, False
        raw = "".join("%s: %s\r\n" % kv for kv in (("Cookie", cookie), ("Origin", origin)) if kv[1]) + "\r\n"
        s.headers = http.client.parse_headers(io.BytesIO(raw.encode()))
        s.rfile, s.out = io.BytesIO(b""), None
    def send(s, status, body=None, raw=None, ctype=None, headers=None):
        s.out = (status, body if raw is None else raw, headers or [])


def call(method, target, cookie=None):
    h = H(method, target, cookie)
    u = urllib.parse.urlsplit(target)
    session.answer(h, method, u.path, urllib.parse.parse_qs(u.query, keep_blank_values=True))
    return h.out


def hget(hs, name): return [v for k, v in hs if k.lower() == name.lower()]
def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}


# ---- 1. goldens: the auth door's address for a fixed state, nonce and challenge ------------------------------------------------------
FIXED = ["STATE-fixed-0123456789abcdefghij", "VERIFIER-fixed-0123456789abcdefghijklmnopqrstuvwxyz0123456789ab", "NONCE-fixed-0123456"]


def fixed_start(cfg, target="/api/auth/signin/google"):
    real = secrets.token_urlsafe
    seq = list(FIXED); secrets.token_urlsafe = lambda n=None: seq.pop(0)
    try:
        config.CFG = cfg
        return call("GET", target)
    finally: secrets.token_urlsafe = real


GOLD_AUTH = ("https://accounts.google.com/o/oauth2/v2/auth?client_id=cid.apps.googleusercontent.com&redirect_uri=https%3A%2F%2Fbrain.example.com%2Fapi%2Fauth%2F"
             "callback%2Fgoogle&response_type=code&scope=openid+email+profile&state=STATE-fixed-0123456789abcdefghij&nonce=NONCE-fixed-0123456&"
             "code_challenge=xVcDp-PvHws9T5NufDq1V0LoZU0_MVUxTK6RhZQiMD0&code_challenge_method=S256&hd=example.com")
GOLD_AUTH_OPEN = GOLD_AUTH[:-len("&hd=example.com")]
pc = conf(PROD)
st, _, hs = fixed_start(pc)
C.add("golden: the auth door's address, one domain, open sign-in off: the domain hint", st == 302 and hget(hs, "Location") == [GOLD_AUTH], hget(hs, "Location"))
st, _, hs = fixed_start(conf(dict(PROD, BRAIN_OPEN_SIGNIN="1")))
C.add("golden: open sign-in on: no domain hint", st == 302 and hget(hs, "Location") == [GOLD_AUTH_OPEN], hget(hs, "Location"))
st, _, hs = fixed_start(conf(dict(PROD, BRAIN_GOOGLE_HD="example.com,example.net", BRAIN_GOOGLE_ALLOW="operator@example.com")))
C.add("golden: two domains: no domain hint", st == 302 and hget(hs, "Location") == [GOLD_AUTH_OPEN], hget(hs, "Location"))
st, _, hs = fixed_start(pc)
sc = sealed_values.unseal(pc["k_state"], jar(hs).get("__Host-brain-signin", ""))
C.add("golden: the state cookie seals state, verifier and nonce (PKCE S256), 600 s, Lax, __Host-",
      sc and sc["s"] == FIXED[0] and sc["v"] == FIXED[1] and sc["n"] == FIXED[2] and sc["cb"] is None
      and any("Max-Age=600; HttpOnly; SameSite=Lax; Secure" in v for v in hget(hs, "Set-Cookie")), (sc, hget(hs, "Set-Cookie")))
C.add("golden: S256 of the verifier is the challenge sent", "code_challenge=" + sealed_values.b64e(__import__("hashlib").sha256(FIXED[1].encode()).digest()) in GOLD_AUTH)

# ---- 2. goldens: /api/auth/providers ------------------------------------------------------------------------------------------------
GOLD_PROVIDERS = {"google": {"id": "google", "name": "Google", "type": "oauth", "signinUrl": "https://brain.example.com/api/auth/signin/google",
                             "callbackUrl": "https://brain.example.com/api/auth/callback/google"}}
config.CFG = pc
st, body, hs = call("GET", "/api/auth/providers")
C.add("golden: /api/auth/providers body", st == 200 and body == GOLD_PROVIDERS and json.dumps(body) == json.dumps(GOLD_PROVIDERS), body)
C.add("golden: /api/auth/providers carries the own CSP", hget(hs, "Content-Security-Policy") == [session.OWN_CSP]
      and session.OWN_CSP == "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")

# ---- 3. goldens: credential_key, open_id, person_of (stored ids: never to change) -------------------------------------------------------
C.add("golden: PERSON_NS", str(config.PERSON_NS) == "5b0c1d8e-3f47-5a21-9e6d-2c8b7f4a1e90")
C.add("golden: credential_key(https issuer, sub)", credentials.credential_key("https://accounts.google.com", "1234567890")
      == "7b691b5f826f4d45e7e589d62263e6df127ca2feae9084492549c134244f8e65", credentials.credential_key("https://accounts.google.com", "1234567890"))
C.add("golden: credential_key: the bare issuer is the same key", credentials.credential_key("accounts.google.com", "1234567890")
      == credentials.credential_key("https://accounts.google.com", "1234567890"))
C.add("golden: credential_key(ISS[0], sub) as the tests write it", credentials.credential_key(config.ISS[0], "g-1") == credentials.credential_key("accounts.google.com", "g-1"))
C.add("golden: open_id(operator, sub)", admit.open_id(OP, "1234567890") == "66882d3a-302a-5839-a970-69a2d50a9713", admit.open_id(OP, "1234567890"))
C.add("golden: person_of(ana, sub)", admit.person_of(pc, "ana@example.com", "1234567890", OP) == "9851bfda-fcbe-5c73-af94-6dfb5a318b1c",
      admit.person_of(pc, "ana@example.com", "1234567890", OP))

# ---- 4. goldens: every refusal of the callback, against a fake token door on loopback (BRAIN_GOOGLE_TEST=1) -------------------------------
NEXT, SEEN = [], []


class Door(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        f = dict(urllib.parse.parse_qsl(s.rfile.read(int(s.headers["Content-Length"])).decode())); SEEN.append((s.path, f))
        if s.path == "/moved":                                           # a redirect the exchange must not follow
            s.send_response(302); s.send_header("Location", "http://127.0.0.1:%d/token" % TPORT); s.send_header("Content-Length", "0"); s.end_headers(); return
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


TPORT = free()
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", TPORT), Door).serve_forever, daemon=True).start()
ORIGIN = "http://127.0.0.1:%d" % free()
LOOP = dict(PROD, PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % TPORT)
lc = conf(LOOP)
C.add("golden: a loopback fake token door starts with the test flag and a loopback origin", isinstance(lc, dict) and lc["token_url"] == LOOP["BRAIN_GOOGLE_TOKEN_URL"], lc)
for name, env in [("a fake token door without the test flag", dict(LOOP, BRAIN_GOOGLE_TEST=None)),
                  ("the test flag on a public origin", dict(LOOP, PANEL_ORIGIN="https://brain.example.com")),
                  ("a fake token door off loopback", dict(LOOP, BRAIN_GOOGLE_TOKEN_URL="http://10.0.0.1:%d/token" % TPORT)),
                  ("a fake https token door", dict(LOOP, BRAIN_GOOGLE_TOKEN_URL="https://127.0.0.1:%d/token" % TPORT)),
                  ("a fake token door with userinfo", dict(LOOP, BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1@evil:%d/token" % TPORT)),
                  ("another https token door", dict(PROD, BRAIN_GOOGLE_TOKEN_URL="https://evil.example/token")),
                  ("the token door with a trailing slash", dict(PROD, BRAIN_GOOGLE_TOKEN_URL="https://oauth2.googleapis.com/token/"))]:
    r = conf({k: v for k, v in env.items() if v is not None})
    C.add("golden: start refused: " + name, isinstance(r, str), r)
C.add("golden: production's token door is the pinned one", pc["token_url"] == "https://oauth2.googleapis.com/token" == config.TOKEN_URL
      and config.AUTH_URL == "https://accounts.google.com/o/oauth2/v2/auth" and tuple(config.ISS) == ("https://accounts.google.com", "accounts.google.com"))


def begin(cfg, target="/api/auth/signin/google"):
    config.CFG = cfg
    st, _, hs = call("GET", target)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(hget(hs, "Location")[0]).query))
    return q, jar(hs)[cfg["state_cookie"]]


def claims(n_, **kw):
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": "g-ana", "email": "ana@example.com", "email_verified": True, "hd": "example.com",
         "nonce": n_, "exp": int(time.time()) + 600}
    c.update(kw); return {k: v for k, v in c.items() if v is not None}


def finish(cfg, q, ck, cl, state=None, target="/api/auth/callback/google"):
    NEXT[:] = [cl] if cl is not None else []
    return call("GET", target + "?state=%s&code=c0de" % urllib.parse.quote(state or q["state"]), "%s=%s" % (cfg["state_cookie"], ck))


def flow(cfg=None, **kw):
    """-> (status, the page or body, session cookie, door hits)"""
    cfg = cfg or lc
    q, ck = begin(cfg); n = len(SEEN)
    st, body, hs = finish(cfg, q, ck, claims(q["nonce"], **kw))
    return st, body if isinstance(body, bytes) else json.dumps(body).encode(), jar(hs).get(cfg["session_cookie"]), len(SEEN) - n


AGAIN, NOT_CONFIRMED, NOT_ADMITTED = b"The sign-in was not completed", b"Google did not confirm this address.", b"This account is not admitted."
st, body, sess, hits = flow()
ana = str(uuid.uuid5(config.PERSON_NS, OP + ":g-ana"))
C.add("golden: the admitted account signs in: 302, a session for its person", st == 302 and sess and sealed_values.unseal(lc["k_session"], sess)["p"] == ana and hits == 1, (st, body[:120]))
C.add("golden: the code went to the token door with the verifier, our callback and the secret",
      SEEN[-1][1].get("redirect_uri") == ORIGIN + "/api/auth/callback/google" and SEEN[-1][1].get("client_secret") == "s3cret-for-test"
      and SEEN[-1][1].get("grant_type") == "authorization_code" and len(SEEN[-1][1].get("code_verifier", "")) > 40, SEEN[-1])
st, *_ = flow(iss="accounts.google.com")
C.add("golden: the bare issuer is an issuer", st == 302)
for name, kw, page in [("nonce not ours", {"nonce": "other"}, AGAIN), ("nonce missing", {"nonce": None}, AGAIN),
                       ("nonce not a string", {"nonce": 7}, AGAIN),
                       ("aud another client", {"aud": "other.apps.googleusercontent.com"}, AGAIN), ("aud a list", {"aud": [CID]}, AGAIN),
                       ("iss another issuer", {"iss": "https://evil.example"}, AGAIN), ("iss missing", {"iss": None}, AGAIN),
                       ("exp a bool", {"exp": True}, AGAIN), ("exp a float", {"exp": time.time() + 600}, AGAIN), ("exp a string", {"exp": "9999999999"}, AGAIN),
                       ("exp past the 60 s leeway", {"exp": int(time.time()) - 61}, AGAIN), ("exp missing", {"exp": None}, AGAIN),
                       ("sub empty", {"sub": ""}, AGAIN), ("sub missing", {"sub": None}, AGAIN), ("sub a number", {"sub": 5}, AGAIN),
                       ("email_verified missing", {"email_verified": None}, NOT_CONFIRMED), ("email_verified \"true\"", {"email_verified": "true"}, NOT_CONFIRMED),
                       ("email_verified 1", {"email_verified": 1}, NOT_CONFIRMED),
                       ("hd another domain", {"hd": "gmail.com"}, NOT_ADMITTED), ("hd missing (a personal account on our address)", {"hd": None}, NOT_ADMITTED),
                       ("hd in capitals", {"hd": "EXAMPLE.COM"}, NOT_ADMITTED), ("an address off the allow-list", {"email": "bob@example.com"}, NOT_ADMITTED)]:
    st, body, sess, hits = flow(**kw)
    C.add("golden: refused: " + name, st == 403 and page in body and not sess and hits == 1, (st, body[:160]))
st, body, sess, hits = flow(exp=int(time.time()) - 50)
C.add("golden: exp inside the 60 s leeway is taken", st == 302 and sess, (st, body[:120]))
# the state: single use, 600 s, compared to the query's
q, ck = begin(lc); n = len(SEEN)
st, _, hs = finish(lc, q, ck, claims(q["nonce"]))
st2, body2, hs2 = finish(lc, q, ck, claims(q["nonce"]))
C.add("golden: refused: the state used again (no second exchange)", st == 302 and st2 == 403 and AGAIN in body2 and len(SEEN) - n == 1, (st, st2))
q, ck = begin(lc); n = len(SEEN)
st, body, _ = finish(lc, q, ck, claims(q["nonce"]), state="another-state")
C.add("golden: refused: a state the cookie does not seal", st == 403 and AGAIN in body and len(SEEN) == n)
old = sealed_values.seal(lc["k_state"], {"g": lc["gen"], "s": "old-state", "v": "v" * 64, "n": "nn", "cb": None, "t": int(time.time()) - 601})
NEXT[:] = [claims("nn")]; n = len(SEEN)
st, body, _ = call("GET", "/api/auth/callback/google?state=old-state&code=c0de", "%s=%s" % (lc["state_cookie"], old))
C.add("golden: refused: a state past 600 s (no exchange)", st == 403 and AGAIN in body and len(SEEN) == n, st)
fresh = sealed_values.seal(lc["k_state"], {"g": lc["gen"], "s": "fresh-state", "v": "v" * 64, "n": "nn", "cb": None, "t": int(time.time()) - 590})
NEXT[:] = [claims("nn")]
st, body, _ = call("GET", "/api/auth/callback/google?state=fresh-state&code=c0de", "%s=%s" % (lc["state_cookie"], fresh))
C.add("golden: a state of 590 s is still good", st == 302, (st, body[:100] if isinstance(body, bytes) else body))
forged = sealed_values.seal(os.urandom(32), {"g": lc["gen"], "s": "forged", "v": "v" * 64, "n": "nn", "cb": None, "t": int(time.time())})
n = len(SEEN); st, body, _ = call("GET", "/api/auth/callback/google?state=forged&code=c0de", "%s=%s" % (lc["state_cookie"], forged))
C.add("golden: refused: a state sealed with another key (no exchange)", st == 403 and len(SEEN) == n)
q, ck = begin(lc); n = len(SEEN)
st, body, _ = call("GET", "/api/auth/callback/google?state=%s&code=c0de&error=access_denied" % q["state"], "%s=%s" % (lc["state_cookie"], ck))
C.add("golden: refused: the provider answered an error (no exchange)", st == 403 and len(SEEN) == n)
# the token door: no redirect followed, nothing but a 200 JSON object
mc = conf(dict(LOOP, BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/moved" % TPORT))
q, ck = begin(mc); n = len(SEEN)
st, body, _ = finish(mc, q, ck, claims(q["nonce"]))
C.add("golden: refused: the token door answers a redirect, never followed", st == 403 and [p for p, _ in SEEN[n:]] == ["/moved"], SEEN[n:])
was = {k: os.environ.pop(k, None) for k in ("http_proxy", "no_proxy", "NO_PROXY")}; os.environ["http_proxy"] = "http://127.0.0.1:1"; n = len(SEEN)
try:
    with outside.real().sign_in.open(urllib.request.Request("http://127.0.0.1:%d/direct" % TPORT, data=b"a=b"), timeout=5) as r: r.read()
except urllib.error.HTTPError: pass
except urllib.error.URLError as e: C.add("the token door was reached", False, str(e))
os.environ.pop("http_proxy"); os.environ.update({k: v for k, v in was.items() if v is not None})
C.add("golden: no proxy: the exchange goes straight to the token door, whatever proxy the environment names", [p for p, _ in SEEN[n:]] == ["/direct"], SEEN[n:])

# ---- 5. the declaration (provider.py): what load() refuses ----------------------------------------------------------------------------
GP = provider.load()
C.add("the declaration: shared/deploy/signin holds one provider, google, with the doors and issuers signin.py had", GP.id == "google" and GP.auth_url == config.AUTH_URL
      and GP.token_url == config.TOKEN_URL and GP.issuers == config.ISS and config.PROVIDER == GP and GP.var("CLIENT_ID") == "BRAIN_GOOGLE_CLIENT_ID")
try: GP.token_url = "https://evil.example/token"; frozen = False
except AttributeError: frozen = True
C.add("the declaration is frozen (no field can be set)", frozen and GP.token_url == "https://oauth2.googleapis.com/token")
try: GP.var("PATH"); opened = True
except KeyError: opened = False
C.add("the declaration's env prefix opens only the seven sign-in settings", not opened)
DECL = json.load(open(os.path.join(os.path.dirname(provider.DEFAULT.rstrip("/")), "signin", "google.json")))


def refused(d=None, name="google.json", extra=None, raw=None):
    t = tempfile.mkdtemp(prefix="decl-", dir=TMP)
    open(os.path.join(t, name), "w").write(raw if raw is not None else json.dumps(d))
    for n, v in (extra or {}).items(): open(os.path.join(t, n), "w").write(json.dumps(v))
    try: provider.load(t); return None
    except ValueError as e: return str(e)


C.add("load: the declaration as it is loads from a directory and from its file", refused(DECL) is None and provider.load(os.path.join(TMP, "x.json")
      if open(os.path.join(TMP, "x.json"), "w").write(json.dumps(DECL)) else None) == GP)
for name, kw in [("an http auth door", {"auth_url": "http://accounts.example/auth"}), ("an http token door", {"token_url": "http://oauth2.example/token"}),
                 ("a token door with userinfo", {"token_url": "https://a@oauth2.example/token"}), ("a token door with no host", {"token_url": "https:///token"}),
                 ("an auth door with a fragment", {"auth_url": "https://accounts.example/auth#x"}), ("a token door not a string", {"token_url": None}),
                 ("an http jwks_uri", {"jwks_uri": "http://x.example/certs"}),
                 ("no issuers", {"issuers": []}), ("issuers not a list", {"issuers": "https://accounts.example"}), ("an empty issuer", {"issuers": [""]}),
                 ("id in capitals", {"id": "Google"}), ("id with a slash", {"id": "go/ogle"}), ("id with a space", {"id": "a b"}), ("id empty", {"id": ""}),
                 ("id starting with a dash", {"id": "-x"}), ("id not a string", {"id": 7}), ("id too long", {"id": "a" * 33}),
                 ("an env prefix outside BRAIN_", {"env": "PATH_"}), ("an env prefix with no trailing _", {"env": "BRAIN_X"}),
                 ("a picture host that is not a domain", {"picture_host": "*.example"}), ("a scope without openid", {"scope": "email profile"}),
                 ("another type", {"type": "saml"}), ("a domain claim that is not a name", {"domain_claim": "h d"})]:
    r = refused(dict(DECL, **kw)); C.add("load refuses " + name, r, r)
r = refused({k: v for k, v in DECL.items() if k != "issuers"}); C.add("load refuses a declaration with no issuers field", r, r)
r = refused(dict(DECL, extra="x")); C.add("load refuses an unknown field", r, r)
r = refused(DECL, extra={"other.json": dict(DECL, id="other")}); C.add("load refuses more than one provider (two files)", r and "more than one" in r, r)
r = refused(raw=json.dumps([DECL, dict(DECL, id="other")])); C.add("load refuses more than one provider (a list of two)", r and "more than one" in r, r)
r = refused(DECL, name="other.json"); C.add("load refuses a file whose name is not its id", r, r)
r = refused(raw="[]"); C.add("load refuses an empty list", r, r)
t = tempfile.mkdtemp(prefix="decl-", dir=TMP)
try: provider.load(t); r = None
except ValueError as e: r = str(e)
C.add("load refuses a directory with no provider", r, r)

# ---- 6. a second declaration, on loopback: its own paths, issuers, domain claim and environment names -------------------------------------
LP = provider.check({"id": "loopidp", "name": "Loop IdP", "type": "oauth", "auth_url": "https://idp.loop.test/authorize", "token_url": "https://idp.loop.test/token",
                     "jwks_uri": "https://idp.loop.test/jwks", "issuers": ["https://idp.loop.test"], "scope": "openid email", "env": "BRAIN_LOOPIDP_",
                     "domain_claim": "org", "domain_hint": "domain", "picture_host": "img.loop.test"})
config.use(LP)
try:
    C.add("second provider: settings under its own names only (the first's names leave it off)", conf(LOOP) is None)
    LE = {"BRAIN_LOOPIDP_CLIENT_ID": CID, "BRAIN_LOOPIDP_SECRET_FILE": SECRET, "BRAIN_LOOPIDP_ALLOW": "ana@example.com", "BRAIN_LOOPIDP_HD": "example.com",
          "PANEL_ORIGIN": ORIGIN, "BRAIN_LOOPIDP_TEST": "1", "BRAIN_LOOPIDP_TOKEN_URL": "http://127.0.0.1:%d/token" % TPORT}
    r = conf(dict(LE, BRAIN_LOOPIDP_TEST=None)); C.add("second provider: its loopback fake token door also needs its test flag", isinstance(r, str) and "BRAIN_LOOPIDP_TEST" in r, r)
    r = conf(dict(LE, BRAIN_LOOPIDP_TOKEN_URL="https://idp.loop.test/token/")); C.add("second provider: its token door is pinned too", isinstance(r, str), r)
    l2 = conf(LE)
    config.CFG = l2
    st, body, _ = call("GET", "/api/auth/providers")
    C.add("second provider: /api/auth/providers names it alone", st == 200 and body == {"loopidp": {"id": "loopidp", "name": "Loop IdP", "type": "oauth",
          "signinUrl": ORIGIN + "/api/auth/signin/loopidp", "callbackUrl": ORIGIN + "/api/auth/callback/loopidp"}}, body)
    q, ck = begin(l2, "/api/auth/signin/loopidp")
    st, _, hs = call("GET", "/api/auth/signin/loopidp")
    loc = hget(hs, "Location")[0]
    C.add("second provider: its auth door, its scope, its domain hint, our /api/auth/callback/loopidp", loc.startswith("https://idp.loop.test/authorize?")
          and q["redirect_uri"] == ORIGIN + "/api/auth/callback/loopidp" and q["scope"] == "openid email" and q["domain"] == "example.com" and "hd" not in q, loc)
    lc2 = lambda n_, **kw: claims(n_, **dict({"iss": "https://idp.loop.test", "org": "example.com", "hd": None}, **kw))
    n = len(SEEN)
    st, body, hs = finish(l2, q, ck, lc2(q["nonce"]), target="/api/auth/callback/loopidp")
    sess = jar(hs).get(l2["session_cookie"])
    C.add("second provider: it answers on /api/auth/callback/loopidp: 302, a session for the same person id", st == 302 and sess
          and sealed_values.unseal(l2["k_session"], sess)["p"] == ana and SEEN[-1][1].get("redirect_uri") == ORIGIN + "/api/auth/callback/loopidp", (st, body))
    q, ck = begin(l2, "/api/auth/signin/loopidp"); n = len(SEEN)
    st, body, hs = finish(l2, q, ck, lc2(q["nonce"]), target="/api/auth/callback/google")
    C.add("second provider: the first's callback path is not its callback (no exchange, no session)", st != 302 and len(SEEN) == n
          and not jar(hs).get(l2["session_cookie"]), st)
    for name, kw, page in [("the first provider's issuer", {"iss": "https://accounts.google.com"}, AGAIN),
                           ("the domain in the first's claim (hd), not its own (org)", {"org": None, "hd": "example.com"}, NOT_ADMITTED),
                           ("exp past the leeway", {"exp": int(time.time()) - 61}, AGAIN), ("nonce not ours", {"nonce": "x"}, AGAIN)]:
        q, ck = begin(l2, "/api/auth/signin/loopidp")
        st, body, hs = finish(l2, q, ck, lc2(q["nonce"], **kw), target="/api/auth/callback/loopidp")
        page = page.replace(b"Google", b"Loop IdP")
        C.add("second provider refuses " + name, st == 403 and page in body and not jar(hs).get(l2["session_cookie"]), (st, body[:120]))
    q, ck = begin(l2, "/api/auth/signin/loopidp")
    st, body, hs = finish(l2, q, ck, lc2(q["nonce"], email_verified=None), target="/api/auth/callback/loopidp")
    C.add("second provider: its own name in the refusal", st == 403 and b"Loop IdP did not confirm this address." in body, body[:160])
    C.add("second provider: a picture only on its own image host", new_account.claims_profile({"picture": "https://a.img.loop.test/x.png"}) == {"picture": "https://a.img.loop.test/x.png"}
          and new_account.claims_profile({"picture": "https://lh3.googleusercontent.com/x"}) == {})
finally:
    config.use(GP)
C.add("back on the declared provider: the goldens' address again", fixed_start(pc)[2] and hget(fixed_start(pc)[2], "Location") == [GOLD_AUTH]
      and new_account.claims_profile({"picture": "https://lh3.googleusercontent.com/x"}) == {"picture": "https://lh3.googleusercontent.com/x"})

# the declaration is a trust anchor (token_url, issuers): it is in the core seal, and an edit to it fails seal check
import importlib.machinery, importlib.util
_ROOT = BRAIN
_ld = importlib.machinery.SourceFileLoader("seal_under_test", os.path.join(_ROOT, "shared/checks/gates/seal"))
seal = importlib.util.module_from_spec(importlib.util.spec_from_loader(_ld.name, _ld)); _ld.exec_module(seal)
_decl = "shared/deploy/signin/google.json"
C.add("seal: shared/deploy/signin is in the core seal (CORE_FILES) and its declaration is in core.seal.json",
      ("shared/deploy/signin", "all") in seal.CORE_FILES and _decl in seal.jload(seal.CORE_SEAL)["files"])
C.add("seal: the declaration as committed passes core-bytes", not [b for b in seal.gate_core_bytes() if _decl in b])
_rd = seal.rd
def _edited(rel):
    b = _rd(rel)
    return b.replace(b"https://oauth2.googleapis.com/token", b"https://evil.example/token") if rel == _decl else b
seal.rd = _edited
try:
    assert _edited(_decl) != _rd(_decl)
    _bad = seal.gate_core_bytes()
finally:
    seal.rd = _rd
C.add("seal: an edit to the declaration (its token_url) fails seal check: CHANGED shared/deploy/signin/google.json",
      any(b.startswith("CHANGED") and _decl in b for b in _bad), _bad)
_pl = os.path.join(_ROOT, "shared", "deploy", "signin", "planted.txt")   # not .json: other tests load the folder meanwhile
open(_pl, "w").write("{}\n")
try:
    _bad = seal.gate_core_bytes()
finally:
    os.remove(_pl)
C.add("seal: a second file planted in shared/deploy/signin fails seal check: ADDED", any(b.startswith("ADDED") and "shared/deploy/signin/planted.txt" in b for b in _bad), _bad)

if __name__ == "__main__":
    C.done("provider")
