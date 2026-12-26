"""The checks on a press and its answer: names, numbers, targets and the posted form."""

import hashlib
import hmac
import html
import json
import re
import secrets
import time
import urllib.parse

from core.api.connections import assertion
from core.api.connections import calls
from core.api.connections import names
from core.api.records import batch
from core.api.records import writers
from core.api.request import context
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session as signin_session

# ---- server presses: /press/<name> -----------------------------------------------------------
# A signed-in person's press reaches ONE broker call that is declared (press.server), signed as the
# role the declaration names with the press key (BRAIN_BROKER_PRESS_KEY_FILE): server to server, never as the person and never
# with a person's identity header. The core names no call, role, kind or host: they are the operator's data.
#   GET  /press/<name> the press form: the declared title and text, one button (a form POST back here), never a write. Fetched by
#                      this site's own script (Accept: application/json, Sec-Fetch-Site same-origin): {"token"} only.
#   POST /press/<name> the press: the sign-in session (the allow-list or an open person's; never a token), this site's Origin AND
#                      Sec-Fetch-Site same-origin, and the press token (HMAC of the sign-in session id with a key derived from the
#                      sign-in key: another site can neither read nor make it). The target is the ONE node of the
#                      declared kind linked to the presser by the declared link kind, the link and the node's current revision both
#                      written by the declared group (or a member, or a holder of change on it): never a node the request names. One
#                      node per press, written by the presser at its own key <key>:<target>:<name>:<number>:<window>:<nonce>; its
#                      id is the broker call's `request` (its idempotency key). The nonce is one INTENT: each GET here (the form,
#                      or the script's token fetch) carries a fresh one, and the POST sends it back. A double click, a browser
#                      retry or a redelivered POST repeats the nonce, finds the same node and gets the same answer; a fresh load
#                      of the form is a new intent, a new node and a new call (a second same-number press minutes later is never
#                      handed the first one's answer). The window stays in the key only as an upper bound: one nonce is one
#                      request for at most one window. The nonce names nothing and grants nothing: the token is the CSRF check.
#                      The answer is only an https address on a declared host (303 to it; {"url"} for the site's script), a state
#                      ({"status"}), or a refusal's code: never a key, a secret or the broker's own words.
# Off (no press key, no declaration, or an undeclared name): the path is answered as any other path of the site.
SERVER_PRESS = re.compile(r"/press/(%s)" % names.NAME)   # the path names no product: what a press is called is the declaration's <name>
FORM_CAP = 4096
NONCE = r"[0-9a-f]{32}"
TYPE = r"[A-Z][A-Za-z0-9]{0,40}"
HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
CALL = r"/api/internal/[a-z0-9][a-z0-9-]{0,40}(?:/[a-z0-9][a-z0-9-]{0,40}){0,3}"
FIELD = r"[a-z][a-z0-9_]{0,31}"
VALUE = r"[a-z0-9][a-z0-9_-]{0,63}"
STATE = r"[a-z][a-z0-9_]{0,39}"
TARGETS = """SELECT l.src::text, l.by::text, n.by::text, n.body FROM link l JOIN node n ON n.id = l.src
 WHERE l.dst = %s AND l.kind = %s AND core_may_see(l.src)"""


def server_presses():
    """the declared server presses (the declaration press.server), or None (off): {role, group, link, kind, request,
    key, target, hosts, window?, presses: {name: {call, title, text, label, fixed?, number?}}}; a malformed press is left out (404).
    Declarations that could not be read now raise (503), and are not "off"."""
    v = calls.declared_now().get("press.server")
    if not isinstance(v, dict): return None
    role, grp, link, kind, req, key, tf, hosts = (v.get(k) for k in ("role", "group", "link", "kind", "request", "key", "target", "hosts"))
    window = v.get("window", 600)
    if not (isinstance(role, str) and role in assertion.ROLES and role not in ("human", "sensors")
            and isinstance(grp, str) and re.fullmatch(names.UUID, grp)
            and isinstance(link, int) and not isinstance(link, bool) and 100 <= link <= 32767
            and all(isinstance(x, str) and re.fullmatch(TYPE, x) for x in (kind, req))
            and server_target_ok(key, tf, hosts, window)): return None
    out, taken = {}, (tf, "request")
    for n, d in (v["presses"].items() if isinstance(v.get("presses"), dict) else ()):
        if not server_press_ok(n, d, taken): continue
        out[n] = d
    return dict(v, window=window, presses=out)


