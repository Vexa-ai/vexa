"""connections_hooks.py · an answer's body and state checks, the sensor's actor, hook reads and writes. Every connections global is read as connections.NAME at call time, because the offline checks reassign them."""
import hashlib, hmac, json, time
import connections


def answer_body(h, m):
    """the request's JSON body (a dict); None when it answered instead (too large, not JSON, not an object)"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > connections.BODY_CAP: h.close_connection = True; h.send(413, {"error": "too large"}, headers=[("Connection", "close")]); return None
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
    if getattr(connections.signin.S.AGENT, "limited", None): h.send(403, {"error": "connections are for the allow-list only"}); return None
    return actor, "core", None, None, dict(body, owner=actor)    # a sensor read names its owner, the caller: never anyone else's data


def hook_read(h, me, gid, body):
    if gid == me: actor = me         # the caller's own hooks, as before
    elif connections.member_of(me, gid): actor = connections.GROUP + gid
    else: h.send(403, {"error": "a group's hook events are read by that group's members only"}); return None
    return "sensors", "core", actor, dict(body, owner=actor)


def hook_write(h, path, me, gid, bearer, body):
    make = path == connections.HOOK_MAKE      # bearer: a token was sent, not the session
    if not bearer and not connections.signin.same_site_write(connections.signin.CFG, h): h.send(403, {"error": "a write needs this site's own Origin"}); return None
    if make and (bearer or getattr(h, "_agent", None) != connections.signin.AGENT):
        h.send(403, {"error": "a group's hook is made by a person's own hand: the sign-in session, never a token"}); return None
    if not connections.may_own(me, gid, make):
        h.send(403, {"error": "a group's hook is made (an operator's Group only) or revoked by the operator or a holder of change on it"}); return None
    return "human", "by:" + me, connections.GROUP + gid, body    # the session claim names who acted (the broker's audit)


def state_invalid(c, sc, state):
    return (not c or c.get("g") != sc["gen"] or not isinstance(c.get("t"), int) or time.time() - c["t"] > connections.STATE_SECONDS or not state
            or not hmac.compare_digest(str(c.get("h") or ""), hashlib.sha256(state.encode()).hexdigest())
            or not isinstance(c.get("p"), str) or not isinstance(c.get("s"), str))


def state_reused(c):
    with connections.LOCK:
        now = time.time()
        for k in [k for k, t in connections.USED.items() if now - t > 900]: del connections.USED[k]
        if c["h"] in connections.USED: return True
        connections.USED[c["h"]] = now
    return False


def grant_read(cfg, c, cid):
    try: days = connections.S.limits.get("grant_days")    # the operator's Limits record; missing or invalid: no grant, refused as any other
    except (connections.S.limits.Missing, connections.S.Fail): days = None
    st, g = connections.call(cfg, "human", c["p"], c["s"], "POST", "/api/sensor-grants",
                 json.dumps({"connection_id": cid, "days": days}, separators=(",", ":")).encode()) if days else (0, None)
    return st == 200
