"""One call of a declared tool: its steps run as the caller, and what it leaves open."""

import hashlib
import json
import re
import uuid

import psycopg

from core.api.language import clock
from core.api.language import computed_fields
from core.api.language import forms
from core.api.records import batch
from core.api.records import budget
from core.api.records import keys
from core.api.records import kinds
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import above
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.api.tools import input_keys
from core.api.tools import offer as tools_offer
from core.api.tools import operator_records
from core.api.tools import problems
from core.api.tools import reads
from core.api.tools import session as tools_session

def declared_offer(name, tool, session):
    offer = tools_offer.offer_of(tool)
    if offer is None:
        raise errors.Fail(404, "no such tool %r for this caller" % name)
    if offer.opens and session is None:
        raise errors.Fail(400, "%s opens a node: it needs a session (initialize first)" % name)
    if offer.lease and session is None:
        raise errors.Fail(400, "%s sets or clears a lease: it needs a session (initialize first)" % name)
    return offer


def chosen_here(tool, args, input_schema, ops, answer):
    """the ids that the caller sent in this call, and those of what the call wrote"""
    chosen = {v.lower() for v in sent_by_caller(args, input_schema, tool.get("calls"))}
    if not reads.is_read_tool(ops): chosen |= {str(r["id"]) for r in answer["results"] if isinstance(r, dict) and r.get("id")}
    return chosen


def after_declared(me, session, offer, answer, may_open=None):
    """may_open: the ids a tool with no operator's vouch may open, or None for any. An open record counts as one the caller sent (step_limits),
    so such a tool opens only what the caller named in this call or what the call itself wrote; for another record nothing opens."""
    first = answer["results"][0] if answer["results"] else None
    if offer.lease and not context.AGENT.dry:
        if offer.lease == "take" and isinstance(first, dict) and first.get("id") and isinstance(first.get("rev"), int):
            tools_session.lease_in_session(me, session, first["id"], first["rev"])
            answer["lease"] = {"job": str(first["id"]), "rev": first["rev"]}
        elif offer.lease == "end":
            tools_session.lease_in_session(me, session, None, None)
    if offer.opens and not context.AGENT.dry:
        now_open = first.get("id") if isinstance(first, dict) else None
        if now_open and offer.opens_field():   # opens: "<field>": the node that field of the first answer names
            now_open = input_keys.field_of(me, now_open, offer.opens_field())
            if now_open and not transaction.may_see(me, now_open):   # a record the caller may not see is not open: nothing opens
                now_open = None
        if now_open and may_open is not None and str(now_open) not in may_open: now_open = None
        if now_open:
            tools_session.open_in_session(me, session, now_open)
            above.live_sessions.session_changed(session)
        answer["now_open"] = now_open
    return answer


def step_refusal(i, a, op, prefix):
    """the first refusal of one step's op, kind, key or existing, else None"""
    if op in ("sign", "erase"): return "step %d: %s" % (i, op)
    if op in ("link", "unlink"):
        try: kn = kinds.kind_named(a.get("kind"))
        except errors.Fail: return "step %d: an unknown link kind" % i
        a["kind"] = kn                                           # resolved once: the write runs the number checked here
        if kn in NO_TOOL_KINDS: return "step %d: a %s link" % (i, kinds.KIND_NAMES.get(kn, kn))
    if op == "fact" and a.get("source") == "consent": return "step %d: a consent fact" % i
    if op == "node" and a.get("key") is not None and not (isinstance(a["key"], str) and a["key"].startswith(prefix)):
        return "step %d: a key outside the tool's own prefix %s" % (i, prefix)   # no seed keys, slots or free keys
    if "existing" in a and not (op == "node" and a["existing"] == problems.EXISTING and a.get("key") is not None
                                and a.get("space") is None):
        return "step %d: existing is \"unend\", on a keyed create in the caller's own space" % i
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


def is_placeholder(value):
    """{"$in": ...}, {"$open": ...}, {"$account": ...} or {"$own": ...}: a value the call fills, so it cannot be checked when the
    tool is written"""
    return isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ("$in", "$open", "$account", "$own")


