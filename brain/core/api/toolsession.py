"""Which declared tools an agent is offered, given the node it has open in its session.

The idea in one paragraph
-------------------------
An agent talks to the tool endpoint inside a session (the id the endpoint hands out when the agent starts). The session
remembers one node: the one the agent has open. A declared tool may say four new things about itself: `on` (a kind name:
it is offered only while a node of that kind is open; "Node" means any open node), `when` (conditions on the open node,
in the automation grammar), `needs_change` (offered only if the agent may change the open node) and `opens` (after a
call, the node it returned is the one open). A tool that says none of them is offered exactly as before. A tool with `on`
may also say `like_open` (step 51): input names, each of which must name another node of the open node's kind when the tool
runs; it never changes which tools are offered. A tool's calls
either all read (get, get_many, find, search, walk, count, whoami, stream) or all write; the read ones answer what the
old core tools of the same names answered, through the same functions (O1, O2). The
session lives in the database, so a restart or another replica keeps the open node.

This file has the pieces that decide: what a tool declares (Offer), what is open (OpenNode), whether the one fits the
other (failed_check), what a tool may declare at all (problems_in_tool), and the session's own reads and writes.
The tool endpoint calls them; nothing here lists or runs a tool on its own.
"""
import hashlib
import json
import os
import re
import threading
import uuid
from typing import Any, NamedTuple

import automations
import toolfield
import toolsession_problems
import toolsession_reads

server: Any = None   # the running server (server.py sets it at start)

READ_OPS = ("get", "get_many", "find", "search", "walk", "count", "sum", "tally", "get_bytes", "whoami", "stream", "connection")   # sum, get_bytes: 7.6; connection: 10 Dec (connections.reader_read); tally: 12 Dec
READ_THREADS = 4                            # a read tool's steps run on at most this many threads at once (each on its own pooled connection)
ALONE_READS = ("stream",)                   # a long poll: the only step of its tool, so no other read waits on it (O2)
FIND_LIM_MAX = 100                          # a find step answers at most this many (O1); the REST door's own caps still apply
GET_MANY_MAX = 50                           # server.NODES_MAX: a get_many step names at most this many nodes
ANY_KIND = "Node"                           # `on: "Node"`: offered whatever kind the open node is
OPEN_FIELDS = ("id", "rev")                 # what {"$open": ...} may name
NEVER_IN_A_READ_TOOL = ("sign", "erase")    # with grant links: a tool that reads may never do these
GRANT_LINK_KINDS = {1, 2, 3, 5}             # member, see, change, in
KNOWN_SESSIONS_MAX = 100000
OFFERS_STEP = 49                            # the first code step that reads on, when, needs_change and opens
LIKE_OPEN_STEP = 51                         # the first code step that checks like_open when a tool runs
LEASE_STEP = 56                             # the first code step that reads lease and opens: "<field>" (core/sql/66-job-lease.sql)
LEASES = ("take", "end")                    # lease: "take" leases the record the tool's first step answers; "end" clears it
OPENS_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
SESSION_HEADER = "Mcp-Session-Id"           # the header the protocol (2025-06-18) names for the session id


class Offer(NamedTuple):
    """What a tool declares about when it is offered. A tool that declares none of it is offered as before."""

    on: str | None
    when: dict | None
    needs_change: bool
    opens: bool | str           # true: the first answer's node is open; "<field>": the node that field of it names (step 56)
    like_open: tuple = ()       # input names, each naming another node of the open node's kind (checked when the tool runs)
    lease: str | None = None    # step 56: "take" (the record the first step answers is the session's lease) or "end"

    def opens_field(self):
        """the field of the first answer's record that names the node to open (opens: "<field>"), or None"""
        return self.opens if isinstance(self.opens, str) else None

    def declares_anything(self):
        return self.on is not None or self.when is not None or self.needs_change or self.opens


class OpenNode(NamedTuple):
    """The node open in a session, as the caller may read it."""

    id: str
    rev: int
    kind: str | None
    body: dict
    facts: dict                 # fact kind -> body of the newest fact of that kind (only the kinds some `when` reads)
    caller_can_change: bool


# ── What a tool declares ──────────────────────────────────────────────────────────────────────────────────────────────

def offer_of(tool):
    """The Offer a tool declares, or None when what it declares cannot be read. A tool whose declaration cannot be read
    is not offered at all: it fails closed instead of being offered to everyone."""
    if offer_problems(tool):
        return None
    opens = tool.get("opens")
    return Offer(on=tool.get("on"), when=tool.get("when"), needs_change=tool.get("needs_change") is True,
                 opens=opens if isinstance(opens, str) else opens is True, like_open=tuple(tool.get("like_open") or ()),
                 lease=tool.get("lease"))


def declares_offer(tool):
    """True when a tool says any of on, when, needs_change, opens or like_open (offer_of reads them)."""
    return (tool.get("on") is not None or tool.get("when") is not None or tool.get("needs_change") is True
            or tool.get("opens") is True or isinstance(tool.get("opens"), str) or bool(tool.get("like_open")))


