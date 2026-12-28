"""The connect page: consent, the provider's callback, and the answer that files or refuses a grant."""

import hashlib
import hmac
import html
import json
import re
import time
import urllib.parse

from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import hooks
from core.api.connections import own_services
from core.api.connections import reader
from core.api.connections import streamed_file
from core.api.limits import limits
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import ended as signin_ended
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session as signin_session

E = html.escape

CSS = """:root{color-scheme:light dark;--bg:#faf9f7;--card:#fff;--line:#e3e1dc;--text:#1f1e1c;--soft:#6b6963;--field:#fff;--warn:#E0A100}
@media(prefers-color-scheme:dark){:root{--bg:#141414;--card:#262626;--line:#3a3a3a;--text:#ededed;--soft:#a8a8a8;--field:#1c1c1c;--warn:#D9A21B}}
*{box-sizing:border-box}body{margin:0;padding:9vh 16px 40px;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{max-width:430px;margin:auto;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:22px 24px}
h1{font-size:17px;font-weight:500;margin:0 0 4px;overflow-wrap:anywhere}p{margin:0}.soft{color:var(--soft);font-size:13px}
dl{display:grid;grid-template-columns:96px 1fr;gap:4px 10px;margin:16px 0;font-size:13px}dt{color:var(--soft)}dd{margin:0;overflow-wrap:anywhere}
details{font-size:13px;color:var(--soft);margin:0 0 16px}summary{cursor:pointer}ul{margin:6px 0 0;padding:0;list-style:none;overflow-wrap:anywhere}li{margin:0 0 4px}
label{display:block}.name{font-weight:500;margin:0 0 4px}input[type=password],input[type=text]{width:100%;font:inherit;color:inherit;background:var(--field);border:1px solid var(--line);border-radius:8px;padding:7px 10px;margin:0 0 6px}
input[type=radio]{accent-color:var(--text);margin:0 8px 0 0}fieldset{border:0;margin:16px 0;padding:0}legend{padding:0;font-weight:500;margin-bottom:4px}
.why{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:16px 0}.warn{border-color:var(--warn);border-left:3px solid var(--warn)}
button,a.go{display:inline-block;margin-top:14px;font:inherit;font-weight:500;color:var(--card);background:var(--text);border:0;border-radius:8px;padding:7px 14px;text-decoration:none;cursor:pointer}
:focus-visible{outline:2px solid var(--soft);outline-offset:2px}"""


def doc(h, title, inner, status=200, head="", extra=(), referrer="same-origin"):
    """the connect page's frame around `inner`. referrer: same-origin where the page holds a form (under no-referrer a browser
    sends "Origin: null" on its post); None keeps the sign-in's no-referrer. extra: more headers (a cookie)."""
    b = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>%s<title>%s</title>"
         "<style>%s</style><main><h1>%s</h1>%s</main></html>" % (head, E(title), CSS, E(title), inner)).encode()
    own = [(k, referrer if referrer and k == "Referrer-Policy" else v) for k, v in signin_session.OWN if k != "Cache-Control"]
    return h.send(status, raw=b, ctype="text/html; charset=utf-8", headers=own + [("Cache-Control", "no-store")] + list(extra))


def refusal(h, why, extra=(), status=403):
    """a connection door's refusal: why (plain text, escaped here), and the way back to the landing page"""
    body = ("<!doctype html><meta charset=utf-8><title>Connections</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>Not connected</h1><p>%s</p><p><a href='%s'>Back</a></p></body>" % (E(why), E(config.LANDING)))
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=signin_session.OWN + list(extra))


# ---- the doors ----------------------------------------------------------------------------------------------------------------
PRESS = re.compile(r"/api/connections/(%s)/connect" % calls.NAME)


def presses():
    """the declared presses: each connect:<name> {do: setup|hook, title, text, ...} landed on "all"; anything malformed is left out
    (its link 404s). Declarations that could not be read now raise (503), and are not "no such path"."""
    v = {k[len("connect:"):]: x for k, x in calls.declared_now().items() if k.startswith("connect:")}
    out = {}
    for n, d in (v.items() if isinstance(v, dict) else ()):
        if press_ok(n, d): out[n] = d
    return out


def press_ok(n, d):
    """a declared connect press is well formed: a name, its title, text and label, and either a setup of a provider or a hook"""
    if not (isinstance(n, str) and re.fullmatch(calls.NAME, n) and isinstance(d, dict)): return False
    if not all(isinstance(d.get(k), str) and 0 < len(d[k]) <= 200 for k in ("title", "text", "label")): return False
    if d.get("do") == "setup": return isinstance(d.get("provider"), str) and bool(re.fullmatch(r"[a-z][a-z0-9_]{0,40}", d["provider"]))
    return (d.get("do") == "hook" and d.get("scheme") in ("hmac", "token") and isinstance(d.get("spec"), dict)
            and isinstance(d.get("page"), dict) and all(isinstance(d["page"].get(k), str) and len(d["page"][k]) <= 400 for k in ("h1", "lead", "after")))