def leave_out_unsent(calls, args, names, required):
    """A read step's value that is only an optional input the call did not send is left out of the step, so the read uses its
    own default (find with no where, stream with no cursor). Only for read tools and only a whole step value: in a write every
    input its steps name must be sent, and a read never gets wider than the caller's own rights either way."""
    def unsent(value):
        return (isinstance(value, dict) and set(value) == {"$in"} and value["$in"] in names
                and value["$in"] not in args and value["$in"] not in required)
    return [{key: value for key, value in step.items() if not unsent(value)} if isinstance(step, dict) else step for step in calls]


def open_names_in(value):
    """The names used in {"$open": name} placeholders, at any depth."""
    if isinstance(value, dict):
        if set(value) == {"$open"}:
            return [value["$open"]]
        return [name for inner in value.values() for name in open_names_in(inner)]
    if isinstance(value, list):
        return [name for inner in value for name in open_names_in(inner)]
    return []


def uses_open(calls):
    return bool(open_names_in(calls))


def is_clock(value):
    """a clock value, exactly: an object whose now is "time" and whose other fields are only plus_minutes and
    plus_days (clock.NOW_KEYS). Any other object, one with a now field among them (a Type's field named now, an edit's
    set {"now": {"$in": ...}}), is plain data and is walked as such"""
    return isinstance(value, dict) and value.get("now") == "time" and set(value) <= set(clock.NOW_KEYS)


def nows_in(value):
    """every clock value (is_clock) in value, at any depth; not looked into further, nor into a placeholder. The one walk both the
    write check (problems.tool_step_problems) and the run (fill_now) use, so the two agree"""
    if is_clock(value):
        return [value]
    if isinstance(value, dict):
        if any(k in problems.PLACEHOLDERS for k in value):
            return []
        return [x for v in value.values() for x in nows_in(v)]
    if isinstance(value, list):
        return [x for v in value for x in nows_in(v)]
    return []


def fill_now(steps):
    """Put the time into every clock value (is_clock): {"now": "time"}, with plus_minutes or plus_days N whole minutes or days
    ahead, this server's own clock when the tool runs, RFC 3339 UTC to the second (clock.now_time), at most the Limits
    record's now_plus_minutes and now_plus_days. Runs on the tool's own steps before the caller's inputs are put in, so a
    {"now": ...} a caller sends is data, not the clock. A value that cannot be given a time (a malformed one, above a top, or
    past what now_time reaches when a top was raised that far) is 400, nothing written; it is not written as null. A tool with
    no clock value reads no limit."""
    found = nows_in(steps)
    if not found:
        return steps
    lim = {name: budget.limit(name) for name in ("now_plus_days", "now_plus_minutes")}
    for x in found:
        try:
            clock.check_now(x, "a now value")
        except forms.Bad as e:
            raise errors.Fail(400, str(e)) from e
        why = clock.now_too_far(x, lim)
        if why:
            raise errors.Fail(400, why)
        if clock.now_time(x) is None:
            raise errors.Fail(400, "a now value reaches at most 366 days ahead (plus_days 366, plus_minutes 527040)")

    def put(value):
        if is_clock(value):
            return clock.now_time(value)
        if isinstance(value, dict):
            if any(k in problems.PLACEHOLDERS for k in value):
                return value
            return {key: put(v) for key, v in value.items()}
        if isinstance(value, list):
            return [put(v) for v in value]
        return value
    return put(steps)


def fill_open(steps, open_node):
    """Put the open node's id and rev into the {"$open": "id"} and {"$open": "rev"} placeholders. Runs before the
    caller's inputs are put in, so an input can never become a placeholder."""
    if isinstance(steps, dict):
        if set(steps) == {"$open"}:
            name = steps["$open"]
            if name == "id":
                return open_node.id
            if name == "rev":
                return open_node.rev
            # problems_in_tool refuses such a tool when it is written; this is the same refusal at call time
            raise errors.Fail(400, "$open names id or rev, not %r" % (name,))
        return {key: fill_open(value, open_node) for key, value in steps.items()}
    if isinstance(steps, list):
        return [fill_open(value, open_node) for value in steps]
    return steps


TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}