def press_token(cfg, session):
    """the press token of one sign-in session: it ends with the session (sign-out, expiry), and only this site's forms carry it"""
    return hmac.new(cfg["k_token"], b"press\0" + session.encode(), hashlib.sha256).hexdigest()


def presser(h):
    """(person, sign-in session id) of the browser session on this request, the allow-list's or an open person's, or None. Never a
    token (a press is a person's own hand). session_caller is the check (and refuses a malformed request or a cross-site write)"""
    if h.headers.get("Authorization") is not None: return None
    me = signin_session.session_caller(h)
    if not me: return None
    s = sealed_values.unseal(config.CFG["k_session"], signin_session.cookies(h).get(config.CFG["session_cookie"]) or "")
    if not (s and isinstance(s.get("s"), str) and s["s"]): return None
    h._agent = context.AGENT.v = context.BROWSER_CLAIM
    return str(me), s["s"]


def target_of(me, d):
    """the nodes of the declared kind linked to `me` by the declared link kind, the link and the node's current revision both
    written by the declared group (writers.holds: the group, a member, or a holder of change on it); read as `me`. Never from the request."""
    with transaction.tx(me) as c:
        rows = c.execute(TARGETS, (me, d["link"])).fetchall()
    found = []
    for src, lby, nby, body in rows:
        try: k = json.loads(body).get("kind")
        except (ValueError, TypeError, AttributeError): continue
        if k == d["kind"] and writers.holds(str(lby), d["group"]) and writers.holds(str(nby), d["group"]): found.append(str(src))
    return sorted(set(found))


def request_of(me, d, name, target, number, nonce, now=None):
    """the press's one node, written by `me` at its own key (a repeat of the same nonce inside the window finds it: existing) -> its id"""
    w = int(time.time() if now is None else now) // d["window"]
    body = {"kind": d["request"], "name": d["presses"][name]["title"], "press": name, "target": target, "window": w, "nonce": nonce}
    if number is not None: body["number"] = number
    key = "%s:%s:%s:%s:%d:%s" % (d["key"], target, name, "" if number is None else number, w, nonce)
    return str(batch.write(me, [{"op": "node", "key": key, "body": body}])[0]["id"])


def answered(d, st, a):
    """the broker's answer -> (status, what the presser gets): an https address on a declared host, a state, or a refusal's code"""
    if st == 200 and isinstance(a, dict): return answered_ok(d, a)
    code = a.get("code") if isinstance(a, dict) else None
    if st in (403, 409, 422, 503): return st, {"status": "refused", "code": code if isinstance(code, str) and re.fullmatch(STATE, code) else "refused"}
    return 502, {"error": a.get("error") if st == 502 and isinstance(a, dict) and isinstance(a.get("error"), str) else "the credential broker refused the call"}


def press(h, m, p, q):
    """GET and POST /press/<name>"""
    cfg = calls.CFG
    bad = signin_session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin_session.OWN + [("Connection", "close")])
    pm = SERVER_PRESS.fullmatch(p)
    d = server_presses() if cfg and "press" in cfg["keys"] and pm else None
    pr = d["presses"].get(pm.group(1)) if d else None
    if not pr: return h.at_root(m, p, q)   # not declared: any other path of the site
    name = pm.group(1)
    if h.headers.get("Authorization") is not None:
        return h.send(403, {"error": "a press is the signed-in person's own: the browser session, never a token"}, headers=signin_session.OWN)
    js = "application/json" in (h.headers.get("Accept") or "")
    if m == "GET": return press_form(h, cfg, d, name, pr, q, js)
    if m != "POST": return h.send(405, {"error": "GET or POST"}, headers=signin_session.OWN + [("Allow", "GET, POST")])
    if h.path != p: return h.send(400, {"error": "a press takes no query"}, headers=signin_session.OWN)
    if h.headers.get("Origin") != config.CFG["origin"] or h.headers.get("Sec-Fetch-Site") != "same-origin":
        return h.send(403, {"error": "a press comes from this site's own form"}, headers=signin_session.OWN)
    who = presser(h)
    if not who: return h.send(401, {"error": "sign in first"}, headers=signin_session.OWN)
    got = press_input(h, cfg, who[1], pr)
    if got is None: return
    nonce, number = got
    am = pr.get("number")
    t = target_of(who[0], d)
    if len(t) != 1:
        st, obj = (404, {"status": "refused", "code": "not_linked"}) if not t else (409, {"status": "refused", "code": "linked_twice"})
        return pressed(h, js, d, pr, st, obj)
    rid = request_of(who[0], d, name, t[0], number, nonce)
    body = dict(pr.get("fixed") or {}); body[d["target"]] = t[0]; body["request"] = rid
    if number is not None: body[am["field"]] = number
    st, a = calls.call(cfg, d["role"], who[0], who[1], "POST", pr["call"], json.dumps(body, separators=(",", ":"), sort_keys=True).encode(),
                 key=cfg["keys"]["press"])
    st, obj = answered(d, st, a)
    return pressed(h, js, d, pr, st, obj)


