"""pkg.tools · how a package's tools become the Tool nodes the core's MCP endpoint offers to agents.

A tool is a class in a package. Its docstring is what the agent reads; its Field and Ref lines are the arguments the agent sends;
its steps are what it does, as one batch run with the agent's own rights. Three lines say when the agent is offered it: `on` names
the kind of record the agent must have open (`Node`: any record), `when` lists conditions that must hold on that record, and
`refused = "<one plain sentence>"` (at most 120 chars) is what the app shows when the core refuses a press of the tool (409, reason
"refused"): compiled to the Tool node's body.refused; without it the app says its own default.
`opens = True` says the record the tool returns becomes the open one. Whether the tool needs the right to change the open record
is never written by hand: it does when a step writes to the open record.

    class Rebuild(Tool):
        \"\"\"Rebuild the open substrate record as a new record that fits its Type.\"\"\"
        on = Node
        when = [it.facts.substrate.stage == "substrate"]
        opens = True
        body = Field(shape={}, required=True)
        steps = [do.create(as_="new", body=arg.body), do.link(Supersedes, frm="new", to=it)]

Inside a tool, `arg.<name>` is an argument the agent sent and `it` is the open record. The file is read as a syntax tree and never
run. A tool either reads or writes. Grant, sign and erase are never in a tool, so the compiler refuses them here, before the core
would refuse them at run time.

A record the caller keeps once, in the caller's own space:

    class AllowAgent(Tool):
        \"\"\"Let the agent read my calls.\"\"\"
        steps = [do.create(as_="consent", own_key="agent-reads-my-calls", body={"kind": "AgentReadsMyCalls"})]

own_key="<a literal>" makes the create keyed in the CALLER's own key space: the core derives the node's id from the caller and the
key (core/sql/23-own-ids.sql core_node_key), so each person has one, and a second call finds it there and applies nothing
(core/api/server.py op_node: Existing, the whole call rolled back, the existing node answered). The key is the tool's own,
tool:<this Tool's id>:<own_key> (the core's R2, core/api/mcp.py step_limits); the install fills the id (@seed{tool:<pkg>/<tool>}).
No space is ever named: a key in any other space (a group's, one the package or the caller picks) is refused here.

A record the person can take back, and give again (core/contracts/toolstep.v1: existing, $account, $open):

    class AllowAgent(Tool):
        \"\"\"Let the agent read my calls.\"\"\"
        steps = [do.create(as_="consent", own_key="consent", existing="unend", body={"kind": "AgentReadsMyCalls"}),
                 do.link(Filed, frm="consent", to={"$account": "meetings"})]

    class StopAgent(Tool):
        \"\"\"Stop the agent reading my calls.\"\"\"
        on = AgentReadsMyCalls
        steps = [do.end(on=it, reason="revoked")]

existing="unend" (only with own_key): a second press finds the caller's own node, unends it if it was ended, and goes on (the core
answers it found, never 409); the filing link it already has is found too. to={"$account": "<key>"}: the caller's own collection
at that key, only as the destination of a Filed (core `in`) link from a record this tool creates. do.end(on=it) ends the open
record: the tool needs change on it, which the core checks.

The time the call runs, by the server's own clock (never the agent's): now() in a step value is {"now": "time"}, and
now(minutes=N) N whole minutes ahead, {"now": "time", "plus_minutes": N}: do.edit(on=it, set={"snooze_until": now(minutes=30)}).

One record per distinct inputs (core/keyed-create):

    class Enrol(Tool):
        \"\"\"Enrol a person in a campaign's step.\"\"\"
        campaign = Ref(Campaign, required=True)
        step = Field(max=40, required=True)
        person = Ref(Person, required=True)
        steps = [do.create(as_="r", key=keyed(arg.campaign, arg.step, arg.person), body={...})]

key=keyed(arg.a, arg.b, ...) keys the create by those inputs' values: a second call with the same values finds the record made by
the first. key=keyed_by(arg.meeting, "vexa_id") keys it by a field of the record an input names (a Ref): one record per meeting's
vexa_id. Each input named is declared on the Tool and required; keyed_by's is a Ref. The core makes the key; the package names no
space and no prefix. A key is never mixed with own_key, and an Automation keys by copy(...), never keyed().

A Type may say which of its own package's tools alone write its records: Meta written_by = ["AllowAgent", "StopAgent"]. Then no
other tool and no automation or mapping of any package creates, edits, ends or unends one (compiler.py written_by_guard).
"""
import ast
import re
from dataclasses import dataclass, field

from . import livecore
from .load import Refused, call_parts as _call, literal as _lit, now_value


# ── What a tool is, once read ──────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Input:
    name: str
    is_ref: bool              # True: the id of a record (Ref); False: a value (Field)
    ref_type: str | None      # for a Ref: the Type it points at
    spec: dict                # max, values, many, shape, required, note


@dataclass
class Step:
    action: str               # one of READ_STEPS or WRITE_STEPS
    args: dict                # the step's keywords, with arg.x and it already translated
    link_kind: str | None     # for do.link and do.unlink: the LinkKind class named


@dataclass
class ToolSpec:
    class_name: str
    description: str
    inputs: list[Input] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    on: str | None = None     # the kind of record that must be open; None: offered whatever is open
    when: list = field(default_factory=list)
    opens: bool = False
    refused: str | None = None   # the one plain sentence the app shows when the core refuses a press of this tool (reason "refused")


# ── The steps a tool may take, and what each takes ─────────────────────────────────────────────────────────────────────────