def declares_lease(tool):
    """True when a tool says lease, or opens a node a field names (step 56: older code would ignore either)"""
    return tool.get("lease") is not None or isinstance(tool.get("opens"), str)


def offer_problems(tool):
    """What is wrong with the four offer fields of a tool, in plain words ([] when nothing is)."""
    on = tool.get("on")
    problems = toolsession_problems.offer_fields(tool, on)
    when = tool.get("when")
    if when is not None:
        if on is None:
            problems.append("when needs on: it reads the open node")         # nothing to read when no kind is named
        problems += when_problems(when)
    if tool.get("needs_change") is True and on is None:
        problems.append("needs_change needs on: it is about the open node")
    return problems + toolsession_problems.offer_like_open(tool, on)


def when_problems(when):
    """A `when` is the automation grammar, and every path in it reads the open node: record.<field>, or
    record.facts.<kind>.<field> for the newest fact of that kind."""
    try:
        automations._when(when, 1, "when")
    except automations.Bad as refusal:
        return [str(refusal)]
    return ["when reads only record.<field> or record.facts.<kind>.<field>: %s" % path
            for path in paths_in(when) if not path.startswith("record.")]


def paths_in(when):
    """Every path a `when` reads, at any depth (an op-tree condition's too)."""
    return automations.when_paths(when)


def fact_kinds_read(when):
    """The fact kinds a `when` reads through record.facts.<kind>.<field>."""
    kinds = set()
    for path in paths_in(when) if when else []:
        pieces = path.split(".")
        if len(pieces) >= 4 and pieces[0] == "record" and pieces[1] == "facts":
            kinds.add(pieces[2])
    return kinds


# ── What a tool may declare at all (checked when the Tool node is written) ────────────────────────────────────────────

def problems_in_tool(tool):
    """Why a Tool node may not be written as it is ([] when it may). Checked in the write's own transaction, so a tool
    that could never run is refused when it is written, not when someone calls it."""
    problems = offer_problems(tool)
    calls = tool.get("calls")
    if not isinstance(calls, list):
        return problems
    reads = [step for step in calls if isinstance(step, dict) and step.get("op") in READ_OPS]
    writes = [step for step in calls if not (isinstance(step, dict) and step.get("op") in READ_OPS)]
    if reads and writes:
        if any(is_grant_sign_or_erase(step) for step in writes):
            problems.append("a tool that reads may not grant, sign or erase")
        else:
            problems.append("a tool either reads or writes, not both")
    if tool.get("on") is not None:                   # a tool with no `on` edits any node it names, as before
        problems += edits_off_the_open_node(calls)
    problems += tool_step_problems(calls)
    problems += input_key_name_problems(tool)
    if uses_open(calls) and tool.get("on") is None:
        problems.append("$open needs on: without it nothing is sure to be open")
    for name in open_names_in(calls):
        if name not in OPEN_FIELDS:
            problems.append("$open names id or rev, not %r" % (name,))
    problems += toolsession_problems.like_open_inputs(tool)
    problems += read_step_problems(reads, len(calls))
    return problems + toolsession_problems.first_step_problems(tool, calls)


def is_placeholder(value):
    """{"$in": ...}, {"$open": ...}, {"$account": ...} or {"$own": ...}: a value the call fills, so it cannot be checked when the
    tool is written"""
    return isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ("$in", "$open", "$account", "$own")


KEY_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")   # a key name, as connections.ENTRY_KEY
OWN_TARGETS = ("end", "unend", "edit")            # the only steps whose id may be {"$own": "<key>"}
EXISTING = "unend"                                # the one value of a keyed create's `existing`
PLACEHOLDERS = ("$in", "$open", "$account", "$own")
IN_KINDS = ("in", 5)                              # the link kind that placeholder's dst goes with


def tool_step_problems(calls):
    """Why a Tool's steps, as the author wrote them, do not fit shared/contracts/toolstep.v1/toolstep.schema.json ([] when they
    all do). This is that schema, in code: shared/checks/gates/contractgoldens runs both on every golden and every Tool step in the
    tree and fails on any step they judge apart. Checked when the Tool is written (problems_in_tool).
      * a step is an object whose op is a fixed name;
      * a placeholder is an object of exactly one field: {"$in": "<input>"} and {"$open": "id" | "rev"} anywhere;
        {"$account": "<key>"} only as the dst of an in link; {"$own": "<key>"} only as the id of an end, an unend or an
        edit (own_tool_node); <key> is a key name (KEY_NAME);
      * a clock value, {"now": "time"} with at most one of plus_minutes, plus_days (a whole number >= 1), anywhere: the time the
        tool runs (fill_now); an object with other fields, or a now other than "time", is plain data (is_clock);
      * `existing` goes only on a keyed create with no space, and is "unend": a create that finds the caller's own node at that
        key brings it back (unends it when ended) and answers it, instead of answering existing and writing nothing;
      * an edit's set values and its patch entries' set, is and check may be computed: an op tree of automations_ops (its ops, arities
        and guard, no get) or {"$field": "<one field of the target>"}; $field stands only there (toolfield.step_problems)."""
    problems = []
    for number, step in enumerate(calls if isinstance(calls, list) else []):
        if not isinstance(step, dict) or not isinstance(step.get("op"), str):
            problems.append("step %d: a step is an object whose op is a fixed name" % number)
            continue
        op = step["op"]
        for field, value in step.items():
            for found in placeholders_in(value):
                problems += placeholder_problems(number, op, step, field, value is found, found)
        for x in nows_in(step):                      # the clock values fill_now fills when it runs: the same walk
            try:
                automations.check_now(x, "step %d: a now value" % number)
            except automations.Bad as e:
                problems.append(str(e))
        if "existing" in step and not (op == "node" and step.get("existing") == EXISTING
                                       and step.get("key") is not None and step.get("space") is None):
            problems.append("step %d: existing is \"unend\", on a keyed create in the caller's own space" % number)
        if is_input_key(step.get("key")):
            problems += input_key_problems(number, op, step)
        problems += toolfield.step_problems(number, step)
    return problems