def providers():
    """what POST /api/setup may ask for here: the providers of the declared setup presses"""
    return sorted({d["provider"] for d in presses().values() if d["do"] == "setup"})

def bind(cfg, ss, state, grant, opened=None):
    """the binding cookie for a broker state: binds the browser, the person and their session (re-checked at the callback: signed
    out or no longer admitted -> refused), the state. opened: door_session's, of an open person whose return this core started,
    so callback admits that open person for this one return; None: the allow-list only"""
    actor, session, addr, hd = ss[:4]
    b = {"g": config.CFG["gen"], "p": actor, "s": session, "e": addr, "hd": hd,
         "h": hashlib.sha256(state.encode()).hexdigest(), "t": int(time.time()), "grant": bool(grant)}
    if opened: b["o"], b["u"] = True, opened[0]
    if opened and len(opened) > 1: b["i"] = opened[1]
    return round_trip.cookie(config.CFG, cfg["cookie"], sealed_values.seal(cfg["k"], b), calls.STATE_SECONDS, "Lax")


def consent(cfg, ss, a, grant, opened=None):
    """the consent cookie for the broker's answer to authorize -> (header, state) or None: Google's own consent URL that makes
    Google ask the person, bound by bind()"""
    state = calls.state_of(a.get("authorize_url")) if isinstance(a, dict) else None
    if not state: return None
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(a["authorize_url"]).query)
    if "consent" not in " ".join(q.get("prompt") or []).split(): return None   # Google always asks the person
    return bind(cfg, ss, state, grant, opened), state


def gate(h, path, d):
    """the press-link rule: True to go on; False when it has answered (refused, or the press page) and the caller stops. Never h.send's
    own return (None): a caller that went on after an answer would make the hook or run setup without the press, and write a second
    response on the same connection"""
    if h.headers.get("Authorization") is not None:
        h.send(403, {"error": "the signed-in person's own: the browser session, never a token"}); return False
    H = h.headers.get
    # a top-level document load the person made: never a fetch, an iframe, a prefetch or a prerender
    if H("Sec-Fetch-Mode") != "navigate" or H("Sec-Fetch-Dest") != "document" or H("Sec-Purpose") is not None or H("Purpose") is not None:
        refusal(h, "Open this link from the brain itself.", []); return False
    if H("Sec-Fetch-Site") != "same-origin" or H("Sec-Fetch-User") != "?1":
        # from anywhere else (a chat, an email, a native app, typed, a sandboxed page of opaque origin): nothing is set up; this
        # origin's own page asks for one press, a same-origin user navigation to this link. Never framed.
        confirm(h, path, d); return False
    return True


def connect(h, cfg, path, d):
    """GET /api/connections/<name>/connect, a declared "setup" press: setup, authorize, then the provider's consent screen (the person's
    one click); after that consent the callback grants the brain a read of what was connected (grant_days, from the Limits record)"""
    if not gate(h, path, d): return None
    ds = calls.door_session(h)                          # the allow-list's or an open person's browser session; never a token
    if not ds: return refusal(h, "Sign in first, then open this link again.", [], 401)
    ss, once = ds[:4], ds[4]
    actor, session = ss[0], ss[1]
    st, a = calls.call(cfg, "human", actor, session, "POST", "/api/setup",
                 json.dumps({"provider": d["provider"], "label": d["label"]}, separators=(",", ":")).encode())
    cid = a.get("connection_id") if st == 200 and isinstance(a, dict) else None
    if not isinstance(cid, str) or not re.fullmatch(calls.CID, cid): return refusal(h, "It could not be set up. Please try again.", [])
    st, a = calls.call(cfg, "human", actor, session, "POST", "/api/connections/%s/authorize" % cid, b"{}")
    c = consent(cfg, ss, a, True, once) if st == 200 else None
    if not c: return refusal(h, "It could not be set up. Please try again.", [])
    return h.send(302, raw=b"", ctype="text/plain", headers=signin_session.OWN + [("Location", a["authorize_url"]), c[0]])

