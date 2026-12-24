"""python3 installer/pkg/tests/origin_test.py · which brain (pkg/send/stored.py): --brain, else $VEXA_BRAIN, else the origin kept with
the one sign-in. No built-in default: with none it stops and says how to set one."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg.send import stored, transport
from pkg.send.sign_in import SignedIn, register

ROWS = []


def check(name, ok, why=""):
    ROWS.append(ok)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": %r" % (why,)))


def stops(env, given=None):
    try:
        return "returned " + stored.brain_origin(given, env=env)
    except SystemExit as e:
        return str(e.code)


HOME = os.environ["VEXA_PKG_HOME"] = os.path.join(tempfile.mkdtemp(), "pkg")
A, B = "https://brain.example", "http://127.0.0.1:8080"

# neither: no env, no sign-in (the store folder not even made)
said = stops({})
check("neither: stops, no default", not said.startswith("returned"), said)
check("neither: says how (VEXA_BRAIN, --brain, signin)", all(w in said for w in ("VEXA_BRAIN=", "--brain", "pkg signin")), said)

# env set: it wins over a sign-in, and is checked as an origin
stored.save_store(A, {"client_id": "c", "token_endpoint": A + "/api/oauth/token", "refresh_token": "r"})
check("env: VEXA_BRAIN is the brain", stored.brain_origin(env={"VEXA_BRAIN": "https://other.example/"}) == "https://other.example")
check("env: a bad VEXA_BRAIN is named as such", stops({"VEXA_BRAIN": "http://other.example"}).startswith("VEXA_BRAIN"))
check("given: --brain wins over the env", stored.brain_origin("https://given.example", env={"VEXA_BRAIN": A}) == "https://given.example")

# stored sign-in: the origin kept with it
check("sign-in: the store keeps its origin", json.load(open(stored.store_path(A)))["origin"] == A)
check("sign-in: the one signed-in brain is the brain", stored.brain_origin(env={}) == A)
legacy = stored.store_path(B)
json.dump({"client_id": "c", "token_endpoint": B + "/api/oauth/token", "refresh_token": "r"}, open(legacy, "w"))   # before origin was kept
check("sign-in: an older store is read by its token endpoint", stored.signed_in() == [B, A], stored.signed_in())
said = stops({})
check("two sign-ins: stops and names both", not said.startswith("returned") and A in said and B in said and "VEXA_BRAIN" in said, said)
os.remove(legacy)
open(os.path.join(HOME, "stray.json"), "w").write("{not json")
check("a stray file is no sign-in", stored.brain_origin(env={}) == A)

# refresh: the refresh token goes only to the sign-in's own origin. A fake POST; fake stores only.
SENT = []


def fake_http(method, url, body=None, headers=None, form=False, timeout=120):
    SENT.append((method, url))
    return 200, {}, json.dumps({"access_token": "fake-a2", "refresh_token": "fake-r2", "expires_in": 3600}).encode()


def refresh(origin, store, legacy=False):
    """write a fake store for origin (as an older file without `origin` when legacy), renew, and say what happened"""
    del SENT[:]
    if legacy:
        json.dump(store, open(stored.store_path(origin), "w"))
    else:
        stored.save_store(origin, store)
    try:
        return "token " + SignedIn(origin).token(renew=True)
    except SystemExit as e:
        return str(e.code)


real_http, transport.http = transport.http, fake_http
C = "https://brain.example:8443"
said = refresh(A, {"client_id": "c", "token_endpoint": A + "/api/oauth/token", "refresh_token": "fake-r"})
check("refresh: a token endpoint on the sign-in's origin refreshes", said == "token fake-a2" and SENT == [("POST", A + "/api/oauth/token")], (said, SENT))
said = refresh(A, {"client_id": "c", "token_endpoint": "https://brain.example:443/api/oauth/token", "refresh_token": "fake-r"})
check("refresh: the default port written out is the same origin", said == "token fake-a2" and len(SENT) == 1, (said, SENT))
said = refresh(A, {"client_id": "c", "token_endpoint": "https://evil.example/api/oauth/token", "refresh_token": "fake-r"})
check("refresh: a foreign host is refused, nothing sent", SENT == [] and "https://evil.example" in said and A in said
      and "sign in again" in said.lower(), (said, SENT))
said = refresh(A, {"client_id": "c", "token_endpoint": "http://brain.example/api/oauth/token", "refresh_token": "fake-r"})
check("refresh: http vs https is refused, nothing sent", SENT == [] and "http://brain.example" in said and A in said, (said, SENT))
said = refresh(A, {"client_id": "c", "token_endpoint": C + "/api/oauth/token", "refresh_token": "fake-r"})
check("refresh: another port is refused, nothing sent", SENT == [] and C in said, (said, SENT))
said = refresh(A, {"client_id": "c", "refresh_token": "fake-r"})
check("refresh: no token endpoint is refused, nothing sent", SENT == [] and A in said, (said, SENT))
said = refresh(B, {"client_id": "c", "token_endpoint": B + "/api/oauth/token", "refresh_token": "fake-r"}, legacy=True)
check("refresh: an older file (no origin) on its own name's origin refreshes", said == "token fake-a2" and SENT == [("POST", B + "/api/oauth/token")], (said, SENT))
said = refresh(B, {"client_id": "c", "token_endpoint": "https://evil.example/api/oauth/token", "refresh_token": "fake-r"}, legacy=True)
check("refresh: an older file pointing elsewhere is checked against its own name, refused", SENT == [] and B in said and "evil.example" in said, (said, SENT))
os.remove(stored.store_path(B))
json.dump({"client_id": "c", "origin": "https://evil.example", "token_endpoint": "https://evil.example/t", "refresh_token": "fake-r"},
          open(stored.store_path(A), "w"))
del SENT[:]
try:
    said = "token " + SignedIn(A).token(renew=True)
except SystemExit as e:
    said = str(e.code)
check("refresh: a file whose kept origin is not its own is refused, nothing sent", SENT == [] and "evil.example" in said and A in said, (said, SENT))

# sign-in: a token endpoint the metadata puts elsewhere is refused before registering
del SENT[:]
transport.http = lambda method, url, body=None, **kw: (SENT.append((method, url)) or (200, {}, json.dumps({
    "token_endpoint": "https://evil.example/token", "registration_endpoint": A + "/api/oauth/register",
    "authorization_endpoint": A + "/api/oauth/authorize"}).encode()))
try:
    register(A, lambda url: None, 1); said = "signed in"
except SystemExit as e:
    said = str(e.code)
check("sign-in: a foreign token endpoint is refused, nothing posted", [m for m, _ in SENT] == ["GET"] and "evil.example" in said, (said, SENT))

# the same one rule for the registration and the authorization endpoint
for name in ("registration_endpoint", "authorization_endpoint"):
    meta = {"token_endpoint": A + "/api/oauth/token", "registration_endpoint": A + "/api/oauth/register",
            "authorization_endpoint": A + "/api/oauth/authorize"}
    meta[name] = "https://evil.example/" + name
    del SENT[:]
    opened = []
    transport.http = lambda method, url, body=None, _m=meta, **kw: (SENT.append((method, url)) or (200, {}, json.dumps(_m).encode()))
    try:
        register(A, opened.append, 1); said = "signed in"
    except SystemExit as e:
        said = str(e.code)
    check("sign-in: a foreign %s is refused, nothing posted or opened" % name.replace("_", " "),
          [m for m, _ in SENT] == ["GET"] and not opened and "evil.example" in said, (said, SENT, opened))
transport.http = real_http

print("origin: %s" % ("all hold" if all(ROWS) else "%d FAILED" % ROWS.count(False)))
sys.exit(0 if all(ROWS) else 1)