# ── A create keyed by the call's inputs: key {"args": [...]} and/or {"field": {"arg": ..., "path": ...}} ─────────────────────
INPUT_KEY_FIELDS = ("args", "field")
TOOLSTEP_SCHEMA = os.path.normpath(os.path.dirname(os.path.abspath(__file__)) + "/../../shared/contracts/toolstep.v1/toolstep.schema.json")


def input_key_path_pattern():
    """a key of inputs' field path, as toolstep.v1 writes it (its create step's key.field.path pattern): the one source"""
    with open(TOOLSTEP_SCHEMA, encoding="utf-8") as f:
        create = json.load(f)["$defs"]["create"]
    return create["then"]["properties"]["key"]["properties"]["field"]["properties"]["path"]["pattern"]


INPUT_KEY_PATH = re.compile(input_key_path_pattern())   # a field of the record, dotted; matched whole (fullmatch)
ID_TEXT = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")   # a record's id as text
INPUT_KEY_WORD = "keyed by inputs"                  # in each of its problems, so own_step_problems keeps them at run time


def is_input_key(key):
    """a create's key that names inputs ({"args": ...} and/or {"field": ...}) rather than a fixed text (toolstep.v1 `input_key`)"""
    return isinstance(key, dict) and any(name in key for name in INPUT_KEY_FIELDS)


def input_key_problems(number, op, step):
    """the shape of an input key, as toolstep.v1's create step says: only on a create (op node), with no
    id, space or existing (it is always the caller's own key space, and a repeat writes nothing); args a non-empty list of
    distinct non-empty names; field {arg, path} exactly, path a field name or a dotted path. Which names the tool declares is
    problems_in_tool's (input_key_name_problems), and the run's."""
    key, out = step["key"], []
    say = lambda why: out.append("step %d: %s: %s" % (number, INPUT_KEY_WORD, why))
    if op != "node":
        say("a key of inputs is only on a create (op node)")
    for f in ("id", "space"):
        if step.get(f) is not None:
            say("no %s: it is the caller's own key space" % f)
    if "existing" in step:
        say("no existing: a repeat answers the record and writes nothing")
    if set(key) - set(INPUT_KEY_FIELDS):
        say("a key of inputs has only args and field")
    if "args" in key and not input_key_args_fit(key["args"]):
        say("args is a list of distinct input names")
    if "field" in key and not input_key_field_fits(key["field"]):
        say("field is {arg: <an input naming a record>, path: <a field of it>}")
    return out


def input_key_args_fit(names):
    """args: a non-empty list of distinct non-empty texts"""
    return isinstance(names, list) and bool(names) and all(isinstance(n, str) and n for n in names) and len(set(names)) == len(names)


def input_key_field_fits(field):
    """field: exactly {arg, path}, arg a non-empty text, path a field name or a dotted path (INPUT_KEY_PATH)"""
    if not (isinstance(field, dict) and set(field) == {"arg", "path"}):
        return False
    return isinstance(field["arg"], str) and bool(field["arg"]) and isinstance(field["path"], str) and bool(INPUT_KEY_PATH.fullmatch(field["path"]))


def input_key_name_problems(tool):
    """each name an input key reads is an input the tool declares; field's arg is a string input (a record's id)"""
    properties = (tool.get("input_schema") or {}).get("properties") or {}
    out = []
    for number, step in enumerate(tool.get("calls") if isinstance(tool.get("calls"), list) else []):
        key = step.get("key") if isinstance(step, dict) else None
        if not is_input_key(key):
            continue
        for name in key.get("args") if isinstance(key.get("args"), list) else []:
            if name not in properties:
                out.append("step %d: %s: args names %r, which is not one of the tool's inputs" % (number, INPUT_KEY_WORD, name))
        field = key.get("field")
        arg = field.get("arg") if isinstance(field, dict) else None
        if isinstance(field, dict) and not (arg in properties and isinstance(properties[arg], dict)
                                            and properties[arg].get("type") in (None, "string")):
            out.append("step %d: %s: field's arg %r is not a string input naming a record" % (number, INPUT_KEY_WORD, arg))
    return out


