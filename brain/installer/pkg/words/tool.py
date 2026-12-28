"""How a package's tools become the Tool nodes the core's MCP endpoint offers to agents.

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
key (core/sql/records/keys.sql core_node_key), so each person has one, and a second call finds it there and applies nothing
(core/api/records/operations.py op_node: Existing, the whole call rolled back, the existing node answered). The key is the tool's own,
tool:<this Tool's id>:<own_key> (the core's core/api/tools/call.py step_limits); the install fills the id (@seed{tool:<pkg>/<tool>}).
No space is ever named: a key in any other space (a group's, one the package or the caller picks) is refused here.

A record the person can take back, and give again (shared/contracts/language.v2: existing, $account, $open):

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
other tool and no automation or mapping of any package creates, edits, ends or unends one (words/written_by.py).
"""
import ast
import re
from dataclasses import dataclass, field

from pkg import contract_path
from pkg.read import Refused, call_parts, is_docstring, literal, now_value
from pkg.words.tool_steps import Step, key_path, read_key, read_steps, read_own_key, read_step_shape, read_step, translate, READ_STEPS, ALONE_STEPS, WRITE_STEPS, OWN_KEY, _KEY_PATH, KEY_WORDS, FIELD, FIELD_NAME, OPEN_RECORD_ID   # cut into tool_steps.py


def read_tool_class(classdef, word, package, where):
    package.tools[classdef.name] = read_tool(classdef, where)


@dataclass
class Input:
    name: str
    is_ref: bool              # True: the id of a record (Ref); False: a value (Field)
    ref_type: str | None      # for a Ref: the Type it points at
    spec: dict                # max, values, many, shape, required, note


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


OPEN_RECORD_REV = {"$open": "rev"}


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
        _, _, spec = call_parts(value, where)
        return Input(name=name, is_ref=False, ref_type=None, spec=spec)
    if marker == "Ref" and len(value.args) == 1 and isinstance(value.args[0], ast.Name):
        spec = {k.arg: literal(k.value, where) for k in value.keywords}
        return Input(name=name, is_ref=True, ref_type=value.args[0].id, spec=spec)     # Ref(it): another record of the open one's Type
    raise Refused("%s: %s: an input is Field(...) or Ref(<Type>, ...)" % (where, name))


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
        "value": literal(condition.comparators[0], where),
    }


def path_on_open_record(node, where):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    if not (isinstance(node, ast.Name) and node.id == "it" and parts):
        raise Refused(where + ": a condition reads the open record: it.<field>")
    return ".".join(["record"] + parts)


def made_here(calls):
    """an edit on a record this same call made (its node step's "as") is at a revision known when the tool is written: a node
    is made at rev 1 and each edit adds one (core/api/records/operations.py op_node, op_edit). So it takes that revision, never an input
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


def checked_set(sets, expect=None, where="a tool"):
    """an edit's set, with each field of expect checked by the core as it writes: a patch entry {path, is} is refused (409) unless
    the field now equals the expected value exactly (core/api/records/operations.py apply_entry), then a set entry writes the value. Never
    {path, old, new}: that only finds old once somewhere in the text, so a part of a section, "v1" in "v12" or a stage name inside
    another passed and the set then wrote over the whole field. So a move from a stage is refused on a record in another stage,
    whatever its Kind's mode.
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
