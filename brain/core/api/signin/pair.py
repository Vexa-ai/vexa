"""Pairing a device: its record is taken, and its session sealed."""

import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.parse

from core.api.records import batch
from core.api.records import keys
from core.api.records import operations
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import attach
from core.api.signin import config
from core.api.signin import pair_pages
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session

# ---- sign in with a code -----------------------------------------------------------------------------------------------------------
# The front end draws the button and the code screen (it reads GET /api/auth/instance for `pair` and `pair_approve`); these are the
# doors behind them:
#   GET  /api/auth/instance       -> {pair: true, pair_approve: <origin> + the approve door, ...}
#   POST /api/auth/pair/start     -> {code: "XXXX-XXXX", expires_at}; the new browser's own sealed cookie keeps its secret
#   GET  /api/auth/pair/wait      -> {status: pending|approved|expired[, where to go]}; approved: sets that browser's session, once
#   POST /api/auth/pair/look      -> {code, who it signs in as, lasts_hours, approved}: what approving it would do
#   POST /api/auth/pair/approve   -> {that same who}: a browser signed in directly (mode a or c, not paired) confirms as itself
#   GET|POST the approve door     -> the same as plain HTML with no script (type the code, see, approve)
# The code alone gives nothing: only the browser with the cookie sealed with it can take the session, and only after a person
# signed in elsewhere typed it and pressed Approve. A plain code writes nothing at its start (the fact table is append-only, so
# an anonymous door must not write): the pending request lives only in its browser's sealed cookie. An approval writes one
# fact (by a signed-in person, limited per minute), and taking it writes one more; both on one operator node (key signin:pairs) under a
# per-code advisory lock, so every replica sees the same pair and each is used once. The cost: the approver is not shown which
# browser started it (nothing about it is stored before approval), so the form says so and wants that browser in front of them.
# The paired session is the approver's (same person, mode and admission, re-checked on every request), marked paired (pp): it cannot
# approve a code, use the doors (made people, their keys, enter links) or start an outside credential flow; it stops at the approver's
# session's expiry at the latest, and the approver's sign-out stops it on every replica (a signed-out fact naming the approver's
# session, read by session_value at most every PAIR_REVOKE_TTL seconds per session).
# Adding a sign-in to a person rides on these doors. The sign-in door with attach=1 runs every check of a sign-in and writes
# nothing: the issuer's claims go back sealed (attach_back). POST /api/auth/pair/start with {"attach": true} then writes one fact,
# attach-start (who it is, sealed), so pair/look and pair/approve show the person approving whose sign-in it adds, and refuse the
# operator, another kind of sign-in and an approver whose own sign-in is older than FRESH_SECONDS. Taking the code writes the record
# (credential_bind) under the code's lock, then gives the person's own session, not a paired one.
PAIR_KEY = "signin:pairs"
PAIR_SECONDS = 300                       # the code's life: "It works once and expires in 5 minutes" (the front end's words)
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: read off one screen, typed on another
PAIR_CAP_NET, PAIR_CAP_TRY = 20, 10      # codes a minute per caller (writes nothing); looks and approvals a minute per approver
PAIR_REVOKE_TTL = 15
REVOKE_LIFE = 90 * 86400   # the longest anything pair_revoked guards can live: an OAuth grant (auth_tokens.MAX_SECONDS); a cookie session
                           # lives 12 h at most (BRAIN_SESSION_SECONDS). An older fact names nothing still live, so the lookup reads
                           # only this window: the index fact_kind_newest (node, kind, at, id) serves it as a range on at
PAIR_CODE = re.compile(r"[A-Z0-9]{8}\Z")
PRATE, PTRY, PREVOKED = {}, {}, {}  # type: ignore[var-annotated]                 # this file's own minute windows (never the shared table); os -> (checked, revoked)


def k_pair(cfg): return hmac.new(cfg["k_session"], b"pair", hashlib.sha256).digest()   # its own key: never a session's seal
def pair_cookie_name(cfg): return "__Host-brain-pair" if cfg["secure"] else "brain-pair"


def pair_norm(v):
    """a typed code -> its 8 characters (upper case, dashes and spaces dropped), or None"""
    if not isinstance(v, str) or len(v) > 32: return None
    c = re.sub(r"[\s-]", "", v.upper())
    return c if PAIR_CODE.match(c) else None


