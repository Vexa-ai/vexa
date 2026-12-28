"""Pairing a device: its record is taken, and its session sealed."""

import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.parse

from core.api.records import keys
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
# signed in elsewhere typed it and pressed Approve. A plain code writes nothing at its start (an anonymous door must not write): the
# pending request lives only in its browser's sealed cookie. An approval (by a signed-in person, limited per minute) makes the code's
# row, and taking it marks the row used, each in one statement (sql/access/signin.sql), so every replica sees the same code and it is
# used once; the row goes at the code's own end. The cost: the approver is not shown which
# browser started it (nothing about it is stored before approval), so the form says so and wants that browser in front of them.
# The paired session is the approver's (same person, mode and admission, re-checked on every request), marked paired (pp): it cannot
# approve a code, use the doors (made people, their keys, enter links) or start an outside credential flow; it stops at the approver's
# session's expiry at the latest, and the approver's sign-out stops it on every replica (ended.py: the approver's session is os).
# Adding a sign-in to a person rides on these doors. The sign-in door with attach=1 runs every check of a sign-in and writes
# nothing: the issuer's claims go back sealed (attach_back). POST /api/auth/pair/start with {"attach": true} then makes the code's
# row with the sign-in it adds (who it is, sealed), so pair/look and pair/approve show the person approving whose sign-in it adds, and refuse the
# operator, another kind of sign-in and an approver whose own sign-in is older than FRESH_SECONDS. Taking the code writes the record
# (credential_bind) before the code is marked used, then gives the person's own session, not a paired one.
PAIR_SECONDS = 300                       # the code's life: "It works once and expires in 5 minutes" (the front end's words)
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: read off one screen, typed on another
PAIR_CAP_NET, PAIR_CAP_TRY = 20, 10      # codes a minute per caller (writes nothing); looks and approvals a minute per approver
PAIR_CODE = re.compile(r"[A-Z0-9]{8}\Z")
PRATE, PTRY = {}, {}  # type: ignore[var-annotated]                 # this file's own minute windows (never the shared table)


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


def code_read(hh):
    """-> (the sign-in the code adds, its approval, whether it was used), each None or False while nothing is said of it"""
    with transaction.tx(keys.OPERATOR) as c: r = c.execute("SELECT adds, approved, used FROM core_code(%s)", (hh,)).fetchone()
    if not r: return None, None, False
    adds, approved = (json.loads(v) if isinstance(v, str) else v for v in r[:2])
    return (adds if isinstance(adds, dict) else None), (approved if isinstance(approved, dict) else None), bool(r[2])


def pair_start(cfg, h, body):
    """a new code for this browser, held only in its sealed cookie (its secret, the code's keyed hash, the expiry, where it was)"""
    if not pair_window(("pn", pair_addr(h)), PAIR_CAP_NET): return h.send(429, {"error": "Too many codes asked for. Wait a minute."}, headers=session.OWN)
    code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    x = int(time.time()) + PAIR_SECONDS
    nxt = body.get("next") if isinstance(body, dict) else None
    nxt = nxt if sealed_values.safe_callback(nxt) and (nxt == config.LANDING or nxt.startswith(config.LANDING + "/") or nxt.startswith(config.LANDING + "?")) else config.LANDING
    add = attach.attach_proof(cfg, h) if body.get("attach") is True else None    # a code to add a sign-in: one per proof
    if add and not attach.attach_start(cfg, pair_hash(cfg, code), add, x): return h.send(503, {"error": "busy"}, headers=session.OWN)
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
    d = session.session(cfg, h)
    if not d: return None, "not_authenticated"
    if d["m"] not in ("a", "c"): return None, "press_required"
    if d.get("pp"): return None, "paired_browser"
    return d["p"], d


def pair_look(cfg, h, code, me, d):
    """-> (200, what approving the code does) or (status, error). Nothing is known of the new browser before approval"""
    if not pair_window(("pt", me), PAIR_CAP_TRY, PTRY): return 429, "too_many"
    c8 = pair_norm(code)
    if not c8: return 404, "not_found"
    try: w, a, _ = code_read(pair_hash(cfg, c8))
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
    now = int(time.time())
    try:
        with transaction.tx(keys.OPERATOR) as c:
            done = c.execute("SELECT done FROM core_code_approve(%s, %s, to_timestamp(%s))",
                             (hh, json.dumps({"w": sealed_values.seal(k_pair(cfg), {"os": d.get("s"), "d": keep}), "at": now}), now + PAIR_SECONDS)).fetchone()[0]
    except Exception: return 503, "busy"
    if not done: return 409, "already_approved"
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
        w, a, used = code_read(t["h"])
        if not a: h.send(200, {"status": "pending"}, headers=session.OWN); return None
        a = dict(sealed_values.unseal(k_pair(cfg), a.get("w") or "") or {}, at=a.get("at"))   # who approved: sealed, so the row tells a reader nothing
        add = t.get("a") if isinstance(t.get("a"), dict) else None
        if used or (add or {}).get("k") != (w or {}).get("k") or (add and not attach.attach_bind(cfg, add, a)):   # one sign-in, named on both sides
            h.send(200, {"status": "expired"}, headers=session.OWN + gone); return None
        with transaction.tx(keys.OPERATOR) as c: took = c.execute("SELECT core_code_use(%s)", (t["h"],)).fetchone()[0]
        if not took: h.send(200, {"status": "expired"}, headers=session.OWN + gone); return None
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
    if session.person(cfg, sealed_values.seal(cfg["k_session"], sess)) != d.get("p"): return None   # admission narrowed, or signed out
    return sess, x