def input_key_value(value):
    """an args value as it goes into the key: a record's id (8-4-4-4-12 hex, any case) as the core writes ids (lowercase), so
    the same record named in either case is one key; any other value byte for byte as sent"""
    return str(uuid.UUID(value)) if isinstance(value, str) and ID_TEXT.fullmatch(value) else value


def input_key_text(tool_id, read):
    """the key text of a create keyed by inputs: "tool:<tool id>:" + the hex sha256 of the canonical JSON (keys sorted, no spaces,
    non-ASCII as \\uXXXX escapes) of {"args": [the named inputs' values, in the order named; one not sent is null; an id lowercase
    (input_key_value)], "field": <the value read>},
    with only those of the two the key names. read: {"args": [...]} and/or {"field": value}. In the caller's own key space, so its
    id is key_id(caller, that text): another caller's is another record, and a caller's text is not the key."""
    text = json.dumps(read, sort_keys=True, separators=(",", ":"), ensure_ascii=True)   # ASCII: \uXXXX escapes, so any text the
    # caller sends (a lone surrogate too) has one stable key and always encodes
    return "tool:%s:%s" % (tool_id, hashlib.sha256(text.encode("utf-8")).hexdigest())


def field_value(me, node_id, path):
    """(visible, found, value): the field at <path> (dotted) of the record node_id, read as the caller; visible False when the caller
    may not see it (or there is none), found False when the record has no such field"""
    with server.tx(me) as c:
        got = c.execute(OPEN_NODE, (node_id,)).fetchone()
    if not got:
        return False, False, None
    value = json.loads(got[2]) if isinstance(got[2], str) else got[2]
    for name in path.split("."):
        if not (isinstance(value, dict) and name in value):
            return True, False, None
        value = value[name]
    return True, True, value


def placeholder_problems(number, op, step, field, whole, found):
    """one placeholder of step <number>, found in <field> (whole: it is that field's whole value) -> its problems"""
    if len(found) != 1:
        return ["step %d: a placeholder is an object of exactly one field" % number]
    name, value = next(iter(found.items()))
    out = []
    if name == "$in" and not isinstance(value, str):
        out.append("step %d: $in names an input" % number)
    if name == "$open" and value not in OPEN_FIELDS:
        out.append("step %d: $open names id or rev" % number)
    if name in ("$account", "$own") and not (isinstance(value, str) and KEY_NAME.fullmatch(value)):
        out.append("step %d: %s names a key: [a-z][a-z0-9_-]{0,63}" % (number, name))
    if name == "$account" and not (whole and field == "dst" and op == "link" and step.get("kind") in IN_KINDS):
        out.append("step %d: $account only as the dst of an in link" % number)
    if name == "$own" and not (whole and field == "id" and op in OWN_TARGETS):
        out.append("step %d: $own only as the id of an end, unend or edit" % number)
    return out


def own_step_problems(calls):
    """the problems of tool_step_problems about {"$own": ...}, `existing` and a key of inputs: checked again when the tool runs, before anything
    is filled (the other placeholders keep their own checks there: fill, own_keyed, step_limits)"""
    return [p for p in tool_step_problems(calls) if "$own" in p or "existing" in p or INPUT_KEY_WORD in p]


def placeholders_in(value):
    """every object with a placeholder field ($in, $open, $account, $own) in value, at any depth; not looked into further"""
    if isinstance(value, dict):
        if any(k in PLACEHOLDERS for k in value):
            return [value]
        return [found for inner in value.values() for found in placeholders_in(inner)]
    if isinstance(value, list):
        return [found for inner in value for found in placeholders_in(inner)]
    return []


def read_step_problems(reads, steps):
    """What a Tool's read steps may not say (O1, O2), checked when the Tool is written; the same functions check the
    filled values again when it runs. Values a call fills ($in, $open) are judged only then."""
    problems = []
    for _number, step in enumerate(reads):
        op = step.get("op")
        if op in ALONE_READS and steps > 1:
            problems.append("%s is the only step of its tool: no other read waits on a long poll" % op)
        problems += toolsession_problems.get_step_problems(op, step)
        problems += toolsession_problems.find_step_problems(op, step)
        if op == "stream" and isinstance(step.get("wait"), (int, float)) and not 0 <= step["wait"] <= 25:
            problems.append("a stream waits 0 to 25 seconds")
        problems += toolsession_problems.connection_step_problems(op, step)
    return problems


def edits_off_the_open_node(calls):
    """In a tool with `on`, an edit step names the open node as {"$open": "id"} and its revision as {"$open": "rev"}:
    the tool edits only the node open in the session, and only as it was when the tool was offered (a later change
    refuses the edit). Only for tools with `on`: a tool without it edits whatever node its inputs name, as before."""
    problems = []
    steps = calls if isinstance(calls, list) else []
    for number, step in enumerate(steps):
        if not (isinstance(step, dict) and step.get("op") == "edit"):
            continue
        if step.get("id") != {"$open": "id"}:
            problems.append("step %d: an edit's id is {\"$open\": \"id\"}, the open node" % number)
        if step.get("rev") != {"$open": "rev"}:
            problems.append("step %d: an edit's rev is {\"$open\": \"rev\"}, the open node as offered" % number)
    return problems


