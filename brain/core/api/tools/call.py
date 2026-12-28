"""One call of a declared tool: its steps run as the caller, and what it leaves open."""


import datetime
import threading
import time


_cl = threading.Lock()
COUNTS: dict = {}          # (tool name, day) -> {"calls", "errors", "retries", "lat": {bucket: n}}
_last_err: dict = {}       # (caller, tool) -> monotonic time of the last error: a call within 60 s after it counts as a retry
KEEP_DAYS = 90             # the days COUNTS keeps, today included
_DAY = [None]              # the day COUNTS was last pruned for
NAMES_PER_DAY = 1000       # distinct tool names counted in one day: the name is the caller's, so a later new name whose call failed counts as OTHER
OTHER = "(other)"
_NAMED: dict = {}          # day -> how many distinct names were counted that day
BUCKETS = ((50, "<50ms"), (200, "<200ms"), (1000, "<1s"), (10 ** 9, ">=1s"))


def count_call(me, name, ms, err):
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat(); now = time.monotonic()
    with _cl:
        if day != _DAY[0]:                                                    # a new day: the days counts_for no longer reads go
            first = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP_DAYS - 1)).isoformat()
            for k in [k for k in COUNTS if k[1] < first]: del COUNTS[k]
            for d in [d for d in _NAMED if d < first]: del _NAMED[d]
            _DAY[0] = day
        if (name, day) not in COUNTS:
            if err and _NAMED.get(day, 0) >= NAMES_PER_DAY: name = OTHER   # a name that has not run may be made up; one that ran is a tool
            if (name, day) not in COUNTS: _NAMED[day] = _NAMED.get(day, 0) + 1
        r = COUNTS.setdefault((name, day), {"calls": 0, "errors": 0, "retries": 0, "lat": {}})
        r["calls"] += 1
        if now - _last_err.get((me, name), -1e9) < 60: r["retries"] += 1
        if err: r["errors"] += 1; _last_err[(me, name)] = now
        else: _last_err.pop((me, name), None)
        b = next(lbl for lim, lbl in BUCKETS if ms < lim); r["lat"][b] = r["lat"].get(b, 0) + 1
        if len(_last_err) > 100000: _last_err.clear()


import hashlib
import json
import re

from core.api.language import computed_fields
from core.api.records import batch
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import needs_above
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.api.tools import input_keys
from core.api.tools import offer as tools_offer
from core.api.tools import problems
from core.api.tools import reads
from core.api.tools import session as tools_session
from core.api.tools.call_inputs import leave_out_unsent, fill_now, fill_open, check, own_keyed, own_tool_node, fill
from core.api.tools.call_limits import sent_by_caller, step_limits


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
            needs_above.live_sessions.session_changed(session)
        answer["now_open"] = now_open
    return answer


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