def form_csp(d):
    """the press form's own policy: no script; its one form posts here, and the 303 after it may go to a declared host only.
    Referrer-Policy is same-origin, never no-referrer: under no-referrer a browser sends `Origin: null` on the form's own POST, and
    press() (rightly) refuses any Origin but this site's, so every real press would be a 403. same-origin
    still sends no referrer to the declared host the 303 goes to."""
    return [("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' %s; frame-ancestors 'none';"
             " base-uri 'none'" % " ".join("https://" + x for x in d["hosts"])), ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"), ("Cache-Control", "no-store")]


def shown(h, d, status, title, inner):
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>%s</h1>%s<p><a href='%s'>Back</a></p></body>" % (html.escape(title), html.escape(title), inner, config.LANDING))
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=form_csp(d))


def pressed(h, js, d, pr, st, obj):
    """the press's answer: JSON for this site's script; for the press form a 303 to the address, or a short answer"""
    if js: return h.send(st, obj, headers=[("Cache-Control", "no-store")])
    if st == 200 and obj.get("url"): return h.send(303, raw=b"", ctype="text/plain", headers=form_csp(d) + [("Location", obj["url"])])
    words = ("Done: %s." % obj["status"].replace("_", " ")) if st == 200 else ("Not done: %s." % str(obj.get("code") or obj.get("error") or "refused").replace("_", " "))
    return shown(h, d, st, pr["title"], "<p>%s</p>" % html.escape(words))


def press_form(h, cfg, d, name, pr, q, js):
    """GET /press/<name>: the press form (never a write), or the press token for this site's own script; either way with a fresh
    nonce (one intent: request_of)"""
    if int(h.headers.get("Content-Length") or 0): return h.send(400, {"error": "no body"}, headers=signin_session.OWN)
    if set(q) - {"number"} or any(len(v) != 1 for v in q.values()): return h.send(400, {"error": "the only query is number"}, headers=signin_session.OWN)
    if js:
        if h.headers.get("Sec-Fetch-Site") != "same-origin": return h.send(403, {"error": "the press token is for this site's own form"}, headers=signin_session.OWN)
        who = presser(h)
        if not who: return h.send(401, {"error": "sign in first"}, headers=signin_session.OWN)
        return h.send(200, {"token": press_token(cfg, who[1]), "nonce": secrets.token_hex(16)}, headers=[("Cache-Control", "no-store")])
    who = presser(h)
    e, here = html.escape, "/press/" + name
    if not who:
        return shown(h, d, 401, pr["title"], "<p>Sign in first, then press again.</p><p><a href='%s'>Sign in</a></p>"
                    % e("/api/auth/signin/google?" + urllib.parse.urlencode({"callbackUrl": here + ("?" + urllib.parse.urlencode({"number": q["number"][0]}) if "number" in q else "")})))
    am, field = pr.get("number"), ""
    if am:
        v = (q.get("number") or [""])[0]
        v = v if re.fullmatch(r"[1-9][0-9]{0,8}", v) and am["min"] <= int(v) <= am["max"] else str(am["min"])
        field = "<p><input name=number type=number required min=%d max=%d step=1 value=%s></p>" % (am["min"], am["max"], v)
    inner = ("<p>%s</p><style>@keyframes arm{from{pointer-events:none;opacity:.4}to{pointer-events:auto;opacity:1}}"
             ".go{padding:.6rem 1rem;border:0;border-radius:.5rem;background:#1a73e8;color:#fff;animation:arm 0s 1s both}</style>"
             "<form method=post action='%s'><input type=hidden name=token value='%s'><input type=hidden name=nonce value='%s'>%s<p><button class=go>%s</button></p></form>"
             % (e(pr["text"]), e(here), press_token(cfg, who[1]), secrets.token_hex(16), field, e(pr["label"])))
    return shown(h, d, 200, pr["title"], inner)


