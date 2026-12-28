"""A session: the cookie that holds it, and the person it stands for.

Sign-in with OpenID Connect inside the core: no second key and no pass-through. The core sets its own session cookie, and the /v1 doors
read it. Which provider: its declaration (provider.py; shared/deploy/signin/<id>.json, outside the core), read at import: its doors,
issuers, scope, picture host and environment names. Below, <ALLOW> is the setting named by the declaration's env prefix and ALLOW
(likewise <CLIENT_ID>, <SECRET_FILE>, <HD>, <OPERATOR>, <TOKEN_URL>, <TEST>).

What it adds to the core:
  * paths on the main origin (server/routes.py): GET /api/auth/providers, GET signin_path(), GET callback_path() (/api/auth/signin/<id>,
    /api/auth/callback/<id>), POST /api/auth/signout, and the test-person and own-delete paths answer() names. Off (<CLIENT_ID> unset)
    they are answered as any undeclared path.
  * one more way to call (routes.AUTH "session"): the cookie this module sets, read by server/caller.py for the /v1 doors that need a
    caller and for a person's own same-site read of bytes; never for /mcp, never when an Authorization header is sent.
Who may sign in (allow-list mode, always on): an account of the provider whose address is on <ALLOW>, verified by the provider (its
verified claim is the boolean true), and whose id token's domain claim (`hd`) names the address's own domain, which is on <HD>. Every
admitted account is a person whose id is derived from its subject alone, and its own person node is made, as that person, at its first
sign-in. The operator is a role, not an account: nobody signs in as the install root (keys.OPERATOR, the database's core_operator(): the
seed key space, the deploy tooling's and brain-api's own identity). <OPERATOR> must be on <ALLOW> but names no identity: that address
signs in as its own person, which an attach may send to the person who holds the operator's role. The role is
membership of operator:group; its rights need a step-up (step_up.elevated: a session signed in at signin_path()?elevate=1 with the
provider's fresh re-authentication, for FRESH_SECONDS), which request/transaction.py marks on the transaction as core.elevated. An open
session steps up too when its person is on the operator's invite list, or named in its settings, and a member of operator:group
(open_may_step_up); while it is stepped up its write fence and write budget are lifted (context.fenced), and nothing else of its open limits.
More providers (off by default; BRAIN_SIGNIN_PROVIDERS, provider.added): each provider the operator adds signs people in beside the
declared one, at its own signin_path and callback_path, through the same start, callback and checks, run with its own settings
(cfg["added"]; doors() names the provider of a settings dict). The state, the session and every seal made from it carry which provider
it was (`i`, the settings' tag), and are refused through any other. Its people are always open persons, with ids of their own
issuer (open_id): an address equal to someone else's joins nothing, no sign-in of it is added to a person or approves one,
it never steps up, and its word on an address is not the verified_email others act on. Admission: its domains, else the open sign-in mode.
The confirm origin and the MCP connector sign in with the declared provider alone.
Open sign-in (off by default, on with BRAIN_OPEN_SIGNIN=1): also any other account of the provider whose
address it verified, personal accounts included, except an address in a domain of <HD> (our own domains sign in only
through the allow-list, with the provider's `hd` proof). An open person is a person of its subject, never the operator; at its first
sign-in one write makes, as that person, its person node and its private group (key account-group:<person>, the person its only
member); then the operator makes its node budget (a Budget node keyed node-budget:<person> in the operator's namespace, meter "nodes",
limit BRAIN_OPEN_NODES; the core lets only the operator write a limit) and grants the person `see` on it (it reads its meter,
and holds no right there). Every node an open person makes after is counted there by limits/budget.py, as the operator, in the open
person's own transaction; an open person with no budget makes no node (fail closed). An open person's id has its own namespace (open_id).
New open persons are limited per address (BRAIN_OPEN_RATE_ADDRESS sign-ins a minute) and in all (BRAIN_OPEN_RATE_MINUTE new persons a
minute), in this process: with N replicas the limits are N times these. An open person's writes are budgeted too
(limits/budget.py): BRAIN_OPEN_WRITES_DAY ops a UTC day, exact across replicas (a meter on its Budget node), and
BRAIN_OPEN_WRITES_MINUTE ops a minute in this process (N times across replicas); its request bodies are capped at
BRAIN_OPEN_BODY_CAP bytes (everyone else: operations.BODY_MAX). BRAIN_OPEN_BUDGET=count (the default: limits ship switched off) counts
every op on the same meters and refuses none for count (budget.COUNT_ONLY); limit, the operator's flag, refuses. The body
cap holds in both. At the connections broker an open session reaches only its own connections, keys and services (connections/calls.py),
and it is never admitted on the confirm origin (its settings carry no open sign-in). An open session carries its mode (m: "c") and every
request re-checks it, so turning the mode off (and the pods restarting with it) ends every open session at once, whatever the session
key; an allow-list session (m: "a") is checked only against the allow-list. The MCP connector (oauth/auth.py) admits whoever may sign in here.
What a session may not do (the same refusals as a token with an `agent` claim; context.BROWSER_CLAIM): vouch, write limits, releases or
caps, land a node on "all". Sign and erase need the person's own signature over the content, which no cookie carries. A write (any method
but GET) needs this site's own Origin header and no Sec-Fetch-Site: cross-site.
Sessions: an HMAC-SHA256 seal with a key from BRAIN_SESSION_KEY_FILE (one key for every replica) and a generation made from that key
and BRAIN_SESSION_EPOCH ("1" unless the operator sets another to end every session on purpose; a release never does); with no key file, a key
and a generation made fresh at each start (one process: a restart ends every session). Signed out: the cookie is dropped, the process that
served the sign-out refuses its id at once, and every other replica within ended.FRESH seconds (ended.py: one row by the session's id).
Nothing here logs a code, state, token, cookie, secret or address.
"""


