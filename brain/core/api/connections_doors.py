"""connections_doors.py · door checks: reader calls, owners, refusals, picked lists and feeds. Every connections global is read as connections.NAME at call time, because the offline checks reassign them."""
import json, re
import connections


def reader_calls_ok(rc):
    return (isinstance(rc, dict) and len(rc) <= 16 and all(isinstance(x, str) and connections.DOOR_CALL.fullmatch(x) and isinstance(bd, dict) and 1 <= len(bd) <= 8
            and all(isinstance(a, str) and connections.DOOR_ARG.fullmatch(a) and isinstance(f, str) and connections.DOOR_ARG.fullmatch(f) for a, f in bd.items())
            for x, bd in rc.items()))


def owner_node(reader, tid, d):
    """the node as the reader reads it -> (body, user id, writer), or None (not found)"""
    import binding
    with connections.S.tx(str(reader)) as c:
        r = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_see(id)", (tid,)).fetchone()
    if not r: return None
    try: b = json.loads(r[0])
    except (TypeError, ValueError): return None
    uid = b.get(binding.field(d["service"])) if isinstance(b, dict) else None
    uid = str(uid) if isinstance(uid, (int, str)) and not isinstance(uid, bool) else ""
    if b.get("kind") != d["kind"] or b.get("connection") != d["connection"] or not binding.UID.fullmatch(uid): return None
    w = r[1]
    if not connections.S.holds(w, d["writers"]): return None      # its current revision by a member of the writers' group
    return b, uid, w


def group_owners(gs, coll, d, uid):
    """the Persons whose own group has the Collection and whose record names uid; None when the answer is 'many'"""
    import worker
    op, owners = connections._operator(), set()
    for g in gs:
        if g == d["writers"]: continue
        with connections.S.tx(str(op)) as c: n = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_see(id)", (g,)).fetchone()
        try: gb = json.loads(n[0]) if n else {}
        except (TypeError, ValueError): gb = {}
        if not (isinstance(gb, dict) and gb.get("kind") == "Group"): continue
        p = n[1]                                               # an account group's writer is its Person (sign-in writes it as them)
        if worker.account_group_of(p) != g or not worker.in_key_space(coll, g, d["collection"]): continue   # (a)
        with connections.S.tx(p) as c:
            ms = [x[0] for x in c.execute("SELECT node::text FROM closure WHERE kind = 1 AND anc = %s ORDER BY node LIMIT 3", (g,)).fetchall()]
        if ms != [p]: return None                              # (c) the Person alone in their account group
        st, got = connections.bound_user(p, d["service"], named=True)
        if st == "many": return None
        if st == "one" and got == uid: owners.add(p)           # (b) the record from that one writer, naming this Person
    return owners


def door_refusal(b, stream):
    if not (isinstance(b.get("call"), str) and connections.DOOR_CALL.fullmatch(b["call"])): return "call is a call's name"
    a = b.get("args") if b.get("args") is not None else {}
    if not isinstance(a, dict) or len(a) > 32: return "args is an object of at most 32"
    if stream and b.get("node") is None: return "a stream call names its node"
    af = b.get("after")
    if af is not None and not (isinstance(af, int) and not isinstance(af, bool) and af >= 0): return "after is a mark"
    pr = b.get("press")
    if pr is not None and not (isinstance(pr, str) and connections.DOOR_PRESS.fullmatch(pr)): return "press is a uuid"
    return None


def pick_list(a, pick, after, lim):
    if not (isinstance(pick, str) and re.fullmatch(r"(/[A-Za-z0-9_]{1,64}){1,4}", pick)): raise connections.S.Fail(400, "pick is a JSON pointer such as /segments")
    v = a
    for k in pick.strip("/").split("/"):
        v = v.get(k) if isinstance(v, dict) else None
    if not isinstance(v, list): raise connections.S.Fail(404, "pick names no list in the answer")
    sk = after if isinstance(after, int) and not isinstance(after, bool) and after > 0 else 0
    n = lim if isinstance(lim, int) and not isinstance(lim, bool) and 1 <= lim <= 500 else 200
    return {"items": v[sk:sk + n], "after": sk, "total": len(v), "next": sk + n if sk + n < len(v) else None}


def feed_get(key, owner, d, call, args, after):
    """the feed for key with this reader counted -> (feed, None, None), or (None, status, answer) when the upstream refused"""
    import worker
    with connections.FEEDS_LK:
        f = connections.FEEDS.get(key)
        if f: f.readers += 1
    if not f:
        st, r = worker.door_stream(owner, d["connection"], call, args, d["automation"], d["broker"], after)
        if st != 200: return None, st, r
        with connections.FEEDS_LK:
            f = connections.FEEDS.get(key)
            if f: f.readers += 1; r.close()
            else: f = connections.FEEDS[key] = connections.Feed(key, r); f.readers = 1
    return f, None, None


def feed_right(me, tid, d, owner, call, args):
    """False when the reader's right ended or the node now binds other args"""
    now_ = connections.node_owner(me, tid, d, want_body=True)
    if now_[0] != owner: return False
    return not (owner != me and connections.reader_args(now_[2], d["reader_calls"][call], args) != args)
