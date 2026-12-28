"""The page where a person's own press makes an answer theirs.
What it is:
  * its OWN origin (CONFIRM_ORIGIN, e.g. https://confirm.<brain host>), served by a listener of its own on CONFIRM_PORT
    (pages/confirm_site.py, rows CROUTES of server/routes.py). Nothing else is served there; none of it is served on the main origin or
    the webapp origin.
  * its own session cookie (__Host-brain-confirm), sealed with a key for this origin only (CONFIRM_SESSION_KEY_FILE; on loopback it may be
    derived from the sign-in's), set at the end of the same Google sign-in, with this origin's own redirect URI. The main origin's cookie
    is not read here and this cookie is not read on the main origin (another name and another seal key); a bearer token, a connector token
    or the dev stand's cookie is never read here.
  * one fixed view, GET /r/<request id>[?choice=<c>], rendered here from the core's own answers (every value escaped). No script at
    all: the press is a plain form POST (CSP default-src 'none', form-action 'self', frame-ancestors 'none'). Its bytes come from
    this image; no brain node changes them.
  * one door, POST /v1/confirm (a form: request, rev, type_rev, choice, and approves_rev and approves_body_sha256 when it approves something):
    accepted only with this origin's cookie, this origin's Origin header, Sec-Fetch-Site: same-origin and no Authorization header. The
    new body is built here from the Request as read (the client sends no body and no facts), under core.via = 'confirm' for that one
    transaction (transaction.through_confirm, asked for nowhere else): the closing edit at the revision the person saw, one fact on the
    node the Request unblocks, and the reserved record through core_confirm_record, all or none. Whoever may change the Request may press,
    and what it approves too; so the record says that a person pressed and who (its `by`), and whoever acts on one looks at that.
What a Request is, is data: the node's kind has a Type at the operator's seed key "type:<kind>", at a revision core_operator()
itself wrote (writers.op_wrote), that declares `answer` (open, to, choices_by, choices, approves, approves_for, hash_field, unblocks,
unblocks_link). Nothing here names a kind.
Nothing here logs a code, state, cookie, secret or address.
"""

import hashlib
import hmac
import html
import json
import re
import time
import urllib.parse

from core.api.records import batch
from core.api.records import keys
from core.api.records import nodes
from core.api.records import writers
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import ended
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session

