"""The account/billing page (/account) and /pricing, served to a SIGNED-OUT visitor.
  WEBAPP=http://127.0.0.1:18641 BRAIN_API=http://127.0.0.1:18640 BRAIN_SEED=results/seed.json .venv/bin/python core/tests/api/server/test_account.py
Signed in (STAND ONLY — dev mock sign-in): on the webapp origin WEBAPP=http://127.0.0.1:18641 (needs BRAIN_SIGNER_KEY to sign
the test persons in)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, re, sys, urllib.request, urllib.error

C = client.Checks()
UNAVAILABLE = {"billing_resolved": False, "billing_state": "unavailable"}   # the fixed answer of the route map (rev 2)
S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))


WEBO = os.environ.get("WEBAPP", "http://127.0.0.1:18641").rstrip("/")   # the operator's pages live only on the webapp origin


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a): return None


def get(path, base=None):
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request((base or client.API) + path), timeout=30) as r: return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e: return e.code, e.headers, e.read()


for p, _word in (("/account", "Account"), ("/pricing", "Pricing")):
    s0, h0, _ = get(p)
    C.add("%s on the panel origin -> 302 to the webapp origin (the operator wrote it), never sandboxed here" % p,
          s0 == 302 and h0["Location"].replace("localhost", "127.0.0.1") == WEBO.replace("localhost", "127.0.0.1") + p, (s0, h0.get("Location")))
    st, h, b = get(p, WEBO); page = b.decode(errors="replace")
    C.add("%s with no token -> 200 text/html, the lifted page" % p, st == 200 and h["Content-Type"].startswith("text/html") and "/_next/static/" in page, st)
    C.add("%s on the webapp origin is not sandboxed and carries the page node's own CSP" % p, not any("sandbox" in c for c in (h.get_all("Content-Security-Policy") or [])) and any("default-src" in c for c in (h.get_all("Content-Security-Policy") or [])), h.get_all("Content-Security-Policy"))
    assets = sorted(set(re.findall(r'(?:src|href)="(/_next/static/[^"]+)"', page)))
    bad = [a for a in assets if get(a, WEBO)[0] != 200]
    C.add("%s: every /_next/static asset it names loads (%d)" % (p, len(assets)), assets and not bad, bad[:3])
st, h, b = get("/api/auth/session")
C.add("/api/auth/session signed out -> 200 {} (next-auth's own signed-out answer), CORS * for the sandboxed page",
      st == 200 and json.loads(b) == {} and h["Access-Control-Allow-Origin"] == "*", (st, b[:60]))
miss = [(p, get(p)[0]) for p in ("/api/account/usage", "/api/account/billing-state", "/api/account/spend-cap", "/api/admin/tokens")]
C.add("signed out, the account data routes answer 404, never invented data", all(s == 404 for _, s in miss), miss)
st, _, b = get("/api/stripe/bot-balance")
C.add("signed out, bot-balance gives the fixed unavailable answer (route map rev 2: nothing runs)", st == 200 and json.loads(b) == UNAVAILABLE, (st, b[:80]))
s7, _, _ = get("/v1/bytes/" + S["seeds"]["web:account:/account.html"])
C.add("the account page node is shared with «all»", s7 == 200, s7)

# ---- signed in, on the webapp origin (STAND ONLY — dev mock sign-in) ----------------------------------------------------------
import http.cookiejar, uuid as _uuid
WEB = os.environ.get("WEBAPP", "http://127.0.0.1:18641")


class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a, **k): return None


def browser():
    j = http.cookiejar.CookieJar()
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(j), NoRedir)
    def req(path, data=None, ctype="application/json"):
        r = urllib.request.Request(WEB + path, data=data, method="POST" if data is not None else "GET", headers={"Content-Type": ctype} if data is not None else {})
        try:
            with o.open(r, timeout=30) as x: st, h, b = x.status, x.headers, x.read()
        except urllib.error.HTTPError as e: st, h, b = e.code, e.headers, e.read()
        try: j_ = json.loads(b)
        except ValueError: j_ = None
        return st, h, b, j_
    return req, j


RUN = _uuid.uuid4().hex[:6]
def person(name):
    p = str(_uuid.uuid4()); t = client.token(p)
    client.call("POST", "/v1/node", {"id": p, "body": {"kind": "Person", "name": "%s (account %s)" % (name, RUN), "email": "%s-%s@stand.test" % (name.lower(), RUN)}}, tok=t)
    return p

pa = person("Ana"); pb = person("Ben")
ra, ja = browser(); rb, jb = browser()
st, h, _, _ = ra("/dev/signin", ("sub=" + pa).encode(), "application/x-www-form-urlencoded")
ck = h.get("Set-Cookie") or ""
C.add("webapp origin: dev sign-in sets an HttpOnly cookie and lands on /account", st == 303 and "HttpOnly" in ck and h["Location"].startswith("/account"), (st, ck[:40]))
rb("/dev/signin", json.dumps({"sub": pb}).encode())
# (worker rebuild): the account routes ran a Script; nothing runs from the brain now. Until a later build
# brings them back as declared reads, signed in they give fixed answers: session {}, no tokens door, the rest unavailable.
st, _, _, s_ = ra("/api/auth/session")
C.add("signed in as A: /api/auth/session -> 200 {} (a fixed answer; no script runs)", st == 200 and s_ == {}, (st, s_))
C.add("A: /api/admin/tokens -> 404 (removed from the route map)", ra("/api/admin/tokens")[0] == 404)
for p_ in ("/api/stripe/bot-balance", "/api/account/billing-events", "/api/account/billing-state", "/api/account/spend-cap"):
    st, _, _, x = ra(p_)
    C.add("A: %s -> the fixed unavailable answer" % p_, st == 200 and x == UNAVAILABLE, (st, x))
C.add("A: /api/account/usage -> 404 (no usage node; page shows no usage)", ra("/api/account/usage")[0] == 404)
st, _, _, t = ra("/api/stripe/topup", json.dumps({"product": "bot", "amount_cents": 1500}).encode())
C.add("A: top up -> 503 unavailable (no script, no fake Stripe redirect)", st == 503 and t == {k: v for k, v in UNAVAILABLE.items() if k != "billing_resolved"}, (st, t))
r0, _ = browser()
C.add("signed out on the webapp origin: session {} and bot-balance unavailable", r0("/api/auth/session")[3] == {} and r0("/api/stripe/bot-balance")[3] == UNAVAILABLE)
st, h, b, _ = r0("/account")
C.add("webapp origin serves /account unsandboxed (own CSP, no sandbox)", st == 200 and b"/_next/static/" in b and "sandbox" not in " ".join(h.get_all("Content-Security-Policy") or []), h.get_all("Content-Security-Policy"))
blocked = [(p_, r0(p_)[0]) for p_ in ("/panel", "/app", "/mcp", "/v1/health", "/v1/whoami", "/v1/bytes/" + S["seeds"]["web:account:/account.html"])]
C.add("webapp origin does not serve /panel, the token-holding frame, /mcp or /v1: 308 to the panel origin, no body", all(s_ == 308 for _, s_ in blocked), blocked)
st, _, _, _ = r0("/api/stripe/topup", json.dumps({"amount_cents": 100}).encode())
C.add("signed out: top up refused (503 unavailable)", st == 503, st)
C.add("cookie cleared (signed out) -> session {}", (lambda: (ja.clear(), ra("/api/auth/session")[3]))()[1] == {} )
C.done("account")
