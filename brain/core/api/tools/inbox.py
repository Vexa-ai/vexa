"""The inbox on tool replies: the records a Setup declares as due for the caller.
A Setup landed on "all" may declare inbox:<name> = {title, kind, where, show?, lim?, per?}. On every
tools/call reply the core runs each one as a find, with the caller's own rights: records of `kind` that `where` (predicate.v1
over record.*) matches, where the value "$roles" reads as the caller's roles, "$me" as the caller's own id and "$groups" as the
groups the caller is in at that moment. The core names no kind and no field: what is
listed, and for whom, is the declaration's.

per (a record field path, record.<field>[.<field>]): the items fold into one line per distinct value of that field. A line is the
newest item with that value (its id, rev and shown fields), plus `per` (the value) and `count` (how many items have it). Up to
FOLD_SCAN items are read for the fold (find calls of list_nodes each, so one or two; every filter in the core's SQL; off the reply
path); `more` says there are more lines than lim, or more items than FOLD_SCAN. Without per, each item is a line of its own.

The caller's roles: person:<the caller's id>, plus the roles its client names in the Caller-Roles header (comma-separated,
each like `sales`). The header only narrows what is listed: every record still passes the caller's own read rights, so a
role named wrongly lists nothing the caller could not find.

The block is in the reply's _meta under INBOX_META and as one more text item. It does not fail a reply: a declaration that
cannot be read is skipped, and a caller with nothing due gets no block. Each (caller, roles, bound) is read again only when the
listener has seen a change since its last read (and then at most once per TTL_S), or once its block is MAX_AGE_S old: a right that
ends by its until changes no record, so a block never outlives MAX_AGE_S. With no listener running, a block lives TTL_S.

Off the reply path: a reply does not wait for the finds.
A fresh block is served as is; a stale one is served and refreshed by one background thread per key; a caller with no block yet
waits at most FIRST_WAIT_S for its first read, then gets none on this reply and the block on a later one. The cache key carries the
request's task bound, agent claim and limits (_key), and the background read runs as that request (context.thread_state), so a request
inside a task bound, or as an agent, does not see a block read for the same person outside it.

The caller's roles may also name its tool session, `session:local_<id>` (SESSION), so records meant for one session reach it; like
every role it comes only from the Caller-Roles header and only narrows.

New since the last reply: each item carries `new`, true when this caller (the same key as the cache: caller,
roles, bound) has not been shown it at its current rev. The text item lists only the new ones, under a heading that still counts
everything due, so an item is listed once and then only counted. An item at a new rev, or leaves the block and comes
back, is new again. The reply's _meta also carries INBOX_CURSOR: a digest of every (id, rev) shown, the same while nothing due
moves. The marks live in this process (one replica's memory, like the cache): a call that goes to the other replica, or the
first call after a restart, may list an item once more; nothing is written to the database for them.
"""

import hashlib
import json
import re
import threading
import time

from core.api.language import when
from core.api.limits import budget
from core.api.records import find
from core.api.stream import listener
from core.api.records import settings
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

ROLES_HEADER = "Caller-Roles"
INBOX_META = "brain/inbox"
INBOX_CURSOR = "brain/inbox_cursor"
ROLE = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")
SESSION = re.compile(r"^session:local_[0-9a-f-]{8,36}$")   # a tool session as a role (42 characters for a full id)
ROLES_MAX = 20
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KIND = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
LIM_DEFAULT, LIM_MAX, SHOW_MAX = 10, 20, 6
PER = re.compile(r"^record(\.[A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$")   # per: a record field path (b2_decl_bad checks the same at landing)
FOLD_SCAN = 1000                             # per: items read, in all, for one fold (as few find calls as list_nodes allows: 1 or 2)
TTL_S = 5.0
FIRST_WAIT_S = 0.04                         # how long a caller with no block yet waits for its first read
MAX_AGE_S = 10 * TTL_S                      # past this a block is read again, and not served (a right ended by its until shows nothing old)
_CACHE: dict = {}                                 # (caller, roles, bound) -> (read at, block, the change count it was read at)
_MOVED = [0]                                      # ticks of the listener that named changed records, since the process started
_HEARD: list = []                                 # the listener _moved is subscribed to
_FLIGHT: dict = {}                                # key -> the Event of the read in flight for it
_LK = threading.Lock()
CACHE_MAX = 10000
_SHOWN: dict = {}                                  # (caller, roles, bound) -> {item id: the rev it was shown at}; least recently shown first
SHOWN_MAX = 10000                                  # past it the least recently shown keys go; the others keep their marks
_UNSHOWN = object()


