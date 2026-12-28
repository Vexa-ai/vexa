"""What is wrong with a described tool, in plain words, before it is ever offered."""

from core.api.language import clock
from core.api.language import computed_fields
from core.api.language import forms
from core.api.language import when
from core.api.records import keys
from core.api.records import kinds
from core.api.request import errors
from core.api.tools import call_inputs
from core.api.tools import input_keys
from core.api.tools import offer
from core.api.tools import reads as tools_reads
from core.api.tools import session

NEVER_IN_A_READ_TOOL = ("sign", "erase")    # with grant links: a tool that reads may never do these
GRANT_LINK_KINDS = {1, 2, 3, 5}             # member, see, change, in


# ── What a tool may declare at all (checked when the Tool node is written) ────────────────────────────────────────────

def problems_in_tool(tool):
    """Why a Tool node may not be written as it is ([] when it may). Checked in the write's own transaction, so a tool
    that could never run is refused when it is written, not when someone calls it."""
    problems = offer.offer_problems(tool)
    calls = tool.get("calls")
    if not isinstance(calls, list):
        return problems
    reads = [step for step in calls if isinstance(step, dict) and step.get("op") in tools_reads.READ_OPS]
    writes = [step for step in calls if not (isinstance(step, dict) and step.get("op") in tools_reads.READ_OPS)]
    if reads and writes:
        if any(is_grant_sign_or_erase(step) for step in writes):
            problems.append("a tool that reads may not grant, sign or erase")
        else:
            problems.append("a tool either reads or writes, not both")
    if tool.get("on") is not None:   # a tool with no `on` edits any node it names
        problems += edits_off_the_open_node(calls)
    problems += tool_step_problems(calls)
    problems += input_keys.input_key_name_problems(tool)
    if call_inputs.uses_open(calls) and tool.get("on") is None:
        problems.append("$open needs on: without it nothing is sure to be open")
    for name in call_inputs.open_names_in(calls):
        if name not in offer.OPEN_FIELDS:
            problems.append("$open names id or rev, not %r" % (name,))
    problems += like_open_inputs(tool)
    problems += read_step_problems(reads, len(calls))
    return problems + first_step_problems(tool, calls)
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
      * an edit's set values and its patch entries' set, is and check may be computed: an op tree (its ops, arities
        and guard, no get) or {"$field": "<one field of the target>"}; $field stands only there (computed_fields.step_problems)."""
    problems = []
    for number, step in enumerate(calls if isinstance(calls, list) else []):
        if not isinstance(step, dict) or not isinstance(step.get("op"), str):
            problems.append("step %d: a step is an object whose op is a fixed name" % number)
            continue
        op = step["op"]
        for field, value in step.items():
            for found in placeholders_in(value):
                problems += placeholder_problems(number, op, step, field, value is found, found)
        for x in call_inputs.nows_in(step):                      # the clock values fill_now fills when it runs: the same walk
            try:
                clock.check_now(x, "step %d: a now value" % number)
            except forms.Bad as e:
                problems.append(str(e))
        if "existing" in step and not (op == "node" and step.get("existing") == EXISTING
                                       and step.get("key") is not None and step.get("space") is None):
            problems.append("step %d: existing is \"unend\", on a keyed create in the caller's own space" % number)
        if input_keys.is_input_key(step.get("key")):
            problems += input_keys.input_key_problems(number, op, step)
        problems += computed_fields.step_problems(number, step)
    return problems


def placeholder_problems(number, op, step, field, whole, found):
    """one placeholder of step <number>, found in <field> (whole: it is that field's whole value) -> its problems"""
    if len(found) != 1:
        return ["step %d: a placeholder is an object of exactly one field" % number]
    name, value = next(iter(found.items()))
    out = []
    if name == "$in" and not isinstance(value, str):
        out.append("step %d: $in names an input" % number)
    if name == "$open" and value not in offer.OPEN_FIELDS:
        out.append("step %d: $open names id or rev" % number)
    if name in ("$account", "$own") and not (isinstance(value, str) and keys.KEY_NAME.fullmatch(value)):
        out.append("step %d: %s names a key: [a-z][a-z0-9_-]{0,63}" % (number, name))
    if name == "$account" and not (whole and field == "dst" and op == "link" and step.get("kind") in IN_KINDS):
        out.append("step %d: $account only as the dst of an in link" % number)
    if name == "$own" and not (whole and field == "id" and op in OWN_TARGETS):
        out.append("step %d: $own only as the id of an end, unend or edit" % number)
    return out


def own_step_problems(calls):
    """the problems of tool_step_problems about {"$own": ...}, `existing` and a key of inputs: checked again when the tool runs, before anything
    is filled (the other placeholders keep their own checks there: fill, own_keyed, step_limits)"""
    return [p for p in tool_step_problems(calls) if "$own" in p or "existing" in p or input_keys.INPUT_KEY_WORD in p]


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
    """What a Tool's read steps may not say, checked when the Tool is written; the same functions check the
    filled values again when it runs. Values a call fills ($in, $open) are judged only then."""
    problems = []
    for _number, step in enumerate(reads):
        op = step.get("op")
        if op in tools_reads.ALONE_READS and steps > 1:
            problems.append("%s is the only step of its tool: no other read waits on a long poll" % op)
        problems += get_step_problems(op, step)
        problems += find_step_problems(op, step)
        if op == "stream" and isinstance(step.get("wait"), (int, float)) and not 0 <= step["wait"] <= 25:
            problems.append("a stream waits 0 to 25 seconds")
        problems += connection_step_problems(op, step)
    return problems


def edits_off_the_open_node(calls):
    """In a tool with `on`, an edit step names the open node as {"$open": "id"} and its revision as {"$open": "rev"}:
    the tool edits only the node open in the session, and only as it was when the tool was offered (a later change
    refuses the edit). Only for tools with `on`: a tool without it edits whatever node its inputs name."""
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
            return kinds.kind_of(kind) in GRANT_LINK_KINDS
        except errors.Fail:
            return False                     # an unknown kind fails in the core anyway
    return False


def offer_fields(tool, on):
    problems = []
    if on is not None and not (isinstance(on, str) and 0 < len(on) <= 100):
        problems.append("on is a kind name")
    if "needs_change" in tool and not isinstance(tool["needs_change"], bool):
        problems.append("needs_change is true or false")
    opens = tool.get("opens")
    if "opens" in tool and not (isinstance(opens, bool) or (isinstance(opens, str) and offer.OPENS_FIELD.match(opens))):
        problems.append("opens is true or false, or the name of a field of the first answer's record")
    if tool.get("lease") is not None and tool["lease"] not in session.LEASES:
        problems.append("lease is take or end")
    return problems


def offer_like_open(tool, on):
    problems = []
    like_open = tool.get("like_open")
    if like_open is not None:
        if not (isinstance(like_open, (list, tuple)) and len(like_open) <= 20
                and all(isinstance(name, str) and 0 < len(name) <= 100 for name in like_open)
                and len(set(like_open)) == len(like_open)):
            problems.append("like_open is a list of input names")
        elif like_open and on is None:              # an empty list names nothing (a listing's _meta carries one for every tool)
            problems.append("like_open needs on: each input it names is compared with the open node")
    return problems


def like_open_inputs(tool):
    problems = []
    like_open = tool.get("like_open")
    if isinstance(like_open, (list, tuple)):
        properties = ((tool.get("input_schema") or {}).get("properties") or {})
        for name in like_open:
            if name not in properties:
                problems.append("like_open names %r, which is not one of the tool's inputs" % (name,))
            elif isinstance(properties[name], dict) and properties[name].get("type") not in (None, "string"):
                problems.append("like_open names %r: a node id is a string input" % (name,))
    return problems


def first_step_problems(tool, calls):
    problems = []
    first = calls[0] if calls else None
    if tool.get("opens") is True and not (isinstance(first, dict) and first.get("op") in ("get", "node")):
        problems.append("a tool that opens starts with a get or a node: its first answer is the node now open")
    if isinstance(tool.get("opens"), str) and not (isinstance(first, dict) and first.get("op") in ("get", "node", "edit")):
        problems.append("a tool that opens a field's node starts with a get, a node or an edit: the field is read from its first answer")
    if tool.get("lease") == "take" and not (isinstance(first, dict) and first.get("op") == "edit"):
        problems.append("a tool with lease take starts with an edit: the record it edits, at the rev it leaves, is the lease")
    return problems


def get_step_problems(op, step):
    problems = []
    if op == "get" and ("id" in step) == ("key" in step):
        problems.append("a get names id or key, one of them")
    if op == "get_many" and ("ids" in step) == ("keys" in step):
        problems.append("a get_many names ids or keys, one of them")
    if op in ("get", "get_many") and "key" not in step and "keys" not in step and ("of" in step or "space" in step):
        problems.append("%s: of and space say whose key: they go with a key" % op)
    if op == "get_many" and isinstance(step.get("ids"), list) and len(step["ids"]) > tools_reads.GET_MANY_MAX:
        problems.append("a get_many names at most %d nodes" % tools_reads.GET_MANY_MAX)
    if op == "get_many" and isinstance(step.get("keys"), list) and len(step["keys"]) > tools_reads.GET_MANY_MAX:
        problems.append("a get_many names at most %d nodes" % tools_reads.GET_MANY_MAX)
    return problems


def find_step_problems(op, step):
    problems = []
    if op == "find" and isinstance(step.get("lim"), int) and not 1 <= step["lim"] <= tools_reads.FIND_LIM_MAX:
        problems.append("a find's lim is 1 to %d" % tools_reads.FIND_LIM_MAX)
    if op == "find" and isinstance(step.get("where"), dict) and not call_inputs.is_placeholder(step["where"]):
        why = when.check_where(step["where"])
        if why:
            problems.append("a find's where: %s" % why)
    return problems


def connection_step_problems(op, step):
    problems = []
    if op == "connection" and not ("node" in step and (isinstance(step.get("call"), str) or call_inputs.is_placeholder(step.get("call")))):
        problems.append("a connection step names a node and a call (a reader call the door's settings name, or a person's own service's)")
    if op == "connection" and isinstance(step.get("lim"), int) and not 1 <= step["lim"] <= 500:
        problems.append("a connection step's lim is 1 to 500")
    return problems