def _answer_doors(h, m, p, cfg):
    pm = PRESS.fullmatch(p)
    if pm:
        d = presses().get(pm.group(1))
        if not d: h.send(404, {"error": "no such path"})
        elif m != "GET": h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
        elif int(h.headers.get("Content-Length") or 0): h.send(400, {"error": "no body"})
        else: (connect if d["do"] == "setup" else hooks.hook)(h, cfg, p, d)
        return True
    om = own_services.OWN_PATH.fullmatch(p)
    os_ = own_services.own_settings() if om else None
    if os_ and om.group(1) == os_["connection"] and om.group(3) in os_["own_calls"]:   # the owner's relay doors: a declared call only
        own_services.own_door(h, m, om.group(1), om.group(2), om.group(3), om.group(4)); return True
    bm, dm = streamed_file.BYTES_PATH.fullmatch(p), reader.DOOR_PATH.fullmatch(p)
    ds = reader.door_settings() if bm or dm else None                     # read once for the request
    if bm and ds and bm.group(1) == ds["connection"]:   # the bytes door (playback)
        streamed_file.bytes_door(h, m, bm.group(1), bm.group(2), bm.group(3), bm.group(4)); return True
    if dm and ds and dm.group(1) == ds["connection"]:   # the door for a named Connection
        reader.door(h, m, p, dm.group(1), bool(dm.group(2))); return True
    return False


def _session_press(h, m, path, body):
    """-> (actor, session, ss, once, body); None when it answered"""
    if h.headers.get("Authorization") is not None:
        h.send(403, {"error": "connections and grants are the signed-in person's own: the browser session, never a token"}); return None
    once = None
    if calls.GRANT_CONNECT.fullmatch(path) or calls.OWN_CONNECT.fullmatch(path):   # the allow-list's or an open person's browser session (door_session): their own connect only
        ds = calls.door_session(h)
        ss, once = (ds[:4], ds[4]) if ds else (None, None)
    else: ss = calls.the_session(h)
    if not ss: h.send(401, {"error": "sign in first"}); return None
    if m != "GET" and not signin_session.same_site_write(config.CFG, h): h.send(403, {"error": "a write needs this site's own Origin"}); return None
    actor, session = ss[0], ss[1]
    calls.expected(body, actor)
    if path == "/api/setup" and body.get("provider") not in providers():
        h.send(400, {"error": "a setup here is for: " + (", ".join(providers()) or "nothing declared")}); return None
    body.pop("owner", None)                  # a person's own doors: the actor is the session's, never a body's
    if path == "/api/setup" and once:      # an open person's setup names the declared label only: one pending setup per provider, not one per label
        body = {"provider": body["provider"], "label": next(d["label"] for d in presses().values() if d["do"] == "setup" and d["provider"] == body["provider"])}
    return actor, session, ss, once, body


def answer(h, m, p, q):
    """the /api/connections doors"""
    cfg = calls.CFG
    bad = signin_session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin_session.OWN + [("Connection", "close")])
    if p.endswith("/") or h.path != p: return h.send(404, {"error": "no such path"})     # no query, no trailing slash: one spelling
    if _answer_doors(h, m, p, cfg): return
    d = calls.door_of(m, p)
    if not d: return h.send(404, {"error": "no such path"})
    path, role = d
    if role == "sensors" and path.rsplit("/", 1)[1] not in hooks.sensors():   # only a sensor the operator declared
        return h.send(404, {"error": "no such path"})
    body = hooks.answer_body(h, m)
    if body is None: return
    if m == "POST" and body.get("owner") is not None and (path in (hooks.HOOK_MAKE, hooks.HOOK_READ) or re.fullmatch(hooks.HOOK_REVOKE, path)):
        return hooks.group_hook(h, cfg, path, body)
    got = _session_press(h, m, path, body) if role == "human" else hooks.sensor_actor(h, body)
    if got is None: return
    actor, session, ss, once, body = got
    data = json.dumps(body, separators=(",", ":")).encode() if m == "POST" else b""
    st, a = calls.call(cfg, role, actor, session, m, path, data)
    extra = []
    if path.endswith("/authorize") and st == 200:
        c = consent(cfg, ss, a, False, once)
        if not c: return h.send(502, {"error": "the credential broker's consent URL is not Google's"})
        extra = [c[0]]
    return h.send(st, a if isinstance(a, (dict, list)) else {"answer": a}, headers=extra)


def may_own(me, gid, make):
    """True when `me` may make (make=True) or revoke a hook owned by gid, read as `me` itself (a task token's bound narrows it).
    Both: `me` sees gid and holds live change on it (core_may_change: a change link, not past its end, from `me` or a group of
    its) or is a member of the operator's group (core_is_operator). make also: gid is a Group whose current revision a member of
    the operator's group wrote."""
    with transaction.tx(me) as c:
        r = c.execute("SELECT v.body, v.by, core_may_change(v.id), core_is_operator(%s::uuid), core_operator_member(v.by) FROM node v "
                      "WHERE v.id = %s AND core_may_see(v.id)", (me, gid)).fetchone()
    if not r: return False
    if not (r[2] or r[3] is True): return False
    if not make: return True
    try: kind = json.loads(r[0]).get("kind")
    except (ValueError, AttributeError): return False
    return kind == "Group" and r[4] is True


