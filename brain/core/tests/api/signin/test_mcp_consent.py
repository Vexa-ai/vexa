"""A connector's sign-in asks the person on a page of ours before any code exists: the page names the client in its own words
(escaped), where the code goes and the person's address; Allow is this browser's same-origin press on this very page, once, for
five minutes; Refuse sends access_denied. Claude, ChatGPT and a loopback client still end with tokens; a renewal shows no page.
No database: the identity provider and the people are invented here.
  python3 core/tests/api/signin/test_mcp_consent.py   [CONSENT_PAGES=<dir>: also writes the pages shown, for a picture]"""

import email.message
import hashlib
import io
import json
import os
import secrets
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.oauth import auth
from core.api.oauth import clients as auth_clients
from core.api.oauth import tokens as auth_tokens
from core.api.signin import config
from core.api.signin import new_account
from core.api.signin import sealed_values
from core.tests import client

TMP = tempfile.mkdtemp(prefix="mcp-consent-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("invented-for-test\n")
KEY = os.path.join(TMP, "session.key"); open(KEY, "wb").write(os.urandom(32))
ORIGIN = "https://brain.example.test"
config.CFG = config.configure({"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.example.test", "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_SESSION_KEY_FILE": KEY,
                               "BRAIN_GOOGLE_ALLOW": "ana@example.test", "BRAIN_GOOGLE_HD": "example.test", "BRAIN_OPEN_SIGNIN": "1",
                               "PANEL_ORIGIN": ORIGIN, "BRAIN_OPERATOR": "00000000-0000-4000-8000-000000000001"})
auth_tokens.CFG = CFG = auth.configure(config.CFG, {})

# ---- the invented identity provider and people: a code names who chose; "ana" is on the allow-list, "sam" a stranger (open sign-in) ----
PEOPLE = {"code-ana": ("11111111-1111-4111-8111-111111111111", "ana@example.test", "example.test", None, "a", None),
          "code-sam": ("22222222-2222-4222-8222-222222222222", "sam@stranger.example.test", None, None, "c", "sub-sam")}
new_account.provider_person = lambda cfg, code, verifier, nonce: PEOPLE.get(code, (None, "refused", None, None, None, None))
USED = set()
def used_once(k, until):
    if k in USED: return False
    USED.add(k); return True
auth_tokens.used_once = used_once
auth_tokens.person_ok = lambda cfg, d: d.get("p") if d.get("p") in {p[0] for p in PEOPLE.values()} else None
auth_tokens.revoked = lambda g: False


class H:
    """one request as the handler holds it; send() keeps the answer"""
    def __init__(s, method, path, headers=None, body=b""):
        s.command, s.path, s.rfile, s.close_connection = method, path, io.BytesIO(body), False
        s.headers = email.message.Message()
        for k, v in (headers or {}).items(): s.headers[k] = v
        if body: s.headers["Content-Length"] = str(len(body))
        s.status = s.obj = s.raw = None; s.out = []
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        s.status, s.obj, s.raw, s.out = status, obj, raw, list(headers)
    def hdr(s, k): return next((v for n, v in s.out if n.lower() == k.lower()), None)
    def cookies(s): return [v for n, v in s.out if n == "Set-Cookie"]
    def text(s): return (s.raw or b"").decode()


def run(method, path, headers=None, body=b""):
    h = H(method, path, headers, body)
    p, _, qs = path.partition("?")
    q = urllib.parse.parse_qs(qs, keep_blank_values=True)
    if p == "/api/auth/callback/google": auth.callback(h, q)
    else: auth.answer(h, method, p, q)
    return h


def jar(h):
    """the browser keeps the connector cookie this answer set (or dropped)"""
    for c in h.cookies():
        name, _, v = c.split(";")[0].partition("=")
        if name == CFG["cookie"]: return v
    return None


def register(redirects, name):
    h = run("POST", "/api/oauth/register", {"Content-Type": "application/json"},
            json.dumps({"redirect_uris": redirects, "client_name": name}).encode())
    return h.obj["client_id"]


def start(cid, red, who="code-ana"):
    """authorize, then the invented provider's return -> (the callback's answer, the browser's cookie, verifier, the client's state)"""
    verifier, cs = secrets.token_urlsafe(48), secrets.token_urlsafe(8)
    cc = sealed_values.b64e(hashlib.sha256(verifier.encode()).digest())
    a = run("GET", "/api/oauth/authorize?" + urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": red,
            "code_challenge": cc, "code_challenge_method": "S256", "state": cs}))
    ck = jar(a)
    gstate = urllib.parse.parse_qs(urllib.parse.urlsplit(a.hdr("Location")).query)["state"][0]
    cb = run("GET", "/api/auth/callback/google?" + urllib.parse.urlencode({"state": gstate, "code": who}), {"Cookie": "%s=%s" % (CFG["cookie"], ck)})
    return cb, jar(cb), verifier, cs


