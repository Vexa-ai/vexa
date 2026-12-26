"""What a service sends by itself: the check of what came, and who writes it."""

import html
import json
import re

from core.api.connections import calls
from core.api.connections import names
from core.api.connections import press
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import session as signin_session

HOOK_MAKE, HOOK_REVOKE, HOOK_READ = "/api/hooks", r"/api/hooks/hk_[0-9a-f]{32}/revoke", "/api/internal/sensor/hook-events"


def sensors():
    """the broker sensors this core forwards to: each sensor:<name> declared true on "all"; anything else 404s here, so a new broker
    sensor route is reachable only once it is declared (fails closed: nothing declared, no sensors). Declarations that could not be read
    now raise (503), and are not "no such sensor"."""
    v = [k[len("sensor:"):] for k, x in calls.declared_now().items() if k.startswith("sensor:") and x is True]
    return {n for n in v if isinstance(n, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,40}", n)} if isinstance(v, list) else set()


def hook(h, cfg, path, d):
    """GET /api/connections/<name>/connect, a declared "hook" press: the person's press makes a hook at the broker with the declared label,
    scheme and spec (its secret generated there; the broker checks the spec) and shows its URL and secret ONCE on the declared page. A lost
    secret means pressing again (a new hook; at most 20 per person at the broker)."""
    if not press.gate(h, path, d): return None
    ss = calls.the_session(h)
    if not ss: return press.refuse(h, "Sign in first, then open this link again.", [], 401)
    st, a = calls.call(cfg, "human", ss[0], ss[1], "POST", "/api/hooks",
                 json.dumps({"label": d["label"], "scheme": d["scheme"], "spec": d["spec"]}, separators=(",", ":")).encode())
    if st == 409: return press.refuse(h, "You have the most webhooks the brain keeps for one person (20). Remove one before making another.", [], 409)
    hid, sec = (a.get("hook_id"), a.get("secret")) if st == 200 and isinstance(a, dict) else (None, None)
    if not (isinstance(hid, str) and re.fullmatch(calls.HID, hid) and isinstance(sec, str) and re.fullmatch(r"[0-9a-f]{64}", sec)):
        return press.refuse(h, "The webhook could not be made. Please try again.", [])
    url, pg, e = config.CFG["origin"] + "/hooks/" + hid, d["page"], html.escape
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:34rem;margin:4rem auto'>"
            "<h1>%s</h1><p>%s The secret is shown only this once.</p><p>Webhook URL<br><code>%s</code></p><details><summary>Show the"
            " webhook secret</summary><p><code>%s</code></p></details><p>%s</p><p><a href='%s'>Back</a></p></body>"
            % (e(d["label"]), e(pg["h1"]), e(pg["lead"]), url, sec, e(pg["after"]), config.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=signin_session.OWN + [("Cross-Origin-Opener-Policy", "same-origin"), ("Cache-Control", "no-store")])


def member_of(me, gid):
    """True when `me` is a member of gid (closure kind 1, any depth), read as `me` (the access rules show a caller its own memberships)"""
    with transaction.tx(me) as c:
        return c.execute("SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (me, gid)).fetchone() is not None


def group_hook(h, cfg, path, body):
    """a hook owned by a group (rules: calls.py's module notes): make, revoke or read, the broker signed for the actor 'group:<id>'"""
    gid = body.pop("owner")
    if not isinstance(gid, str) or not re.fullmatch(names.UUID, gid): return h.send(400, {"error": "owner is a group's node id"})
    token = (h.headers.get("Authorization") or "").startswith("Bearer ")   # else the session authenticates (server/caller.py)
    me = str(h.caller(session=True))     # a bearer token or the sign-in session; neither (or a forged token): 401
    if getattr(context.AGENT, "limited", None): return h.send(403, {"error": "connections are for the allow-list only"})
    calls.expected(body, me)
    got = hook_read(h, me, gid, body) if path == HOOK_READ else hook_write(h, path, me, gid, token, body)
    if got is None: return
    role, session, actor, body = got
    data = json.dumps(body, separators=(",", ":")).encode()
    st, a = calls.call(cfg, role, actor, session, "POST", path, data)
    if path == HOOK_MAKE and st == 200 and isinstance(a, dict) and not record_hook(me, gid, a.get("hook_id")):
        st2, _ = calls.call(cfg, role, actor, session, "POST", "/api/hooks/%s/revoke" % a.get("hook_id"), b"{}")
        return h.send(503 if st2 in (200, 404) else 502, {"error": "the group's hook could not be recorded, so it was not kept"})
    if path == HOOK_MAKE and st == 409: a = {"error": "this group has the most webhooks the brain keeps for one owner (20)"}
    if st == 422: a = {"error": "the broker refused the request body (label, scheme or secret)"}   # never echo what was sent
    return h.send(st, a if isinstance(a, (dict, list)) else {"answer": a})


HOOK_RECORD = "connections"           # the source of a group hook's record fact (not reserved: its maker writes it)


def record_hook(me, gid, hid):
    """True once the group hook hid is recorded on gid, written by its maker `me` (who holds change on gid, or is the operator)"""
    if not isinstance(hid, str) or not re.fullmatch(calls.HID, hid): return False
    try:
        with transaction.tx(me) as c:
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                      (gid, json.dumps({"kind": "group-hook", "hook_id": hid}), HOOK_RECORD))
        return True
    except Exception:
        return False


# the group hooks an erase of the caller would leave live: those they made, and every one on a group that goes with them. The database answers:
# a group they have left is hidden from them
ERASED_HOOKS = "SELECT node::text, hook FROM core_erase_hooks()"


def erase_hooks(me):
    """before core_erase_self, in a signed erase (records/signed.py) and the own delete: revoke every group hook the erase of `me` would
    leave live (see ERASED_HOOKS). The broker's 200, or its 404 (no such live hook: revoked already), counts; anything else refuses the
    erase, nothing erased"""
    with transaction.tx(me) as c:
        rows = c.execute(ERASED_HOOKS).fetchall()
    if not rows: return 0
    if calls.CFG is None: raise errors.Fail(503, "this erase would leave a group's webhooks live and the credential broker is not configured")
    for gid, hid in rows:
        if not isinstance(hid, str) or not re.fullmatch(calls.HID, hid): continue
        st, _ = calls.call(calls.CFG, "human", calls.GROUP + gid, "erase:" + me, "POST", "/api/hooks/%s/revoke" % hid, b"{}")
        if st not in (200, 404): raise errors.Fail(502, "a group's webhook could not be revoked, so nothing was erased")
    return len(rows)


def erase_stopped(me, run):
    """an erase of `me` in its order: the person is stopped first (core_erase_stop, in a transaction of its own, so every door refuses
    them from then on), then their group hooks and their connections are ended at the broker, then `run` erases. When any of it fails
    the stop is taken back, nothing is erased, and the error goes on"""
    with transaction.tx(me) as c: c.execute("SELECT core_erase_stop(true)").fetchone()
    try:
        erase_hooks(me); erase_connections(me)
        return run()
    except BaseException:
        try:
            with transaction.tx(me) as c: c.execute("SELECT core_erase_stop(false)").fetchone()
        except Exception: pass
        raise


def erase_connections(me):
    """after erase_hooks and before core_erase_self: each connection of `me` at the far side is deleted there and its grant revoked at the
    provider. Its 200 counts; anything else refuses the erase, nothing erased. No broker configured: there are none"""
    if calls.CFG is None: return 0
    st, a = calls.call(calls.CFG, "human", me, "erase:" + me, "POST", "/api/connections/erase", b"{}")
    if st != 200: raise errors.Fail(502, "this person's connections could not be ended, so nothing was erased")
    return a.get("ended", 0) if isinstance(a, dict) else 0


def answer_body(h, m):
    """the request's JSON body (a dict); None when it answered instead (too large, not JSON, not an object)"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > calls.BODY_CAP: h.close_connection = True; h.send(413, {"error": "too large"}, headers=[("Connection", "close")]); return None
    raw = h.rfile.read(n) if n else b""
    body = {}
    if m == "POST":
        try: body = json.loads(raw) if raw else {}
        except ValueError: h.send(400, {"error": "body is not JSON"}); return None
        if not isinstance(body, dict): h.send(400, {"error": "the request body is a JSON object"}); return None
    return body


def sensor_actor(h, body):
    """a bearer token or the session: the caller reads only its own data -> (actor, session, ss, once, body); None when it answered"""
    actor = h.caller(session=True)
    if getattr(context.AGENT, "limited", None): h.send(403, {"error": "connections are for the allow-list only"}); return None
    calls.expected(body, actor)
    return actor, "core", None, None, dict(body, owner=actor)    # a sensor read names its owner, the caller: never anyone else's data


def hook_read(h, me, gid, body):
    if gid == me: actor = me   # the caller's own hooks
    elif member_of(me, gid): actor = calls.GROUP + gid
    else: h.send(403, {"error": "a group's hook events are read by that group's members only"}); return None
    return "sensors", "core", actor, dict(body, owner=actor)


def hook_write(h, path, me, gid, bearer, body):
    make = path == HOOK_MAKE      # bearer: a token was sent, not the session
    if not bearer and not signin_session.same_site_write(config.CFG, h): h.send(403, {"error": "a write needs this site's own Origin"}); return None
    if make and (bearer or getattr(h, "_agent", None) != context.BROWSER_CLAIM):
        h.send(403, {"error": "a group's hook is made by a person's own hand: the sign-in session, never a token"}); return None
    if not press.may_own(me, gid, make):
        h.send(403, {"error": "a group's hook is made (an operator's Group only) or revoked by the operator or a holder of change on it"}); return None
    return "human", "by:" + me, calls.GROUP + gid, body    # the session claim names who acted (the broker's audit)
