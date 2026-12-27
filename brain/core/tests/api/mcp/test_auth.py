"""The MCP connector's sign-in (mcp/auth.py) and the brain_* tools (the brain's tools): offline checks, then the whole
connector flow over HTTP the way Claude runs it (401 -> protected-resource metadata -> authorization-server metadata -> register ->
authorize -> Google -> callback -> token -> /mcp -> refresh), against a brain-api this test starts itself with a fake Google token door
on loopback (BRAIN_GOOGLE_TEST=1).
  BRAIN_DSN=... BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python core/tests/api/mcp/test_auth.py
Without BRAIN_DSN only the offline part runs (and it says so)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import auth
from core.api.mcp import auth_clients
from core.api.mcp import auth_tokens
from core.api.records import keys
from core.api.request import caller_tokens
from core.api.server import counters
from core.api.server import routes
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import pair
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import step_up
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, contextlib, email.message, hashlib, html, http.client, http.server, json, os, re, secrets, socket, subprocess, sys, tempfile, threading, time, urllib.parse

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = keys.fid(1)


stand_in(FakeServer)
if not hasattr(FakeServer, "erased"): FakeServer.erased = staticmethod(lambda p: False)   # no tombstone offline
TMP = tempfile.mkdtemp(prefix="mcpauth-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
KEYF = os.path.join(TMP, "state.key"); open(KEYF, "wb").write(os.urandom(32))
BASE = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_GOOGLE_ALLOW": "operator@example.com,ana@example.com",
        "BRAIN_GOOGLE_HD": "example.com", "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": keys.fid(1), "PANEL_ORIGIN": "https://brain.example.com"}

# ---- 1. settings ------------------------------------------------------------------------------------------------------------------
sc = config.configure(BASE)
C.add("off without Google sign-in", auth.configure(None) is None)
C.add("off with BRAIN_MCP_OAUTH=0", auth.configure(sc, {"BRAIN_MCP_OAUTH": "0"}) is None)
cfg = auth.configure(sc, {})
C.add("on with sign-in: issuer <origin>/api/oauth, resource <origin>/mcp, Claude's two callbacks and ChatGPT's one",
      cfg["issuer"] == "https://brain.example.com/api/oauth" and cfg["resource"] == "https://brain.example.com/mcp" and cfg["redirects"] == list(auth_clients.REDIRECTS)
      and cfg["redirects"] == list(auth_clients.CLAUDE) + ["https://chatgpt.com/connector_platform_oauth_redirect"], cfg)
C.add("BRAIN_MCP_REDIRECTS replaces the default list", auth.configure(sc, {"BRAIN_MCP_REDIRECTS": auth_clients.CLAUDE[0]})["redirects"] == [auth_clients.CLAUDE[0]])
for bad in ("http://claude.ai/cb", "https://claude.ai/cb?x=1", "https://*.claude.ai/cb", "https://a@claude.ai/cb", "https://claude.ai/cb#f"):
    try: auth.configure(sc, {"BRAIN_MCP_REDIRECTS": bad}); ok = False
    except SystemExit: ok = True
    C.add("start refused: redirect %s" % bad, ok)
sk1 = config.configure(dict(BASE, BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="7"))
sk2 = config.configure(dict(BASE, BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="8"))
sk3 = config.configure(dict(BASE, BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="8", BRAIN_MCP_EPOCH="2"))
C.add("a release (new session epoch) keeps connector tokens; a new BRAIN_MCP_EPOCH ends them",
      sk1["gen"] != sk2["gen"] and sk1["mgen"] == sk2["mgen"] and sk3["mgen"] != sk2["mgen"] and sk1["k_mcp"] not in (sk1["k_session"], sk1["k_state"]))

# ---- 2. pure checks -------------------------------------------------------------------------------------------------------------
v = secrets.token_urlsafe(48); ch = sealed_values.b64e(hashlib.sha256(v.encode()).digest())
C.add("PKCE S256 matches", auth_tokens.pkce_ok(v, ch))
C.add("PKCE: another verifier, a short one, plain method all refused", not auth_tokens.pkce_ok(v + "x", ch) and not auth_tokens.pkce_ok("short", sealed_values.b64e(hashlib.sha256(b"short").digest())) and not auth_tokens.pkce_ok(ch, ch))
for r, want in [("https://claude.ai/api/mcp/auth_callback", True), ("https://claude.com/api/mcp/auth_callback", True), ("http://127.0.0.1:33418/callback", True),
                ("http://localhost:9/cb", True), ("http://[::1]:9/cb", True), ("https://claude.ai/api/mcp/auth_callback/x", False), ("https://evil.example/cb", False),
                ("http://127.0.0.1.evil.example/cb", False), ("http://127.0.0.1:1/cb?x=1", False), ("http://u@127.0.0.1/cb", False), ("javascript:alert(1)", False),
                ("http://127.0.0.1:99999/cb", False), ("https://chatgpt.com/connector_platform_oauth_redirect", True),
                ("https://chatgpt.com/connector_platform_oauth_redirect/x", False), ("http://chatgpt.com/connector_platform_oauth_redirect", False),
                ("https://chatgpt.com/connector/oauth/abc", False)]:
    C.add("redirect %s -> %s" % (r, want), auth_clients.redirect_ok(cfg, r) is want)
cid = auth_tokens.seal(cfg, "c", {"r": ["https://claude.ai/api/mcp/auth_callback"], "n": "Claude", "i": 1})
C.add("a client id we issued reads back; a changed one or another key's does not", auth_clients.client_of(cfg, cid) and not auth_clients.client_of(cfg, cid[:-2] + "AA")
      and not auth_clients.client_of(dict(cfg, k=os.urandom(32)), cid))
C.add("a seal of one type is not another (a client id is not an access token)", auth_tokens.unseal(cfg, "at", cid) is None)
C.add("an expired seal is refused", auth_tokens.unseal(cfg, "code", auth_tokens.seal(cfg, "code", {"x": int(time.time()) - 1})) is None)

# ---- 2b. Client ID Metadata Documents and loopback redirects ---------------------------------------------------------------------
for u, want in [("https://claude.ai/oauth/mcp-oauth-client-metadata", True), ("https://claude.ai/", False), ("https://claude.ai", False),
                ("http://claude.ai/oauth/x", False), ("https://claude.ai:8443/oauth/x", False), ("https://u@claude.ai/oauth/x", False),
                ("https://claude.ai/oauth/x#f", False), ("https://claude.ai:443/oauth/x", True)]:
    C.add("is_cimd %s -> %s" % (u, want), auth_clients.is_cimd(u) is want)
for a, want in [("93.184.216.34", True), ("2606:4700::6810:84e5", True), ("10.0.0.1", False), ("127.0.0.1", False), ("169.254.169.254", False),
                ("100.64.1.1", False), ("192.168.1.1", False), ("::1", False), ("fe80::1", False), ("::ffff:10.0.0.1", False), ("::ffff:127.0.0.1", False),
                ("64:ff9b::a00:1", False), ("64:ff9b::808:808", False), ("2002:7f00:1::", False), ("fec0::1", False), ("224.0.0.1", False), ("0.0.0.0", False), ("fc00::1", False), ("not-an-ip", False)]:
    C.add("public %s -> %s" % (a, want), auth_clients.public(a) is want)
C.add("loopback redirect: a port the client chose matches its portless registration", auth_clients.registered("http://localhost:43117/callback", ["http://localhost/callback"]))
C.add("loopback redirect: another path does not", not auth_clients.registered("http://localhost:43117/other", ["http://localhost/callback"]))
C.add("loopback redirect: another host does not", not auth_clients.registered("http://127.0.0.1:43117/callback", ["http://localhost/callback"]))
for r in ("http://evil.example\\@localhost/callback", "http://u@localhost:9/callback", "http://localhost/call\nback", "http://localhost/callback\r\n", "http://localhost/callback#x"):
    C.add("loopback redirect: %a does not, though its host and path read the same" % r, not auth_clients.registered(r, ["http://localhost/callback"]))
C.add("https redirect: exact only", not auth_clients.registered("https://claude.ai/api/mcp/auth_callback/", ["https://claude.ai/api/mcp/auth_callback"]))
U = "https://example.test/oauth/client"
def doc(**kw): d = {"client_id": U, "client_name": "T", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "token_endpoint_auth_method": "none"}; d.update(kw); return json.dumps(d).encode()
def fetched(status=200, body=None, cc=None):
    auth_clients.CIMD_CACHE.clear(); auth_clients.FETCH = lambda url, addr: (status, {"cache-control": cc} if cc else {}, body if body is not None else doc())
    return auth_clients.cimd(U)
C.add("cimd: a good document", (fetched() or {}).get("r") == ["https://claude.ai/api/mcp/auth_callback"])
C.add("cimd: client_id must be its URL", fetched(body=doc(client_id="https://evil.example/x")) is None)
C.add("cimd: a redirect status is not followed", fetched(status=302) is None)
C.add("cimd: over 10 KB refused", fetched(body=b" " * (10 * 1024 + 1) + doc()) is None)
C.add("cimd: a confidential client refused", fetched(body=doc(token_endpoint_auth_method="client_secret_post")) is None)
C.add("cimd: no redirect_uris refused", fetched(body=doc(redirect_uris=[])) is None)
C.add("cimd: not JSON refused", fetched(body=b"<html>") is None)
fetched(cc="public, max-age=300")
C.add("cimd: cached for its max-age", U in auth_clients.CIMD_CACHE and 290 < auth_clients.CIMD_CACHE[U][0] - time.time() <= 300)
C.add("cimd: a client whose document names a foreign redirect is not a client", (auth_clients.CIMD_CACHE.clear(), setattr(auth_clients, "FETCH", lambda u, a: (200, {}, doc(redirect_uris=["https://evil.example/cb"])))) and auth_clients.client_of(cfg, U) is None)
# ChatGPT and the Codex app name themselves by this document: private_key_jwt preferred, none also listed (its published shape)
GPT, GPT_CB = "https://chatgpt.com/oauth/client.json", auth_clients.CHATGPT[0]
def gptdoc(**kw):
    d = {"client_id": GPT, "client_uri": "https://chatgpt.com/", "redirect_uris": [GPT_CB], "client_name": "ChatGPT", "token_endpoint_auth_method": "private_key_jwt",
         "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"], "response_types": ["code"], "token_endpoint_auth_signing_alg": "RS256",
         "grant_types": ["authorization_code", "refresh_token", "urn:ietf:params:oauth:grant-type:jwt-bearer"], "jwks_uri": "https://chatgpt.com/oauth/jwks.json"}
    d.update(kw); return json.dumps({k: v for k, v in d.items() if v is not None}).encode()
def gpt(conf=None, **kw):
    auth_clients.CIMD_CACHE.clear(); auth_clients.FETCH = lambda url, addr: (200, {"cache-control": "public, max-age=300"}, gptdoc(**kw))
    return auth_clients.client_of(conf or cfg, GPT)
C.add("cimd: ChatGPT's document is a public client (none is among its methods), its redirect allowed by default", (gpt() or {}).get("r") == [GPT_CB], gpt())
C.add("cimd: its preferred method alone (private_key_jwt, none not listed) is refused", gpt(token_endpoint_auth_methods_supported=["private_key_jwt"]) is None)
C.add("cimd: private_key_jwt with no list of methods is refused", gpt(token_endpoint_auth_methods_supported=None) is None)
C.add("cimd: a list of methods that is not a list is refused (the string none)", gpt(token_endpoint_auth_methods_supported="none") is None)
C.add("cimd: a confidential client that also lists none is a public client here", (gpt(token_endpoint_auth_method="client_secret_basic",
      token_endpoint_auth_methods_supported=["client_secret_basic", "none"]) or {}).get("r") == [GPT_CB])
C.add("cimd: client_id must still be its URL", gpt(client_id="https://chatgpt.com/oauth/other.json") is None)
C.add("cimd: ChatGPT's document under BRAIN_MCP_REDIRECTS without its redirect is not a client", gpt(auth.configure(sc, {"BRAIN_MCP_REDIRECTS": ",".join(auth_clients.CLAUDE)})) is None)
auth_clients.FETCH = None; auth_clients.CIMD_CACHE.clear()

# ---- 2c. open sign-in through the connector (an outside person could not add the connector) ---------------------------
import uuid as _uuid
FakeServer.AGENT = threading.local(); stand_in(FakeServer)
def ok_as(conf, d):
    config.CFG = conf; FakeServer.AGENT.limited = None
    p = auth_tokens.person_ok(cfg, d); return p, FakeServer.AGENT.limited
OPENC = config.configure(dict(BASE, BRAIN_OPEN_SIGNIN="1")); CLOSED = config.configure(BASE)
pa, pc = str(_uuid.uuid4()), str(_uuid.uuid4())
alice = {"p": pc, "e": "alice@gmail.com", "hd": "", "m": "c", "u": "g-alice"}
C.add("open token: admitted while open sign-in is on, on an open person's budget", ok_as(OPENC, alice) == (pc, pc))
C.add("open token: stops once open sign-in is off", ok_as(CLOSED, alice) == (None, None))
C.add("open token: an address in our own domain is refused", ok_as(OPENC, dict(alice, e="eve@example.com"))[0] is None)
C.add("open token: a subdomain of ours is refused", ok_as(OPENC, dict(alice, e="eve@x.example.com"))[0] is None)
C.add("open token: never the operator", ok_as(OPENC, dict(alice, p=keys.fid(1)))[0] is None)
C.add("an unknown mode is refused", ok_as(OPENC, dict(alice, m="z"))[0] is None)
C.add("allow-list token (no m): admitted, no open budget", ok_as(OPENC, {"p": pa, "e": "ana@example.com", "hd": "example.com"}) == (pa, None))
C.add("allow-list token: a consumer account with our address (no hd) is refused", ok_as(OPENC, {"p": pa, "e": "ana@example.com", "hd": ""})[0] is None)
C.add("who(): an open person carries m and subject; the allow-list nothing", auth.who("c", "s") == {"m": "c", "u": "s"} and auth.who("a", None) == {})
# nobody signs in as the install root; an MCP seat signed in with an attached sign-in acts as the one Person, normal power
C.add("allow-list token naming the install root (a token of <OPERATOR>'s address from before): refused",
      ok_as(CLOSED, {"p": keys.fid(1), "e": "operator@example.com", "hd": "example.com"})[0] is None)
P77 = str(_uuid.uuid4()); _cl = credentials.credential_live
credentials.credential_live = lambda k, p: (k, p) == ("k-team", P77)
seat = {"p": P77, "e": "operator@example.com", "hd": "example.com", "k": "k-team"}
C.add("an MCP seat signed in with the team address attached to an open Person acts as that Person, allow-list (no open budget)",
      ok_as(OPENC, seat) == (P77, None))
C.add("... and stops once that attach record ends", (setattr(credentials, "credential_live", lambda k, p: False), ok_as(OPENC, seat))[1] == (None, None))
credentials.credential_live = _cl
FakeServer.AGENT.elevated = None
C.add("a connector token is never elevated (server.H.caller marks only a stepped-up cookie session; signin.elevated takes no claims)",
      step_up.elevated({"p": P77, "e": "operator@example.com", "hd": "example.com", "gi": "g", "x": int(time.time()) + 3600, "el": int(time.time()) + 60}, P77) is False)
config.CFG = sc

# an OAuth revoke reaches every replica: revoke writes a grant-revoked fact (signin.pair_signout), revoked() reads it back
import io
class _RevokeH:
    def __init__(s, rt):
        raw = ("token=" + rt).encode(); s.headers = {"Content-Length": str(len(raw)), "Content-Type": "application/x-www-form-urlencoded"}
        s.rfile, s.sent = io.BytesIO(raw), None
    def send(s, st, body, headers=None): s.sent = (st, body); return st
_ps, _pr, _wrote = pair.pair_signout, pair.pair_revoked, []
try:
    pair.pair_revoked = lambda g: g == "gi-elsewhere"
    C.add("a grant revoked on another replica is refused here", auth_tokens.revoked("gi-elsewhere") and not auth_tokens.revoked("gi-live"))
    rt = "vxr." + auth_tokens.seal(cfg, "rt", {"gi": "gi-r1", "c": cid})
    pair.pair_signout = lambda g, kind="signed-out": _wrote.append((g, kind)) or True
    h = _RevokeH(rt); auth.revoke(cfg, h, {})
    C.add("revoke writes a grant-revoked fact for its grant, 200", h.sent[0] == 200 and _wrote == [("gi-r1", "grant-revoked")], (h.sent, _wrote))
    pair.pair_revoked = lambda g: g in ("gi-elsewhere", "gi-r1")
    h = _RevokeH("vxr." + auth_tokens.seal(cfg, "rt", {"gi": "gi-r1", "c": cid})); auth.revoke(cfg, h, {})
    C.add("a replayed revoke of a grant already revoked writes no second fact, 200", h.sent[0] == 200 and _wrote == [("gi-r1", "grant-revoked")], (h.sent, _wrote))
    pair.pair_signout = lambda g, kind="signed-out": False
    h = _RevokeH("vxr." + auth_tokens.seal(cfg, "rt", {"gi": "gi-r2", "c": cid})); auth.revoke(cfg, h, {})
    C.add("revoke that cannot reach every replica: 503 temporarily_unavailable (RFC 7009)", h.sent[0] == 503 and h.sent[1].get("error") == "temporarily_unavailable", h.sent)
finally:
    pair.pair_signout, pair.pair_revoked = _ps, _pr

# ChatGPT's own requests, offline (FETCH serves its document): authorize with resource -> the Google sign-in; then its token
# request as a public client (client_id, PKCE verifier, resource; no client authentication) -> a token pair for the resource
class _H:
    def __init__(s, body=b""):
        s.headers = {"Content-Length": str(len(body)), "Content-Type": "application/x-www-form-urlencoded"}; s.rfile, s.sent = io.BytesIO(body), None
    def send(s, st, body=None, headers=None, raw=None, ctype=None): s.sent = (st, body, dict(headers or []), raw); return st
def gq(**kw): return {k: [v] for k, v in kw.items()}
config.CFG = sc
auth_clients.FETCH = lambda url, addr: (200, {}, gptdoc()) if url == GPT else (404, {}, b"")
try:
    gv = secrets.token_urlsafe(48); gch = sealed_values.b64e(hashlib.sha256(gv.encode()).digest())
    h = _H(); auth.authorize(cfg, h, gq(response_type="code", client_id=GPT, redirect_uri=GPT_CB, code_challenge=gch, code_challenge_method="S256",
                                           state="gpt-st", resource="https://brain.example.com/mcp", scope="brain"))
    C.add("ChatGPT authorize (resource named): a redirect to the Google sign-in, not the 400 page", h.sent[0] == 302
          and h.sent[2].get("Location", "").startswith(config.AUTH_URL + "?"), h.sent[:3])
    h = _H(); auth.authorize(cfg, h, gq(response_type="code", client_id=GPT, redirect_uri=GPT_CB, code_challenge=gch, code_challenge_method="S256",
                                           state="gpt-st", resource="https://elsewhere.example/mcp"))
    loc = urllib.parse.urlsplit(h.sent[2].get("Location", ""))
    C.add("ChatGPT authorize, another resource: invalid_target back to its redirect, with iss", h.sent[0] == 302 and loc.geturl().startswith(GPT_CB + "?")
          and dict(urllib.parse.parse_qsl(loc.query)).get("error") == "invalid_target" and dict(urllib.parse.parse_qsl(loc.query)).get("iss") == cfg["issuer"], h.sent[:3])
    now = int(time.time())
    gcode = auth_tokens.seal(cfg, "code", {"p": pa, "e": "ana@example.com", "hd": "example.com", "k": None, "c": GPT, "r": GPT_CB, "cc": gch, "a": now, "x": now + 120,
                                       "s": secrets.token_urlsafe(16)})
    def gtok(**over):
        f = {"grant_type": "authorization_code", "code": gcode, "client_id": GPT, "code_verifier": gv, "redirect_uri": GPT_CB, "resource": "https://brain.example.com/mcp"}
        f.update(over); h = _H(urllib.parse.urlencode({k: v for k, v in f.items() if v is not None}).encode()); auth.token(cfg, h, {}); return h.sent
    st = gtok(client_secret="x")
    C.add("ChatGPT token: a client secret is still refused (401)", st[0] == 401 and st[1].get("error") == "invalid_client", st[:2])
    st = gtok(resource="https://elsewhere.example/mcp")
    C.add("ChatGPT token: another resource is refused (invalid_target)", st[0] == 400 and st[1].get("error") == "invalid_target", st[:2])
    st = gtok()
    gat = auth_tokens.unseal(cfg, "at", (st[1] or {}).get("access_token", "")[4:]) if st[0] == 200 else None
    C.add("ChatGPT token: a public client's exchange -> a token pair, its audience the resource, its client ChatGPT's id", st[0] == 200 and gat
          and gat["aud"] == "https://brain.example.com/mcp" and gat["c"] == GPT and gat["p"] == pa and st[1]["refresh_token"].startswith("vxr."), st[:2])
    st = gtok(grant_type="refresh_token", code=None, code_verifier=None, redirect_uri=None, refresh_token=(st[1] or {}).get("refresh_token"))
    C.add("ChatGPT refresh: a new pair", st[0] == 200 and st[1].get("access_token", "").startswith("vxa."), st[:2])
    def posted(door, body):
        h = _H(json.dumps(body).encode()); h.headers["Content-Type"] = "application/json"
        try: door(cfg, h, {})
        except Exception as e: return (type(e).__name__,)
        return h.sent
    for k, v in (("refresh_token", 123), ("resource", 1), ("code", ["x"]), ("client_id", {"a": 1})):
        f = {"grant_type": "refresh_token", "client_id": GPT, "refresh_token": "vxr.x"}; f[k] = v
        st = posted(auth.token, f)
        C.add("token: %s that is not text is refused 400 invalid_request" % k, st[0] == 400 and st[1].get("error") == "invalid_request", st[:2])
    st = posted(auth.token, {"grant_type": "refresh_token", "client_id": GPT, "refresh_token": "vxr.x", "resource": None, "scope": None, "foo": 1})
    C.add("token: a null parameter is absent, and one the door does not read is not judged", st[0] == 400 and st[1].get("error") == "invalid_grant", st[:2])
    st = posted(auth.register, {"redirect_uris": [auth_clients.CLAUDE[0]], "token_endpoint_auth_method": "none", "grant_types": [[1]]})
    C.add("register: grant_types holding a non-text item is refused 400 invalid_client_metadata", st[0] == 400 and st[1].get("error") == "invalid_client_metadata", st[:2])
finally:
    auth_clients.FETCH = None; auth_clients.CIMD_CACHE.clear()

# ---- 2d. what a refused person sees, and what the log says of it ------------------------------------------------------------------
# the client is a local one whose return address holds a quote and tags, as redirect_ok lets it
ODD_CB, ODD_STATE = 'http://127.0.0.1:1/"><b>x</b>', 's"><i>'
h = _H(json.dumps({"redirect_uris": [ODD_CB]}).encode()); h.headers["Content-Type"] = "application/json"; auth.register(cfg, h, {})
ODD = h.sent[1].get("client_id")
C.add("a loopback return address with a quote and tags is registered (what the page must stand)", h.sent[0] == 201 and bool(ODD), h.sent[:2])
INVITED = config.configure(dict(BASE, BRAIN_OPEN_SIGNIN="invited"))


class _Back:
    """the browser's request when it comes back from the provider"""
    def __init__(s, cookie): s.path, s.headers, s.sent = "/api/auth/callback/google", email.message.Message(), None; s.headers["Cookie"] = cookie
    def send(s, st, obj=None, ctype=None, raw=None, headers=()): s.sent = (st, (raw or b"").decode(), list(headers)); return st