def pair_hash(cfg, code): return hmac.new(k_pair(cfg), code.encode(), hashlib.sha256).hexdigest()


def pair_addr(h):
    """the caller for the start window: Cloudflare's own header when present (it overwrites any value a client sends), else the socket;
    never X-Forwarded-For. Spoofing it only buys codes that are cookies: start writes nothing"""
    v = (h.headers.get("CF-Connecting-IP") or "").strip()[:64]
    a = getattr(h, "client_address", None); return v or (a[0] if a else "")


def pair_window(key, lim, d=None):
    """a minute's window for key in d (PRATE: anonymous starts; PTRY: signed-in people who approve, so starts never crowd them out)"""
    d = PRATE if d is None else d
    with session.LOCK:
        now = time.time()
        if len(d) > 20000:
            for k in [k for k, v in d.items() if not v or now - v[-1] > 60]: del d[k]
            if len(d) > 20000: return False                             # full of live windows: refuse, never clear others' limits
        v = [t for t in d.get(key, []) if now - t < 60]
        if len(v) >= lim: d[key] = v; return False
        d[key] = v + [now]
        return True


def pair_id(): return keys.key_id(keys.OPERATOR, PAIR_KEY)


def pair_node():
    """the operator node the approvals live on, made at the first approval (only the operator reads it: no grant)"""
    try: batch.write(keys.OPERATOR, [{"op": "node", "key": PAIR_KEY, "body": {"kind": "SigninPairs"}}])
    except (errors.Fail, operations.Existing): pass
    return pair_id()


PAIR_FACT = "SELECT body FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' = %s AND body->>'h' = %s ORDER BY id LIMIT 1"


def pair_read(c, nid, kind, hh):
    r = c.execute(PAIR_FACT, (nid, kind, hh)).fetchone()
    b = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
    return b if isinstance(b, dict) else None


def pair_revoked(os_, here=True):
    """the session (or OAuth grant) `os_` ended on any replica: a signed-out, grant-revoked or pair-revoked fact, read at most
    every PAIR_REVOKE_TTL s"""
    if not isinstance(os_, str) or not os_: return True
    now = time.time()
    with session.LOCK:
        if here and os_ in session.REVOKED: return True                        # here=False: the fact only (sign-out's once-per-session check)
        hit = PREVOKED.get(os_)
        if hit and now - hit[0] < PAIR_REVOKE_TTL: return hit[1]
    try:
        with transaction.tx(keys.OPERATOR) as c:
            r = c.execute("SELECT 1 FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' IN ('signed-out', 'grant-revoked', 'pair-revoked')"
                          " AND at > now() - make_interval(secs => %s) AND body->>'os' = %s LIMIT 1", (pair_id(), REVOKE_LIFE, os_)).fetchone()
        rev = r is not None
    except Exception: return bool(hit and hit[1])                       # the database away or busy: the last answer (none: still live),
                                                                        # not cached, so the next request reads again
    with session.LOCK:
        if len(PREVOKED) > 20000:
            for k in [k for k, v in PREVOKED.items() if not v[1] or now - v[0] > PAIR_REVOKE_TTL]: del PREVOKED[k]
        PREVOKED[os_] = (now, rev)
    return rev


def pair_signout(s_, kind="signed-out"):
    """at sign-out (or an OAuth grant's revoke, kind grant-revoked): a fact naming it, so every replica stops the session, what it
    approved with a code, and the sessions made under it, within PAIR_REVOKE_TTL s (pair_revoked).
    -> False when that could not be written (twice): the sign-out then answers 503 instead of claiming success"""
    if not config.CFG or not isinstance(s_, str) or not s_: return True
    for _ in range(2):
        try:
            nid = pair_node()                                           # made at the first sign-out when no code was ever approved
            with transaction.tx(keys.OPERATOR) as c:
                c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (nid, json.dumps({"kind": kind, "os": s_})))
            with session.LOCK: PREVOKED[s_] = (time.time(), True)               # a replay within the cache's 15 s reads it, not a stale "live"
            return True
        except Exception: time.sleep(0.2)
    return False