def granted(cfg, c, a):
    """after the consent, what the brain itself may do with the new connection -> what went wrong, or None"""
    if a.get("provider") and not grants.account_grant_write(cfg, c["p"], c["s"], a["provider"], a.get("connection_id")):
        return "Connected, but the brain may not use it yet. Please try again."
    if c.get("grant") is True:                     # started at a setup press: the brain may read what was just connected for it
        cid = a.get("connection_id")
        if not isinstance(cid, str) or not re.fullmatch(calls.CID, cid) or not grant_read(cfg, c, cid):
            return "Connected, but the brain may not read it yet. Please try again."
    return None


def callback(h, q):
    """GET /api/auth/callback/google with a broker state: forwarded, as the person who started it, to the broker"""
    cfg, sc = calls.CFG, config.CFG
    again = "It was not connected. Please try again."
    bad = signin_session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin_session.OWN + [("Connection", "close")])
    if h.command != "GET": return h.send(405, {"error": "GET only"}, headers=signin_session.OWN + [("Allow", "GET")])
    c = sealed_values.unseal(cfg["k"], signin_session.cookies(h).get(cfg["cookie"]) or "")
    state, code, err = round_trip.first(q, "state"), round_trip.first(q, "code"), round_trip.first(q, "error")
    gone = [round_trip.cookie(sc, cfg["cookie"], "", 0, "Lax")]
    if state_invalid(c, sc, state): return refusal(h, again, gone)
    out = signin_ended.ended(c["s"])   # signed out since the try began, on any replica
    if out or not ((not c.get("i") and admit.admitted(sc, c.get("e"), c.get("hd"))) or calls.opened_ok(sc, c)): return refusal(h, again, gone)   # or no longer admitted
    if state_reused(c): return refusal(h, again, gone)
    fwd = {"state": state, **{k: v for k, v in (("code", code), ("error", err)) if v}}
    path = "/api/auth/callback/google?" + urllib.parse.urlencode(fwd)
    st, a = calls.call(cfg, "human", c["p"], c["s"], "GET", path)
    ok = st == 200 and isinstance(a, dict) and a.get("status") == "connected"
    if not ok: return refusal(h, again, gone)
    why = granted(cfg, c, a)
    if why: return refusal(h, why, gone)
    # a same-origin hop, not a 302: after Google's cross-site chain the browser withholds the Strict session from a redirected load,
    # so the panel would look signed out; a navigation this origin's own page starts carries it
    body = ("<!doctype html><meta charset=utf-8><meta http-equiv=refresh content='0;url=%s'><title>Connected</title>"
            "<body style='font-family:system-ui;max-width:26rem;margin:4rem auto'><h1>Connected</h1>"
            "<p><a href='%s'>Continue</a></p></body>" % (config.LANDING, config.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=signin_session.OWN + gone)


def confirm(h, path, d):
    title, what = html.escape(d["title"]), html.escape(d["text"])
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:26rem;"
            "margin:4rem auto'><h1>%s</h1><p>%s</p>"
            "<style>@keyframes arm{from{pointer-events:none;opacity:.4}to{pointer-events:auto;opacity:1}}"
            ".go{display:inline-block;padding:.6rem 1rem;border-radius:.5rem;background:#1a73e8;color:#fff;text-decoration:none;"
            "animation:arm 0s 1s both}</style>"          # pressable after 1 s: a double-click lure cannot land on it
            "<p><a class=go href='%s'>%s</a></p><p><a href='%s'>Back</a></p></body>" % (title, title, what, path, title, config.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=signin_session.OWN + [("Cross-Origin-Opener-Policy", "same-origin")])


def state_invalid(c, sc, state):
    return (not c or c.get("g") != sc["gen"] or not isinstance(c.get("t"), int) or time.time() - c["t"] > calls.STATE_SECONDS or not state
            or not hmac.compare_digest(str(c.get("h") or ""), hashlib.sha256(state.encode()).hexdigest())
            or not isinstance(c.get("p"), str) or not isinstance(c.get("s"), str))


def state_reused(c):
    return calls.used_before("connect", c["h"], calls.STATE_SECONDS)


def grant_read(cfg, c, cid):
    try: days = limits.get("grant_days")    # the operator's Limits record; missing or invalid: no grant, refused as any other
    except (limits.Missing, errors.Fail): days = None
    st, g = calls.call(cfg, "human", c["p"], c["s"], "POST", "/api/sensor-grants",
                 json.dumps({"connection_id": cid, "days": days}, separators=(",", ":")).encode()) if days else (0, None)
    return st == 200
