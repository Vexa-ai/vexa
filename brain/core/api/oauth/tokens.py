"""The connector's codes and tokens: sealed, opened, used once and revoked."""

import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid

from core.api import erase
from core.api.records import keys
from core.api.request import context
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import owned_people
from core.api.signin import ended
from core.api.signin import sealed_values
from core.api.signin import session as signin_used_once
from core.api.signin import test_people

CFG = None   # auth.configure's answer; None: off (it needs Google sign-in)
PREFIX = "/api/oauth"
STATE_PREFIX = "vxm_"
CODE_SECONDS, ACCESS_SECONDS, REFRESH_SECONDS, MAX_SECONDS = 120, 3600, 30 * 86400, 90 * 86400
LOCK = threading.Lock()
SCOPE = "brain"


# ---- pure ----------------------------------------------------------------------------------------------------------------------
def seal(cfg, t, d): return sealed_values.seal(cfg["k"], dict(d, t=t, g=cfg["g"]))


def unseal(cfg, t, v):
    d = sealed_values.unseal(cfg["k"], v) if isinstance(v, str) and 0 < len(v) <= 4096 else None
    if not d or d.get("t") != t or d.get("g") != cfg["g"]: return None
    x = d.get("x")
    if x is not None and (not isinstance(x, int) or isinstance(x, bool) or x < time.time()): return None
    return d


def pkce_ok(verifier, challenge):
    """RFC 7636 S256: 43..128 unreserved characters, base64url(sha256(verifier)) == challenge"""
    if not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9\-._~]{43,128}", verifier) or not isinstance(challenge, str): return False
    return hmac.compare_digest(sealed_values.b64e(hashlib.sha256(verifier.encode()).digest()), challenge)


def revoked(g):
    """the grant ended, here or on any replica (ended.py)"""
    return isinstance(g, str) and ended.ended(g)


def used_once(k, until):
    """True the first time k is used, on any replica (signin/session.py), False after or when that cannot be told"""
    return signin_used_once.use("mcp", k, until)


def person_ok(cfg, d):
    """the token's person is still admitted, as session.session_caller re-checks a cookie: an allow-list person (m absent or "a") by
    admit.admitted on its address, never the install root; an open person (m "c") while open sign-in is on, its
    address outside our domains (admit.open_person), on the invite list when sign-in is "invited", never the operator. An open
    person's calls run on an open person's budget (AGENT.limited), as its cookie's"""
    sc = config.CFG
    if not sc: return None
    op, m = keys.OPERATOR, d.get("m", "a")
    if m == "a":
        if not admit.admitted(sc, d.get("e"), d.get("hd")): return None
        if d.get("p") == op: return None   # nobody signs in as the install root
    elif m == "c":
        if not admit.open_person(sc, d.get("e")) or d.get("p") == op: return None   # open sign-in off: every open token stops
        if not admit.invited(sc, d.get("e"), d.get("u")): return None   # "invited": off the list: the token stops
    else: return None
    try: p = str(uuid.UUID(d.get("p")))
    except Exception: return None
    if d.get("k") and not credentials.credential_live(d.get("k"), p): return None   # an added sign-in's seals stop with its record
    if erase.erased(p): return None                                         # an erased account's connector tokens stop at once
    if m == "c": context.AGENT.limited = p   # an open person's budget, as session.session_caller
    return p


# ---- the bearer, read by server/caller.py on /mcp and on the doors whose auth is "connector" --------------------------------------
def bearer_caller(token):
    """an access token we issued -> its person (still admitted), or None. A test token (m "t") -> its test person while its
    owner's credential lives (test_caller)"""
    cfg = CFG
    if not cfg or not token.startswith("vxa."): return None
    d = unseal(cfg, "at", token[4:])
    if not d or d.get("aud") != cfg["resource"] or revoked(d.get("gi")): return None
    if d.get("m") == "t": return test_caller(d)
    return person_ok(cfg, d) if d.get("m", "a") in ("a", "c") else None


def claims(token):
    """the claims of a live access token (bearer_caller already said yes on this request): what server/caller.py keeps as the
    request's credential (AGENT.cred), so the test-account doors can tell an owner's token from a test token"""
    return unseal(CFG, "at", token[4:]) if CFG and isinstance(token, str) and token.startswith("vxa.") else None


TEST_TOKEN_SECONDS = 3600   # a test token's longest life


def test_caller(d):
    """a test token -> its test person, or None: the id recomputes from its owner (test_people.test_id), neither is erased, and the
    owner's credential it was sealed with still lives (owned_people.owner_bound: a revoked or expired connector token or a signed-out
    session ends it). Its calls run on an open person's budget (AGENT.limited), as its cookie's"""
    t, n, p = d.get("w"), d.get("n"), d.get("p")              # w: the owner ("t" is the seal's own type field)
    if not (isinstance(t, str) and isinstance(n, str) and isinstance(p, str)) or p != test_people.test_id(keys.OPERATOR, t, n): return None
    o = d.get("o")
    if erase.erased(p) or not isinstance(o, dict) or o.get("p") != t or not owned_people.owner_bound(o): return None
    if test_people.e2e_marked(t, p): return None               # the owner's end-to-end test person: their own browser only
    context.AGENT.limited = p
    return p


def test_token(cfg, person, owner, n, o):
    """a test token for the test person `person` of `owner`, sealed with o (owned_people.owner_seal: the owner's credential, kept only
    as what owner_bound re-checks): -> (token, expiry). Its life: at most the owner credential's, at most TEST_TOKEN_SECONDS.
    Its own grant id, so POST /api/oauth/revoke ends it alone"""
    x = min(int(time.time()) + TEST_TOKEN_SECONDS, int(o["x"]))
    return "vxa." + seal(cfg, "at", {"p": person, "m": "t", "w": owner, "n": n, "o": o, "aud": cfg["resource"], "gi": secrets.token_urlsafe(12),
                                     "x": x, "s": secrets.token_urlsafe(12)}), x