READ_STEPS = {
    "whoami": set(),
    "get": {"id", "key", "of", "space", "rev"},          # id, or key (of or space say whose key); rev: the body at that revision
    "get_many": {"ids", "keys", "of", "space"},          # at most 50 (core)
    "find": {"kind", "q", "where", "in_", "lim", "cursor", "order", "desc"},   # lim 1..100 (core); order seq | at | record.<field>, desc False: oldest first
    "search": {"q"},
    "walk": {"node", "kind", "dir", "depth"},
    "count": {"node", "kind", "dir"},
    "stream": {"nodes", "cursor", "wait"},               # the only step of its tool; wait 0..25 s (core)
    "connection": {"node", "call", "pick", "after", "lim", "args"},   # the door's reader call for one node (core: connections.reader_read, 10 Dec);
                                                              # args: a person's own service's (a KeyConnection, 11 Dec)
                                                              # pick a list in the answer, after/lim (1..500) slice it
}
ALONE_STEPS = {"stream"}                                 # a long poll: no other step waits on it
WRITE_STEPS = {
    "create": {"as_", "body", "own_key", "existing", "key"},  # own_key: keyed in the caller's own space; existing="unend": a re-press;
                                                               # key=keyed(arg.x, ...) | keyed_by(arg.r, "<path>"): by inputs (docstring)
    "link": {"frm", "to"},
    "unlink": {"frm", "to"},
    "fact": {"on", "body"},
    "edit": {"on", "set", "expect", "field", "value", "check", "say"},   # expect {field: value}: refused unless the field holds that value
                                                          # now; field=arg.f, value=arg.v: one field the agent names, from a values list;
                                                          # check=<an op tree>, say="<words>": refused with those words unless it is
                                                          # true. A set or expect value, and check, may be an op tree over field("<f>")
                                                          # (the edited record's own field) and arg.x (core/api/toolfield.py)
    "end": {"on", "reason"},                             # on=it: ends the open record (the core checks change on it)
}
NEVER_LINKED_BY_A_TOOL = {"member", "see", "change", "landing", 1, 2, 3, 110}   # rights and landing: a person grants those

OWN_KEY = re.compile(r"[a-z][a-z0-9_-]{0,63}")          # an own_key: one short word, as the core's own keys (core/api/mcp.py OWN_KEY)

# the core's tool session fills a step's clock value (core/now-minutes): until the brain in use runs it (livecore.runs: the pinned
# core holds the marker and the live build contains its commit), a tool with now() is held, never written where {"now": "time"}
# would be stored as data
FILL_NOW = ("api/toolsession.py", "def fill_now(")

_KEY_PATH = []   # keyed_by's path rule, read once from the pinned core's toolstep.v1 (key_path); [None] when it has none


def key_path():
    """keyed_by's path rule: the pattern core/contracts/toolstep.v1/toolstep.schema.json gives a create's key.field.path, read
    from the pinned core (corepath), the one source the core's own toolsession.INPUT_KEY_PATH is compiled from too. None when
    the pinned core's toolstep.v1 has no key of inputs yet (before core/keyed-create): then keyed_by is refused."""
    if not _KEY_PATH:
        import json, os
        from .corepath import core_path; path = core_path("contracts", "toolstep.v1", "toolstep.schema.json")
        pattern = None
        if os.path.exists(path):
            node = json.load(open(path, encoding="utf-8"))
            for step in ("$defs", "create", "then", "properties", "key", "properties", "field", "properties", "path", "pattern"):
                node = node.get(step) if isinstance(node, dict) else None
            pattern = node if isinstance(node, str) else None
        _KEY_PATH.append(re.compile(pattern) if pattern else None)
    return _KEY_PATH[0]


KEY_WORDS = ("keyed", "keyed_by")
# the core runs an edit's computed values (op trees, field("<f>"), check) once it holds core/api/toolfield.py's resolved: until the
# brain in use runs it, a tool with one is held, as one with now() is, so an op tree is not written as data
COMPUTED = ("api/toolfield.py", "def resolved(")
FIELD = "$field"
FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")   # one top-level field (core/api/toolfield.py NAME)
# the text the pinned core's tool session holds once it runs a keyed create (core/keyed-create, toolstep.v1 input_key); until
# then such a tool is held (see held)
KEYED_CORE_MARK = "def is_input_key("

OPEN_RECORD_ID = {"$open": "id"}
OPEN_RECORD_REV = {"$open": "rev"}


# ── Reading a Tool class ───────────────────────────────────────────────────────────────────────────────────────────────────

def read_tool(classdef, where):
    """class X(Tool): ... -> ToolSpec. Refuses anything a tool may not hold."""
    tool = ToolSpec(class_name=classdef.name, description="")

    for line in classdef.body:
        if is_docstring(line):
            tool.description = " ".join(line.value.value.split())
            continue
        if not is_simple_assignment(line):
            raise Refused(where + ": a Tool holds a docstring, on, when, opens, refused, its inputs and steps = [do...]")

        name, value = line.targets[0].id, line.value
        if name == "on":
            tool.on = read_on(value, where)
        elif name == "when":
            tool.when = read_when(value, where)
        elif name == "opens":
            tool.opens = read_opens(value, where)
        elif name == "refused":
            tool.refused = read_refused(value, where)
        elif name == "steps":
            tool.steps = read_steps(value, where)
        else:
            tool.inputs.append(read_input(name, value, where))

    if not tool.description:
        raise Refused(where + ": a Tool needs a docstring: it is what the agent reads")
    if not tool.steps:
        raise Refused(where + ": a Tool needs steps")
    if tool.when and not tool.on:
        raise Refused(where + ": when is checked on the open record, so the tool names one: on = <Type> or Node")
    if any(i.ref_type == "it" for i in tool.inputs) and not tool.on:
        raise Refused(where + ": Ref(it) names a record of the open record's Type, so the tool names one: on = <Type> or Node")
    read_keyed(tool, where)
    return tool