def check(sch, args):
    """the small part of JSON Schema a tool's inputs need: object, required, properties' types, additionalProperties false, and
    the bounds a declared tool's Field states"""
    if not isinstance(args, dict): raise errors.Fail(400, "arguments must be an object")
    props = sch.get("properties", {})
    need = [k for k in sch.get("required", []) if k not in args]
    if need: raise errors.Fail(400, "missing input %r: this tool needs %s" % (need[0], ", ".join(map(repr, sch.get("required", [])))))
    for k, v in args.items():
        if k not in props:
            if sch.get("additionalProperties") is False: raise errors.Fail(400, "unknown input %r" % k)
            continue
        check_value(props[k], v, "input %r" % k)


def check_value(p, v, what):
    """one value against its property: type, enum, maxLength and pattern of a string, maximum/minimum of a number,
    maxItems and items of a list. A null passes the bounds: whether it may be sent is the type's matter"""
    ty = p.get("type")
    tys = ty if isinstance(ty, list) else [ty] if ty else []
    if tys and not any(isinstance(v, TYPES[x]) and not (x in ("integer", "number") and isinstance(v, bool)) for x in tys if x in TYPES):
        raise errors.Fail(400, "%s is not %s" % (what, "/".join(tys)))
    if "enum" in p and v not in p["enum"]: raise errors.Fail(400, "%s is not one of %s" % (what, p["enum"]))
    if isinstance(v, str):
        if isinstance(p.get("maxLength"), int) and len(v) > p["maxLength"]:
            raise errors.Fail(400, "%s is %d characters, more than its max %d" % (what, len(v), p["maxLength"]), reason="too_long")
        if isinstance(p.get("pattern"), str):
            try: rx = re.compile(p["pattern"])
            except re.error as e: raise errors.Fail(400, "%s: the tool's pattern does not compile" % what) from e
            if not rx.search(v): raise errors.Fail(400, "%s does not match %s" % (what, p["pattern"]))
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(p.get("maximum"), (int, float)) and v > p["maximum"]:
            raise errors.Fail(400, "%s is %s, more than its maximum %s" % (what, v, p["maximum"]))
        if isinstance(p.get("minimum"), (int, float)) and v < p["minimum"]:
            raise errors.Fail(400, "%s is %s, less than its minimum %s" % (what, v, p["minimum"]))
    elif isinstance(v, list):
        if isinstance(p.get("maxItems"), int) and len(v) > p["maxItems"]:
            raise errors.Fail(400, "%s has %d items, more than its max %d" % (what, len(v), p["maxItems"]))
        if isinstance(p.get("items"), dict):
            for i, x in enumerate(v): check_value(p["items"], x, "%s item %d" % (what, i))


OWN_KEY = keys.KEY_NAME   # a key in the caller's own group's key space: [a-z][a-z0-9_-]{0,63}


def own_keyed(me, name):
    """{"$account": "<name>"} in a declared tool's calls: the caller's OWN node at key <name> in the key space of its own group
    (the one sign-in writes at the caller's key), worked out here from the caller's identity alone; never an id the caller sends.
    400 when the author's name is not such a key; 403 when the caller has none there it may see (no such group, or no node at
    that key). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise errors.Fail(400, "$account names a key: [a-z][a-z0-9_-]{0,63}")
    me = str(me)
    group = keys.key_id(me, "account-group:" + me)
    coll = keys.space_key_id(group, name)
    if not (transaction.may_see(me, group) and transaction.may_see(me, coll)):
        raise errors.Fail(403, "the caller has no node of its own at %s" % name, reason="no_account")
    return coll


def own_tool_node(me, tool_id, name):
    """{"$own": "<key>"} in a declared tool's calls: the CALLER's own node this tool keyed at <key>, the node a keyed create of
    this tool writes for the caller: key "tool:<this Tool's id>:<key>" in the caller's own key space (no space), so its id is
    core_key_id(key) as the caller (keys.key_id(me, key)). Worked out from the caller and the tool
    alone, not from what the caller sends: another person's node, or a node another tool keyed, has another id. 400 when
    <key> is not a key name; 404 when the caller has no such node it may see (no create). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise errors.Fail(400, "$own names a key: [a-z][a-z0-9_-]{0,63}")
    nid = keys.key_id(str(me), "tool:%s:%s" % (tool_id, name))
    if not transaction.may_see(str(me), nid):
        raise errors.Fail(404, "the caller has no node of its own at this tool's key", reason="not_found")
    return nid