def every_replica_reads_offers(deployed_step, schema_record, need=OFFERS_STEP):
    """True when no replica that ignores on, when, needs_change and opens can be serving, so a Tool that declares them
    may be written. Code older than step 49 would offer such a tool to everyone and run it whatever is open (fail open).

    deployed_step: this process's BRAIN_SCHEMA_SEQ, None on a stand that is not deployed (one process, nothing older).
    schema_record: the deploy's newest (seq, compat_min). Readiness keeps every replica whose code step is below
    compat_min out of service, so compat_min >= 49 means every serving replica reads offers. Step 49 itself declares
    compat_min 40 (old code keeps serving through the rollout); a later step raises it once every replica runs step-49
    code, and only then can such a tool be written on a deployed brain."""
    if deployed_step is None:
        return True
    if not schema_record:
        return False                        # deployed, and the record cannot be read: refuse rather than guess
    seq, compat_min = schema_record
    lowest_code_served = compat_min if compat_min is not None else seq
    return lowest_code_served >= need


def is_grant_sign_or_erase(step):
    """Why it exists: a tool whose calls mix reads and writes is refused either way, but one whose write step grants,
    signs or erases is the dangerous case (a "read" tool that quietly hands out rights), so problems_in_tool names it
    apart. True for a sign or erase step, a link step that grants (member, see, change, in), or a step whose op or link
    kind is left to the caller (it could become any of those)."""
    if not isinstance(step, dict) or not isinstance(step.get("op"), str):
        return True
    if step["op"] in NEVER_IN_A_READ_TOOL:
        return True
    if step["op"] in ("link", "unlink"):
        kind = step.get("kind")
        if isinstance(kind, (dict, list)):
            return True
        try:
            return server.kind_of(kind) in GRANT_LINK_KINDS
        except server.Fail:
            return False                     # an unknown kind fails in the core anyway
    return False


def leave_out_unsent(calls, args, names, required):
    """A read step's value that is only an optional input the call did not send is left out of the step, so the read uses its
    own default (find with no where, stream with no cursor). Only for read tools and only a whole step value: a write keeps the
    old check (every input its steps name is sent), and a read never gets wider than the caller's own rights either way."""
    def unsent(value):
        return (isinstance(value, dict) and set(value) == {"$in"} and value["$in"] in names
                and value["$in"] not in args and value["$in"] not in required)
    return [{key: value for key, value in step.items() if not unsent(value)} if isinstance(step, dict) else step for step in calls]


def is_read_tool(calls):
    """True when every step reads (problems_in_tool keeps reads and writes apart)."""
    if not isinstance(calls, list) or not calls:
        return False
    return all(isinstance(step, dict) and step.get("op") in READ_OPS for step in calls)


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


# ── Does a tool fit what is open ──────────────────────────────────────────────────────────────────────────────────────

def failed_check(offer, open_node):
    """None when the tool is offered with this node open (None: nothing open);
    else the name of the first check that fails."""

    if offer.on is None:
        return None                         # a tool for no particular node: offered as before

    if open_node is None:
        return "on"                         # nothing is open, so no tool for an open node

    if offer.on != ANY_KIND and open_node.kind != offer.on:
        return "on"                         # a tool for one kind is not offered on another

    if offer.needs_change and not open_node.caller_can_change:
        return "needs_change"               # the caller may read this node but not change it

    if offer.when and not automations.holds(offer.when, {"record": record_seen_by_when(open_node)}):
        return "when"                       # the node is not in the state the tool is for

    return None


# Read with the caller's rights: a node the caller may not see answers as missing (the same refusal as one that does not exist).
# A plain read, never a lock: a caller may name a node it may only read, and must not hold up its owner's edits.
NODE_KIND = """SELECT n.body FROM node n WHERE n.id = %s AND core_may_see(n.id)"""


def refuse_unlike_open(c, name, offer, open_node, args):
    """like_open, checked inside the caller's transaction `c`: every input it names that the call gives must name a node the
    caller may see, of the open node's kind, and not the open node itself. Else 400, naming the input. It narrows what a call
    may name, never which tools are offered (that stays on, when and needs_change). Run before the batch (for the message)
    and again after the batch's steps, in the batch's own transaction (mcp.run_writes): a refusal there rolls the batch back."""
    for field in offer.like_open:
        if field not in args:
            continue                                 # an input the call leaves out names nothing
        value = args[field]
        try:
            node_id = str(server.U(str(value), field))
        except server.Fail as exc:
            raise server.Fail(400, "%s: input %s is not a node id" % (name, field), input=field, reason="like_open") from exc
        if node_id == open_node.id:
            raise server.Fail(400, "%s: input %s names the open node itself, not another %s" % (name, field, open_node.kind),
                              input=field, reason="like_open")
        found = c.execute(NODE_KIND, (node_id,)).fetchone()
        if found is None:
            raise server.Fail(400, "%s: input %s names no node the caller may read" % (name, field), input=field, reason="like_open")
        text = found[0]
        body = json.loads(text) if isinstance(text, str) and text.startswith("{") else None
        kind = body.get("kind") if isinstance(body, dict) else None
        if kind != open_node.kind:
            raise server.Fail(400, "%s: input %s names a node of kind %s; the open node is of kind %s" % (name, field, kind, open_node.kind),
                              input=field, reason="like_open")