import os
import psycopg

from core.api.request import transaction

DEV = os.environ.get("DEV_MOCK_SIGNIN") == "1"


def dev_people():
    """STAND ONLY: the people the stand's fixture cast names (fx.cast, loaded only by BOOTSTRAP_FIXTURE); none elsewhere"""
    people = []
    try:
        with transaction.tx(transaction.ALL) as c:
            for name, i in c.execute("SELECT name, id FROM fx.cast WHERE name IN ('root','admin_a','member_10','member_14','outsider','contractor') ORDER BY n"):
                people.append({"name": "fixture " + name, "id": str(i)})
    except psycopg.Error: pass
    return people


DEV_SIGNIN = """<!doctype html><meta charset="utf-8"><title>Dev sign-in</title>
<style>body{font:15px system-ui;margin:40px}button{display:block;margin:6px 0;padding:6px 12px;font:inherit}</style>
<h1>Dev stand sign-in</h1><div id="l"></div><script>
fetch("/dev/people").then(r=>r.json()).then(d=>d.people.forEach(p=>{var b=document.createElement("button");b.textContent=p.name;
b.onclick=async()=>{var t=(await (await fetch("/dev/token",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sub:p.id})})).json()).token;
sessionStorage.setItem("brain.token",t);location.href="/panel"};document.getElementById("l").appendChild(b)}));
</script>"""


import re
import threading
import time
import uuid

from core.api import erase
from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import test_people
from core.api.signin import ended
from core.api.signin import link
from core.api.signin import round_trip
from core.api.signin import sealed_values