def press_ok(n, d):
    if not (isinstance(n, str) and re.fullmatch(names.NAME, n) and isinstance(d, dict)): return False
    if not all(isinstance(d.get(k), str) and 0 < len(d[k]) <= 200 for k in ("title", "text", "label")): return False
    if d.get("do") == "setup": return isinstance(d.get("provider"), str) and bool(re.fullmatch(r"[a-z][a-z0-9_]{0,40}", d["provider"]))
    return (d.get("do") == "hook" and d.get("scheme") in ("hmac", "token") and isinstance(d.get("spec"), dict)
            and isinstance(d.get("page"), dict) and all(isinstance(d["page"].get(k), str) and len(d["page"][k]) <= 400 for k in ("h1", "lead", "after")))


def server_number_ok(am, taken, fx):
    return (isinstance(am, dict) and isinstance(am.get("field"), str) and re.fullmatch(FIELD, am["field"])
            and am["field"] not in taken and am["field"] not in fx
            and all(isinstance(am.get(k), int) and not isinstance(am.get(k), bool) and 1 <= am[k] <= 10000000
                    for k in ("min", "max")) and am["min"] <= am["max"])


def server_press_ok(n, d, taken):
    if not (isinstance(n, str) and re.fullmatch(names.NAME, n) and isinstance(d, dict)): return False
    if not (isinstance(d.get("call"), str) and re.fullmatch(CALL, d["call"])): return False
    if not all(isinstance(d.get(k), str) and 0 < len(d[k]) <= 200 for k in ("title", "text", "label")): return False
    fx = d.get("fixed") if d.get("fixed") is not None else {}
    if not (isinstance(fx, dict) and all(isinstance(a, str) and re.fullmatch(FIELD, a) and a not in taken
                                         and isinstance(b, str) and re.fullmatch(VALUE, b) for a, b in fx.items())): return False
    am = d.get("number")
    return am is None or server_number_ok(am, taken, fx)


def server_target_ok(key, tf, hosts, window):
    return (isinstance(key, str) and re.fullmatch(names.NAME, key) and isinstance(tf, str) and re.fullmatch(FIELD, tf) and tf != "request"
            and isinstance(hosts, list) and hosts and all(isinstance(x, str) and re.fullmatch(HOST, x) for x in hosts)
            and isinstance(window, int) and not isinstance(window, bool) and 60 <= window <= 3600)


def answered_ok(d, a):
    u = a.get("url")
    if u is not None:
        s = urllib.parse.urlsplit(u) if isinstance(u, str) and len(u) <= 2048 else None
        try: port = s.port if s else None
        except ValueError: s = None
        if s and s.scheme == "https" and s.hostname in d["hosts"] and s.username is None and port is None and not re.search(r"[\s\x00-\x1f\\]", u):
            return 200, {"url": u}
        return 502, {"error": "the broker's address is not on a declared host"}
    if isinstance(a.get("state"), str) and re.fullmatch(STATE, a["state"]): return 200, {"status": a["state"]}
    return 502, {"error": "the broker's answer has no address and no state"}


def press_input(h, cfg, sess, pr):
    """the press form's fields -> (nonce, number); None when it answered a refusal"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > FORM_CAP: h.close_connection = True; h.send(413, {"error": "too large"}, headers=signin_session.OWN + [("Connection", "close")]); return None
    raw = h.rfile.read(n) if n else b""
    try: f = urllib.parse.parse_qs(raw.decode("ascii"), keep_blank_values=True, strict_parsing=bool(raw), max_num_fields=4)
    except (ValueError, UnicodeDecodeError): h.send(400, {"error": "the press is a form: token, nonce, and number when it takes one"}, headers=signin_session.OWN); return None
    if any(len(v) != 1 for v in f.values()) or set(f) - {"token", "nonce", "number"} or ("number" in f) != bool(pr.get("number")):
        h.send(400, {"error": "the press is a form: token, nonce, and number when it takes one"}, headers=signin_session.OWN); return None
    if not hmac.compare_digest((f.get("token") or [""])[0].encode(), press_token(cfg, sess).encode()):
        h.send(403, {"error": "the press token does not match this sign-in: open the press again"}, headers=signin_session.OWN); return None
    nonce = (f.get("nonce") or [""])[0]
    if not re.fullmatch(NONCE, nonce): h.send(400, {"error": "nonce: the 32 hex characters the form carried"}, headers=signin_session.OWN); return None
    number, am = None, pr.get("number")
    if am:
        a = f["number"][0]
        if not re.fullmatch(r"[1-9][0-9]{0,8}", a) or not am["min"] <= int(a) <= am["max"]:
            h.send(400, {"error": "number: a whole number from %d to %d" % (am["min"], am["max"])}, headers=signin_session.OWN); return None
        number = int(a)
    return nonce, number