def record_seen_by_when(open_node):
    """The open node as a `when` reads it: its body, plus `facts`, the newest fact of each kind some `when` reads."""
    return dict(open_node.body, facts=open_node.facts)


def is_clock(value):
    """a clock value (13 Dec 2026), exactly: an object whose now is "time" and whose other fields are only plus_minutes and
    plus_days (automations.NOW_KEYS). Any other object, one with a now field among them (a Type's field named now, an edit's
    set {"now": {"$in": ...}}), is plain data and is walked as such"""
    return isinstance(value, dict) and value.get("now") == "time" and set(value) <= set(automations.NOW_KEYS)


def nows_in(value):
    """every clock value (is_clock) in value, at any depth; not looked into further, nor into a placeholder. The one walk both the
    write check (tool_step_problems) and the run (fill_now) use, so the two agree"""
    if is_clock(value):
        return [value]
    if isinstance(value, dict):
        if any(k in PLACEHOLDERS for k in value):
            return []
        return [x for v in value.values() for x in nows_in(v)]
    if isinstance(value, list):
        return [x for v in value for x in nows_in(v)]
    return []


def fill_now(steps):
    """Put the time into every clock value (is_clock): {"now": "time"}, with plus_minutes or plus_days N whole minutes or days
    ahead, this server's own clock when the tool runs, RFC 3339 UTC to the second (automations.now_time), at most the Limits
    record's now_plus_minutes and now_plus_days. Runs on the tool's own steps before the caller's inputs are put in, so a
    {"now": ...} a caller sends is data, not the clock. A value that cannot be given a time (a malformed one, above a top, or
    past what now_time reaches when a top was raised that far) is 400, nothing written; it is not written as null. A tool with
    no clock value reads no limit."""
    found = nows_in(steps)
    if not found:
        return steps
    lim = {name: server.limit(name) for name in ("now_plus_days", "now_plus_minutes")}
    for x in found:
        try:
            automations.check_now(x, "a now value")
        except automations.Bad as e:
            raise server.Fail(400, str(e)) from e
        why = automations.now_too_far(x, lim)
        if why:
            raise server.Fail(400, why)
        if automations.now_time(x) is None:
            raise server.Fail(400, "a now value reaches at most 366 days ahead (plus_days 366, plus_minutes 527040)")

    def put(value):
        if is_clock(value):
            return automations.now_time(value)
        if isinstance(value, dict):
            if any(k in PLACEHOLDERS for k in value):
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
            raise server.Fail(400, "$open names id or rev, not %r" % (name,))
        return {key: fill_open(value, open_node) for key, value in steps.items()}
    if isinstance(steps, list):
        return [fill_open(value, open_node) for value in steps]
    return steps


# ── Tools as listed: keep only those that fit ─────────────────────────────────────────────────────────────────────────

def listed_offer(listed_tool):
    """The Offer a tools/list entry carries in its _meta (the endpoint's listing puts it there),
    or None for a tool that declares none."""
    fields = (listed_tool.get("_meta") or {}).get("brain/offer")
    return offer_of(fields) if fields else None


def only_fitting(me, listed, session_id):
    """tools/list for this session: every tool that declares nothing, and the declaring ones that fit the open node.
    When no listed tool names `on`, the list is answered as it is, with no database read."""
    offers = {tool["name"]: listed_offer(tool) for tool in listed["tools"]}
    declared = [offer for offer in offers.values() if offer is not None]
    if not any(offer.on is not None for offer in declared):
        return listed
    kinds = set()
    for offer in declared:
        kinds |= fact_kinds_read(offer.when)
    open_node = open_node_of(me, session_id, kinds)
    fitting = []
    for tool in listed["tools"]:
        offer = offers[tool["name"]]
        if offer is None or failed_check(offer, open_node) is None:
            fitting.append(tool)
    return {"tools": fitting}


# ── The session: one per agent connection, kept in the database ───────────────────────────────────────────────────────

_known_sessions: dict = {}           # session id -> its caller; a session's caller never moves, so this is safe to keep


def new_session(me):
    """Start a session for the caller; its id goes back to the client in the session header."""
    with server.tx(me) as c:
        session_id = str(c.execute("SELECT core_tool_session_new()").fetchone()[0])
    remember(session_id, me)
    return session_id