def roles_of(me, header):
    """the caller's roles: person:<id> and each valid role the header names (at most ROLES_MAX), in order, once each"""
    roles = ["person:%s" % me]
    for role in (header or "").split(","):
        role = role.strip()
        if (ROLE.match(role) or SESSION.match(role)) and role not in roles and len(roles) <= ROLES_MAX:
            roles.append(role)
    return tuple(roles)


def declarations():
    """{name: value} of every inbox:<name> declared on "all", as the core read them (settings.declared, kept DECL_TTL_S)"""
    return {k[len("inbox:"):]: v for k, v in sorted(settings.declared().items()) if k.startswith("inbox:") and isinstance(v, dict)}


def with_roles(value, roles, groups=()):
    """a where with every "$roles" read as the list of roles, every "$me" as the caller's bare id (roles[0] is person:<id>), and
    every "$groups" as the ids of the groups the caller is in now"""
    if value == "$roles":
        return list(roles)
    if value == "$me":
        return roles[0].split(":", 1)[1]
    if value == "$groups":
        return sorted(groups)
    if isinstance(value, dict):
        return {k: with_roles(v, roles, groups) for k, v in value.items()}
    if isinstance(value, list):
        return [with_roles(v, roles, groups) for v in value]
    return value


def groups_of(me):
    """the groups the caller is in at this moment: membership only, not "all", not themself (as own_keys.groups_of)"""
    with transaction.tx(me) as c:
        return {str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()} - {str(me), transaction.ALL}


def uses_groups(value):
    """the where names "$groups" somewhere: only then is the caller's group list read"""
    if value == "$groups":
        return True
    if isinstance(value, dict):
        return any(uses_groups(v) for v in value.values())
    if isinstance(value, list):
        return any(uses_groups(v) for v in value)
    return False


def query_of(decl, roles, groups=()):
    """the find one declaration runs, or None when it cannot be read (then it is skipped)"""
    kind, where, lim = decl.get("kind"), decl.get("where"), decl.get("lim", LIM_DEFAULT)
    if not (isinstance(kind, str) and KIND.match(kind) and isinstance(where, dict)):
        return None
    if isinstance(lim, bool) or not isinstance(lim, int) or not 1 <= lim <= LIM_MAX:
        return None
    where = with_roles(where, roles, groups)
    if when.check_where(where):
        return None
    per = decl.get("per")
    if per is not None:
        if not (isinstance(per, str) and PER.match(per) and not per.startswith("record.facts")):
            return None
        return {"kind": [kind], "where": [json.dumps(where)], "lim": [str(fold_batch())], "per": per}
    return {"kind": [kind], "where": [json.dumps(where)], "lim": [str(lim + 1)]}   # one more than shown: says there are more


def shown(decl):
    show = decl.get("show") or ["title"]
    return [f for f in show if isinstance(f, str) and FIELD.match(f)][:SHOW_MAX] if isinstance(show, list) else ["title"]


def field_in(body, field):
    """a top-level text or number field of a body as find answers it (a whole JSON text, or its first characters)"""
    if isinstance(body, dict):
        value = body.get(field)
        return value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None
    if isinstance(body, str):
        try:
            return field_in(json.loads(body), field)
        except ValueError:
            m = re.search(r'"%s"\s*:\s*("(?:[^"\\]|\\.)*"|-?[0-9][0-9.eE+-]*)' % re.escape(field), body)   # its first characters only: read what is there
            if m:
                try:
                    return json.loads(m.group(1))
                except ValueError:
                    return None
    return None


def fold_batch():
    """items one find call of a fold reads: as many as one find may answer (list_nodes), at most FOLD_SCAN"""
    try:
        most = int(budget.limit("list_nodes"))
        return FOLD_SCAN if most > FOLD_SCAN else max(1, most)
    except Exception:                        # noqa: BLE001 no limit to read: the find's own default bound
        return 200


PER_VALUES = ("SELECT id::text, CASE WHEN left(ltrim(body), 1) = '{' AND pg_input_is_valid(body, 'jsonb') THEN body::jsonb #> %s::text[] END"
              " FROM node WHERE id = ANY(%s::uuid[])")