def logged(f):
    """-> (what f gave, the refusals it logged)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out): r = f()
    return r, [x for x in out.getvalue().splitlines() if x.startswith("signin: refused")]


def came_back(conf, address, on_list=None, cookie=True, claims_=True, **q):
    """a person starts at the odd client, picks `address` at the provider and comes back -> (status, page, headers, the refusals logged)"""
    was = config.CFG, auth_tokens.CFG, round_trip.id_claims, admit.on_list
    config.CFG, auth_tokens.CFG = conf, cfg
    round_trip.id_claims = lambda *a: {"iss": "https://accounts.google.com", "sub": "g-odd", "email": address, "email_verified": True} if claims_ else None
    if on_list: admit.on_list = on_list
    try:
        h = _H(); auth.authorize(cfg, h, gq(response_type="code", client_id=ODD, redirect_uri=ODD_CB, code_challenge=gch, code_challenge_method="S256", state=ODD_STATE))
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(h.sent[2]["Location"]).query))["state"]
        b = _Back(h.sent[2]["Set-Cookie"].split(";")[0] if cookie else "")
        _, lines = logged(lambda: auth.callback(b, gq(**dict({"state": state, "code": "c0de"}, **q))))
        return b.sent + (lines,)
    finally: config.CFG, auth_tokens.CFG, round_trip.id_claims, admit.on_list = was


def unreadable(*a): raise RuntimeError("no answer from the database")
def links(body): return [html.unescape(x) for x in re.findall(r'href="([^"]*)"', body)]
def tags(body): return re.findall(r"<([a-z!][a-z0-9]*)", body)
def query(u): return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(u).query))


st, body, hs, lines = came_back(sc, "Eve@example.com")
two = links(body)
C.add("not admitted: a page of ours, not a silent return", st == 403 and "Location" not in dict(hs) and "This account cannot open this Brain" in body, (st, hs))
C.add("...it shows the address the provider proved and no other", re.findall(r"[\w.]+@[\w.]+", re.sub(r'href="[^"]*"', "", body)) == ["eve@example.com"], body)
C.add("...it says nothing of a list or of invitations", not re.search("invit|list", re.sub(r'href="[^"]*"', "", body), re.I), body)
C.add("...the return address adds no tag, and the page holds two links only", len(two) == 2 and tags(body) == ["!doctype", "meta", "meta", "meta", "title", "body", "h1", "p", "p", "p", "a", "p", "a"], tags(body))
C.add("...one link goes back to the client with the answer it always got", two[1:] and two[1].startswith(ODD_CB + "?")
      and query(two[1]) == {"error": "access_denied", "error_description": "This account is not admitted.", "state": ODD_STATE, "iss": cfg["issuer"]}, two)
h = _H(); auth.authorize(cfg, h, {k: [v] for k, v in query(two[0]).items()})
C.add("...the other starts the same sign-in again, so another account can be chosen", two[0].startswith(cfg["issuer"] + "/authorize?") and h.sent[0] == 302
      and h.sent[2]["Location"].startswith(config.AUTH_URL + "?") and query(two[0]).get("code_challenge") == gch and query(two[0]).get("state") == ODD_STATE, h.sent[:3])
C.add("...the state cookie is dropped", any(k == "Set-Cookie" and v.startswith("__Host-brain-mcp=;") and "Max-Age=0" in v for k, v in hs), hs)
C.add("...one log line, a fixed word and no address", lines == ["signin: refused: own_domain"], lines)
tagged = came_back(sc, '"<b>x</b>"@example.com')
C.add("an address with tags in it adds none to the page", tagged[0] == 403 and tags(tagged[1]) == tags(body), tagged[1])
off = came_back(INVITED, "eve@gmail.com", on_list=lambda *a: False)
C.add("off the invite list: the very same page, whatever the reason", off[0] == 403 and off[1].replace("eve@gmail.com", "") == body.replace("eve@example.com", ""), off[1])
C.add("...logged by its own word", off[3] == ["signin: refused: not_listed"], off[3])
busy = came_back(INVITED, "eve@gmail.com", on_list=unreadable)
C.add("the invite list cannot be read: busy, try again, and never that the account is not admitted", busy[0] == 503 and "Busy, try again" in busy[1]
      and not re.search("@|invit|list", re.sub(r'href="[^"]*"', "", busy[1]), re.I) and query(links(busy[1])[1]).get("error") == "temporarily_unavailable", busy[:2])
C.add("...logged by its own word", busy[3] == ["signin: refused: list_not_read"], busy[3])
for name, kw, status, word in (("cancelled at the provider", {"error": "access_denied"}, 302, "cancelled"), ("no answer from the provider", {"claims_": False}, 302, "no_answer"),
                               ("back too late, or in another browser", {"cookie": False}, 403, "too_late")):
    got = came_back(sc, "eve@example.com", **kw)
    C.add("%s: as before, and one log line" % name, got[0] == status and got[3] == ["signin: refused: " + word]
          and (status != 302 or dict(got[2])["Location"].startswith(ODD_CB + "?error=access_denied")), got)
auth_clients.FETCH = lambda url, addr: (404, {}, b"")
for name, over, word in (("an unknown client", {"client_id": "made-up"}, "unknown_client"), ("a client whose description is not read", {"client_id": GPT}, "description_not_read"),
                         ("a return address that is not registered", {"redirect_uri": "http://127.0.0.1:1/other"}, "return_address"),
                         ("a return address a browser reads as another site", {"redirect_uri": ODD_CB.replace("http://", "http://evil.example\\@")}, "return_address"), ("no PKCE", {"code_challenge": ""}, "invalid_request")):
    h, ask = _H(), dict({"response_type": "code", "client_id": ODD, "redirect_uri": ODD_CB, "code_challenge": gch, "code_challenge_method": "S256"}, **over)
    _, lines = logged(lambda: auth.authorize(cfg, h, gq(**ask)))
    C.add("%s: refused, and one log line" % name, h.sent[0] in (302, 400) and lines == ["signin: refused: " + word], (h.sent, lines))
auth_clients.CIMD_CACHE[GPT] = (time.time() - 1, {"r": []})
C.add("a description kept past its time is not the reason", auth_clients.why_none(GPT) == "description_not_read")
auth_clients.FETCH = None; auth_clients.CIMD_CACHE.clear()
C.add("/mcp/ is /mcp: the same door, the same call name", all(routes.pick(routes.ROUTES, "POST", p).run == "mcp" and counters.call_name("POST", p) == "mcp" for p in ("/mcp", "/mcp/")))


if not os.environ.get("BRAIN_DSN"):
    print("no BRAIN_DSN: the HTTP flow did not run (offline part only; not a pass of the flow)")
    C.done("mcpauth (offline)")


# ---- 3. the connector flow over HTTP ----------------------------------------------------------------------------------------------
def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


GPORT, APORT = free(), free()
ORIGIN = "http://127.0.0.1:%d" % APORT
CID = BASE["BRAIN_GOOGLE_CLIENT_ID"]
op = keys.fid(1)
NEXT, SEEN = [], []
CB = "https://claude.ai/api/mcp/auth_callback"


class Google(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        f = dict(urllib.parse.parse_qsl(s.rfile.read(int(s.headers["Content-Length"])).decode())); SEEN.append(f)
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GPORT), Google).serve_forever, daemon=True).start()
env = dict(os.environ, API_PORT=str(APORT), BRAIN_OPERATOR=op, BRAIN_GOOGLE_CLIENT_ID=CID, BRAIN_GOOGLE_SECRET_FILE=SECRET,
           BRAIN_GOOGLE_ALLOW="operator@example.com,ana@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0",
           BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="1", BRAIN_BUILD="testbuild")
env.pop("DEV_MOCK_SIGNIN", None)


def start(**kw):
    e = dict(env, **kw)
    p = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=e, stdout=open(os.path.join(TMP, "api.log"), "a"), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p


def req(m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=15)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def hget(hs, name): return [v for k, v in hs if k.lower() == name.lower()]
def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}
def form(d): return urllib.parse.urlencode(d)
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def claims(nonce, **kw):
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": "g-operator", "email": "operator@example.com", "email_verified": True, "hd": "example.com",
         "nonce": nonce, "exp": int(time.time()) + 600}
    c.update(kw); return {k: v for k, v in c.items() if v is not None}


def register(redirects=(CB,)):
    return req("POST", "/api/oauth/register", {"Content-Type": "application/json"}, json.dumps({"redirect_uris": list(redirects), "client_name": "Claude",
               "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}))


def enter_as(client, email="operator@example.com", sub="g-operator", redirect=CB, **kw):
    """authorize -> Google -> callback: -> (code, state back, answer headers, verifier); kw: more of Google's claims (hd=None: a consumer account)"""
    ver = secrets.token_urlsafe(48); chal = sealed_values.b64e(hashlib.sha256(ver.encode()).digest())
    st, _, hs = req("GET", "/api/oauth/authorize?" + form({"response_type": "code", "client_id": client, "redirect_uri": redirect, "code_challenge": chal,
                    "code_challenge_method": "S256", "state": "claude-st", "resource": ORIGIN + "/mcp", "scope": "brain"}))
    g = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit((hget(hs, "Location") or [""])[0]).query))
    ck = jar(hs).get("brain-mcp")
    NEXT[:] = [claims(g.get("nonce"), email=email, sub=sub, **kw)]
    s2, shown, hs2 = req("GET", "/api/auth/callback/google?" + form({"state": g.get("state", ""), "code": "c0de"}), {"Cookie": "brain-mcp=%s" % ck})
    loc = (hget(hs2, "Location") or [""])[0]
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))
    return {"auth": (st, hs, g, ck), "cb": (s2, loc, back, hs2), "verifier": ver, "page": shown}