def read_keyed(tool, where):
    """a create's key=keyed(...) | keyed_by(...): each input it names is declared on the Tool and required (a key made from a
    value the call left out would key every such call alike); keyed_by's input is a Ref, the record whose field keys it"""
    inputs = {i.name: i for i in tool.inputs}
    for step in tool.steps:
        key = step.args.get("key") if step.action == "create" else None
        if key is None:
            continue
        names = key.get("args", []) + ([key["field"]["arg"]] if "field" in key else [])
        for name in names:
            if name not in inputs:
                raise Refused("%s: do.create(key=%s(arg.%s)): the Tool declares no input %s" % (where, key_word(key), name, name))
            if not inputs[name].spec.get("required"):
                raise Refused("%s: do.create(key=%s(arg.%s)): %s is keyed on, so it is required=True" % (where, key_word(key), name, name))
        ref = key["field"]["arg"] if "field" in key else None
        if ref and not inputs[ref].is_ref:
            raise Refused("%s: do.create(key=keyed_by(arg.%s, ...)): %s is a Field; keyed_by reads a field of the record a Ref "
                          "names (key=keyed(arg.%s) keys by the value itself)" % (where, ref, ref, ref))


def key_word(key):
    return "keyed" if "args" in key else "keyed_by"   # the word an author wrote for the part named in a refusal


def read_key(node, where):
    """key=keyed(arg.a, arg.b, ...) -> {"args": ["a", "b", ...]}; key=keyed_by(arg.r, "<path>") -> {"field": {"arg": "r", "path":
    "<path>"}}. Anything else as a key is refused: a tool keys a create by its inputs, or in the caller's own space (own_key)"""
    word = getattr(getattr(node, "func", None), "id", None)
    if not (isinstance(node, ast.Call) and word in KEY_WORDS and not node.keywords):
        raise Refused(where + ": a tool keys a create by its inputs, key=keyed(arg.<a>, ...) or key=keyed_by(arg.<a Ref>, \"<field>\"), "
                      "or in the caller's own space, own_key=\"<word>\"; no literal key, no key in a group's or any other space")
    def input_name(n):
        if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "arg":
            return n.attr
        raise Refused("%s: %s(...) names the Tool's inputs: arg.<name>" % (where, word))
    if word == "keyed":
        by = [n for n in node.args if isinstance(n, ast.Call)]
        names = [input_name(n) for n in node.args if not isinstance(n, ast.Call)]
        if len(by) > 1 or (by and getattr(by[0].func, "id", None) != "keyed_by"):
            raise Refused(where + ": keyed(arg.<a>, ..., keyed_by(arg.<a Ref>, \"<field>\")): inputs, and at most one keyed_by")
        if (not names and not by) or len(set(names)) != len(names):
            raise Refused(where + ": keyed(arg.<a>, arg.<b>, ...): one or more inputs, each once")
        return dict({"args": names} if names else {}, **(read_key(by[0], where) if by else {}))
    rule = key_path()
    if rule is None:
        raise Refused(where + ": keyed_by(...) waits for the pinned core's toolstep.v1 key of inputs (core/keyed-create): its "
                      "schema names no field path yet")
    if len(node.args) != 2 or not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
                                   and rule.fullmatch(node.args[1].value)):
        raise Refused(where + ': keyed_by(arg.<a Ref>, "<field>"): the input and one field of the record it names, '
                      "[a-z_][a-z0-9_]* (a.b for a field inside one)")
    return {"field": {"arg": input_name(node.args[0]), "path": node.args[1].value}}


def is_docstring(line):
    return isinstance(line, ast.Expr) and isinstance(line.value, ast.Constant) and isinstance(line.value.value, str)


def is_simple_assignment(line):
    return isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)


def read_on(value, where):
    if not isinstance(value, ast.Name):
        raise Refused(where + ": on = <the Type class itself>, or Node for any record")
    return value.id


def read_opens(value, where):
    if not (isinstance(value, ast.Constant) and value.value is True):
        raise Refused(where + ": opens = True, or leave it out")
    return True


REFUSED_MAX = 120


def read_refused(value, where):
    """refused = "<one plain sentence>": what the app shows a person when the core refuses a press of this tool (409, reason
    "refused"), in place of the core's own developer text, which is the same for every tool. One sentence, at most 120 chars."""
    if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
        raise Refused(where + ": refused = \"<one plain sentence>\", a literal")
    text = " ".join(value.value.split())
    if not text or len(text) > REFUSED_MAX or "\n" in value.value:
        raise Refused(where + ": refused is one plain sentence of 1 to %d chars" % REFUSED_MAX)
    return text


def read_input(name, value, where):
    marker = getattr(getattr(value, "func", None), "id", None)
    if marker == "Field":
        _, _, spec = _call(value, where)
        return Input(name=name, is_ref=False, ref_type=None, spec=spec)
    if marker == "Ref" and len(value.args) == 1 and isinstance(value.args[0], ast.Name):
        spec = {k.arg: _lit(k.value, where) for k in value.keywords}
        return Input(name=name, is_ref=True, ref_type=value.args[0].id, spec=spec)     # Ref(it): another record of the open one's Type
    raise Refused("%s: %s: an input is Field(...) or Ref(<Type>, ...)" % (where, name))


# ── when: conditions on the open record ────────────────────────────────────────────────────────────────────────────────────
# Written on `it`, compiled to the automation grammar the core already checks (automations.holds), where the open record is
# `record`. `it.facts.<kind>.<field>` reads the newest fact of that kind on the record.

