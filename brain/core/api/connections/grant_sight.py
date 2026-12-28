"""Sight that follows a Grant: while a Grant is live, its holder sees what it is a Grant on.

What it is a Grant on is the record the operator keyed connection:<the Grant's connection> (the one record a package's connection
seeds; a copy at another id is not it). One `see` link from the Person's own group onto it, until the Grant's expiry: the access
rules end it then by themselves. Written right after the Grant (grant_sight), through the core's own link writes, as the operator;
the link names the Grant (via). A Grant ended or revoked before its expiry takes the link in the same write (access/sight.sql). A see link with no Grant named (a share by hand)
is never renewed nor removed."""

import datetime
import time

from core.api.connections import calls
from core.api.connections import grants
from core.api.language import clock
from core.api.records import batch
from core.api.records import keys as records_keys
from core.api.records import nodes
from core.api.request import transaction
from core.api.signin import new_account as signin_new_account

CONNECTION_KEY = "connection:"      # the record a connection named N declares is at the operator's key connection:N


def grant_sight(person, connection, automation, dry=False):
    """right after a Grant is written (or renewed): its holder's sight of what it is a Grant on, as the operator. A fault never
    refuses the caller. -> the ops written (dry: that would be), or None"""
    try:
        op = calls._operator()
        if not op: return None
        with transaction.tx(str(op)) as c: st = sight_state(c, str(person), connection, automation)
        ops = sight_ops(st)
        if ops and not dry:
            batch.write(str(op), ops)
        return ops
    except Exception as e:
        print("grant sight: %s not done (%s); its next Grant write tries again" % (person, type(e).__name__), flush=True)
        return None


REVOKED_SQL = "SELECT 1 FROM fact WHERE node = %s AND body->>'kind' = 'grant' AND body->>'state' IN ('revoked', 'expired') LIMIT 1"


def _grant_expires(c, gid, person, connection):
    """the Grant at gid -> its expiry while it is live (written by its person, naming them and this connection, unexpired, not
    ended, not revoked), else None"""
    g = c.execute("SELECT by, body, core_ended_at(id) FROM node WHERE id = %s", (gid,)).fetchone()
    b = nodes.body_of({"body": g[1]}) if g else None
    if not (g and str(g[0]) == person and g[2] is None and b.get("kind") == "Grant"): return None
    if b.get("person") != person or b.get("connection") != connection: return None
    e = clock.epoch(b.get("expires"))
    if not e or e <= time.time() or c.execute(REVOKED_SQL, (gid,)).fetchone(): return None
    return b["expires"]


def _sight_target(c, connection):
    """the record a Grant on this connection is on: the operator's key connection:<it>, when it is there, not ended, and of a kind
    other than Person or Group -> its id, else None"""
    target = records_keys.sid(CONNECTION_KEY + connection)
    t = c.execute("SELECT body FROM node WHERE id = %s AND core_ended_at(id) IS NULL", (target,)).fetchone()
    kind = nodes.body_of({"body": t[0]}).get("kind") if t else None
    return target if kind and kind not in ("Person", "Group") else None


def sight_state(c, person, connection, automation):
    """in the operator's transaction c -> {target (None: not a record to see), group, grant, expires (None: the Grant is not live),
    held (the group has a see link on it), ours (that link was given through a Grant), until (that link's)}"""
    group, gid = signin_new_account.group_id(person), grants.grant_of(person, connection, automation)
    target, link = _sight_target(c, connection), None
    if target:
        link = c.execute("SELECT until, via FROM link WHERE src = %s AND dst = %s AND kind = 2", (group, target)).fetchone()
    ours = bool(link and link[1] is not None)
    return {"target": target, "group": group, "grant": gid, "expires": _grant_expires(c, gid, person, connection),
            "ours": ours, "held": bool(link),
            "until": link[0].astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ours and link[0] else None}


def sight_ops(st):
    """pure: the state -> the writes (the core's own link ops), [] when nothing is to change. The see link names the Grant it is given
    through (via): ending that Grant ends the link in the same transaction (access/lost-rights.sql)"""
    t, g, exp = st["target"], st["group"], st["expires"]
    if not t: return []
    give = {"op": "link", "src": g, "dst": t, "kind": "see", "until": exp, "via": st["grant"]}
    if exp and not st["held"]:
        return [give]
    if exp and st["ours"] and st.get("until") != exp:
        return [{"op": "unlink", "src": g, "dst": t, "kind": "see"}, give]
    if not exp and st["ours"]:
        return [{"op": "unlink", "src": g, "dst": t, "kind": "see"}]
    return []
