"""Who reads or owns a connection, what a list shows, and what a person picked in it."""

import json
import re

from core.api.connections import broker
from core.api.connections import streamed_file
from core.api.connections import calls
from core.api.connections import feed
from core.api.connections import declared_accounts
from core.api.connections import grants
from core.api.connections import calls as names
from core.api.connections import own_keys as connections_own_keys
from core.api.connections import own_services
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import binding as signin_binding
from core.api.signin import config
from core.api.signin import session

# ---- the door for a named Connection -------------------------------------------------------------
# POST /api/connections/<connection>         {call, args?, node?, press?}        one broker.v1 request
# POST /api/connections/<connection>/stream  {call, args?, node, after?}         one held feed for readers
# The browser's own session only, an allow-list or an open Person's, never a token; a write from this site's own Origin.
# Without `node` the caller is the owner and the request goes under their own Grant. With it, the node must be one the caller may
# see, of the kind the settings name, written (its current revision) by a member of the group the settings name; its owner is the
# Person whose account group holds change on the Collection the node's writer filed it in, and whose one service user record
# (calls.bound_user: found by its `about` link, written by the identity first_grant names) names the node's user id. A reader makes only
# the calls the settings name as a reader's, and each is bound to that one node: its args are taken from the node's own body by the
# settings' binding {arg: field}, never from the reader; a reader who sends any other arg or value is refused. A call that binds nothing
# (a list over all the owner has) is never a reader's. Whatever fails answers "not found" and sends nothing to the broker. The owner's
# Grant is found and checked by broker.door_grant.
DOOR_PRESS = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")   # one press (door_body)
DOOR_ARG = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
DOOR_PATH = re.compile(r"/api/connections/(%s)(/stream)?" % names.CONNECTION)


def door_settings():
    """the door's part of the declaration account.first_grant: {service, kind, writers, reader_calls, collection} beside first_grant's -> one dict, or
    None (the door answers "no such path"). collection: the key, in an account group's own key space, of the Collection those
    nodes are filed in. service: the service name binding.field reads (<service>_user); writers: the id of the Group whose
    members write the nodes a reader reads (of the kind `kind`); reader_calls: the calls a reader who is not the owner may make (at most 16),
    each {call: {arg: field}} with 1 to 8 bindings: the call's args, all of them, are the node's own body fields (reader_args). A list of
    names, or a call that binds nothing, is not a door setting. Declarations that could not be read now raise (503): read first, so
    first_grant reads the same ones."""
    v = calls.declared_now().get("account.first_grant") or {}
    d = grants.first_grant()
    if not d: return None
    svc, wr, rc, kd, ck = v.get("service"), v.get("writers"), v.get("reader_calls"), v.get("kind"), v.get("collection")
    if not (isinstance(ck, str) and re.fullmatch(declared_accounts.ENTRY_KEY, ck) and isinstance(kd, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", kd) and isinstance(svc, str) and signin_binding.SERVICE.fullmatch(svc) and isinstance(wr, str) and re.fullmatch(names.UUID, wr)
            and reader_calls_ok(rc)): return None
    return dict(d, service=svc, kind=kd, writers=wr, reader_calls={x: dict(bd) for x, bd in rc.items()}, collection=ck,
                bytes_calls=streamed_file.bytes_settings(v.get("bytes_calls")), bytes_limits=streamed_file.bytes_limits(v.get("bytes_limits")))


def reader_args(body, bind, sent):
    """a reader's call bound to its one node: the args are {arg: body[field]} for each binding, a
    non-empty string or a whole number from the node's own body; the reader may send none of them or exactly those values, nothing
    else -> the args, or None (not found)"""
    if not isinstance(body, dict) or not isinstance(sent, dict): return None
    out = {}
    for a, f in bind.items():
        v = body.get(f)
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v)): return None
        out[a] = v
    if any(k not in out or isinstance(sent[k], bool) or type(sent[k]) is not type(out[k]) or sent[k] != out[k] for k in sent): return None
    return out


def node_owner(reader, tid, d, want_body=False):
    """-> (owner, the node's user id), or (None, why) with why "none" (not found) or "many" (more than one match). Three
    conditions: (a) the account group is the Group whose own key space the Collection sits in (the Person's own key
    account-group:<person>; broker.account_group_of, in_key_space), never just any holder of change, so the writers' group and any
    other group given change never resolve; (b) the record counts only from the identity first_grant names, for its revision and its
    link (bound_user), and it must name that same Person; (c) exactly one match: two filings by the writer, a second member of the
    group, or two records answer not found. Reads: the node as the reader; its filing (filed_in, each link's writer) as its writer;
    the group as the operator; its members as the Person; the record by bound_user.
    want_body: the answer is (owner, user id, the node's body as read here), the body a reader's args are bound to."""
    if not (isinstance(tid, str) and re.fullmatch(names.UUID, tid)): return None, "none"
    got = owner_node(reader, tid, d)
    if got is None: return None, "none"
    b, uid, w = got
    with transaction.tx(w) as c:                                         # filed_in with each link's writer: only the writer's own filing counts
        cs = c.execute("SELECT dst::text FROM link WHERE src = %s AND kind = 5 AND by = %s", (tid, w)).fetchall()
        if len(cs) != 1: return None, ("many" if cs else "none")
        coll = cs[0][0]
        gs = [x[0] for x in c.execute("SELECT src::text FROM link WHERE dst = %s AND kind = 3 AND (until IS NULL OR until > now()) "
                                      "ORDER BY src LIMIT 16", (coll,)).fetchall()]
    owners = group_owners(gs, coll, d, uid)
    if owners is None or len(owners) > 1: return None, "many"
    if not owners: return None, "none"
    return (owners.pop(), uid, b) if want_body else (owners.pop(), uid)