COMPARISONS = {ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge"}


def read_when(value, where):
    if not isinstance(value, ast.List) or not value.elts:
        raise Refused(where + ": when = [<condition>, ...]")
    return {"all": [read_condition(c, where) for c in value.elts]}


def read_condition(condition, where):
    is_comparison = isinstance(condition, ast.Compare) and len(condition.ops) == 1
    if not is_comparison or type(condition.ops[0]) not in COMPARISONS:
        raise Refused(where + ": a condition is it.<field> <compared to> <a literal>, e.g. it.state == \"proposed\"")
    return {
        "path": path_on_open_record(condition.left, where),
        "op": COMPARISONS[type(condition.ops[0])],
        "value": _lit(condition.comparators[0], where),
    }


def path_on_open_record(node, where):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    if not (isinstance(node, ast.Name) and node.id == "it" and parts):
        raise Refused(where + ": a condition reads the open record: it.<field>")
    return ".".join(["record"] + parts)


# ── steps ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def read_steps(value, where):
    if not isinstance(value, ast.List):
        raise Refused(where + ": steps = [do.<step>(...), ...]")
    steps = [read_step(call, where) for call in value.elts]

    actions = {step.action for step in steps}
    if actions & READ_STEPS.keys() and actions & WRITE_STEPS.keys():
        raise Refused(where + ": a tool either reads or writes, not both")
    if actions & ALONE_STEPS and len(steps) > 1:
        raise Refused(where + ": do.stream is the only step of its tool: no other read waits on a long poll")
    for step in steps:
        read_step_shape(step, where)
    read_own_key(steps, where)
    return steps


def read_own_key(steps, where):
    """own_key is a literal word, never a value the agent sends; existing is "unend", and only on an own_key create"""
    for step in steps:
        a = step.args
        if step.action == "create" and "own_key" in a and not (isinstance(a["own_key"], str) and OWN_KEY.fullmatch(a["own_key"])):
            raise Refused(where + ": do.create(own_key=...) is a literal word, [a-z][a-z0-9_-]{0,63}: the key is the tool's own, "
                          "never the agent's")
        if step.action == "create" and "existing" in a and (a["existing"] != "unend" or "own_key" not in a):
            raise Refused(where + ": do.create(existing=\"unend\") only, and only with own_key: a re-press of the caller's own record")


def read_step_shape(step, where):
    """what the core checks again when the Tool is written (core/api/toolsession.py read_step_problems), said here first"""
    a = step.args
    if step.action == "get" and ("id" in a) == ("key" in a):
        raise Refused(where + ": do.get(id=...) or do.get(key=...), one of them")
    if step.action == "get_many" and ("ids" in a) == ("keys" in a):
        raise Refused(where + ": do.get_many(ids=...) or do.get_many(keys=...), one of them")
    if step.action in ("get", "get_many") and "key" not in a and "keys" not in a and ("of" in a or "space" in a):
        raise Refused(where + ": of and space say whose key: they go with a key")
    if step.action == "find" and isinstance(a.get("lim"), int) and not 1 <= a["lim"] <= 100:
        raise Refused(where + ": do.find(lim=...) is 1 to 100")
    if step.action == "stream" and isinstance(a.get("wait"), (int, float)) and not 0 <= a["wait"] <= 25:
        raise Refused(where + ": do.stream(wait=...) is 0 to 25 seconds")


def read_step(call, where):
    known = READ_STEPS | WRITE_STEPS
    func = getattr(call, "func", None)
    is_do_call = isinstance(call, ast.Call) and isinstance(func, ast.Attribute) and getattr(func.value, "id", None) == "do"
    if not is_do_call or func.attr not in known:
        raise Refused(where + ": a tool step is one of do." + ", do.".join(sorted(known)))

    action = func.attr
    args = {k.arg: read_key(k.value, where) if action == "create" and k.arg == "key" else translate(k.value, where)
            for k in call.keywords}
    if action == "create" and "key" in args and {"own_key", "existing"} & set(args):
        raise Refused(where + ": do.create keys by its inputs (key=keyed(...)) or in the caller's own space (own_key=...), never "
                      "both; existing=\"unend\" goes with own_key only")
    if action == "create" and "space" in args:
        raise Refused(where + ": a tool keys a create only in the caller's own space: do.create(as_=..., own_key=\"<word>\", "
                      "body=...); no key in a group's or any other space, and no space the package or the agent names")
    if set(args) - known[action]:
        raise Refused("%s: do.%s takes %s" % (where, action, ", ".join(sorted(known[action])) or "nothing"))

    link_kind = None
    if action in ("link", "unlink"):
        if len(call.args) != 1 or not isinstance(call.args[0], ast.Name):
            raise Refused("%s: do.%s(<a LinkKind class>, frm=..., to=...)" % (where, action))
        link_kind = call.args[0].id
    elif call.args:
        raise Refused("%s: do.%s takes keywords only" % (where, action))

    if action == "end" and args.get("on") != OPEN_RECORD_ID:
        raise Refused(where + ": do.end ends the open record: do.end(on=it, reason=\"...\")")
    if action == "end" and "reason" in args and not (isinstance(args["reason"], str) and OWN_KEY.fullmatch(args["reason"])):
        raise Refused(where + ": do.end(reason=...) is a literal word, [a-z][a-z0-9_-]{0,63}")
    if action == "edit" and args.get("on") != OPEN_RECORD_ID and not (isinstance(args.get("on"), dict) and "$in" in args["on"]) \
            and not isinstance(args.get("on"), str):
        raise Refused(where + ": do.edit changes the open record, a record named by an argument, or one an earlier "
                              "do.create(as_=...) of the same tool made: do.edit(on=arg.x | \"<its as_>\", set={...})")
    return Step(action=action, args=args, link_kind=link_kind)


def translate(node, where):
    """a step's value: arg.x is the argument x, it is the open record's id, and everything else is a literal"""
    if isinstance(node, ast.Attribute) and getattr(node.value, "id", None) == "arg":
        return {"$in": node.attr}
    if isinstance(node, ast.Name) and node.id == "it":
        return OPEN_RECORD_ID
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "now":     # the server's clock: now(), now(minutes=N)
        return now_value(node, where, units=("minutes",))
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "field":   # the edited record's own field: field("text")
        if len(node.args) != 1 or node.keywords or not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                                                         and FIELD_NAME.fullmatch(node.args[0].value)):
            raise Refused(where + ": field(\"<a field of the record the edit changes>\"): one literal name, no path or link")
        return {FIELD: node.args[0].value}
    if isinstance(node, ast.Dict):
        return {_lit(k, where): translate(v, where) for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.List, ast.Tuple)):
        return [translate(v, where) for v in node.elts]
    return _lit(node, where)