STATE_SECONDS = 600
LONGEST = 90 * 86400     # a session lives at most this long from its sign-in, renewed or not (sql: core_session_longest)
RENEW_EVERY = 3600       # a session in use is sealed again with a new end at most this often
OWN_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
OWN = [("Content-Security-Policy", OWN_CSP), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")]
LOCK = threading.Lock()                     # admit.py's and credentials.py's own windows


TOKEN_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")


def strict(h):
    """-> None, or (status, error) and the connection is to close: the request target is a path (origin-form), every
    header name is a token, exactly one Content-Length of digits or none, no Transfer-Encoding at all"""
    if not h.path.startswith("/") or h.path.startswith("//"): return 400, "the request target must be a path"
    if any(not TOKEN_NAME.match(k) for k in h.headers.keys()): return 400, "a header name that is not a token"
    cls = h.headers.get_all("Content-Length") or []
    if len(cls) > 1 or (cls and not re.fullmatch(r"[0-9]{1,12}", cls[0])): return 400, "at most one Content-Length, of digits"
    if h.headers.get_all("Transfer-Encoding") is not None: return 400, "no Transfer-Encoding"
    return None


def cookies(h):
    """the request's cookies, name -> value (the last of a repeated name). Each "name=value" pair is read on its own, not with
    SimpleCookie.load, which silently drops every cookie after one it cannot parse (a sibling app's JSON, a quote, a backslash, a space,
    a bare word): a cookie this site did not set must not hide one it did. Values are never trusted here: every cookie this module
    reads is a seal (unseal)"""
    out = {}
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, eq, v = part.strip().partition("=")
        if eq and TOKEN_NAME.match(k): out[k] = v.strip()
    return out


def same_site_write(cfg, h):
    """a write carrying the cookie: this site's own Origin (browsers send it on every same-origin POST, PUT, DELETE fetch) and not
    marked cross-site. A missing Origin, "null" (an opaque-origin frame or bytes) or any other origin is refused"""
    return h.headers.get("Origin") == cfg["origin"] and h.headers.get("Sec-Fetch-Site") != "cross-site"


# ---- the session, read by server/caller.py --------------------------------------------------------------------------------------


def session(cfg, h):
    """the live session behind the request's cookie: its sealed fields, or None"""
    return session_value(cfg, cookies(h).get(cfg["session_cookie"]))


def session_value(cfg, v):
    """the live session a sealed cookie value carries: its fields, the person at "p" and the mode at "m", or None. The one place a session
    is read: whoever needs a field takes it from here.
      p  the person            m   a: allow-list, c: open, t: a test person its owner made
      s  the session's id      pp  signed in with a code (the approver's session is os)
      x  its expiry            e, hd, u, k, i, lk, t, n: its address, domain, invite, added sign-in, provider, link, owner, name"""
    if not v: return None
    s = sealed_values.unseal(cfg["k_session"], v)
    if not s or s.get("g") != cfg["gen"] or not isinstance(s.get("x"), int) or isinstance(s.get("x"), bool) or s["x"] < time.time(): return None
    s["m"] = s.get("m", "a")                                            # no mode in the cookie: the allow-list
    if not mode_live(cfg, s, s["m"], keys.OPERATOR): return None
    if s.get("pp") and ended.ended(s.get("os")): return None                # signed in with a code: over once the approver signs out
    try: s["p"] = str(uuid.UUID(s.get("p")))
    except Exception: return None
    s["a"] = signed_in(cfg, s)
    if time.time() - s["a"] > LONGEST: return None                          # renewed by use, never past LONGEST from its sign-in
    if erase.erased(s["p"]): return None                                    # an erased account's cookies stop at once
    if s.get("k") and not credentials.credential_live(s.get("k"), s["p"]): return None   # an added sign-in stops with its record
    return s


def person(cfg, v):
    """the person of the live session a sealed cookie value carries, or None"""
    s = session_value(cfg, v)
    return s["p"] if s else None


def signed_in(cfg, s):
    """when a session was signed in: kept in its cookie, or, for a cookie sealed before that was kept, its end less its life"""
    return s["a"] if isinstance(s.get("a"), int) else s["x"] - cfg["seconds"]


def latest_end(cfg, s):
    """the latest a session could still be alive, a copy of its cookie renewed included: what a sign-out of it holds until"""
    return signed_in(cfg, s) + LONGEST


def renewed(cfg, s):
    """a session in use lives on: its cookie sealed again, ending cfg["seconds"] from now and never past LONGEST from its sign-in, once
    RENEW_EVERY has passed since it was last sealed -> the Set-Cookie header, or None when not due"""
    now = int(time.time())
    if s.get("m") == "t" or s["x"] - now > cfg["seconds"] - RENEW_EVERY: return None   # a test person ends with its owner
    x = min(now + cfg["seconds"], s["a"] + LONGEST)
    if x <= s["x"]: return None
    return round_trip.cookie(cfg, cfg["session_cookie"], sealed_values.seal(cfg["k_session"], dict(s, x=x)), x - now, "Strict")


def session_caller(h):
    """a /v1 door that needs a caller, no Authorization header (server/caller.py) -> the session's person, or None (no cookie or
    a dead one: the door answers 401). A request carrying a live cookie is parsed strictly; a write must come from this site."""
    cfg = config.CFG
    if not cfg or cfg["session_cookie"] not in (h.headers.get("Cookie") or ""): return None
    bad = strict(h)
    if bad: h.close_connection = True; raise errors.Fail(*bad)
    s = session(cfg, h)
    me = s["p"] if s else None
    if s: context.AGENT.cred = ("s", s); h.session_renewed = renewed(cfg, s)   # read once for the request; its cookie, sealed again when due
    context.AGENT.limited = me if s and s["m"] in ("c", "t") else None   # limits/budget.py: an open person's own nodes count, or are
                                                                          # refused; a test person runs on an open person's budget too
    # `limited` is the role-neutral mark of the same session: the broker's hook and sensor doors refuse it, never a product word
    if me and h.command != "GET" and not same_site_write(cfg, h): raise errors.Fail(403, "a write with the sign-in cookie needs this site's own Origin")
    return me


# ---- the sign-in paths ----------------------------------------------------------------------------------------------------------


def refused(h, m, want, own):
    """what every auth path checks first, answered here when it fails -> True when refused: a request parsed strictly, a body no larger
    than config.BODY_CAP and read away (no path here reads one), the method the path takes"""
    bad = strict(h)
    if bad: h.close_connection = True; h.send(bad[0], {"error": bad[1]}, headers=own + [("Connection", "close")]); return True
    n = int(h.headers.get("Content-Length") or 0)
    if n > config.BODY_CAP: h.close_connection = True; h.send(413, {"error": "too large"}, headers=own + [("Connection", "close")]); return True
    if n: h.rfile.read(n)
    if m != want: h.send(405, {"error": "%s only" % want}, headers=own + [("Allow", want)]); return True
    return False


def answer(h, m, p, q):
    """the auth routes: /api/auth/providers, signin_path(), callback_path(), /api/auth/signout and the own-delete paths"""
    cfg = config.CFG
    own = link.headers() if p == link.PATH else OWN                    # the link's path: kept by no cache, whatever the answer
    want = {"/api/auth/signout": "POST", "/api/auth/delete/cancel": "POST"}.get(p, "GET")
    if p in ("/api/auth/delete", link.PATH) and m in ("GET", "POST"): want = m   # delete: its state, then its start
    if refused(h, m, want, own): return None
    if cfg.get("link"):                                                  # sign-in by link: no provider, no round trip
        if p == "/api/auth/providers": return h.send(200, {}, headers=OWN)
        if p == link.PATH and m == "GET": return link.redeem(cfg, h, q)
        if p.startswith(("/api/auth/signin/", "/api/auth/callback/")): return h.send(404, {"error": "this brain signs people in by a link its operator makes"}, headers=OWN)
    elif p == link.PATH: return h.send(404, {"error": "no such path"}, headers=own)
    if p == "/api/auth/providers":
        return h.send(200, {x.id: {"id": x.id, "name": x.name, "type": x.type, "signinUrl": cfg["origin"] + config.signin_path(x),
                                   "callbackUrl": cfg["origin"] + config.callback_path(x)} for x in map(config.doors, config.every(cfg))}, headers=OWN)
    for v in config.every(cfg):
        if p == config.signin_path(config.doors(v)): return round_trip.start(v, h, q)
        if p == config.callback_path(config.doors(v)): return round_trip.callback(v, h, q)
    if p == "/api/auth/delete" and m == "GET": return round_trip.own_delete_door(cfg, h, p, q, m)
    if not same_site_write(cfg, h): return h.send(403, {"error": "this needs this site's own Origin"}, headers=own)
    if p == link.PATH: return link.redeem(cfg, h, q)
    if p in ("/api/auth/delete", "/api/auth/delete/cancel"): return round_trip.own_delete_door(cfg, h, p, q, m)
    return signout(cfg, h)


def owned_live(s, op):
    """the session of a person its owner made: still that owner's own, and the owner still signed in"""
    t, n = s.get("t"), s.get("n")
    if not isinstance(t, str) or not isinstance(n, str) or s.get("p") != test_people.test_id(op, t, n) or erase.erased(t): return False
    return not ended.ended(s.get("os"))                                   # its owner signed out: this one ends with it


def mode_live(cfg, s, m, op):
    """the sealed session's mode still admits its person (a: allow-list, c: open, t: made by its owner), through the provider it came by"""
    v = config.through(cfg, s.get("i"))
    if v is None or (v is not cfg and m != "c"): return False                  # its provider was taken off; an added one gives only open sessions
    if m == "a" and s.get("lk"):                                          # opened by a link (link.py)
        if not link.live(cfg, s, op): return False
    elif m == "a":
        if not admit.admitted(cfg, s.get("e"), s.get("hd")): return False      # admission narrowed since: the cookie stops working
        if s.get("p") == op: return False   # nobody signs in as the install root
    elif m == "c":
        if not admit.open_person(v, s.get("e"), s.get("hd")) or s.get("p") == op: return False   # open sign-in off since: every open cookie stops
        if not admit.invited(v, s.get("e"), s.get("u")): return False        # "invited": taken off the list since: the cookie stops
    elif m == "t":                                                      # a test person: its id derives from its owner's
        if not owned_live(s, op): return False
    else: return False
    return not ended.ended(s.get("s"))                                    # signed out, on any replica


def signout(cfg, h):
    lost = False
    for v in (cookies(h).get(cfg["session_cookie"]), cookies(h).get(cfg["owner_cookie"])):   # inside a test account: the owner's too
        s = sealed_values.unseal(cfg["k_session"], v or "")
        if s and isinstance(s.get("s"), str) and isinstance(s.get("x"), int):
            lost = not ended.end(s["s"], latest_end(cfg, s)) or lost                     # it, and what it approved with a code, stop on every replica
    if lost: return h.send(503, {"error": "signed out here, but another server, or a browser you approved with a code, may still accept it: sign out again"},
                           headers=OWN + [round_trip.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])   # the session cookie kept: the retry needs it
    return h.send(200, {"url": cfg["origin"] + config.LANDING}, headers=OWN + [round_trip.cookie(cfg, cfg["session_cookie"], "", 0, "Strict"),
                                                                        round_trip.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])


import hashlib

from core.api.records import keys
from core.api.request import transaction


def key_of(kind, value): return hashlib.sha256(("%s\0%s" % (kind, value)).encode()).hexdigest()


def use(kind, value, until):
    """True the first time `value` of `kind` is used before `until` (epoch seconds), on any replica; False after; None when it cannot be
    told (the database away): refused as well, but nobody is to blame"""
    try:
        with transaction.tx(keys.OPERATOR) as c: return bool(c.execute("SELECT core_use_once(%s, to_timestamp(%s))", (key_of(kind, value), until)).fetchone()[0])
    except Exception: return None


def seen(kind, value):
    """whether `value` of `kind` was used already, without using it; None when it cannot be told"""
    try:
        with transaction.tx(keys.OPERATOR) as c: return bool(c.execute("SELECT core_used_once(%s)", (key_of(kind, value),)).fetchone()[0])
    except Exception: return None