def check_session(me, session_id):
    """Refuse (404, as a missing one) a session id that is not this caller's.
    A session's owner is read once per process."""
    try:
        session_id = str(server.U(session_id, "session"))
    except server.Fail as exc:
        raise server.Fail(404, "no such session: initialize again", reason="not_found") from exc
    owner = _known_sessions.get(session_id)
    if owner is None:
        with server.tx(me) as c:
            found = c.execute("SELECT 1 FROM core_tool_session_of(%s)", (session_id,)).fetchone()
        if found:
            remember(session_id, me)
            owner = str(me)
    if owner != str(me):
        raise server.Fail(404, "no such session: initialize again", reason="not_found")
    return session_id


def remember(session_id, me):
    if len(_known_sessions) > KNOWN_SESSIONS_MAX:
        _known_sessions.clear()
    _known_sessions[session_id] = str(me)


def forget(session_id):
    _known_sessions.pop(session_id, None)


def open_node_id(me, session_id):
    """The id of the node open in the session, or None (no session, it is gone, or nothing open)."""
    if session_id is None:
        return None
    with server.tx(me) as c:
        found = c.execute("SELECT open_node FROM core_tool_session_of(%s)", (session_id,)).fetchone()
    if not found or found[0] is None:
        return None
    return str(found[0])


def open_node_of(me, session_id, fact_kinds=()):
    """The node open in the session as the caller may read it now, or None: no session id, nothing open, or the caller
    may no longer see it (then it counts as nothing open). A session that is gone from the database (idle 30 days, or
    one of more than 1,000) is refused 404, as check_session refuses an unknown one. The session and its node are read
    in one statement: tools/list costs one round trip for it, plus one per fact kind a `when` reads."""
    if session_id is None:
        return None
    with server.tx(me) as c:
        found = c.execute(OPEN_NODE_OF_SESSION, (session_id,)).fetchone()
        if not found:
            forget(session_id)
            raise server.Fail(404, "no such session: initialize again", reason="not_found")
        node_id, node = found
        if node_id is None or node is None:
            return None                              # nothing open, or a node the caller may no longer see
        rev, text, can_change = node
        return open_node_from(c, node_id, rev, text, can_change, fact_kinds=fact_kinds)


# One answer when the session is the caller's (none when it is not, or is gone): the id open in it, and that node's
# [rev, body, may the caller change it], or NULL when nothing is open or the caller may not see it.
OPEN_NODE_OF_SESSION = """SELECT s.open_node,
       (SELECT jsonb_build_array(n.rev, n.body, core_may_change(n.id))
          FROM node n WHERE n.id = s.open_node AND core_may_see(n.id))
  FROM core_tool_session_of(%s) s"""
OPEN_NODE = """SELECT n.id, n.rev, n.body, core_may_change(n.id)
  FROM node n WHERE n.id = %s AND core_may_see(n.id)"""

# The newest fact of one kind on a node, as the caller may read it: the fact table's own walls (fact_see) decide which
# facts the caller sees, exactly as a REST read of the node's facts. Read newest first along the table's key (node, id),
# so it stops at the first fact of the kind; a node with many newer facts of other kinds costs a longer walk, never a
# wrong answer.
NEWEST_FACT_OF_KIND = """SELECT f.body FROM fact f
  WHERE f.node = %s AND f.body->>'kind' = %s ORDER BY f.id DESC LIMIT 1"""


def read_open_node(c, node_id, fact_kinds=()):
    """Read one node inside the caller's transaction `c`: what a check of `on`, `when` and `needs_change` needs."""
    found = c.execute(OPEN_NODE, (node_id,)).fetchone()
    if not found:
        return None
    return open_node_from(c, *found, fact_kinds=fact_kinds)


def open_node_from(c, node_id, rev, text, can_change, fact_kinds=()):
    """An OpenNode from the node as read, plus the newest fact of each kind a `when` reads (read in the same
    transaction)."""
    body = json.loads(text) if isinstance(text, str) and text.startswith("{") else {}
    body = body if isinstance(body, dict) else {}
    facts = {}
    for kind in sorted(fact_kinds):
        newest = c.execute(NEWEST_FACT_OF_KIND, (str(node_id), kind)).fetchone()
        if newest:
            facts[kind] = newest[0]
    return OpenNode(id=str(node_id), rev=rev, kind=body.get("kind"), body=body, facts=facts,
                    caller_can_change=bool(can_change))


def open_in_session(me, session_id, node_id):
    """The caller now has this node open in its session."""
    with server.tx(me) as c:
        kept = c.execute("SELECT core_tool_session_open(%s, %s)", (session_id, node_id)).fetchone()[0]
    if not kept:
        raise server.Fail(404, "no such session: initialize again", reason="not_found")


def lease_in_session(me, session_id, job, rev):
    """The caller's session now has a lease on job at rev (job None clears it): every fact the session writes from now on carries
    {job, rev, session} as its cause (core/sql/66-job-lease.sql). Only a record the caller may change can be leased."""
    with server.tx(me) as c:
        kept = c.execute("SELECT core_tool_session_lease_set(%s, %s, %s)", (session_id, job, rev)).fetchone()[0]
    if not kept:
        raise server.Fail(404, "no such session: initialize again", reason="not_found")