# ── The Tool node the core serves ──────────────────────────────────────────────────────────────────────────────────────────

def made_here(calls):
    """an edit on a record this same call made (its node step's "as") is at a revision known when the tool is written: a node
    is made at rev 1 and each edit adds one (core/api/server.py op_node, op_edit). So it takes that revision, never an input
    (an agent cannot read a record before the call that makes it): a record made and moved through its Flow in one batch"""
    revs = {}
    for c in calls:
        if c["op"] == "node" and isinstance(c.get("as"), str):
            if "key" in c or "own_key" in c or "existing" in c:      # a keyed node may be there already, at a revision past 1
                revs[c["as"]] = None
                continue
            revs[c["as"]] = 1
        elif c["op"] == "edit" and isinstance(c.get("id"), str):
            if c["id"] not in revs:
                raise Refused("do.edit(on=%r): no earlier do.create(as_=%r) in this tool" % (c["id"], c["id"]))
            if revs[c["id"]] is None:
                raise Refused("do.edit(on=%r): its do.create is keyed (key, own_key or existing), so the record may be there already "
                              "at a revision past 1: edit it through an argument's rev instead" % c["id"])
            c["rev"] = revs[c["id"]]
            revs[c["id"]] += 1


def tool_node(tool, where, find_type, find_link_code, seed_key=None):
    """ToolSpec -> the Tool node body. find_type(name) gives the kind a Type class stands for; find_link_code(name) gives a
    LinkKind class's code, or None when the name is no LinkKind. seed_key: the key the install writes this Tool at
    (tool:<pkg>/<name>), which an own_key create names for the core's tool:<this Tool's id>: prefix."""
    schema = input_schema(tool.inputs, find_type)
    calls = [call for step in tool.steps for call in calls_of(step, tool, where, find_link_code)]
    for call in calls:
        if call["op"] == "node" and "own_key" in call:
            if not seed_key:
                raise Refused(where + ": do.create(own_key=...) needs the Tool's own key (tool:<pkg>/<name>), which the package gives")
            call["key"] = own_tool_key(seed_key, call.pop("own_key"))
    made_here(calls)
    # two records edited in one call are at two revisions: each edit takes its own, <the record's input>_rev (edit_brief could never save, its one rev held against both)
    by_id = [c for c in calls if c["op"] == "edit" and c.get("rev") == {"$in": "rev"}]
    if len({c["id"]["$in"] for c in by_id}) > 1:
        for c in by_id:
            record = c["id"]["$in"]
            if record + "_rev" in {i.name for i in tool.inputs}:
                raise Refused("%s: %s_rev is the name of the revision of the record %s: name that input otherwise" % (where, record, record))
            c["rev"] = {"$in": record + "_rev"}
            schema["properties"][record + "_rev"] = {"type": "integer", "description": "the rev of the record in %s, as get_node answers it" % record}
            schema["required"] = sorted(set(schema.get("required", [])) | {record + "_rev"})
    elif by_id:                                         # an edit by id names the revision it read
        schema["properties"]["rev"] = {"type": "integer", "description": "the record's rev, as get_node answers it"}
        schema["required"] = sorted(set(schema.get("required", [])) | {"rev"})

    refused = refused_calls(calls, set(schema["properties"]), schema.get("required", []))
    for call in calls:                                  # a field the agent names is one of a list, never kind
        for entry in call.get("patch", []) if call["op"] == "edit" else []:
            if "path" not in entry:                     # a check {check, say}: it names no field
                continue
            named = entry["path"][0]
            if isinstance(named, dict) and "$in" in named:
                listed = schema["properties"].get(named["$in"], {}).get("enum")
                if not listed or "kind" in listed:
                    refused.append("do.edit(field=arg.%s): the input lists the fields it may name (values=[...]), never kind"
                                   % named["$in"])
    if refused:
        raise Refused("%s: a tool step may not do this: %s" % (where, "; ".join(refused)))

    body = {"kind": "Tool", "name": snake(tool.class_name), "description": tool.description,
            "input_schema": schema, "calls": calls}
    if tool.on:
        body["on"] = "Node" if tool.on == "Node" else find_type(tool.on)
    if tool.when:
        body["when"] = tool.when
    if writes_to_open_record(calls):
        body["needs_change"] = True
    if tool.opens:
        body["opens"] = True
    if tool.refused:
        body["refused"] = tool.refused       # the app's words for a refused press (Tool node body.refused); the core reads none of it
    like_open = [i.name for i in tool.inputs if i.ref_type == "it"]
    if like_open:
        body["like_open"] = like_open        # each names a record of the open record's Type, never the open record itself
    return body


# ── What the core cannot run yet: held ─────────────────────────────────────────────────────────────────────────────────────
# A tool is declared in its package and carried in the release, but the install writes no Tool node for it while the core's
# MCP endpoint would offer it and could not run it as declared (core gap G20): it reads no on, when, opens or like_open, fills only
# $in, never $open, and offers its own generic tool in place of a declared one of the same name.