def fill(x, args, names, own=None, own_tool=None):
    """the caller's inputs into {"$in": name}; own(name) into the author's {"$account": name}, the caller's own node (own_keyed);
    own_tool(name) into the author's {"$own": name}, the caller's own node this tool keyed (own_tool_node).
    A value the caller sent is put in as sent and never filled again: that placeholder is the author's, never the caller's."""
    if isinstance(x, dict):
        if set(x) == {"$account"}:
            if own is None: raise errors.Fail(400, "$account is filled only when a declared tool runs")
            return own(x["$account"])
        if set(x) == {"$own"}:
            if own_tool is None: raise errors.Fail(400, "$own is filled only when a declared tool runs")
            return own_tool(x["$own"])
        if set(x) == {"$in"}:
            n = x["$in"]
            if n not in names: raise errors.Fail(400, "the tool's calls name an input it does not declare: %r" % n)
            if n not in args: raise errors.Fail(400, "missing input %r" % n)
            return args[n]
        return {k: fill(v, args, names, own, own_tool) for k, v in x.items()}
    if isinstance(x, list): return [fill(v, args, names, own, own_tool) for v in x]
    return x


def unwrap_refused(a):
    """call_tool reached as a plain GENERIC call (a door that does not unwrap it): refused"""
    raise errors.Fail(400, "call_tool runs only as a tools/call")


def unwrap(name, args):
    """call_tool(name, args) -> (name, args) of the declared tool it names; any other call as it is"""
    if name != "call_tool": return name, args
    d, p, r, _ = generic_tools.GENERIC["call_tool"]
    check(generic_tools.schema(p, r), args if args is not None else {})
    inner = args["name"]
    if inner in generic_tools.GENERIC: raise errors.Fail(400, "%s is a core call: call it by its own name" % inner, reason="not_declared")
    context.AGENT.tool = obs_tool_name(inner)   # the log line names the tool run, as its own tools/call does
    return inner, args.get("args") or {}


def call_tool(me, name, args, coll=None, session=None, *, guard=None):
    """one tool call. request_id: one per call, sent again on a retry: its writes apply once (write() numbers them <id>:<n> and hashes
    the call's name and arguments). dry_run: its writes run and roll back. call_tool(name, args) is the declared tool it names (unwrap)."""
    name, args = unwrap(name, args)
    if args is not None and not isinstance(args, dict): raise errors.Fail(400, "arguments is an object")
    args = dict(args or {})
    rid, dry = args.pop("request_id", None), args.pop("dry_run", False)
    if rid is not None and not (isinstance(rid, str) and re.fullmatch(r"[A-Za-z0-9._:-]{8,120}", rid)): raise errors.Fail(400, "request_id: 8 to 120 of A-Z a-z 0-9 . _ : -")
    if not isinstance(dry, bool): raise errors.Fail(400, "dry_run is true or false")
    w = generic_tools.write_args(name) if name in generic_tools.GENERIC else generic_tools.WRITE_ARGS
    if rid is not None and "request_id" not in w: raise errors.Fail(400, "%s has no request_id: it is for tools that write" % name)
    if dry and "dry_run" not in w: raise errors.Fail(400, "%s has no dry_run" % name)
    context.AGENT.rid, context.AGENT.nwrite, context.AGENT.dry = rid, 0, dry
    context.AGENT.rsum = hashlib.sha256(json.dumps([name, args], sort_keys=True, separators=(",", ":")).encode()).hexdigest() if rid else None
    try: return _call(me, name, args, coll, session, guard)   # session: the session id, None on REST
    finally: context.AGENT.rid = context.AGENT.rsum = None; context.AGENT.dry = False


