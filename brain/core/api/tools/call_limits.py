"""What a declared tool's steps may touch: the ids they name, the boxes they file into, the kinds they may write, and the limits
of what the caller sent."""

import uuid

import psycopg

from core.api.records import keys
from core.api.records import kinds
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import operator_records
from core.api.tools import problems
from core.api.tools import reads
from core.api.tools.call_inputs import check, own_keyed, own_tool_node


def step_refusal(i, a, op, prefix):
    """the first refusal of one step's op, kind or key, else None (`existing` is judged once, before the fill: problems.own_step_problems)"""
    if op in ("sign", "erase"): return "step %d: %s" % (i, op)
    if op in ("link", "unlink"):
        try: kn = kinds.kind_named(a.get("kind"))
        except errors.Fail: return "step %d: an unknown link kind" % i
        a["kind"] = kn                                           # resolved once: the write runs the number checked here
        if kn in NO_TOOL_KINDS: return "step %d: a %s link" % (i, kinds.KIND_NAMES.get(kn, kn))
    if op == "fact" and a.get("source") == "consent": return "step %d: a consent fact" % i
    if op == "node" and a.get("key") is not None and not (isinstance(a["key"], str) and a["key"].startswith(prefix)):
        return "step %d: a key outside the tool's own prefix %s" % (i, prefix)   # no seed keys, slots or free keys
    return None


def files_in_own_box(me, a, op, made, known):
    """whether this step files a node made in this call in a collection that every place keeps for itself (packages/places.sql core_box). Such a
    node lands with the group that the caller named, or with the caller, and nowhere the tool's author chose, so any tool may name the collection: a package that a
    group's own maker put in force has no operator's vouch. With no group named it may not: a collection holds in some of the caller's groups
    alone, so the author would choose the group by it. Nor may a node that was there before and is only pressed again.
    made: {name: whether this call makes it new}. known: the ids the caller sent and its own folders, which step_id judges"""
    if op != "link" or a.get("kind") != kinds.kind_named("in") or a.get("at") is None or not isinstance(a.get("src"), str) or not made.get(a["src"]): return False
    try: to = str(uuid.UUID(a.get("dst")))
    except (ValueError, TypeError, AttributeError): return False              # a name that this call gave, or no text: step_id judges it
    if to in known: return False
    try:
        with transaction.tx(me) as c:
            transaction.work_at(c, transaction.U(a["at"], "at"))
            box = c.execute("SELECT core_box_read(%s)", (to,)).fetchone()[0]     # itself: no such collection, or one the caller may not see
    except psycopg.Error as e: raise errors.db_fail(e, me) from e
    return box is None or str(box) != to


def step_ids(me, i, a, op, made, sent, own, owned, vouched, bad, ids):
    """the id fields of one step: refusals go to bad, the fixed ids to check go to ids"""
    if not vouched and a.get("at") is not None and not (isinstance(a["at"], str) and a["at"] in sent):
        bad.append("step %d: a fixed place the caller did not send" % i); return
    if not vouched and files_in_own_box(me, a, op, made, sent.union(own)): return   # its src is this call's own node, its end is judged
    for f in ("id", "node", "src", "dst"): step_id(me, i, a, op, f, made, sent, own, owned, vouched, bad, ids)


def points_at(a, v, made):
    """whether a step only points at the record v: a link to it, of a kind that passes no access, from another record: one this call makes
    new, or one that is there, whose id is then judged as changed by the step. A record that a key found again is neither"""
    src = a.get("src")
    return a.get("op") == "link" and isinstance(src, str) and made.get(src, True) and a.get("dst") == v != src and type(a.get("kind")) is int \
        and a["kind"] >= 100 and a["kind"] not in NO_TOOL_KINDS