WRITE_OPS = {"node", "edit", "link", "unlink", "fact", "end"}       # the ops of the core's write() a tool uses (core/api/server.py OPS)
_GENERIC = []


def generic_names():
    """the core's own MCP tool names (core/api/mcp.py GENERIC), read from its source: a declared tool never shadows one"""
    if not _GENERIC:
        import os
        from .corepath import core_path
        path = core_path("api", "mcp.py")                                   # brain/core when materialised, else the repo's core/
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "GENERIC" and isinstance(node.value, ast.Dict):
                _GENERIC.extend(k.value for k in node.value.keys)
        offer = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", None) == "MCP_OFFER"]
        if offer:                                     # 7.5: /mcp offers only MCP_OFFER of GENERIC (a declared tool may take any other name)
            _GENERIC[:] = [n for n in _GENERIC if n in set(offer[-1])]
        if not _GENERIC:
            raise Refused("pkg reads the core's generic tool names from core/api/mcp.py GENERIC, and found none")
    return set(_GENERIC)


_CORE_READS = []
_TOOLSESSION = []


def core_has(text):
    """True when the pinned core's tool session (core/api/toolsession.py) holds this text: fill_open (the core fills $open from
    the node open in the caller's MCP session) and LIKE_OPEN_STEP (it checks like_open) are read from its source"""
    if not _TOOLSESSION:
        import os
        from .corepath import core_path; path = core_path("api", "toolsession.py")
        _TOOLSESSION.append(open(path, encoding="utf-8").read() if os.path.exists(path) else "")
    return text in _TOOLSESSION[0]


def core_keys_by_inputs():
    """True when the pinned core runs a create keyed by a tool's inputs (core/keyed-create, toolstep.v1 input_key): its tool
    session (core/api/toolsession.py) holds KEYED_CORE_MARK"""
    return core_has(KEYED_CORE_MARK)


def core_read_ops():
    """the read ops the pinned core runs in a declared tool (core/api/toolsession.py READ_OPS), read from its source"""
    if not _CORE_READS:
        import os
        from .corepath import core_path; path = core_path("api", "toolsession.py")
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "READ_OPS":
                _CORE_READS.extend(ast.literal_eval(node.value))
        if not _CORE_READS:
            raise Refused("pkg reads the core's read ops from core/api/toolsession.py READ_OPS, and found none")
    return set(_CORE_READS)


def new_reads(calls):
    """the read steps that need the core's reads: get_many, find, stream, and get by key or rev"""
    out = []
    for c in calls:
        if c["op"] in ("get_many", "find", "stream") or (c["op"] == "get" and ("key" in c or "rev" in c)):
            out.append(c["op"] + (" by key" if "key" in c else " with rev" if c["op"] == "get" and "rev" in c else ""))
    return out


def held(body, others=()):
    """why the core could not run this Tool node as declared today; [] when it can. others: the package's other Tool bodies,
    each with why it is held, so a tool that makes a record on a Flow is held while every tool that moves that record is"""
    why = []
    if any(True for _ in open_refs(body["calls"])) and not core_has("def fill_open("):
        why.append("it acts on the open record, and the core fills no $open")
    if body["name"] in generic_names():
        why.append("the core offers its own %s in its place" % body["name"])
    core_reads = core_read_ops()
    other = sorted({c["op"] for c in body["calls"]} - WRITE_OPS - set(READ_STEPS))
    if other:
        why.append("%s is no op of the core's write" % ", ".join(other))
    if "get_many" not in core_reads and new_reads(body["calls"]):
        why.append("the running core reads no %s yet (O1/O2)" % ", ".join(new_reads(body["calls"])))
    if any(True for _ in clock_values(body["calls"])) and not livecore.runs(*FILL_NOW):
        why.append("it writes the server's clock (now()), and the brain's core fills no now in a tool step yet (core/now-minutes)%s"
                   % livecore.note())
    if any(c["op"] == "node" and isinstance(c.get("key"), dict) for c in body["calls"]) and not core_keys_by_inputs():
        why.append("the core takes no keyed create yet (core/keyed-create)")
    if computed(body["calls"]) and not livecore.runs(*COMPUTED):
        why.append("it computes an edit's value or check (an op tree, field()), and the brain's core runs none in a tool step yet "
                   "(core/tool-field-ops)%s" % livecore.note())
    if body.get("like_open"):                         # the core has it (LIKE_OPEN_STEP) but refuses a Tool that says it until
        why.append("the core takes no like_open yet")  # every replica runs step-51 code (9 Dec: 400 on install)
    why += stranded(body, others)
    return why


def stranded(body, others):
    """A record on a Flow that no offered tool moves on would wait in its first stage for ever: a Question asked and never
    answered. And the record lands where the caller's defaults put it, which the person it is for may not see (G35). So the tool
    that makes it is held as long as every tool on its kind is."""
    why = []
    for call in body["calls"]:
        made = call.get("body") if call["op"] == "node" else None
        if not isinstance(made, dict) or "stage" not in made or not isinstance(made.get("kind"), str):
            continue
        movers = sorted(other["name"] for other, reasons in others if other.get("on") == made["kind"])
        if movers and all(reasons for other, reasons in others if other.get("on") == made["kind"]):
            why.append("it makes a %s no offered tool moves on (%s held), in the caller's defaults, which the person it is for "
                       "may not see (G35)" % (made["kind"], ", ".join(movers)))
    return why


def clock_values(value):
    """every {"now": "time", ...} in a tool's calls"""
    if isinstance(value, dict):
        if value.get("now") == "time" and set(value) <= {"now", "plus_minutes"}:
            yield value
        else:
            for v in value.values():
                yield from clock_values(v)
    elif isinstance(value, list):
        for v in value:
            yield from clock_values(v)