def pair_start(cfg, h, body):
    """a new code for this browser, held only in its sealed cookie (its secret, the code's keyed hash, the expiry, where it was)"""
    if not pair_window(("pn", pair_addr(h)), PAIR_CAP_NET): return h.send(429, {"error": "Too many codes asked for. Wait a minute."}, headers=session.OWN)
    code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    x = int(time.time()) + PAIR_SECONDS
    nxt = body.get("next") if isinstance(body, dict) else None
    nxt = nxt if sealed_values.safe_callback(nxt) and (nxt == config.LANDING or nxt.startswith(config.LANDING + "/") or nxt.startswith(config.LANDING + "?")) else config.LANDING
    add = attach.attach_proof(cfg, h) if body.get("attach") is True else None    # a code to add a sign-in: one per proof
    if add and not attach.attach_start(cfg, pair_hash(cfg, code), add): return h.send(503, {"error": "busy"}, headers=session.OWN)
    ck = sealed_values.seal(k_pair(cfg), dict({"g": cfg["gen"], "h": pair_hash(cfg, code), "w": secrets.token_urlsafe(24), "x": x, "n": nxt}, **({"a": add} if add else {})))
    return h.send(200, {"code": code[:4] + "-" + code[4:], "expires_at": x, "attach": bool(add)},
                  headers=session.OWN + [round_trip.cookie(cfg, pair_cookie_name(cfg), ck, PAIR_SECONDS, "Strict")] + ([round_trip.cookie(cfg, attach.attach_cookie_name(cfg), "", 0, "Strict")] if add else []))


def pair_wait(cfg, h):
    """the new browser polls: pending, expired, or approved, and then (once) its session is set and it is sent to where it was"""
    t = sealed_values.unseal(k_pair(cfg), session.cookies(h).get(pair_cookie_name(cfg)) or "")
    gone = [round_trip.cookie(cfg, pair_cookie_name(cfg), "", 0, "Strict")]
    if not t or t.get("g") != cfg["gen"] or not isinstance(t.get("h"), str) or not isinstance(t.get("w"), str) or not isinstance(t.get("x"), int) \
            or t["x"] < time.time():
        return h.send(200, {"status": "expired"}, headers=session.OWN + gone)
    taken = pair_take(cfg, h, t, gone)
    if taken is None: return None
    got = pair_session(cfg, t, *taken)
    if got is None: return h.send(200, {"status": "expired"}, headers=session.OWN + gone)
    sess, x = got
    return h.send(200, {"status": "approved", "url": cfg["origin"] + (t.get("n") if sealed_values.safe_callback(t.get("n")) else config.LANDING)},
                  headers=session.OWN + gone + [round_trip.cookie(cfg, cfg["session_cookie"], sealed_values.seal(cfg["k_session"], sess), x - int(time.time()), "Strict")])


def pair_approver(cfg, h):
    """(person, sealed session fields) of a browser signed in directly (mode a or c, not itself paired), or (None, error)"""
    raw = session.cookies(h).get(cfg["session_cookie"])
    me = session.session_value(cfg, raw)
    if not me: return None, "not_authenticated"
    d = sealed_values.unseal(cfg["k_session"], raw or "")
    if not d or d.get("m") not in ("a", "c"): return None, "press_required"
    if d.get("pp"): return None, "paired_browser"
    return me, d


def pair_look(cfg, h, code, me, d):
    """-> (200, what approving the code does) or (status, error). Nothing is known of the new browser before approval"""
    if not pair_window(("pt", me), PAIR_CAP_TRY, PTRY): return 429, "too_many"
    c8 = pair_norm(code)
    if not c8: return 404, "not_found"
    try:
        with transaction.tx(keys.OPERATOR) as c: hh = pair_hash(cfg, c8); a, w = pair_read(c, pair_id(), "pair-approved", hh), pair_read(c, pair_id(), "attach-start", hh)
    except Exception: return 503, "busy"
    add = attach.attach_seen(cfg, w, me, d)
    if add and "error" in add: return add["status"], add["error"]
    lasts = max(0, min(cfg["seconds"], int(d.get("x") or 0) - int(time.time())))
    return 200, dict({"code": c8[:4] + "-" + c8[4:], "account": d.get("e") or me, "browser": None, "opened_at": None, "same_network": None,
                 "lasts_hours": None if add else (max(1, round(lasts / 3600)) if lasts else None), "approved": bool(a)}, **({"attach": add["e"]} if add else {}))