def nonce(page):
    return page.split("name=f value='", 1)[1].split("'", 1)[0]


PRESS = {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1", "Sec-Fetch-Dest": "document",
         "Content-Type": "application/x-www-form-urlencoded"}


def press(ck, f, a="allow", **change):
    hd = dict(PRESS, **({"Cookie": "%s=%s" % (CFG["cookie"], ck)} if ck else {}))
    for k, v in change.items():
        k = k.replace("_", "-")
        if v is None: hd.pop(k, None)
        else: hd[k] = v
    return run("POST", "/api/oauth/consent", hd, urllib.parse.urlencode({"a": a, "f": f}).encode())


def back_of(h):
    loc = h.hdr("Location") or ""
    return loc, dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))


def exchange(cid, red, code, verifier):
    return run("POST", "/api/oauth/token", {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(
        {"grant_type": "authorization_code", "client_id": cid, "redirect_uri": red, "code": code, "code_verifier": verifier}).encode())


C = client.Checks()
CLAUDE, CHATGPT, LOOP = auth_clients.CLAUDE[0], auth_clients.CHATGPT[0], "http://127.0.0.1:53682/callback"
PAGES = os.environ.get("CONSENT_PAGES")

# ---- Allow, for each kind of client: no code before the press; after it, tokens ----
for label, red in (("Claude", CLAUDE), ("ChatGPT", CHATGPT), ("a loopback client", LOOP)):
    cid = register([red], label + " connector")
    cb, ck, verifier, cs = start(cid, red)
    page = cb.text()
    C.add("%s: after the provider, a page of ours (200), not a redirect" % label, cb.status == 200 and cb.hdr("Location") is None, (cb.status, cb.hdr("Location")))
    C.add("%s: no code exists before Allow (none in the page, no redirect)" % label, "code=" not in page and cb.hdr("Location") is None and auth_tokens.unseal(CFG, "code", ck or "") is None, cb.out)
    host = urllib.parse.urlsplit(red).netloc
    C.add("%s: the page names the client as given by itself, where the code goes and the address" % label,
          "“%s connector”" % label in page and "gives itself" in page and host in page and "ana@example.test" in page, page[:400])
    csp = cb.hdr("Content-Security-Policy") or ""
    C.add("%s: not framable (frame-ancestors 'none', X-Frame-Options DENY)" % label, "frame-ancestors 'none'" in csp and cb.hdr("X-Frame-Options") == "DENY", cb.out)
    C.add("%s: no form-action and no opener policy, so the client's own hops and popups go on" % label,
          "form-action" not in csp and cb.hdr("Cross-Origin-Opener-Policy") is None and "default-src 'none'" in csp, (csp, cb.out))
    C.add("%s: the pending grant lives in this browser's HttpOnly cookie, five minutes" % label,
          any("HttpOnly" in c and "Max-Age=%d" % auth.CONSENT_SECONDS in c for c in cb.cookies()) and ck, cb.cookies())
    if PAGES and label == "Claude": open(os.path.join(PAGES, "consent.html"), "w").write(page)
    al = press(ck, nonce(page))
    loc, got = back_of(al)
    C.add("%s: Allow -> 303 to its redirect with a code and its state" % label, al.status == 303 and loc.startswith(red) and got.get("code") and got.get("state") == cs, (al.status, loc[:120]))
    tk = exchange(cid, red, got.get("code"), verifier)
    C.add("%s: the code gives tokens at the token door" % label, tk.status == 200 and str(tk.obj.get("access_token", "")).startswith("vxa."), (tk.status, tk.obj))
    if label == "Claude": first = (cid, tk.obj)

# ---- an existing connector's renewal: the token door only, no page, keeps working ----
cid, tk = first
rf = run("POST", "/api/oauth/token", {"Content-Type": "application/x-www-form-urlencoded"},
         urllib.parse.urlencode({"grant_type": "refresh_token", "client_id": cid, "refresh_token": tk["refresh_token"]}).encode())
C.add("renewal: 200 with new tokens, as JSON (no page)", rf.status == 200 and rf.obj.get("refresh_token") and rf.raw is None, (rf.status, rf.obj))
C.add("renewal: the new access token reaches /mcp's caller", auth_tokens.bearer_caller(rf.obj["access_token"]) == PEOPLE["code-ana"][0])

# ---- Refuse -> access_denied, no code ----
cid = register([CLAUDE], "Refused one")
cb, ck, verifier, cs = start(cid, CLAUDE)
rf = press(ck, nonce(cb.text()), "deny")
loc, got = back_of(rf)
C.add("Refuse: 303 to the redirect with error=access_denied and its state, no code", rf.status == 303 and got.get("error") == "access_denied" and got.get("state") == cs and "code" not in got, loc)

# ---- a link started by another browser: the press without this browser's cookie, or with another's ----
cid = register([CLAUDE], "Other browser")
cb, ck, verifier, cs = start(cid, CLAUDE)
cb2, ck2, _, _ = start(cid, CLAUDE)
for why, h in (("no cookie", press(None, nonce(cb.text()))), ("another browser's cookie", press(ck2, nonce(cb.text())))):
    C.add("another browser (%s): 403, no redirect, no code" % why, h.status == 403 and h.hdr("Location") is None, (h.status, h.out))

# ---- a forged origin: refused, and the person's own press still works after it ----
for why, ch in (("a foreign Origin", {"Origin": "https://evil.example.test"}), ("no Origin", {"Origin": None}), ("Origin null", {"Origin": "null"}),
                ("cross-site", {"Sec-Fetch-Site": "cross-site"}), ("same-site, not same-origin", {"Sec-Fetch-Site": "same-site"}),
                ("not a person's navigation (fetch)", {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}),
                ("no user activation", {"Sec-Fetch-User": None}), ("with a token", {"Authorization": "Bearer x"})):
    h = press(ck, nonce(cb.text()), **ch)
    C.add("forged press (%s): 403, no code" % why, h.status == 403 and h.hdr("Location") is None, (h.status, h.out))
ok = press(ck, nonce(cb.text()))
C.add("after the forged ones the person's own press still works", ok.status == 303 and back_of(ok)[1].get("code"), ok.out)

# ---- a replay: the same press again ----
again = press(ck, nonce(cb.text()))
C.add("replay of Allow: 403, no second code", again.status == 403 and again.hdr("Location") is None, (again.status, again.out))

# ---- ended: past its five minutes ----
auth.CONSENT_SECONDS, keep = -1, auth.CONSENT_SECONDS
cb, ck, verifier, cs = start(register([CLAUDE], "Late"), CLAUDE)
auth.CONSENT_SECONDS = keep
late = press(ck, nonce(cb.text()))
C.add("after its minutes: 403, no code", late.status == 403 and late.hdr("Location") is None, (late.status, late.out))

# ---- a client name with tags is text ----
cid = register([CLAUDE], "<script>alert(1)</script><b onclick=x>Evil</b>")
cb, ck, _, _ = start(cid, CLAUDE)
page = cb.text()
C.add("a client name with tags is escaped: no tag of it in the page", "<script" not in page and "<b " not in page and "&lt;script&gt;" in page, page[:600])
if PAGES: open(os.path.join(PAGES, "consent-tags.html"), "w").write(page)

# ---- a stranger signing in to their own empty space (open sign-in) sees their own address ----
cb, ck, verifier, cs = start(register([CHATGPT], "ChatGPT"), CHATGPT, "code-sam")
C.add("a stranger (open sign-in): the page names their own address", cb.status == 200 and "sam@stranger.example.test" in cb.text(), cb.text()[:400])
al = press(ck, nonce(cb.text()))
code = auth_tokens.unseal(CFG, "code", back_of(al)[1].get("code") or "")
C.add("a stranger's Allow: the code carries their open mode and subject", bool(code) and code.get("m") == "c" and code.get("u") == "sub-sam", code)

# ---- the provider's cancel still goes straight back with access_denied (no page needed: no person) ----
cid = register([CLAUDE], "Cancel")
verifier = secrets.token_urlsafe(48)
a = run("GET", "/api/oauth/authorize?" + urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CLAUDE,
        "code_challenge": sealed_values.b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256", "state": "s1"}))
gs = urllib.parse.parse_qs(urllib.parse.urlsplit(a.hdr("Location")).query)["state"][0]
cx = run("GET", "/api/auth/callback/google?" + urllib.parse.urlencode({"state": gs, "error": "access_denied"}), {"Cookie": "%s=%s" % (CFG["cookie"], jar(a))})
C.add("the provider's cancel: back with access_denied", cx.status == 302 and "error=access_denied" in (cx.hdr("Location") or ""), cx.out)
C.done("mcp consent")