def _call(me, name, args, coll=None, session=None, guard=None):
    if name in generic_tools.GENERIC:
        if guard: guard(name, None, None, None)
        d, p, r, f = generic_tools.GENERIC[name]; check(generic_tools.schema(p, r), args); return f(me, args)
    found = declared_tools.declared(me, coll); t = found.get(name)
    g = declared_tools.gone_state(t[0]) if t else None
    if not t or g == "past": declared_tools.tool_names.not_offered(found, name)
    t, shared = t[0], t[2]
    if g: raise errors.Fail(410, "gone, use %s" % t.get("use"), use=t.get("use"), until=t.get("until"))
    return declared_tools.tool_names.told_whose(t, run_declared(me, name, t, shared, args, session, guard))


def run_declared(me, name, tool, shared, args, session, guard=None):
    """Run one declared tool for the caller:
      1. it must fit the node open in the session (on, needs_change, when), or it is refused
         409 "not offered now";
      2. the open node's id and rev go into its {"$open": ...} placeholders, the server's time into its {"now": "time"} values
         (with plus_minutes or plus_days: fill_now), then the caller's inputs
         into {"$in": ...}, the caller's own node into {"$account": "<key>"} (own_keyed) and the caller's own node this tool
         keyed into {"$own": "<key>"} (own_tool_node; only an end's, unend's or edit's id: problems.own_step_problems);
      3. a read tool runs its reads, each answering what the REST read answers;
      4. a write tool runs as one batch with the caller's own rights (run_writes);
      5. after a tool that opens, its first answer's node is the session's open node (after_declared says which one a tool with no
         vouch may open), and the session's streams are told; opens: "<field>" opens the node that field of the first answer's record names;
      6. a tool with lease: "take" leases the record its first step edited, at the rev it left ({job, rev} in the
         answer): the session's writes carry it as their cause until a tool with lease: "end" clears it."""
    offer = declared_offer(name, tool, session)
    fact_kinds = tools_offer.fact_kinds_read(offer.when)
    open_node = None
    if offer.on is not None:
        open_node = tools_session.open_node_of(me, session, fact_kinds)
    refuse_unless_offered(name, offer, open_node)

    input_schema = tool.get("input_schema") or generic_tools.schema({}, [])
    check(input_schema, args)
    if offer.like_open and open_node is not None:          # each input like_open names: another node of the open node's kind
        with transaction.tx(me) as c:
            tools_offer.refuse_unlike_open(c, name, offer, open_node, args)
    calls = tool.get("calls")
    if open_node is not None:
        calls = fill_open(calls, open_node)
    calls = fill_now(calls)                     # the server's clock, before the caller's inputs: a sent {now} is data
    names = set(input_schema.get("properties", {}))
    if reads.is_read_tool(calls):                     # a read step leaves out what an optional input the call left out names
        calls = leave_out_unsent(calls, args, names, set(input_schema.get("required") or ()))
    misplaced = problems.own_step_problems(calls)       # $own and existing as the author wrote them, before the inputs are filled
    misplaced += [p for i, step in enumerate(calls if isinstance(calls, list) else []) if isinstance(step, dict)
                  for p in computed_fields.step_problems(i, step)]   # computed values, checked again as the tool runs
    if misplaced:
        raise errors.Fail(403, "a tool step may not do this (R2)", steps=misplaced)
    calls = computed_fields.bind(calls, lambda x: fill(x, args, names))   # an edit's computed places: worked out when the edit runs, at its rev
    mine, kept = {}, {}                                      # name -> the caller's own node there, each worked out once
    ops = fill(calls, args, names, lambda n: mine[n] if isinstance(n, str) and n in mine else mine.setdefault(n, own_keyed(me, n)),
               lambda n: kept[n] if isinstance(n, str) and n in kept else kept.setdefault(n, own_tool_node(me, tool["id"], n)))
    if not isinstance(ops, list) or not ops:
        raise errors.Fail(400, "the tool declares no calls")

    if guard: guard(name, tool, ops, open_node)
    if reads.is_read_tool(ops):
        if context.AGENT.rid is not None or context.AGENT.dry:
            raise errors.Fail(400, "%s reads: request_id and dry_run are for tools that write" % name)
        answer = {"tool": tool["id"], "results": reads.run_reads(me, ops, tool.get("vouched"), generic_tools.TOOL_READS)}
    else:
        answer = run_writes(me, name, tool, shared, args, input_schema, ops, offer, open_node, fact_kinds, tuple(mine.values()),
                            tuple(kept.values()))

    return after_declared(me, session, offer, answer, None if tool.get("vouched") else chosen_here(tool, args, input_schema, ops, answer))