def folded(me, q, lim):
    """(lines, more) for a declaration with per: every item the find answers (at most FOLD_SCAN), one line per distinct value of per,
    newest first (the find's order: the first item of a value is its newest), each the newest item with per and count"""
    path = q["per"].split(".")[1:]
    query = {k: v for k, v in q.items() if k != "per"}
    found, cursor = [], None
    while len(found) < FOLD_SCAN:
        answer = find.find(me, dict(query, **({"cursor": [cursor]} if cursor else {})))
        found += answer.get("results") or []
        cursor = answer.get("cursor")
        if not cursor:
            break
    if not found:
        return [], False
    found = found[:FOLD_SCAN]
    with transaction.tx(me) as c:                         # the field itself, from the whole record (find answers a body's first characters)
        values = {i: v for i, v in c.execute(PER_VALUES, (path, [r["id"] for r in found])).fetchall()}
    lines, at = [], {}
    for r in found:
        value = values.get(r["id"])
        key = json.dumps(value, sort_keys=True)
        if key in at:
            at[key]["count"] += 1
            continue
        at[key] = dict(r, per=value if value is None or isinstance(value, (str, int, float, bool)) else json.dumps(value)[:80], count=1)
        lines.append(at[key])
    return lines[:lim], len(lines) > lim or bool(cursor)


def read(me, roles):
    """[{name, title, items: [{id, kind, <show>...}], more}] for the caller: each declaration with something due (the finds)"""
    out, groups = [], None
    for name, decl in declarations().items():
        if groups is None and uses_groups(decl.get("where")):
            try:
                groups = groups_of(me)
            except Exception:                # noqa: BLE001 no group list: "$groups" matches nothing on this read
                groups = set()
        q = query_of(decl, roles, groups or ())
        if q is None:
            continue
        fields = shown(decl)
        try:
            if "per" in q:
                lim = decl.get("lim", LIM_DEFAULT)
                found, more = folded(me, q, lim)
            else:
                found = find.find(me, q).get("results") or []
                lim = int(q["lim"][0]) - 1
                found, more = found[:lim], len(found) > lim
        except errors.Fail:
            continue                         # a declaration this caller cannot run lists nothing
        if not found:
            continue
        items = [dict({"id": r["id"], "kind": r.get("kind")}, **({"rev": r["rev"]} if isinstance(r.get("rev"), int) else {}),
                      **{f: field_in(r.get("body"), f) for f in fields},
                      **({"per": r["per"], "count": r["count"]} if "count" in r else {})) for r in found]
        out.append({"name": name, "title": str(decl.get("title"))[:80], "items": items, "more": more})
    return out


_SAID: set = set()


def _failed(e, where):
    """an inbox read failed: the reply goes out without it. Said once per place, error class and SQLSTATE on stderr (the pod log): those
    only, as an error's own words may carry a value"""
    k = (where, type(e).__name__, getattr(e, "sqlstate", None))
    if k in _SAID: return
    _SAID.add(k)
    import sys
    print("inbox: %s failed (%s, sqlstate %s)" % k, file=sys.stderr, flush=True)


def _moved(_nodes):
    _MOVED[0] += 1


def _changes():
    """the change count the listener has seen, or None while none runs (the tool list starts it: listener.ensure)"""
    heard = listener.L
    if heard is None:
        return None
    if heard not in _HEARD:
        heard.subscribe_nodes(_moved)
        _HEARD.append(heard)
    return _MOVED[0]


def _key(me, roles):
    """the cache key: the caller, its roles, and what of the request narrows a read (the task bound, the agent claim, the limits)"""
    a = context.AGENT
    return (str(me), tuple(roles), getattr(a, "bound", None), getattr(a, "v", None), repr(getattr(a, "limited", None)),
            repr(getattr(a, "elevated", None)))


def _refresh(key, me, roles, state, done):
    """one background read for key, as the request whose context.thread_state() is state (no tool session); stores the block, then
    wakes whoever waits on done. The change count is read FIRST, so a change landing during the read moves it again"""
    try:
        context.take_thread_state(state[:5] + (None,) + state[6:])
        seen = _changes()
        out = read(me, roles)
        with _LK:
            if len(_CACHE) > CACHE_MAX:
                _CACHE.clear()
            _CACHE[key] = (time.monotonic(), out, seen)
    except Exception as e:                   # noqa: BLE001 the inbox is extra: a failed read keeps the last block, and is said
        _failed(e, "read")
    finally:
        with _LK:
            _FLIGHT.pop(key, None)
        done.set()