CFG = None        # configure()'s answer; None: the confirm origin is off
AGENT = "confirm"   # the agent claim of a confirm-session call (context.AGENT.v): the agent refusals hold for everything but the record
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
CHOICE = re.compile(r"[A-Za-z][A-Za-z ]{0,39}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
BODY_CAP = 4096
CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
OWN = [("Content-Security-Policy", CSP), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
       ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin")]
REFUSED = "a confirm comes only from the confirm door"


def _check_origin(scfg, E, origin):
    """-> (the split origin, is loopback); refuses any unsafe origin"""
    if not scfg: raise SystemExit("refused: CONFIRM_ORIGIN needs Google sign-in (BRAIN_GOOGLE_CLIENT_ID): the press is the person's own sign-in")
    u = urllib.parse.urlsplit(origin)
    if u.scheme not in ("https", "http") or not u.hostname or u.path or u.query or u.fragment or "@" in u.netloc:
        raise SystemExit("refused: CONFIRM_ORIGIN is an origin (scheme://host[:port], nothing after it)")
    loop = u.hostname in ("127.0.0.1", "localhost", "::1")
    if u.scheme != "https" and not loop: raise SystemExit("refused: CONFIRM_ORIGIN must be https outside loopback")
    if (u.scheme == "https") != scfg["secure"]: raise SystemExit("refused: CONFIRM_ORIGIN and the main origin are both https or both loopback")
    p = urllib.parse.urlsplit(scfg["origin"])
    if origin == scfg["origin"] or (not loop and u.hostname == p.hostname):
        raise SystemExit("refused: CONFIRM_ORIGIN must be its own origin (another host than the main origin's)")
    return u, loop


def _check_port(E):
    try: port = int(E("CONFIRM_PORT") or "")
    except ValueError as exc: raise SystemExit("refused: CONFIRM_PORT is the port of the confirm origin's listener") from exc
    if not 1 <= port <= 65535 or str(port) == (E("API_PORT") or "18640") or str(port) == (E("WEBAPP_PORT") or ""):
        raise SystemExit("refused: CONFIRM_PORT is its own port (not the API's or the webapp's)")
    return port


def _session_keys(scfg, E):
    kf = E("CONFIRM_SESSION_KEY_FILE") or ""
    if kf:   # its own key: a reader of the main origin's session key cannot forge a press
        with open(kf, "rb") as f: own = f.read()
        if len(own) < 32: raise SystemExit("refused: CONFIRM_SESSION_KEY_FILE holds fewer than 32 bytes")
        sk = E("BRAIN_SESSION_KEY_FILE")
        if sk and open(sk, "rb").read() == own: raise SystemExit("refused: CONFIRM_SESSION_KEY_FILE must not be the main origin's session key")
        base = {"k_session": hmac.new(own, b"session", hashlib.sha256).digest(), "k_state": hmac.new(own, b"state", hashlib.sha256).digest()}
    elif scfg["secure"]: raise SystemExit("refused: outside loopback the confirm origin needs its own CONFIRM_SESSION_KEY_FILE (32+ bytes, not the main origin's)")
    else: base = scfg
    return base


def configure(scfg, env=None):
    """-> the settings, or None when CONFIRM_ORIGIN is unset. Needs Google sign-in (config.CFG); any unsafe setting refuses start."""
    import os
    E = (env if env is not None else os.environ).get
    origin = (E("CONFIRM_ORIGIN") or "").rstrip("/")
    if not origin:
        if E("CONFIRM_PORT"): raise SystemExit("refused: CONFIRM_PORT is set but CONFIRM_ORIGIN is not")
        return None
    if scfg and scfg.get("link"): raise SystemExit("refused: the confirm origin needs a sign-in provider; this brain signs in by link")
    _check_origin(scfg, E, origin)
    port = _check_port(E)
    base = _session_keys(scfg, E)
    d = lambda k, w: hmac.new(base[k], w, hashlib.sha256).digest()
    c = {k: scfg[k] for k in ("client_id", "secret_file", "secure", "allow", "hd", "op", "token_url", "seconds")}
    c.update(origin=origin, port=port, k_session=d("k_session", b"confirm-session"), k_state=d("k_state", b"confirm-state"),
             gen=hashlib.sha256(b"confirm-generation\0" + scfg["gen"].encode()).hexdigest()[:24],
             session_cookie="__Host-brain-confirm" if scfg["secure"] else "brain-confirm",
             state_cookie="__Host-brain-confirm-signin" if scfg["secure"] else "brain-confirm-signin")
    return c


# ---- who is pressing --------------------------------------------------------------------------------------------------------
def session_caller(h):
    """the person behind this origin's own cookie, or None. Never a bearer, a connector, the main origin's cookie or the dev cookie."""
    if not CFG or h.headers.get("Authorization") is not None: return None
    return session.person(CFG, session.cookies(h).get(CFG["session_cookie"]))


def same_origin_post(h):
    """the press is a form POST from this view: this origin's Origin, Sec-Fetch-Site exactly same-origin, no Authorization"""
    return (h.headers.get("Authorization") is None and h.headers.get("Origin") == CFG["origin"]
            and h.headers.get("Sec-Fetch-Site") == "same-origin")


# ---- what a Request is (data: its Type's answer block) -----------------------------------------------------------------------
def parse(t):
    try:
        b = json.loads(t) if isinstance(t, str) else t
        return b if isinstance(b, dict) else {}
    except ValueError: return {}


def answer_of(me, kind):
    """the answer block of the vouched Type at the operator's seed key type:<kind>, or None"""
    if not isinstance(kind, str) or not kind or len(kind) > 80: return None
    try: t = nodes.get_node(me, keys.sid("type:" + kind), {"facts_limit": ["1"], "links_limit": ["1"]})
    except errors.Fail: return None
    if t.get("vouched") is not True or not writers.op_wrote(t.get("by")): return None   # the exact writer
    b = parse(t["body"])
    if b.get("kind") != "Type" or b.get("name") != kind: return None
    a = b.get("answer")
    return (a, t["id"], t["rev"]) if isinstance(a, dict) and isinstance(a.get("choices"), dict) and a.get("open") and a.get("to") else None


def sha_of(v): return hashlib.sha256(("" if v is None else str(v)).encode()).hexdigest()


def bound(ap, sha, rev):
    """'' when the approved node still is what the Request binds (sha256 of hash_field when set, else the core-stamped rev)"""
    s = str(ap.get("sha256") or "")
    if s: return "" if HEX64.match(s) and s == sha else ("changed" if HEX64.match(s) else "approves")
    r = ap.get("rev")
    if isinstance(r, bool) or not (isinstance(r, int) or (isinstance(r, str) and r.isdigit())): return "approves"
    return "" if int(r) == rev else "changed"


def _read_bound(me, A, ap):
    if not UUID.match(str(ap.get("node") or "")): raise errors.Fail(409, "it names something to approve that is not a node")
    an = nodes.get_node(me, str(ap["node"]).lower(), {"facts_limit": ["1"], "links_limit": ["1"]})
    ab = parse(an["body"]); hf = A.get("hash_field") or "text"; sha = sha_of(ab.get(hf))
    return {"node": an["id"], "name": str(ab.get("name") or ""), "rev": an["rev"], "sha": sha, "bound": bound(ap, sha, an["rev"]),
            "mine": an["can_change"],
            "body_sha": hashlib.sha256(str(an["body"]).encode()).hexdigest(), "field": hf, "shown": "" if ab.get(hf) is None else str(ab.get(hf)),
            "whole": json.dumps({k: x for k, x in ab.items() if k != hf}, indent=1, ensure_ascii=False, sort_keys=True)}


def _read_freed(me, A, n, un):
    if not UUID.match(un): raise errors.Fail(409, "it names something it unblocks that is not a node")
    if A.get("unblocks_link") is not None and not any(str(l.get("id")).lower() == un and str(l.get("kind")) == str(A["unblocks_link"])
                                                      and l.get("dir") == "in" for l in n["links"]):
        raise errors.Fail(409, "what it says it unblocks does not wait on it")
    try: return {"id": un, "name": str(parse(nodes.get_node(me, un, {"facts_limit": ["1"], "links_limit": ["1"]})["body"]).get("name") or "")}
    except errors.Fail: return {"id": un, "name": ""}


def _whose(me, by):
    """whose press a record is, for this reader"""
    if by == me: return "your"
    try: name = parse(nodes.get_node(me, by, {"facts_limit": ["1"], "links_limit": ["1"]})["body"]).get("name")
    except errors.Fail: name = None
    return "%s's" % name if isinstance(name, str) and name else "another person's"


def read(me, rid):
    """-> the view of a Request for this caller, every value from the core, or raise Fail. Choice is not checked here."""
    n = nodes.get_node(me, rid, {"facts_limit": ["50"], "links_limit": ["200"]})
    b = parse(n["body"]); got = answer_of(me, b.get("kind"))
    if not got: raise errors.Fail(409, "this is not something that can be answered here")
    A, tid, trev = got
    by = str(b.get(A.get("choices_by") or "") or "")
    ch = A["choices"].get(by) if isinstance(A["choices"].get(by), list) else []
    v = {"id": n["id"], "rev": n["rev"], "body": b, "A": A, "choices": [str(c) for c in ch if isinstance(c, str) and CHOICE.match(c)],
         "open": b.get("status") == A["open"], "type": (tid, trev), "can_change": n["can_change"], "ap": None, "un": None,
         "record": next((f for f in n["facts"] if f.get("source") == "confirm"), None)}
    if v["record"]: v["whose"] = _whose(me, str(v["record"].get("by")))
    ap = b.get(A.get("approves") or "") if A.get("approves") else None
    if isinstance(ap, dict): v["ap"] = _read_bound(me, A, ap)
    elif isinstance(A.get("approves_for"), list) and by in A["approves_for"]:
        raise errors.Fail(409, "an approval that names nothing to approve")
    un = str(b.get(A.get("unblocks") or "") or "").lower()
    if un: v["un"] = _read_freed(me, A, n, un)
    return v


def label_of(v, choice):
    c = str(choice or "").strip().lower()
    return next((x for x in v["choices"] if x.lower() == c), None)


# ---- the door ---------------------------------------------------------------------------------------------------------------
def named(form):
    """The request a form names, and its revision."""
    rid = str(form.get("request") or "")
    if not UUID.match(rid): raise errors.Fail(400, "request")
    try: return rid.lower(), int(form.get("rev") or "")
    except ValueError as exc: raise errors.Fail(400, "rev") from exc


def press(h, me, form):
    """POST /v1/confirm -> (request id, the record id). Every refusal raises Fail."""
    rid, rev = named(form); v = read(me, rid)
    if not v["open"]: raise errors.Fail(409, "it is no longer open")
    if v["rev"] != rev or str(form.get("type_rev") or "") != str(v["type"][1]): raise errors.Fail(409, "it changed since you opened it: open it again")
    label = label_of(v, form.get("choice"))
    if not label: raise errors.Fail(400, "that answer is not one of its choices")
    ap = v["ap"]; seen, seen_rev = str(form.get("approves_body_sha256") or ""), str(form.get("approves_rev") or "")
    if ap:
        if not ap["mine"]: raise errors.Fail(403, "only who may change what it approves can approve it")
        if ap["bound"]: raise errors.Fail(409, "what it approves changed since it was asked")
        if seen != ap["body_sha"] or seen_rev != str(ap["rev"]): raise errors.Fail(409, "what it approves changed since you opened it: open it again")
    elif seen or seen_rev: raise errors.Fail(400, "approves")
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    b = dict(v["body"]); b["status"] = v["A"]["to"]; b["answer"] = {"choice": label, "at": at, "via": "confirm", "by": me}
    ref = ("R%s" % b["n"]) if isinstance(b.get("n"), int) else "the request"
    ops = [{"op": "edit", "id": rid, "rev": rev, "body": b}]
    if v["un"]: ops.append({"op": "fact", "node": v["un"]["id"], "source": "confirm door",   # a note only: the proof is the record on the request
                            "body": {"kind": "answer", "what": "%s answered «%s»; the record is on the request" % (ref, label), "request": rid, "choice": label}})

    def pre(c):
        transaction.through_confirm(c)
        if ap:   # what the person approved, read again inside the act itself, held until commit
            r = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id) FOR SHARE", (ap["node"],)).fetchone()
            if not r or r[1] != ap["rev"] or hashlib.sha256(str(r[0]).encode()).hexdigest() != ap["body_sha"] \
                    or bound(v["body"].get(v["A"]["approves"]), sha_of(parse(r[0]).get(ap["field"])), r[1]):
                raise errors.Fail(409, "what it approves changed since you opened it: open it again", reason="refused")
        # read, not locked: a lock takes the right to change the Type, which only an operator has. core_confirm_record looks at its revision again.
        t = c.execute("SELECT rev FROM node WHERE id = %s", (v["type"][0],)).fetchone()
        if not t or t[0] != v["type"][1]: raise errors.Fail(409, "what an answer is changed since you opened it: open it again", reason="refused")

    def post(c, out):
        return {"record": c.execute("SELECT core_confirm_record(%s, %s, %s, %s, %s, %s, %s, %s)",
                                    (rid, label, rev, ap["node"] if ap else None, ap["rev"] if ap else None, ap["body_sha"] if ap else None,
                                     v["type"][0], v["type"][1])).fetchone()[0]}
    context.AGENT.v = AGENT
    res = batch.write(me, ops, pre=pre, post=post)
    return rid, res[-1]["record"]


def form_of(h):
    if (h.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        raise errors.Fail(415, "a form")
    n = int(h.headers.get("Content-Length") or 0)
    if n > BODY_CAP: h.close_connection = True; raise errors.Fail(413, "too large")
    raw = h.rfile.read(n).decode("utf-8", "replace") if n else ""
    try: q = urllib.parse.parse_qs(raw, keep_blank_values=True, max_num_fields=8)
    except ValueError as exc: raise errors.Fail(400, "too many fields") from exc
    return {k: v[0] for k, v in q.items() if len(v) == 1}


# ---- the view ---------------------------------------------------------------------------------------------------------------
E = lambda x: html.escape("" if x is None else str(x), quote=True)
STYLE = """:root{--bg:#fbfaf8;--fg:#1d1c1a;--mut:#6b6862;--line:#e3e0da;--acc:#1f5fbf;--accfg:#fff;--warn:#9a3b12}
@media (prefers-color-scheme:dark){:root{--bg:#161514;--fg:#ecebe8;--mut:#a29f99;--line:#34322f;--acc:#6ea0ff;--accfg:#0b1426;--warn:#ffb08a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:44rem;margin:0 auto;padding:2rem 16px 4rem}h1{font-size:1.4rem;line-height:1.3;margin:.2rem 0 1rem}
.k{color:var(--mut);font-size:.85rem;text-transform:uppercase;letter-spacing:.04em}.row{border-top:1px solid var(--line);padding:.7rem 0}
.row b{display:block;color:var(--mut);font-weight:500;font-size:.85rem}.ctx{white-space:pre-wrap}
form{display:inline}button{font:inherit;padding:.55rem 1.2rem;border-radius:8px;border:1px solid var(--line);background:transparent;color:var(--fg);cursor:pointer;margin:.3rem .5rem .3rem 0}
button.p{background:var(--acc);border-color:var(--acc);color:var(--accfg)}.st{padding:.8rem 1rem;border:1px solid var(--line);border-radius:8px;margin:1rem 0}
.w{color:var(--warn)}.foot{margin-top:2rem;color:var(--mut);font-size:.85rem}"""


def doc(title, inner):
    return ("<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<meta name=referrer content=same-origin><title>%s</title><style>%s</style></head><body><main>%s</main></body></html>"
            % (E(title), STYLE, inner)).encode()


def _view_info(b, v):
    rows = []
    for k, nm in (("ask", "The ask"), ("context", "What is going on"), ("lean", "Our lean"), ("lean_why", "Why"), ("risk", "Risk"), ("why_you", "Why you")):
        if b.get(k): rows.append("<div class=row><b>%s</b><div class=ctx>%s</div></div>" % (nm, E(b[k])))
    if v["un"]: rows.append("<div class=row><b>Unblocks</b>%s</div>" % E(v["un"]["name"] or v["un"]["id"]))
    if v["ap"]:
        ap = v["ap"]; w = {"changed": " <span class=w>· changed since it was asked</span>", "approves": " <span class=w>· cannot be checked</span>"}.get(ap["bound"], "")
        rows.append("<div class=row><b>Approves</b>%s, revision %s%s<details open><summary>The exact %s you approve</summary><div class=ctx>%s</div></details>"
                    "<details><summary>Every other field it binds</summary><div class=ctx>%s</div></details></div>"
                    % (E(ap["name"] or ap["node"]), E(ap["rev"]), w, E(ap["field"]), E(ap["shown"]), E(ap["whole"])))
    return rows


def _view_state(v, b, pre, out):
    rec = v["record"]
    if not v["open"]:
        if rec and isinstance(rec.get("body"), dict):
            out.append("<div class=st>Answered by %s press: <b>%s</b> · %s</div>" % (E(v["whose"]), E(rec["body"].get("choice")), E(rec.get("at"))))
        else:
            out.append("<div class=st>Status: %s · no press recorded</div>" % E(b.get("status")))
    elif not v["can_change"]:
        out.append("<div class=st>You may read this but not answer it.</div>")
    elif v["ap"] and not v["ap"]["mine"]:
        out.append("<div class=st>You may read what it approves but not change it, so it is not yours to approve.</div>")
    elif v["ap"] and v["ap"]["bound"]:
        out.append("<div class='st w'>What it approves no longer matches what was asked. It cannot be answered here.</div>")
    elif not v["choices"]:
        out.append("<div class=st>It lists no answers.</div>")
    else:
        sel = label_of(v, pre)
        if sel: out.append("<div class=st>Answer: <b>%s</b></div>" % E(sel))
        for c in v["choices"]:
            out.append("<form method=post action='/v1/confirm'><input type=hidden name=request value='%s'><input type=hidden name=rev value='%s'>"
                       "<input type=hidden name=type_rev value='%s'><input type=hidden name=choice value='%s'>%s<button type=submit%s>%s</button></form>"
                       % (E(v["id"]), E(v["rev"]), E(v["type"][1]), E(c), "<input type=hidden name=approves_rev value='%s'><input type=hidden name=approves_body_sha256 value='%s'>" % (E(v["ap"]["rev"]), E(v["ap"]["body_sha"])) if v["ap"] else "",
                          " class=p" if c == sel or (not sel and len(v["choices"]) == 1) else "", E(c)))


def view(v, me, pre=None, note=None):
    b = v["body"]; ref = ("R%s" % b["n"]) if isinstance(b.get("n"), int) else ""
    out = ["<div class=k>%s%s</div><h1>%s</h1>" % (E(ref + " · ") if ref else "", E(b.get("ask_kind") or ""), E(b.get("name") or ""))] + _view_info(b, v)
    if note: out.append("<div class=st>%s</div>" % E(note))
    _view_state(v, b, pre, out)
    out.append("<div class=foot>Signed in on this site only. <form method=post action='/api/auth/signout'><button type=submit>Sign out</button></form></div>")
    return doc((ref + " · " if ref else "") + str(b.get("name") or "Request"), "".join(out))


def error_view(status, msg):
    return doc("Not answered", "<h1>Not answered</h1><div class=st>%s</div>" % E(msg))


# ---- the routes (pages/confirm_site.py dispatches to these) -----------------------------------------------------------------
def at_view(h, m, p, q):
    if m != "GET": raise errors.Fail(405, "GET only")
    rid = p[3:]
    if not UUID.match(rid): raise errors.Fail(404, "no such request")
    rid = rid.lower(); pre = (q.get("choice") or [""])[0]
    pre = pre if CHOICE.match(pre or "") else ""
    me = session_caller(h)
    if not me:
        cb = "/r/%s" % rid + ("?choice=%s" % urllib.parse.quote(pre) if pre else "")
        return h.send(303, raw=b"", ctype="text/plain", headers=OWN + [("Location", CFG["origin"] + "/api/auth/signin/google?callbackUrl=" + urllib.parse.quote(cb, safe=""))])
    try: v = read(me, rid)
    except errors.Fail as f: return h.send(f.status, raw=error_view(f.status, f.msg if f.status != 404 else "Not found."), ctype="text/html; charset=utf-8", headers=OWN)
    note = "Your answer was recorded." if (q.get("done") or [""])[0] == "1" else None
    return h.send(200, raw=view(v, me, pre, note), ctype="text/html; charset=utf-8", headers=OWN)


def at_confirm(h, m, p, q):
    """POST /v1/confirm: the one door that writes a confirm"""
    if m != "POST": raise errors.Fail(405, "POST only")
    bad = session.strict(h)
    if bad: h.close_connection = True; raise errors.Fail(*bad)
    if not same_origin_post(h): raise errors.Fail(403, REFUSED)
    me = session_caller(h)
    if not me: raise errors.Fail(403, REFUSED)
    try: rid, rec = press(h, me, form_of(h))
    except errors.Fail as f:
        return h.send(f.status, raw=error_view(f.status, f.msg), ctype="text/html; charset=utf-8", headers=OWN)
    return h.send(303, raw=b"", ctype="text/plain", headers=OWN + [("Location", CFG["origin"] + "/r/%s?done=1" % rid)])


def at_auth(h, m, p, q):
    """this origin's own Google sign-in (round_trip.start and callback with this origin's settings) and its sign-out"""
    bad = session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=OWN + [("Connection", "close")])
    n = int(h.headers.get("Content-Length") or 0)
    if n > BODY_CAP: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=OWN + [("Connection", "close")])
    if n: h.rfile.read(n)
    want = {"/api/auth/signout": "POST"}.get(p, "GET")
    if m != want: return h.send(405, {"error": "%s only" % want}, headers=OWN + [("Allow", want)])
    if p == "/api/auth/signin/google":
        cb = round_trip.first(q, "callbackUrl")
        if not (isinstance(cb, str) and cb.startswith("/r/") and sealed_values.safe_callback(cb)): return h.send(400, raw=error_view(400, "Open the link of a request."), ctype="text/html; charset=utf-8", headers=OWN)
        return round_trip.start(CFG, h, q)
    if p == "/api/auth/callback/google": return round_trip.callback(CFG, h, q)
    if not same_origin_post(h): return h.send(403, {"error": "sign-out needs this site's own Origin"}, headers=OWN)
    s = sealed_values.unseal(CFG["k_session"], session.cookies(h).get(CFG["session_cookie"]) or "")
    if s and isinstance(s.get("s"), str) and isinstance(s.get("x"), int) and not ended.end(s["s"], session.latest_end(CFG, s)):   # on every replica
        return h.send(503, raw=doc("Not signed out", "<h1>Not signed out everywhere</h1><p>Sign out again.</p>"), ctype="text/html; charset=utf-8", headers=OWN)
    return h.send(200, raw=doc("Signed out", "<h1>Signed out</h1>"), ctype="text/html; charset=utf-8",
                  headers=OWN + [round_trip.cookie(CFG, CFG["session_cookie"], "", 0, "Strict")])


def at_none(h, m, p, q):
    return h.send(404, raw=error_view(404, "Not found."), ctype="text/html; charset=utf-8", headers=OWN)