def open_refs(value):
    if isinstance(value, dict):
        if set(value) == {"$open"}:
            yield value
        else:
            for v in value.values():
                yield from open_refs(v)
    elif isinstance(value, list):
        for v in value:
            yield from open_refs(v)


def input_schema(inputs, find_type):
    properties, required = {}, []
    for item in inputs:
        spec = dict(item.spec)
        if spec.pop("required", False):
            required.append(item.name)
        note = spec.pop("note", None)

        if item.is_ref:
            target = ("another record of the open record's Type" if item.ref_type == "it" else
                      "a record" if item.ref_type == "Node" else "a " + find_type(item.ref_type))
            schema = {"type": "string", "description": note or "the id of " + target}
        elif spec.get("integer"):
            schema = {"type": "integer"}
        elif spec.get("number"):                       # 19 Dec 2026: a JSON number
            schema = {"type": "number"}
        elif spec.get("boolean"):                      # a JSON true or false (units_known, estimate); else a plain input is text
            schema = {"type": "boolean"}
        elif spec.get("many"):
            schema = {"type": "array", "items": {"type": "object"} if "shape" in spec else {"type": "string"}}
        elif "shape" in spec:
            schema = {"type": "object"}
        else:
            schema = {"type": "string"}

        if "values" in spec:
            schema["enum"] = spec["values"]
        if "max" in spec and schema["type"] in ("integer", "number"):
            schema["maximum"] = spec["max"]
        if "min" in spec and schema["type"] in ("integer", "number"):
            schema["minimum"] = spec["min"]
        if "max" in spec and schema["type"] == "string":
            schema["maxLength"] = spec["max"]
        if "pattern" in spec and schema["type"] == "string":
            schema["pattern"] = spec["pattern"]
        if schema["type"] == "array":                   # many=True: max_items bounds the list; max and pattern bound each item
            if "max_items" in spec:
                schema["maxItems"] = spec["max_items"]
            if schema["items"].get("type") == "string":
                if "max" in spec:
                    schema["items"]["maxLength"] = spec["max"]
                if "pattern" in spec:
                    schema["items"]["pattern"] = spec["pattern"]
        if note and "description" not in schema:
            schema["description"] = note
        properties[item.name] = schema
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def calls_of(step, tool, where, find_link_code):
    """one step as the batch ops the core runs: one, or for a LinkKind that compiles to core links (Base's PartOf: in and
    owned_by), one link of each"""
    call = call_of(step, tool, where, find_link_code)
    if call["op"] in ("link", "unlink") and isinstance(call["kind"], list):
        return [dict(call, kind=kind) for kind in call["kind"]]
    return [call]


def call_of(step, tool, where, find_link_code):
    """one step as the batch op the core runs"""
    a = step.args
    if step.action == "whoami":
        return {"op": "whoami"}
    if step.action in READ_STEPS:                       # a read: its keywords as the core's step names them (in_ is in)
        return dict({"op": step.action}, **{("in" if k == "in_" else k): v for k, v in a.items()})
    if step.action == "create":
        own = {"own_key": a["own_key"]} if "own_key" in a else {}     # made the key in tool_node, with the Tool's seed key
        if "key" in a:
            own["key"] = a["key"]                                   # {"args": [...]} | {"field": {"arg", "path"}}: the core makes it
        if "existing" in a:
            own["existing"] = a["existing"]
        return dict({"op": "node", "as": a["as_"], "body": a["body"]}, **own)
    if step.action == "end":
        return dict({"op": "end", "id": OPEN_RECORD_ID}, **({"reason": a["reason"]} if "reason" in a else {}))
    if step.action == "fact":
        return {"op": "fact", "node": a["on"], "body": a["body"], "source": "tool:" + snake(tool.class_name)}
    if step.action == "edit" and "field" in a:
        # one field the agent names: its input lists the fields it may name (values=[...]), which the core checks before it
        # writes (core/api/mcp.py check: enum), so a tool never writes a field its Type does not declare, nor stage or kind
        if set(a) - {"on", "field", "value"} or "value" not in a or not (isinstance(a["field"], dict) and "$in" in a["field"]):
            raise Refused(where + ": do.edit(on=..., field=arg.<a field input with values=[...]>, value=arg.<value>)")
        rev = OPEN_RECORD_REV if a["on"] == OPEN_RECORD_ID else {"$in": "rev"}
        return {"op": "edit", "id": a["on"], "rev": rev, "patch": [{"path": [a["field"]], "set": a["value"]}]}
    if step.action == "edit":
        head = {"op": "edit", "id": a["on"], "rev": OPEN_RECORD_REV if a["on"] == OPEN_RECORD_ID else {"$in": "rev"}}   # rev: as read
        return dict(head, **guarded(checked_set(a["set"], a.get("expect"), where), a, where))
    code = find_link_code(step.link_kind)
    if code is None:
        raise Refused("%s: do.%s(%s): not a LinkKind Base declares" % (where, step.action, step.link_kind))
    if isinstance(a["to"], dict) and "$account" in a["to"]:
        made = [s.args.get("as_") for s in tool.steps if s.action == "create"]
        if not (step.action == "link" and code == ["in"] and set(a["to"]) == {"$account"} and isinstance(a["to"]["$account"], str)
                and OWN_KEY.fullmatch(a["to"]["$account"]) and a["frm"] in made):
            raise Refused(where + ": to={\"$account\": \"<key>\"} is the caller's own collection at that key, only in "
                          "do.link(Filed, frm=<a record this tool creates>, to={\"$account\": \"<key>\"})")
    return {"op": step.action, "src": a["frm"], "dst": a["to"], "kind": code}