def lease_of(me, session_id):
    """{job, rev} the session has, or None"""
    if session_id is None:
        return None
    with server.tx(me) as c:
        found = c.execute("SELECT core_tool_session_lease(%s)", (session_id,)).fetchone()
    return found[0] if found and found[0] else None


def field_of(me, node_id, field):
    """the id one field of a record names, as the caller reads it, or None (no such field, not an id, or a record it may not see)"""
    with server.tx(me) as c:
        found = c.execute(OPEN_NODE, (node_id,)).fetchone()
    if not found:
        return None
    body = json.loads(found[2]) if isinstance(found[2], str) and found[2].startswith("{") else {}
    value = body.get(field) if isinstance(body, dict) else None
    try:
        return str(server.U(value, field)) if isinstance(value, str) else None
    except server.Fail:
        return None


# ── Running a read tool: the REST reads, with the caller's rights ─────────────────────────────────────────────────────

def run_reads(me, steps, vouched=False, reads=None):
    """Each read step answers exactly what the old core tool of the same name answered for the same caller and inputs: the same
    function (`reads`, the endpoint's read functions: get, get_many, find, and size for the default answer size), the same
    rights (the caller's own transaction and walls), the same default answer size (tool_get_bytes). vouched: the tool is the
    operator's own at its current revision."""
    if len(steps) > 1 and any(step.get("op") in ALONE_READS for step in steps):
        raise server.Fail(400, "a stream is the only step of its tool", reason="refused")
    if len(steps) < 2:
        return [run_read(me, step, vouched, reads) for step in steps]
    # A read tool's steps do not read each other's answers, so they run at once (at most READ_THREADS, each in its own
    # transaction from the pool, as they did one after another). Each thread carries the request's thread state first: the
    # caller's claims, a task's bound, the session and the request's arrival, the worker's cause (server.thread_state).
    # Answers keep the steps' order; the first step (in that order) that failed is raised, as when they ran one by one.
    state, request_db = server.thread_state(), getattr(server.AGENT, "db", None)
    answers, failures, times = [None] * len(steps), [None] * len(steps), []
    turn = iter(range(len(steps)))
    turn_lock = threading.Lock()
    threads = READ_THREADS if len(steps) > READ_THREADS else len(steps)
    finished = [threading.Event() for n in range(threads)]

    def run_some(done):
        db = [0.0, 0] if request_db is not None else None    # this thread's own database time, added to the request's after
        times.append(db)
        server.take_thread_state(state, db)
        try:
            while True:
                with turn_lock:
                    i = next(turn, None)
                if i is None:
                    return
                try:
                    answers[i] = run_read(me, steps[i], vouched, reads)
                except Exception as failure:    # kept, raised below in the steps' order
                    failures[i] = failure
        finally:
            server.take_thread_state(None)
            done.set()

    for n, done in enumerate(finished):
        threading.Thread(target=run_some, args=(done,), name="read-step-%d" % n, daemon=True).start()
    for done in finished:
        done.wait()
    if request_db is not None:
        for used in times:
            request_db[0] += used[0]; request_db[1] += used[1]
    for failure in failures:
        if failure is not None:
            raise failure
    return answers


def run_read(me, step, vouched=False, reads=None):
    op = step["op"]
    inputs = {key: value for key, value in step.items() if key != "op"}
    if op in ("get", "get_many") and inputs.get("of") == "operator" and not vouched:
        # the operator's key space is read only by a tool the operator wrote: an author's tool names no one else's keys
        raise server.Fail(403, "of: operator is read only by the operator's own tool", reason="not_allowed")
    if op == "get":
        return reads["get"](me, inputs)
    if op == "get_many": return toolsession_reads.run_get_many(me, inputs, reads)
    if op == "find": return toolsession_reads.run_find(me, inputs, reads)
    if op in ("sum", "tally", "get_bytes"):                  # 7.6: the core's own sum and get_bytes (tally: 12 Dec), as their calls answer
        return reads[op](me, inputs)
    if op == "search":
        return server.reads.search(me, dict(reads["size"](), **as_query(inputs)))
    if op == "walk":
        return server.reads.walk(me, as_query(inputs))
    if op == "count":
        return server.count(me, as_query(inputs))
    if op == "connection":                                  # 10 Dec: the door's reader path for one node (connections.reader_read)
        return server.connections.reader_read(me, inputs.get("node"), inputs.get("call"), inputs.get("pick"), inputs.get("after"), inputs.get("lim"), inputs.get("args"))
    if op == "stream":
        if isinstance(inputs.get("nodes"), list):
            inputs["nodes"] = reads["ids"](inputs["nodes"])
        return server.flow.stream(me, as_query(inputs))
    return server.whoami(me, as_query(inputs))


def as_query(inputs):
    """Inputs as the REST door reads its query string: each value a one-item list of text (true and false as a query
    string writes them, not Python's True and False)."""
    return {key: [query_text(value)] for key, value in inputs.items()}


def query_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