def door_body(raw, stream):
    """the door's body -> (call, args, node, after, press, its `expect` if any: calls.expected) or a refusal text. press: the caller's one id for one press (a uuid), so a re-sent
    request is the same call (broker.door_request); a stream call has none"""
    try: b = json.loads(raw) if raw else {}
    except ValueError: return "body is not JSON"
    if not isinstance(b, dict) or set(b) - {"call", "args", "node", "expect"} - ({"after"} if stream else {"press"}): return "the body is {call, args, node}"
    why = door_refusal(b, stream)
    if why: return why
    a = b.get("args") if b.get("args") is not None else {}
    af, pr = b.get("after"), b.get("press")
    return b["call"], a, b.get("node"), af, (pr.lower() if pr else None), {k: b[k] for k in ("expect",) if k in b}


def door(h, m, p, conn, stream):
    """the door for a named Connection: one request, or a held feed (stream); conn: the path's connection name"""
    d = door_settings()
    if not d or conn != d["connection"]: return h.send(404, {"error": "no such path"})
    if m != "POST": return h.send(405, {"error": "POST only"}, headers=[("Allow", "POST")])
    ds = calls.door_session(h)   # the browser's session, an open Person's too; never a token
    if not ds: return h.send(401, {"error": "sign in first"})
    if not session.same_site_write(config.CFG, h): return h.send(403, {"error": "a write needs this site's own Origin"})
    n = int(h.headers.get("Content-Length") or 0)
    if n > calls.BODY_CAP: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=[("Connection", "close")])
    got = door_body(h.rfile.read(n) if n else b"", stream)
    if isinstance(got, str): return h.send(400, {"error": got})
    call, args, tid, after, press, page = got
    me = ds[0]
    calls.expected(page, me)
    if tid is None: owner = me
    else:
        got = node_owner(me, tid, d, want_body=True)
        if not got[0]: return h.send(404, {"error": "not found"})
        owner = got[0]
        if owner != me:                                        # a reader: only a reader's call, its args the node's own
            if call not in d["reader_calls"]: return h.send(404, {"error": "not found"})
            args = reader_args(got[2], d["reader_calls"][call], args)
            if args is None: return h.send(404, {"error": "not found"})
    if not stream:
        st, a = broker.door_request(owner, d["connection"], call, args, d["automation"], d["broker"], press=press, by=me)
        return h.send(st, a)
    full = own_services.own_slot(me, "stream", own_services.OWN_LIMITS)   # one budget of open streams a person, with the relay doors
    if full: return h.send(429, {"error": "too many open streams", "limit": full}, headers=[("Retry-After", "5")])
    try: return feed.feed_join(h, me, owner, tid, d, call, args, after)
    finally: own_services.own_free(me, "stream")


def reader_read(me, tid, call, pick=None, after=None, lim=None, args=None):
    """a declared read tool's `connection` step: the door's reader path for one node, with the caller's
    own identity in place of a browser session. The node must be one the caller may see, of the settings' kind, owned as node_owner
    finds it (its three conditions); the call must be one of the settings' reader_calls, whoever the caller is (not an
    owner's call that binds nothing: no list over all an owner has, and no write); its args are the node's own body fields by the
    settings' binding (reader_args, the caller sends none); a refusal answers "not found" (the server's counters count it); the
    request is broker.door_request's, under the owner's Grant, by the caller. pick: a JSON pointer to a list in the answer, then
    after (skip that many) and lim (at most that many, 1..500) slice it; total says how long the list is, next where to go on.
    -> the upstream answer, as the door passes it. A person's own service (a KeyConnection or an OAuthConnection) is own_keys.read's:
    its call and args are the caller's, within what its owner said yes to on the page, which the broker keeps."""
    if calls.CFG and connections_own_keys.record(me, tid) is not None: return connections_own_keys.read(me, tid, call, args)
    d = door_settings() if calls.CFG else None
    if not d: raise errors.Fail(404, "not found")
    if not (isinstance(call, str) and names.DOOR_CALL.fullmatch(call) and call in d["reader_calls"]): raise errors.Fail(404, "not found", reason="not_a_reader_call")
    if not (isinstance(tid, str) and re.fullmatch(names.UUID, tid)): raise errors.Fail(400, "node is a node's id")
    got = node_owner(me, tid, d, want_body=True)
    if not got[0]: raise errors.Fail(404, "not found")
    args = reader_args(got[2], d["reader_calls"][call], {})
    if args is None: raise errors.Fail(404, "not found")
    st, a = broker.door_request(got[0], d["connection"], call, args, d["automation"], d["broker"], by=me)
    if st != 200:   # the door's own refusal words reach the caller, others only the owner; a fault is named only as a fault
        said = a.get("reason") if st < 500 and isinstance(a, dict) else None
        if got[0] != me and not door_word(a): said = None   # the owner's connection state is the owner's
        raise errors.Fail(st, str(said or ("the connection failed" if st >= 500 else "the connection refused")), reason="connection")
    if pick is None: return a
    return pick_list(a, pick, after, lim)