def step_id(me, i, a, op, f, made, sent, own, owned, vouched, bad, ids):
    v = a.get(f)
    if v is None: return
    if not isinstance(v, str): bad.append("step %d: %s is not a string id" % (i, f)); return
    if v in made: return
    if v in owned and v not in sent:                         # only ending, unending or editing the caller's own tool-keyed node
        if not (f == "id" and op in problems.OWN_TARGETS):
            bad.append("step %d: $own only as the id of an end, unend or edit" % i)
        return
    if v in own and v not in sent:                           # only filing a node made in this call, by an in link
        if not (op == "link" and f == "dst" and a.get("kind") == kinds.kind_named("in") and a.get("src") in made):
            bad.append("step %d: $account only as the dst of an in link from a node made in this call" % i)
        return
    if op == "node" and f == "id": bad.append("step %d: names an id" % i); return
    try: v = str(uuid.UUID(v))
    except ValueError: return                                # a ref name the core resolves (or refuses)
    if v == me:
        # the one exception: a link TO or FROM the caller's own identity node whose kind passes no access (a number >= 100,
        # resolved by step_refusal; member, see, change, same-as, in, owned_by, keeps and landing stay refused). An edit, fact,
        # end, create or unlink on it stays refused. Not counted among the fixed ids the vouch check reads: it is the caller's own.
        if op == "link" and f in ("src", "dst") and type(a.get("kind")) is int and a["kind"] >= 100 and a["kind"] not in NO_TOOL_KINDS:
            if v not in sent and not vouched: bad.append("step %d: a fixed id %s the caller did not send" % (i, v))
            return
        bad.append("step %d: the caller's own identity node" % i); return
    if v not in sent and not vouched: bad.append("step %d: a fixed id %s the caller did not send" % (i, v)); return
    ids.append((i, v))


NO_TOOL_KINDS = {1, 2, 3, 110}       # member, see, change, landing: never from a tool step


def _strings(x):
    if isinstance(x, str): yield x
    elif isinstance(x, dict):
        for v in x.values(): yield from _strings(v)
    elif isinstance(x, list):
        for v in x: yield from _strings(v)


def author_values(sch):
    """values the tool's author fixed in its schema (a default, a const, an enum of one): never counted as sent by the caller"""
    out = set()
    for v in ((sch or {}).get("properties") or {}).values():
        if not isinstance(v, dict): continue
        for x in ([v.get("default"), v.get("const")] + (v["enum"] if isinstance(v.get("enum"), list) and len(v["enum"]) == 1 else [])):
            out |= set(_strings(x))
    return out


def sent_by_caller(args, sch, calls):
    """only a value the caller supplied counts as sent; any string the author wrote, anywhere in the schema or the
    calls at any depth, never does"""
    return {v for v in _strings(args)} - set(_strings(sch)) - set(_strings(calls))


def step_limits(me, ops, args, vouched, tool_id="", sch=None, calls=None, open_ids=(), own=(), owned=()):
    """a declared tool's step touches only what the same call creates and the ids the caller sent; never a grant, membership or
    landing link, a consent fact, the caller's own identity node (but a link to or from it of a kind >= 100, not landing) or an
    operator-vouched node (operator_records.py: but what a member of the operator's group wrote as a person); a fixed id the author wrote only when
    the tool itself is vouched by the operator at its current revision, or as files_in_own_box says; so is the place a step names. own: the ids own_keyed filled, not counted
    as sent: each only as the dst of an `in` link whose src this call made, refused anywhere else. owned: the ids own_tool_node
    filled ($own), not counted as sent: each only as the id of an end, unend or edit. existing: only "unend", on a keyed create
    with no space (the key is the tool's own, as every key a tool step writes). -> list of refusals ([] = fine)"""
    bad, made, sent = [], {}, sent_by_caller(args, sch, calls)
    sent |= set(open_ids)                            # the node open in the session counts as an id the caller sent (after_declared says who may open one)
    prefix = "tool:%s:" % tool_id
    ids = []
    pressed = {a["key"] for a in ops if isinstance(a, dict) and a.get("existing") and isinstance(a.get("key"), str)}   # a key pressed again may be there before, whichever step names it
    for i, a in enumerate(ops):
        if not isinstance(a, dict): bad.append("step %d is not an object" % i); continue
        op = a.get("op")
        why = step_refusal(i, a, op, prefix)
        if why: bad.append(why); continue
        step_ids(me, i, a, op, made, sent, own, owned, vouched, bad, ids)
        if op == "node" and isinstance(a.get("as"), str): made[a["as"]] = made.get(a["as"], True) and not a.get("existing") and a.get("key") not in pressed
    if ids and not vouched:                                          # a vouched tool is the operator's own: its fixed targets stand
        shut = operator_records.closed(me, tool_id, {v for _, v in ids}, {v for _, v in ids} - {v for i, v in ids if not points_at(ops[i], v, made)})
        bad += ["step %d: an operator-vouched node" % i for i, v in ids if v in shut]
    return bad