def pair_approve(cfg, h, code, me, d):
    """-> (200, {who it signs in as}) or (status, error): the approval carries the approver's session fields the paired session needs (never the
    cookie itself); its `os` is the approver's session id, which sign-out revokes"""
    st, seen = pair_look(cfg, h, code, me, d)
    if st != 200: return st, seen
    if seen["approved"]: return 409, "already_approved"
    hh = pair_hash(cfg, pair_norm(code))
    keep = {k: d[k] for k in ("p", "e", "hd", "m", "u", "k", "i", "x", "g") if k in d}
    try:
        nid = pair_node()
        with transaction.tx(keys.OPERATOR) as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("pair:" + hh,))
            if pair_read(c, nid, "pair-approved", hh): return 409, "already_approved"
            w = pair_read(c, nid, "attach-start", hh)                    # the approval names the sign-in it adds
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')",
                      (nid, json.dumps(dict({"kind": "pair-approved", "h": hh, "os": d.get("s"), "d": keep, "at": int(time.time())}, **({"k": w["k"]} if w else {})))))
    except Exception: return 503, "busy"
    return 200, dict({"account": seen["account"]}, **({"attach": seen["attach"]} if "attach" in seen else {}))


def _pair_route(cfg, h, m, p, raw):
    if m == "POST" and not session.same_site_write(cfg, h): return h.send(403, {"error": "this needs this site's own Origin"}, headers=session.OWN)
    if p == "/panel/approve":
        if m == "GET": return pair_pages.pair_html(cfg, h, m, {})
        try: form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=8)
        except ValueError: return h.send(400, {"error": "a form of at most 8 fields"}, headers=session.OWN)
        return pair_pages.pair_html(cfg, h, m, form)
    try: body = json.loads(raw) if raw else {}
    except ValueError: body = None
    if not isinstance(body, dict): return h.send(400, {"error": "a JSON object"}, headers=session.OWN)
    if p == "/api/auth/pair/start": return pair_start(cfg, h, body)
    me, d = pair_approver(cfg, h)
    if not me: return h.send(401 if d == "not_authenticated" else 403, {"error": d}, headers=session.OWN)
    st, r = (pair_look if p == "/api/auth/pair/look" else pair_approve)(cfg, h, body.get("code"), me, d)
    return h.send(st, r if st == 200 else {"error": r}, headers=session.OWN)


def pair_take(cfg, h, t, gone):
    """-> (the approval, the sign-in it adds) once this code is marked used; None when it answered already (it sent the answer itself)"""
    try:
        nid = pair_id()
        with transaction.tx(keys.OPERATOR) as c:
            if not pair_read(c, nid, "pair-approved", t["h"]): h.send(200, {"status": "pending"}, headers=session.OWN); return None   # no lock to say no
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("pair:" + t["h"],))
            a = pair_read(c, nid, "pair-approved", t["h"])
            if pair_read(c, nid, "pair-used", t["h"]): h.send(200, {"status": "expired"}, headers=session.OWN + gone); return None
            add = t.get("a") if isinstance(t.get("a"), dict) else None
            if (add or {}).get("k") != a.get("k") or (add and not attach.attach_bind(cfg, add, a)):   # one sign-in, named on both sides
                h.send(200, {"status": "expired"}, headers=session.OWN + gone); return None
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (nid, json.dumps({"kind": "pair-used", "h": t["h"]})))
    except Exception: h.send(200, {"status": "pending"}, headers=session.OWN); return None   # busy: the browser polls again in 2 s
    return a, add


def pair_session(cfg, t, a, add):
    """-> (the new browser's session fields, their expiry), or None when it may not sign in"""
    d = a.get("d") if isinstance(a.get("d"), dict) else {}
    x = int(time.time()) + cfg["seconds"] if add else min(int(time.time()) + cfg["seconds"], int(d.get("x") or 0))   # an added sign-in: its own
    if d.get("g") != cfg["gen"] or x <= time.time() or not t["x"] - PAIR_SECONDS <= int(a.get("at") or 0) <= t["x"]: return None
    sid = secrets.token_urlsafe(16)
    sess = (dict({f: add[f] for f in ("e", "hd", "m", "k")}, p=d.get("p"), g=cfg["gen"], x=x, s=sid, **({"u": add["u"]} if add["m"] == "c" else {}))
            if add else dict({k: d[k] for k in ("p", "e", "hd", "m", "u", "k", "i") if k in d}, g=cfg["gen"], x=x, s=sid, pp=1, os=a.get("os")))
    if session.session_value(cfg, sealed_values.seal(cfg["k_session"], sess)) != d.get("p"): return None   # admission narrowed, or signed out
    return sess, x