def refuse_unless_offered(name, offer, open_node):
    """A tool that does not fit what is open now is refused, naming the check that failed (on, when or needs_change)."""
    failed = tools_offer.failed_check(offer, open_node)
    if failed is not None:
        raise errors.Fail(409, "not offered now", tool=name, failed=failed, reason="not_offered")


def run_writes(me, name, tool, shared, args, input_schema, ops, offer, open_node, fact_kinds, own=(), owned=()):
    # ops may carry computed_fields.Computed objects (a declared edit's computed set and checks): they are resolved when the edit runs, so
    # nothing here may json.dumps them
    """The write half of run_declared: the checks on the steps, then one batch with the caller's own rights.

    When the tool is for an open node, the batch's own transaction first reads that node again (still_offered) and
    refuses the call, writing nothing, when the node is no longer the one the tool was offered on:
      - its revision changed since run_declared read it (409 "not offered now", failed "rev"): any change to its body,
        including a field a `when` reads, or its kind;
      - or it no longer fits (on, needs_change, when), read with the caller's rights at that moment.
    An edit step must also carry {"$open": "rev"}, so the edit itself is refused by the core if the node moves after
    that read. What is left: a fact a `when` reads (record.facts.<kind>) is not in the revision. A fact of that
    kind committed by someone else after still_offered read it and before this batch commits is not seen; the window is
    that one transaction, and the tool runs as if offered on the facts as they were at its start.
    A keyed create with existing: "unend" (re-press) leaves the batch without that field; its key goes to operations.op_node through
    AGENT.repress for this one write, so a create that finds the caller's own node at that key unends it and answers it.
    like_open is checked there again after the batch's steps (still_like_open), with plain reads and no lock: a kind edit
    committed before that read refuses (400) and the batch rolls back; one committed after it, before the commit, is not
    seen (the same one-transaction window as the facts above)."""
    off_the_open_node = problems.edits_off_the_open_node(tool.get("calls")) if offer.on is not None else []
    if off_the_open_node:
        raise errors.Fail(403, "a tool step may not do this", steps=off_the_open_node)
    if shared and declared_tools.grant_ops(ops):                                    # checked again when it runs, on the filled steps
        raise errors.Fail(403, "a shared tool may not hold grant operations", steps=declared_tools.grant_ops(ops))
    open_ids = ()
    if open_node is not None:
        open_ids = (open_node.id,)                   # the caller chose to open it: it counts as an id the caller sent
    ops = keyed_by_inputs(me, tool, args, ops)       # a create keyed by the call's inputs: its key text, worked out here
    calls = tool.get("calls")
    bad = step_limits(me, ops, args, tool.get("vouched"), tool["id"], input_schema, calls, open_ids, own, owned)
    if bad:
        raise errors.Fail(403, "a tool step may not do this (R2)", steps=bad)

    def still_offered(c):
        now = tools_session.read_open_node(c, open_node.id, fact_kinds)
        if now is not None and now.rev != open_node.rev:
            raise errors.Fail(409, "not offered now", tool=name, failed="rev", reason="not_offered")
        refuse_unless_offered(name, offer, now)

    def still_like_open(c, out):
        """like_open again, after the batch's steps and in its own transaction, with plain reads (no lock: a caller may name a
        node it may only read). A named node whose kind changed meanwhile refuses with 400, and the whole batch rolls back."""
        tools_offer.refuse_unlike_open(c, name, offer, open_node, args)
        return None   # adds no answer (batch.write)

    check_first = still_offered if open_node is not None else None
    check_last = still_like_open if offer.like_open and open_node is not None else None
    repress = frozenset(a["key"] for a in ops if isinstance(a, dict) and a.get("op") == "node" and a.get("existing") == problems.EXISTING)
    ops = [{k: v for k, v in a.items() if k != "existing"} if isinstance(a, dict) else a for a in ops]
    # AGENT.repress is the one thread-state side path of $own and existing: set here around this one write, read only by
    # operations.op_node (a re-press of the caller's own key), emptied after it whatever happens; nothing else is passed that way
    context.AGENT.repress = repress
    try:
        # Only a declared, vouched tool can supply destinations resolved from $account.
        results = batch.write(me, ops, pre=check_first, post=check_last,
                          account_folders=own if tool.get("vouched") and not shared else ())
    finally: context.AGENT.repress = frozenset()
    return {"tool": tool["id"], "results": results}