def block(me, roles):
    """the caller's block with no reply delayed by the finds: fresh as is, stale as is plus a refresh, none yet: up to FIRST_WAIT_S"""
    key, state = _key(me, roles), context.thread_state()
    now, seen = time.monotonic(), _changes()
    with _LK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < MAX_AGE_S and (now - hit[0] < TTL_S or (seen is not None and hit[2] == seen)):
            return hit[1]                    # nothing changed since it was read
        if hit and now - hit[0] >= MAX_AGE_S:
            hit = None                       # too old to serve: only a fresh read lists anything
        done = _FLIGHT.get(key)
        if done is None:
            done = _FLIGHT[key] = threading.Event()
            try:
                threading.Thread(target=_refresh, args=(key, me, roles, state, done), daemon=True, name="inbox-read").start()
            except Exception:                # noqa: BLE001 no thread: no flight left behind, the next call tries again
                _FLIGHT.pop(key, None); done.set()
                return hit[1] if hit else []
    if hit:
        return hit[1]
    done.wait(FIRST_WAIT_S)
    with _LK:
        hit = _CACHE.get(key)
    return hit[1] if hit and time.monotonic() - hit[0] < MAX_AGE_S else []


def marked(key, blk):
    """(the block with each item's `new`, the cursor) for this caller; the marks become what this reply shows. Leaves blk as it is
    (the cache's own lists)"""
    shown_now, out = {}, []
    with _LK:
        was = _SHOWN.get(key) or {}
        for one in blk:
            items = []
            for item in one["items"]:
                rev = item.get("rev")
                items.append(dict(item, new=was.get(item["id"], _UNSHOWN) != rev))
                shown_now[item["id"]] = rev
            out.append(dict(one, items=items))
        _SHOWN.pop(key, None)
        _SHOWN[key] = shown_now                   # only what is due now: an item that leaves and comes back is new again
        while len(_SHOWN) > SHOWN_MAX:
            del _SHOWN[next(iter(_SHOWN))]
    cursor = hashlib.sha256(json.dumps(sorted(shown_now.items(), key=lambda x: x[0]), default=str).encode()).hexdigest()[:16]
    return out, cursor


def text_of(blk):
    """the block as one text item: one line a heading (everything due, and how many are new), one line a new item; an item
    already shown is counted, not listed again. Nothing new in any declaration: one line in all, each title with its count"""
    if blk and not any(item.get("new", True) for one in blk for item in one["items"]):   # nothing new: one line, the counts only
        line = "Inbox"
        for one in blk:
            line += " · %s %d%s" % (one["title"], len(one["items"]), "+" if one["more"] else "")
        return line + " · 0 new"
    text = ""
    for one in blk:
        new = [item for item in one["items"] if item.get("new", True)]
        text += "Inbox · %s (%d%s)%s\n" % (one["title"], len(one["items"]), "+" if one["more"] else "",
                                           " · %d new" % len(new) if new else " · nothing new")
        for item in new:
            said = ""
            for k, v in item.items():
                if k not in ("id", "kind", "rev", "new", "count") and v not in (None, ""):
                    said += (" · " if said else "") + str(v)
            if item.get("count", 1) > 1:
                said += " (%d)" % item["count"]           # per: how many items fold into this line
            text += "  %s  %s\n" % (item["id"], said)
    return text.rstrip("\n")


def attach(me, roles, reply):
    """adds the caller's inbox to one tools/call reply (a JSON-RPC answer with a result); it does not fail it"""
    if me is None or not roles or not isinstance(reply, dict) or not isinstance(reply.get("result"), dict):
        return reply
    try:
        key = _key(me, roles)
        blk = block(me, roles)
        if blk:
            blk, cursor = marked(key, blk)
        else:
            with _LK:
                hit = _CACHE.get(key)
                if hit and hit[1] == []:
                    _SHOWN.pop(key, None)         # a read that found nothing due: what comes back later is new again
    except Exception as e:                   # noqa: BLE001 the inbox is extra: no reply is refused for it, and the failure is said
        _failed(e, "fold")
        return reply
    if blk:
        result = reply["result"]
        result.setdefault("_meta", {})[INBOX_META] = blk
        result["_meta"][INBOX_CURSOR] = cursor
        result.setdefault("content", []).append({"type": "text", "text": text_of(blk)})
    return reply