def tok(client, code, verifier, redirect=CB, f=None):
    return req("POST", "/api/oauth/token", FORM, form(f or {"grant_type": "authorization_code", "code": code, "client_id": client, "code_verifier": verifier,
               "redirect_uri": redirect, "resource": ORIGIN + "/mcp"}))


def rpc(at, method, params=None, i=1):
    st, j, hs = req("POST", "/mcp", {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": "Bearer " + at},
                    json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}))
    return st, j


def tool(at, name, args):
    st, j = rpc(at, "tools/call", {"name": name, "arguments": args})
    r = (j or {}).get("result") or {}
    return r.get("isError"), r.get("structuredContent"), (st, j)


proc = start()
try:
    # discovery, as a client finds it
    st, j, hs = req("POST", "/mcp", {"Content-Type": "application/json"}, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
    wa = " ".join(hget(hs, "WWW-Authenticate"))
    C.add("/mcp with no token: 401 naming the protected-resource metadata", st == 401 and 'resource_metadata="%s/api/oauth/protected-resource"' % ORIGIN in wa, (st, wa))
    st, _, hs = req("POST", "/mcp/", {"Content-Type": "application/json"}, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
    C.add("/mcp/ with no token: the same 401", st == 401 and " ".join(hget(hs, "WWW-Authenticate")) == wa, (st, hs))
    st, prm, _ = req("GET", "/api/oauth/protected-resource")
    C.add("protected-resource metadata: resource /mcp, our issuer", st == 200 and prm["resource"] == ORIGIN + "/mcp" and prm["authorization_servers"] == [ORIGIN + "/api/oauth"], prm)
    a1, a2 = req("GET", "/api/oauth/.well-known/oauth-authorization-server"), req("GET", "/api/oauth/.well-known/openid-configuration")
    C.add("authorization-server metadata at both discovery paths, the same document", a1[0] == a2[0] == 200 and a1[1] == a2[1], (a1[0], a2[0]))
    m = a1[1]
    C.add("metadata: issuer, S256 only, public clients, registration, code + refresh", m["issuer"] == ORIGIN + "/api/oauth" and m["code_challenge_methods_supported"] == ["S256"]
          and m["token_endpoint_auth_methods_supported"] == ["none"] and m["registration_endpoint"] == ORIGIN + "/api/oauth/register"
          and set(m["grant_types_supported"]) == {"authorization_code", "refresh_token"}, m)
    for wk in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
        C.add("root %s: the same resource metadata (Claude Code's `mcp login` probes only the root)" % wk, req("GET", wk)[1] == prm)
    for wk in ("/.well-known/oauth-authorization-server", "/.well-known/oauth-authorization-server/api/oauth", "/.well-known/openid-configuration/api/oauth"):
        C.add("root %s: the same server metadata" % wk, req("GET", wk)[1] == a1[1])
    C.add("root /.well-known/openid-configuration (no path): not ours (404)", req("GET", "/.well-known/openid-configuration")[0] == 404)
    C.add("POST to metadata: 405", req("POST", "/api/oauth/protected-resource", {"Content-Length": "0"})[0] == 405)
    C.add("unknown /api/oauth path: 404", req("GET", "/api/oauth/nope")[0] == 404)
    # registration
    st, reg, _ = register()
    C.add("register: 201, a public client for Claude's callback", st == 201 and reg.get("client_id") and reg["token_endpoint_auth_method"] == "none", (st, reg))
    client = reg["client_id"]
    C.add("register: a foreign redirect refused", register(("https://evil.example/cb",))[0] == 400)
    C.add("register: one good, one foreign: refused", register((CB, "https://evil.example/cb"))[0] == 400)
    C.add("register: a confidential client refused", req("POST", "/api/oauth/register", {"Content-Type": "application/json"},
                                                          json.dumps({"redirect_uris": [CB], "token_endpoint_auth_method": "client_secret_post"}))[0] == 400)
    C.add("register: loopback (Claude Code) allowed", register(("http://localhost:33418/callback",))[0] == 201)
    # authorize
    f = enter_as(client)
    st, hs, g, ck = f["auth"]
    C.add("authorize: 302 to Google, our callback, state vxm_, PKCE, account chooser", st == 302 and (hget(hs, "Location") or [""])[0].startswith(config.AUTH_URL)
          and g.get("state", "").startswith("vxm_") and g.get("redirect_uri") == ORIGIN + "/api/auth/callback/google" and g.get("code_challenge_method") == "S256"
          and g.get("prompt") == "select_account" and g.get("client_id") == CID, g)
    C.add("authorize: its own Lax state cookie (the panel's sign-in cookie untouched)", ck and any(v.startswith("brain-mcp=") and "SameSite=Lax" in v and "HttpOnly" in v for v in hget(hs, "Set-Cookie"))
          and not any(v.startswith("brain-signin=") for v in hget(hs, "Set-Cookie")))
    s2, loc, back, hs2 = f["cb"]
    C.add("callback: 302 to Claude's redirect with code, Claude's state and iss", s2 == 302 and loc.startswith(CB + "?") and back.get("code") and back.get("state") == "claude-st"
          and back.get("iss") == ORIGIN + "/api/oauth", (s2, loc[:80]))
    C.add("callback: no panel session cookie is set", not any(v.startswith("brain-session=") and "Max-Age=0" not in v for v in hget(hs2, "Set-Cookie")))
    C.add("callback: the Google token door got our secret and PKCE", SEEN and SEEN[-1].get("client_secret") == "s3cret-for-test"
          and sealed_values.b64e(hashlib.sha256(SEEN[-1]["code_verifier"].encode()).digest()) == g["code_challenge"])
    C.add("callback: the same Google state twice is refused", req("GET", "/api/auth/callback/google?" + form({"state": g["state"], "code": "c0de"}), {"Cookie": "brain-mcp=%s" % ck})[0] == 403)
    # authorize refusals
    bad = lambda **kw: req("GET", "/api/oauth/authorize?" + form(dict({"response_type": "code", "client_id": client, "redirect_uri": CB, "code_challenge": "x" * 43,
                                                                       "code_challenge_method": "S256", "state": "s"}, **kw)))
    C.add("authorize: unknown client -> 400 page, no redirect", bad(client_id="nope")[0] == 400)
    C.add("authorize: a redirect not registered -> 400 page, no redirect", bad(redirect_uri="https://claude.com/api/mcp/auth_callback")[0] == 400)
    r = bad(code_challenge_method="plain")
    C.add("authorize: no S256 -> error back to the client", r[0] == 302 and "error=invalid_request" in hget(r[2], "Location")[0])
    r = bad(resource="https://other.example/mcp")
    C.add("authorize: another resource -> invalid_target", r[0] == 302 and "error=invalid_target" in hget(r[2], "Location")[0])
    # token
    code, ver = back["code"], f["verifier"]
    C.add("token: a wrong verifier refused", tok(client, code, ver[:-1] + ("A" if ver[-1] != "A" else "B"))[1].get("error") == "invalid_grant")
    C.add("token: another client refused", tok(register()[1]["client_id"], code, ver)[1].get("error") == "invalid_grant")
    st, t, _ = tok(client, code, ver)
    C.add("token: access + refresh, Bearer, 1 h", st == 200 and t.get("access_token", "").startswith("vxa.") and t.get("refresh_token", "").startswith("vxr.")
          and t["token_type"] == "Bearer" and t["expires_in"] == 3600, (st, t))
    C.add("token: a code is used once", tok(client, code, ver)[1].get("error") == "invalid_grant")
    at = t["access_token"]
    # MCP as the operator
    st, j = rpc(at, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
    C.add("mcp: initialize with the connector token", st == 200 and "result" in j, (st, j))
    st, j = rpc(at, "tools/list")
    names = {x["name"] for x in j["result"]["tools"]}
    want = {"brain_whoami", "brain_search", "brain_object", "brain_fact", "brain_link", "brain_document_upsert", "brain_document_edit", "brain_card",
            "whoami", "search", "get_node", "put_node", "put_link", "add_fact", "batch"}
    C.add("mcp: tools/list offers the brain_* tools and the generic calls", want <= names, sorted(want - names))
    e, w, raw = tool(at, "brain_whoami", {})
    C.add("brain_whoami: the operator, our host, the build, agent connector", not e and w["person"] == op and w["host"] == ORIGIN and w["revision"] == "testbuild"
          and w["agent"] == "connector", raw)
    e, w, raw = tool(at, "whoami", {})
    C.add("whoami (generic): the operator", not e and w.get("caller") == op, raw)
    # writes as the operator, through the brain_* tools
    key = "%s" % secrets.token_hex(4)
    e, d, raw = tool(at, "brain_document_upsert", {"key": key, "kind": "note", "title": "Connector test", "body": "line one\nthe zebra-%s two" % key[-8:]})
    C.add("brain_document_upsert: a new document", not e and d.get("created") and d.get("revision"), raw)
    e, s, raw = tool(at, "brain_search", {"q": "zebra-%s" % key[-8:]})
    C.add("brain_search: finds it, with type, key, name and a snippet", not e and s["results"] and s["results"][0]["type"] == "Document" and s["results"][0]["key"] == key
          and s["results"][0]["name"] == "Connector test" and "zebra" in s["results"][0]["snippet"], raw)
    e, o, raw = tool(at, "brain_object", {"id_or_key": key})
    C.add("brain_object by key: the document, its text", not e and o["type"] == "Document" and o["body"].startswith("line one"), raw)
    rev = o["revision"]
    e, x, raw = tool(at, "brain_document_upsert", {"key": key, "kind": "note", "title": "Connector test", "body": "again"})
    C.add("brain_document_upsert over an existing one without base_revision: 409", e and raw[1]["result"]["structuredContent"].get("error", "").startswith("base_revision_required"), raw)
    e, x, raw = tool(at, "brain_document_edit", {"key": key, "base_revision": rev, "edits": [{"old": "line one", "new": "line 1"}, {"lines": [2, 1], "text": "inserted"}]})
    C.add("brain_document_edit: both edits", not e and x["revision"] > rev, raw)
    C.add("brain_document_edit: a stale revision is refused", tool(at, "brain_document_edit", {"key": key, "base_revision": rev, "edits": [{"old": "line 1", "new": "x"}]})[0])
    e, o, _ = tool(at, "brain_object", {"id_or_key": o["id"]})
    C.add("brain_object by id: the edited text", o["body"] == "line 1\ninserted\nthe zebra-%s two" % key[-8:], o.get("body"))
    e, fct, raw = tool(at, "brain_fact", {"about": key, "kind": "note", "body": "{\"text\": \"seen\"}", "source_uri": "test:mcpauth"})
    C.add("brain_fact: written", not e, raw)
    e, n2, raw = tool(at, "brain_document_upsert", {"key": key + "-b", "kind": "note", "title": "B"})
    e, lk, raw = tool(at, "brain_link", {"from_": key, "to": key + "-b", "kind": "104", "evidence": "test:mcpauth"})
    C.add("brain_link by number, with evidence", not e and lk["link"] and lk["fact"], raw)
    e, lk, raw = tool(at, "brain_link", {"from_": key, "to": key + "-b", "kind": "no-such-kind"})
    C.add("brain_link: an unnamed kind is refused (the core knows no names)", e, raw)
    e, cd, raw = tool(at, "brain_card", {"title": "Card %s" % key, "owner": "ops", "about": [key]})
    C.add("brain_card: made and linked about the document (needs panel:link-kinds seeded), or refused for the missing name", (not e and cd["links"] == 1)
          or (e and "panel:link-kinds" in json.dumps(raw)), raw)
    C.add("brain_card: neither about nor waits_on is refused", tool(at, "brain_card", {"title": "x", "owner": "ops"})[0])
    e, o, _ = tool(at, "brain_object", {"id_or_key": key, "fields": ["facts"]})
    C.add("brain_object: the fact is on it", any((x.get("body") or {}).get("kind") == "note" for x in o.get("facts", [])), o)
    # what a connector may not do
    e, x, raw = tool(at, "put_link", {"src": "00000000-0000-0000-0000-000000000001", "dst": o["id"], "kind": 110})
    C.add("connector: may not land a node on «all» (the agent refusal)", e, raw)
    C.add("connector token on /v1: not a way in (401)", req("GET", "/v1/whoami", {"Authorization": "Bearer " + at})[0] == 401)
    st, j, hs = req("POST", "/mcp", {"Content-Type": "application/json", "Authorization": "Bearer " + at[:-3] + "AAA"}, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    C.add("a forged connector token: 401 invalid_token", st == 401 and 'error="invalid_token"' in " ".join(hget(hs, "WWW-Authenticate")))
    rtok = req("POST", "/api/oauth/token", FORM, form({"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": client}))
    C.add("refresh: a new pair", rtok[0] == 200 and rtok[1]["access_token"].startswith("vxa.") and rtok[1]["access_token"] != at, rtok)
    C.add("refresh: another client's refresh refused", req("POST", "/api/oauth/token", FORM, form({"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                                                                                                   "client_id": register()[1]["client_id"]}))[1].get("error") == "invalid_grant")
    # claude.ai's and Claude Code's own Client ID Metadata Documents, fetched for real (claude.ai, over the network)
    CLAUDE_CIMD, CODE_CIMD = "https://claude.ai/oauth/mcp-oauth-client-metadata", "https://claude.ai/oauth/claude-code-client-metadata"
    C.add("metadata: CIMD supported, revoke named", m.get("client_id_metadata_document_supported") is True and m.get("revocation_endpoint") == ORIGIN + "/api/oauth/revoke")
    fc = enter_as(CLAUDE_CIMD)
    C.add("claude.ai by CIMD: authorize -> Google -> code back to claude.ai", fc["auth"][0] == 302 and fc["cb"][1].startswith(CB + "?") and fc["cb"][2].get("code"), (fc["auth"][0], fc["cb"][1][:90]))
    st, tc, _ = tok(CLAUDE_CIMD, fc["cb"][2].get("code", ""), fc["verifier"])
    C.add("claude.ai by CIMD: token", st == 200 and tc.get("access_token", "").startswith("vxa."), (st, tc))
    e, w, raw = tool(tc.get("access_token", ""), "brain_whoami", {})
    C.add("claude.ai by CIMD: brain_whoami is the operator", not e and (w or {}).get("person") == op, raw)
    LB = "http://localhost:43117/callback"
    fk = enter_as(CODE_CIMD, redirect=LB)
    C.add("Claude Code by CIMD: a loopback port it chose is accepted, the code comes back there", fk["cb"][1].startswith(LB + "?") and fk["cb"][2].get("code"), fk["cb"][1][:80])
    C.add("Claude Code by CIMD: token", tok(CODE_CIMD, fk["cb"][2].get("code", ""), fk["verifier"], redirect=LB)[0] == 200)
    # ChatGPT's and the Codex app's published document (chatgpt.com, over the network): private_key_jwt preferred, none also listed
    fg = enter_as(GPT, redirect=GPT_CB)
    C.add("ChatGPT by CIMD: authorize -> Google -> code back to chatgpt.com, with iss", fg["auth"][0] == 302 and fg["cb"][1].startswith(GPT_CB + "?")
          and fg["cb"][2].get("code") and fg["cb"][2].get("iss") == ORIGIN + "/api/oauth", (fg["auth"][0], fg["cb"][1][:90]))
    C.add("ChatGPT by CIMD: token as a public client", tok(GPT, fg["cb"][2].get("code", ""), fg["verifier"], redirect=GPT_CB)[0] == 200)
    C.add("CIMD: a redirect its document does not name -> 400 page", req("GET", "/api/oauth/authorize?" + form({"response_type": "code", "client_id": CLAUDE_CIMD,
          "redirect_uri": "https://claude.com/api/mcp/auth_callback", "code_challenge": "x" * 43, "code_challenge_method": "S256"}))[0] == 400)
    C.add("CIMD: a URL on a private address is not a client (400 page)", req("GET", "/api/oauth/authorize?" + form({"response_type": "code",
          "client_id": "https://127.0.0.1.nip.io/oauth/x", "redirect_uri": CB, "code_challenge": "x" * 43, "code_challenge_method": "S256"}))[0] == 400)
    # revoke
    rv = req("POST", "/api/oauth/revoke", FORM, form({"token": tc["refresh_token"], "client_id": CLAUDE_CIMD}))
    C.add("revoke: 200", rv[0] == 200, rv)
    C.add("revoke: the grant's access token stops working (401)", rpc(tc["access_token"], "tools/list")[0] == 401)
    C.add("revoke: its refresh token is refused", req("POST", "/api/oauth/token", FORM, form({"grant_type": "refresh_token", "refresh_token": tc["refresh_token"],
          "client_id": CLAUDE_CIMD}))[1].get("error") == "invalid_grant")
    C.add("revoke: another grant is untouched", rpc(at, "tools/list")[0] == 200)
    C.add("revoke: garbage still answers 200", req("POST", "/api/oauth/revoke", FORM, form({"token": "nope"}))[0] == 200)
    C.add("token: unsupported grant", req("POST", "/api/oauth/token", FORM, form({"grant_type": "password", "client_id": client}))[1].get("error") == "unsupported_grant_type")
    # a person: their own space only
    fa = enter_as(client, email="ana@example.com", sub="g-ana")
    ta = tok(client, fa["cb"][2]["code"], fa["verifier"])[1]["access_token"]
    e, w, _ = tool(ta, "brain_whoami", {})
    C.add("Ana connects as herself, not the operator", not e and w["person"] != op and not w["operator"], w)
    e, o, raw = tool(ta, "brain_object", {"id_or_key": key})
    C.add("Ana does not see the operator's document (404)", e and raw[1]["result"]["structuredContent"].get("error", "").startswith("not found"), raw)
    C.add("Ana's search does not find it", not tool(ta, "brain_search", {"q": "zebra-%s" % key[-8:]})[1]["results"])
    # a test person for a subagent, from Ana's own connector token
    e, t1, raw = tool(ta, "test_account_new", {})
    tp1, tt1 = (t1 or {}).get("person"), (t1 or {}).get("token")
    C.add("Ana's token makes a test person and a test token", not e and isinstance(tp1, str) and isinstance(tt1, str) and tt1.startswith("vxa."), raw)
    C.add("the test token lives at most Ana's token (1 h)", isinstance((t1 or {}).get("expires"), int) and t1["expires"] <= time.time() + auth_tokens.ACCESS_SECONDS + 5, t1)
    pay = base64.urlsafe_b64decode(tt1[4:].split(".")[0] + "===").decode(errors="replace")
    C.add("the test token shows no address, hd or subject: o holds ids only", "ana@" not in pay and "example.com" not in pay
          and "g-ana" not in pay and "@" not in pay and set(json.loads(pay).get("o", {})) <= {"k", "p", "gi", "x"}, pay[:200])
    e, w, raw = tool(tt1, "whoami", {})
    C.add("on /mcp the test token is the test person", not e and w.get("caller") == tp1 and tp1 != op, raw)
    e, lst, raw = tool(ta, "test_accounts", {})
    C.add("Ana lists her test person", not e and [a["person"] for a in lst.get("accounts", [])] == [tp1], raw)
    C.add("a test token makes no test person", tool(tt1, "test_account_new", {})[0] is True)
    C.add("a test token gets no enter link", tool(tt1, "test_account_enter", {"person": tp1})[0] is True)
    C.add("a test token lists nothing", tool(tt1, "test_accounts", {})[0] is True)
    e, en, raw = tool(ta, "test_account_enter", {"person": tp1})
    C.add("Ana's token gets a one-time enter link on the panel origin", not e and en.get("url", "").startswith(ORIGIN + "/api/auth/test/enter?t="), raw)
    C.add("the operator gets no link for Ana's test person", tool(at, "test_account_enter", {"person": tp1})[0] is True)
    st, j, _ = req("POST", "/v1/test-account", {"Authorization": "Bearer " + ta, "Content-Type": "application/json"}, "{}")
    C.add("POST /v1/test-account takes the connector token too", st == 201 and j.get("token", "").startswith("vxa."), (st, j))
    st, j, _ = req("POST", "/v1/test-account", {"Authorization": "Bearer " + caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op),
                   "Content-Type": "application/json"}, "{}")
    C.add("a signed bearer (no id to revoke) makes no test person (403)", st == 403, (st, j))
    C.add("a test token on /v1 makes no test person (403)", req("POST", "/v1/test-account", {"Authorization": "Bearer " + tt1,
          "Content-Type": "application/json"}, "{}")[0] == 403)
    e, t2, _ = tool(ta, "test_account_new", {"person": tp1}); tt2 = (t2 or {}).get("token")
    req("POST", "/api/oauth/revoke", FORM, form({"token": tt2}))
    C.add("revoking a test token ends it alone", rpc(tt2, "tools/list")[0] == 401 and rpc(tt1, "tools/list")[0] == 200 and rpc(ta, "tools/list")[0] == 200)
    fa2 = enter_as(client, email="ana@example.com", sub="g-ana")
    ta2 = tok(client, fa2["cb"][2]["code"], fa2["verifier"])[1]["access_token"]
    e, t3, _ = tool(ta2, "test_account_new", {"person": tp1}); tt3 = (t3 or {}).get("token")
    C.add("a token from Ana's second connector works", rpc(tt3, "tools/list")[0] == 200)
    req("POST", "/api/oauth/revoke", FORM, form({"token": ta2}))
    C.add("Ana revokes that connector: its test token ends at once (401), the other stays", rpc(tt3, "tools/list")[0] == 401 and rpc(tt1, "tools/list")[0] == 200)
    # C17 (decision 7): a sign-in added to Ana (its record written by the operator, as credential_bind writes it): the seals carry the record's k
    RT = "refresh_token"                                                         # RFC 6749 § 6: the grant's name and its field
    OH = {"Authorization": "Bearer " + caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op), "Content-Type": "application/json"}
    PA = tool(ta, "brain_whoami", {})[1]["person"]
    SB = "g-c17-" + os.urandom(4).hex(); KB = credentials.credential_key(config.ISS[0], SB)
    st, wj, _ = req("POST", "/v1/batch", OH, json.dumps({"ops": [{"op": "node", "key": credentials.CREDENTIAL + KB, "as": "$r",
                    "body": {"kind": "Credential", "person": PA, "m": "a", "via": "c17", "at": "c17"}}, {"op": "link", "src": PA, "dst": "$r", "kind": "see"}]}))
    fb = enter_as(client, "ana@example.com", SB)
    tb = tok(client, fb["cb"][2].get("code", ""), fb["verifier"])[1]
    ab, rb = [next((v for v in tb.values() if str(v).startswith(x)), "") for x in ("vxa.", "vxr.")]
    MC = auth.configure(config.configure(env), env)
    sa, sr = auth_tokens.unseal(MC, "at", ab[4:]) or {}, auth_tokens.unseal(MC, "rt", rb[4:]) or {}
    e, w, raw = tool(ab, "brain_whoami", {})
    C.add("C17: the added sign-in's code gives seals that name Ana and carry the record's k, and its calls are Ana's",
          st == 200 and sa.get("p") == sr.get("p") == PA and sa.get("k") == sr.get("k") == KB and not e and (w or {}).get("person") == PA, (st, sa, sr, raw))
    rid = ((wj.get("results") or [{}])[0] if isinstance(wj, dict) else {}).get("id")
    st = req("PUT", "/v1/node/%s" % rid, OH, json.dumps({"rev": req("GET", "/v1/node/%s" % rid, OH)[1].get("rev"), "set": {"ended": True}}))[0]
    time.sleep(pair.PAIR_REVOKE_TTL + 1)
    C.add("C17: the operator sets ended on the record: within 16 s its seal answers 401 on its calls (bearer_caller) and its refresh is refused",
          st == 200 and rpc(ab, "tools/list")[0] == 401 and tok(client, None, None, f={"grant_type": RT, RT: rb, "client_id": client})[1].get("error") == "invalid_grant")
    fx = enter_as(client, email="eve@example.com", sub="g-eve")
    C.add("an address not admitted: a page that names it, no code and no return to the client by itself", fx["cb"][0] == 403 and fx["cb"][1] == ""
          and "eve@example.com" in fx["page"] and "error=access_denied" in fx["page"], (fx["cb"][:3], fx["page"]))
finally:
    proc.terminate(); proc.wait(5)

# open sign-in through the connector, over HTTP: an outside Google person adds the connector; claim and done refuse it
# (the MCP tools claim and done wrote outside write()'s budget for an open person, as REST's doors do not)
proc = start(BRAIN_OPEN_SIGNIN="1")
try:
    RUN = secrets.token_hex(4)
    fo = enter_as(client, email="alice.%s@gmail.com" % RUN, sub="g-alice-" + RUN, hd=None)
    C.add("open sign-in: authorize sends Google no hd hint (any Google account may choose)", fo["auth"][0] == 302 and "hd" not in fo["auth"][2], fo["auth"][2])
    C.add("open sign-in: an outside person's code comes back to the client", fo["cb"][2].get("code") and "error" not in fo["cb"][2], fo["cb"][2])
    st, to, _ = tok(client, fo["cb"][2].get("code", ""), fo["verifier"])
    ao = (to or {}).get("access_token", "") if isinstance(to, dict) else ""
    so = auth_tokens.unseal(auth.configure(config.configure(dict(env, BRAIN_OPEN_SIGNIN="1")), env), "at", ao[4:]) or {}
    C.add("open sign-in: token for the outside person, sealed m=c with its subject", st == 200 and ao.startswith("vxa.") and so.get("m") == "c"
          and so.get("u") == "g-alice-" + RUN, (st, so))
    e, w, raw = tool(ao, "brain_whoami", {})
    C.add("open sign-in: the outside person's calls are its own, never the operator", not e and (w or {}).get("person") not in (None, op), raw)
    fr = tok(client, None, None, f={"grant_type": "refresh_token", "refresh_token": to.get("refresh_token", ""), "client_id": client})
    C.add("open sign-in: its refresh gives a token sealed m=c again", fr[0] == 200 and (auth_tokens.unseal(auth.configure(config.configure(dict(env,
          BRAIN_OPEN_SIGNIN="1")), env), "at", fr[1].get("access_token", "")[4:]) or {}).get("m") == "c", fr[:2])
    NOQ = "00000000-0000-0000-0000-00000000beef"; OQ = tool(at, "brain_object", {"id_or_key": key})[1]["id"]   # the operator's own node: an empty queue
    e, x, raw = tool(ao, "claim", {"queue": NOQ, "seconds": 1})
    C.add("open person: MCP claim refused with REST's words (no_limited)", e is True and (x or {}).get("error") == "an open person account may not claim queue items", raw)
    e, x, raw = tool(ao, "done", {"item": NOQ, "lease": NOQ, "result": {}})
    C.add("open person: MCP done refused with REST's words (no_limited)", e is True and (x or {}).get("error") == "an open person account may not finish queue items", raw)
    e, x, raw = tool(at, "claim", {"queue": OQ, "seconds": 1})
    C.add("the operator's MCP claim runs (an empty queue: no item)", not e and x == {"item": None}, raw)
    e, x, raw = tool(at, "done", {"item": NOQ, "lease": NOQ, "result": {}})
    C.add("the operator's MCP done runs into the core (refused there, never as an open person)", "open person" not in json.dumps(x), raw)
    e, x, raw = tool(ta, "claim", {"queue": OQ, "seconds": 1})
    C.add("an allow-list person's MCP claim is not refused as an open person's", "open person" not in json.dumps(x), raw)
finally:
    proc.terminate(); proc.wait(5)

# admission narrowed: Ana off the allow-list -> her token and her refresh stop working; a new release epoch keeps the operator's
proc = start(BRAIN_GOOGLE_ALLOW="operator@example.com", BRAIN_SESSION_EPOCH="2")
try:
    C.add("after a release: the operator's connector token still works", rpc(at, "tools/list")[0] == 200)
    C.add("off the allow-list: Ana's token 401", rpc(ta, "tools/list")[0] == 401)
    C.add("off the allow-list, Ana's test token is not cut at once (ids only): it ends at its expiry, at most 1 h after it was made",
          rpc(tt1, "tools/list")[0] == 200 and t1["expires"] <= time.time() + auth_tokens.ACCESS_SECONDS)
finally:
    proc.terminate(); proc.wait(5)
proc = start(BRAIN_MCP_EPOCH="2")
try: C.add("a new BRAIN_MCP_EPOCH ends every connector", rpc(at, "tools/list")[0] == 401)
finally: proc.terminate(); proc.wait(5)
C.done("mcpauth")