def keyed_by_inputs(me, tool, args, ops):
    """A create step keyed by the call's inputs (toolstep.v1 input_key): key {"args": [<input>, ...]} and/or
    {"field": {"arg": <an input naming a record>, "path": <a field of that record>}}. Its key becomes the text
    input_keys.input_key_text works out: "tool:<this Tool's id>:" + sha256 of the canonical JSON of the values it names, in the
    caller's own key space (no space, so the node's id is key_id(caller, that text)); not a text the caller sends.
      * args: the named inputs' values, in the order named (one not sent is null; a record's id lowercase, as field's arg);
      * field: the record the input names is read AS THE CALLER; one it may not see, or none, is 404 not_found and nothing is
        written; a record without that field is 400 and nothing is written.
    The same inputs give the same key, so a second call finds the record its first made: op_node raises operations.Existing and the
    WHOLE call answers [{id, rev, existing: true}] and writes nothing (no edit, no fact, no link from any other step).
    Which steps are keyed by inputs is read from the Tool's own steps as the author wrote them (tool["calls"], before any input
    is filled), not from the filled ops: a key the author wrote as {"$in": ...} is filled with what the caller sent and goes on
    as it is (a key that is not text is refused by step_limits), so a caller does not choose the names or the path. -> ops"""
    declared = tool.get("calls") if isinstance(tool.get("calls"), list) else []
    keyed = [i for i, step in enumerate(declared) if isinstance(step, dict) and input_keys.is_input_key(step.get("key"))]
    if not keyed:
        return ops
    if len(declared) != len(ops):
        raise errors.Fail(403, "a tool step may not do this (R2)", steps=["a key of inputs: the steps run are not the steps written"])
    wrong = input_keys.input_key_name_problems(tool)
    if wrong:
        raise errors.Fail(403, "a tool step may not do this (R2)", steps=wrong)
    out = list(ops)
    for i in keyed:
        out[i] = dict(ops[i], key=input_keys.input_key_text(tool["id"], input_key_read(me, declared[i]["key"], args)))
    return out


def input_key_read(me, key, args):
    """what a key of inputs (as the author wrote it) names, for this call: {"args": [...]} and/or {"field": value}"""
    read = {}
    if "args" in key:
        read["args"] = [input_keys.input_key_value(args.get(n)) for n in key["args"]]
    if "field" in key:
        named = args.get(key["field"]["arg"])
        try: named = transaction.U(named, key["field"]["arg"])
        except errors.Fail: raise errors.Fail(400, "%s names a record: an id" % key["field"]["arg"]) from None
        visible, found, value = input_keys.field_value(me, named, key["field"]["path"])
        if not visible:
            raise errors.Fail(404, "the record the key reads is not there for the caller", reason="not_found")
        if not found:
            raise errors.Fail(400, "the record the key reads has no %s" % key["field"]["path"])
        read["field"] = value
    return read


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


TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def obs_tool_name(name):
    """the tool name as the log line carries it: a name as tools are named, else "?" (a caller's free text never reaches the log)"""
    return name if isinstance(name, str) and TOOL_NAME.fullmatch(name) else "?"


def result(obj, err=False):
    return {"content": [{"type": "text", "text": json.dumps(obj, default=str)}], "structuredContent": obj, "isError": err}


def run_tool(me, name, args):
    """one declared tool run outside tools/call (POST /v1/tool): the same call_tool, so the same caller, rights, placeholders and
    existing, with no collection and no session; its answer is the result object tools/call answers. A core call (GENERIC) is
    refused: it has its own door."""
    if name in generic_tools.GENERIC: raise errors.Fail(403, "%s is a core call, not a declared tool: not for this door" % name, reason="not_declared")
    context.AGENT.tool = obs_tool_name(name)   # the log line for this request names the tool, as tools/call does
    return result(call_tool(me, name, args))