def own_tool_key(seed_key, own_key):
    """the key of an own_key create: tool:<this Tool's id>:<own_key>, the only key the core lets a tool step make (core/api/mcp.py
    step_limits, R2/S8), in the caller's own space (no space: core_node_key derives the id from the caller). The install puts the
    Tool's id in for @seed{<its key>} (pkg/install.py resolve)."""
    return "tool:@seed{%s}:%s" % (seed_key, own_key)


def checked_set(sets, expect=None, where="a tool"):
    """an edit's set, with each field of expect checked by the core as it writes: a patch entry {path, is} is refused (409) unless
    the field now equals the expected value exactly (core/api/server.py apply_entry), then a set entry writes the value. Never
    {path, old, new}: that only finds old once somewhere in the text, so a part of a section, "v1" in "v12" or a stage name inside
    another passed and the set then wrote over the whole field. So a move from a stage is refused on a record in another stage,
    or of another kind, whatever its Kind's mode.
    expect {field: value or {"$in": input}} -> {"set": ..., "patch": [...]} for the edit call"""
    if not expect:
        return {"set": sets}
    if not isinstance(expect, dict) or not isinstance(sets, dict) or set(expect) - set(sets):
        raise Refused(where + ": do.edit(expect={field: value}) checks only fields its set writes")
    patch = []
    for f, old in expect.items():
        patch += [{"path": [f], "is": old}, {"path": [f], "set": sets[f]}]
    rest = {f: v for f, v in sets.items() if f not in expect}
    return dict({"patch": patch}, **({"set": rest} if rest else {}))


def guarded(edit, a, where):
    """an edit's check (do.edit(check=<an op tree>, say="<words>")) as its first patch entry {check, say}: the core refuses the edit
    (409 guard_failed, with say) unless it computes true against the record at the revision the edit names (core/api/toolfield.py)"""
    if "say" in a and "check" not in a:
        raise Refused(where + ": do.edit(say=...) words a check: give check=<an op tree> too")
    if "check" not in a:
        return edit
    if not (isinstance(a["check"], dict) and (set(a["check"]) == {"op", "args"} or set(a["check"]) == {FIELD})):
        raise Refused(where + ": do.edit(check=...) is an op tree {\"op\": ..., \"args\": [...]} over field(\"<f>\") and arg.x")
    if "say" in a and not (isinstance(a["say"], str) and 0 < len(a["say"]) <= 200):
        raise Refused(where + ": do.edit(say=...) is a literal of 1 to 200 characters")
    entry = dict({"check": a["check"]}, **({"say": a["say"]} if "say" in a else {}))
    return dict(edit, patch=[entry] + edit.get("patch", []))


def computed(calls):
    """the edit steps with a computed value: an op tree or a field("<f>") as a set or expect value, or a check"""
    def tree(v): return isinstance(v, dict) and (set(v) in ({"op", "args"}, {FIELD}))
    out = []
    for c in calls:
        if c["op"] != "edit":
            continue
        entries = c.get("patch") if isinstance(c.get("patch"), list) else []
        if any(tree(v) for v in (c.get("set") or {}).values()) or any(
                isinstance(e, dict) and ("check" in e or tree(e.get("set")) or tree(e.get("is"))) for e in entries):
            out.append(c)
    return out


def writes_to_open_record(calls):
    """a tool needs the right to change the open record when it edits or ends it, adds a fact to it, or links from it or ends a link
    from it (a link of a package's code needs change on its source, to add and to end: core/sql/06-rules.sql link_rights)"""
    return any((c["op"] in ("edit", "end") and c["id"] == OPEN_RECORD_ID) or (c["op"] == "fact" and c["node"] == OPEN_RECORD_ID)
               or (c["op"] in ("link", "unlink") and c["src"] == OPEN_RECORD_ID) for c in calls)


def refused_calls(calls, input_names, required=None):
    """what the core would refuse in a tool's calls, found now: sign, erase, a link that grants rights, an argument never declared"""
    refused = []
    for i, call in enumerate(calls):
        if call["op"] in ("sign", "erase"):
            refused.append("step %d: %s" % (i, call["op"]))
        if call["op"] == "edit" and ("body" in call or not {"set", "unset", "patch"} & set(call)):
            refused.append("step %d: an edit that replaces the whole body; send set, unset or patch" % i)
        if call["op"] in ("link", "unlink") and call.get("kind") in NEVER_LINKED_BY_A_TOOL:
            refused.append("step %d: a %s link" % (i, call["kind"]))
    refused += ["$in %r names no input" % name for name in arguments_used(calls) if name not in input_names]
    optional = set() if required is None else set(input_names) - set(required)
    # a read tool's step leaves out a whole value that names an optional input the call did not send (core:,
    # toolsession.leave_out_unsent); anywhere else an optional input must be sent
    left_out = {v["$in"] for c in calls if c["op"] in READ_STEPS for v in c.values() if isinstance(v, dict) and set(v) == {"$in"}} \
        if all(c["op"] in READ_STEPS for c in calls) else set()
    refused += ["input %r is filled into a step but not required: the core refuses a call that leaves it out" % name
                for name in sorted((set(arguments_used(calls)) & optional) - left_out)]
    return refused


def arguments_used(value):
    if isinstance(value, dict):
        if set(value) == {"$in"}:
            yield value["$in"]
        else:
            for v in value.values():
                yield from arguments_used(v)
    elif isinstance(value, list):
        for v in value:
            yield from arguments_used(v)


def snake(class_name):
    out = ""
    for i, ch in enumerate(class_name):
        if ch.isupper() and i:
            out += "_"
        out += ch.lower()
    return out