def door_word(a):
    """the answer is the door's own first refusal, given by the door itself (a DoorRefusal), the one refusal another reader is told"""
    return isinstance(a, broker.DoorRefusal) and a.get("reason") == "connect first"


def reader_calls_ok(rc):
    return (isinstance(rc, dict) and len(rc) <= 16 and all(isinstance(x, str) and names.DOOR_CALL.fullmatch(x) and isinstance(bd, dict) and 1 <= len(bd) <= 8
            and all(isinstance(a, str) and DOOR_ARG.fullmatch(a) and isinstance(f, str) and DOOR_ARG.fullmatch(f) for a, f in bd.items())
            for x, bd in rc.items()))


def owner_node(reader, tid, d):
    """the node as the reader reads it -> (body, user id, writer), or None (not found)"""
    with transaction.tx(str(reader)) as c:
        r = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_see(id)", (tid,)).fetchone()
    if not r: return None
    try: b = json.loads(r[0])
    except (TypeError, ValueError): return None
    uid = b.get(signin_binding.field(d["service"])) if isinstance(b, dict) else None
    uid = str(uid) if isinstance(uid, (int, str)) and not isinstance(uid, bool) else ""
    if b.get("kind") != d["kind"] or b.get("connection") != d["connection"] or not signin_binding.UID.fullmatch(uid): return None
    w = r[1]
    if not writers.holds(w, d["writers"]): return None      # its current revision by a member of the writers' group
    return b, uid, w


def group_owners(gs, coll, d, uid):
    """the Persons whose own group has the Collection and whose record names uid; None when the answer is 'many'"""
    op, owners = calls._operator(), set()
    for g in gs:
        if g == d["writers"]: continue
        with transaction.tx(str(op)) as c: n = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_see(id)", (g,)).fetchone()
        try: gb = json.loads(n[0]) if n else {}
        except (TypeError, ValueError): gb = {}
        if not (isinstance(gb, dict) and gb.get("kind") == "Group"): continue
        p = n[1]                                               # an account group's writer is its Person (sign-in writes it as them)
        if broker.account_group_of(p) != g or not broker.in_key_space(coll, g, d["collection"]): continue   # (a)
        with transaction.tx(p) as c:
            ms = [x[0] for x in c.execute("SELECT node::text FROM closure WHERE kind = 1 AND anc = %s ORDER BY node LIMIT 3", (g,)).fetchall()]
        if ms != [p]: return None                              # (c) the Person alone in their account group
        st, got = calls.bound_user(p, d["service"], named=True)
        if st == "many": return None
        if st == "one" and got == uid: owners.add(p)           # (b) the record from that one writer, naming this Person
    return owners


def door_refusal(b, stream):
    if not (isinstance(b.get("call"), str) and names.DOOR_CALL.fullmatch(b["call"])): return "call is a call's name"
    a = b.get("args") if b.get("args") is not None else {}
    if not isinstance(a, dict) or len(a) > 32: return "args is an object of at most 32"
    if stream and b.get("node") is None: return "a stream call names its node"
    af = b.get("after")
    if af is not None and not (isinstance(af, int) and not isinstance(af, bool) and af >= 0): return "after is a mark"
    pr = b.get("press")
    if pr is not None and not (isinstance(pr, str) and DOOR_PRESS.fullmatch(pr)): return "press is a uuid"
    return None


def pick_list(a, pick, after, lim):
    if not (isinstance(pick, str) and re.fullmatch(r"(/[A-Za-z0-9_]{1,64}){1,4}", pick)): raise errors.Fail(400, "pick is a JSON pointer such as /segments")
    v = a
    for k in pick.strip("/").split("/"):
        v = v.get(k) if isinstance(v, dict) else None
    if not isinstance(v, list): raise errors.Fail(404, "pick names no list in the answer")
    sk = after if isinstance(after, int) and not isinstance(after, bool) and after > 0 else 0
    n = lim if isinstance(lim, int) and not isinstance(lim, bool) and 1 <= lim <= 500 else 200
    return {"items": v[sk:sk + n], "after": sk, "total": len(v), "next": sk + n if sk + n < len(v) else None}
