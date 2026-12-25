"""A Flow: the stages a record moves through, who may move it, and what each move needs.

A Flow is a class of Stage, Move and Field lines (sdk.Flow). A Type is put on one with `flow = <the Flow>`; its records then
carry the stage in the field `stage`, may carry a `due`, and carry the fields the Flow adds. What the core checks on every write
is compiled onto the Type's kind.v1 Kind/2 declaration: `moves {field, start, to}`. What kind.v1 cannot check (who may make a
move, the act it needs, in which stages a field may be edited, stall hours) rides on that declaration as data, under `base`.

Each move that needs no act becomes a tool, offered only on a record of the Type in one of the move's starting stages, and only
to its actor: whoever may change the record (`record.can_change`, as get_node answers it). The core refuses its edit on a record
of another kind. A move that needs an act gets no
tool: an act is approved by a person's press (the core's confirm record), never made by an agent.

    read_flow(classdef, where) -> FlowSpec          from package.py's syntax tree
    flow_fields(flow) -> {field: spec}              the fields a Type on the Flow carries
    moves_of(flow) -> kind.v1 moves                 {field, start, to}
    move_tools(flow, type_name, flow_name) -> [Tool node body]
"""
import ast
from dataclasses import dataclass, field

from pkg.read import Refused, call_parts, is_docstring, literal
from .names import snake
from .tool import FIELD, checked_set


def read_flow_class(classdef, word, package, where):
    package.flows[classdef.name] = read_flow(classdef, where)


STAGE_FIELD = "stage"            # where a record on a Flow keeps its stage: one name, so a Board or a Tally reads any Flow
DUE_FIELD = "due"                # when a record on a Flow is due: a time, RFC 3339
DUE = {"max": 40, "note": "when it is due, RFC 3339"}
KINDS = ("active", "resting", "final")
OWN = {STAGE_FIELD, DUE_FIELD}   # a Flow adds no field of these names: they are Base's


@dataclass
class FlowSpec:
    name: str
    doc: str = ""
    stages: dict = field(default_factory=dict)     # name -> {"kind", "start"?, "stall"?}, in written order
    moves: dict = field(default_factory=dict)      # name -> {"from": [...], "to", "who"?, "act"?}
    fields: dict = field(default_factory=dict)     # name -> (Field keywords, edit stages or None)


def read_flow(classdef, where):
    flow = FlowSpec(classdef.name)
    names = set()
    for line in classdef.body:
        line_where = "%s line %d" % (where, line.lineno)
        if is_docstring(line):
            flow.doc = " ".join(line.value.value.split())
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(line_where + ": a Flow holds a docstring and Stage, Move and Field lines")
        name, value = line.targets[0].id, line.value
        if name in names:
            raise Refused("%s: %s named twice in one Flow" % (line_where, name))
        names.add(name)
        word = getattr(getattr(value, "func", None), "id", None)
        if word == "Stage":
            flow.stages[name] = read_stage(value, line_where)
        elif word == "Move":
            flow.moves[name] = read_move(value, line_where)
        elif word == "Field":
            _, args, keywords = call_parts(value, line_where)
            if args:
                raise Refused(line_where + ": a Flow's field is named by its line")
            edit = keywords.pop("edit", None)
            flow.fields[name] = (keywords, edit)
        else:
            raise Refused("%s: %s: a Flow line is Stage(...), Move(...) or Field(...)" % (line_where, name))
    check_flow(flow, where)
    return flow


def read_stage(call, where):
    if len(call.args) != 1:
        raise Refused(where + ': Stage("active" | "resting" | "final", ...)')
    kind = literal(call.args[0], where)
    if kind not in KINDS:
        raise Refused("%s: a stage is %s" % (where, ", ".join(KINDS)))
    stage = {"kind": kind}
    for keyword in call.keywords:
        value = literal(keyword.value, where)
        if keyword.arg == "start" and value is True:
            stage["start"] = True
        elif keyword.arg == "stall":
            if kind != "active":
                raise Refused(where + ": stall hours are for an active stage only: a resting or final stage never waits")
            if not (isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 8760):
                raise Refused(where + ": stall is a whole number of hours, 1 to 8760")
            stage["stall"] = value
        else:
            raise Refused(where + ": Stage takes start=True and stall=<hours>")
    return stage


def read_move(call, where):
    if call.args:
        raise Refused(where + ": Move(frm=..., to=..., who=..., act=..., lease=..., by=...)")
    move = {}
    for keyword in call.keywords:
        if keyword.arg == "frm":
            frm = literal(keyword.value, where)
            move["from"] = [frm] if isinstance(frm, str) else frm
        elif keyword.arg == "to":
            move["to"] = literal(keyword.value, where)
        elif keyword.arg in ("who", "act"):
            if not isinstance(keyword.value, ast.Name):
                raise Refused("%s: %s names a class Base declares" % (where, keyword.arg))
            move["_" + keyword.arg] = keyword.value.id
        elif keyword.arg == "lease":    # R2 (core step 56): take: the session's writes carry this record as their cause until an end
            lease = literal(keyword.value, where)
            if lease not in ("take", "end"):
                raise Refused(where + ": lease is \"take\" (the move's record is the session's lease) or \"end\"")
            move["lease"] = lease
        elif keyword.arg == "by":       # the one Tool of the package that makes this move (with what it needs): no generic move tool
            by = literal(keyword.value, where)
            if not (isinstance(by, str) and by[:1].isupper() and by.isidentifier()):
                raise Refused(where + ": by names a Tool class of the package, as text")
            move["by"] = by
        else:
            raise Refused(where + ": Move takes frm, to, who, act, lease and by")
    if "from" not in move or "to" not in move:
        raise Refused(where + ": a Move names frm and to")
    if not (isinstance(move["from"], list) and move["from"] and all(isinstance(s, str) for s in move["from"])):
        raise Refused(where + ": frm is a stage or a list of stages")
    return move


def check_flow(flow, where):
    if not flow.doc:
        raise Refused(where + ": a Flow needs a docstring")
    if not flow.stages:
        raise Refused(where + ": a Flow has stages")
    if not any(s["kind"] == "final" for s in flow.stages.values()):
        raise Refused(where + ": a Flow has a final stage")
    for name, move in flow.moves.items():
        for stage in move["from"] + [move["to"]]:
            if stage not in flow.stages:
                raise Refused("%s: move %s names %s, which is no stage of %s" % (where, name, stage, flow.name))
        if move["to"] in move["from"]:
            raise Refused("%s: move %s goes nowhere" % (where, name))
        if any(flow.stages[s]["kind"] == "final" for s in move["from"]):
            raise Refused("%s: move %s leaves a final stage" % (where, name))
    for name, (keywords, edit) in flow.fields.items():
        if name in OWN:
            raise Refused("%s: %s is Base's on every Flow; a Flow adds other fields" % (where, name))
        if edit is not None and not (isinstance(edit, list) and edit and all(s in flow.stages for s in edit)):
            raise Refused("%s: field %s: edit lists stages of %s" % (where, name, flow.name))
    reached = set(starts(flow))
    for _ in flow.stages:
        reached |= {m["to"] for m in flow.moves.values() if set(m["from"]) & reached}
    lost = [s for s in flow.stages if s not in reached]
    if lost:
        raise Refused("%s: no move reaches %s" % (where, ", ".join(lost)))


def starts(flow):
    """the stages a record is made in: those marked start, or the first stage"""
    marked = [name for name, s in flow.stages.items() if s.get("start")]
    return marked or [next(iter(flow.stages))]


def flow_fields(flow):
    """the fields a Type on this Flow carries: its stage, its due, and the Flow's own fields, less text=, which
    only the schema checks read"""
    fields = {STAGE_FIELD: {"values": list(flow.stages), "required": True}, DUE_FIELD: dict(DUE)}
    for name, (keywords, _) in flow.fields.items():
        fields[name] = {word: value for word, value in keywords.items() if word != "text"}
    return fields


def moves_of(flow):
    """kind.v1 moves: a record is made in a start stage; a move to S is allowed from each stage some move names. A move that
    needs an act is left out: Kind/2 cannot ask for its approval (core gaps G6, G29), so until it can, nobody may make it"""
    to = {}
    for move in flow.moves.values():
        if "_act" in move:
            continue
        to.setdefault(move["to"], [])
        to[move["to"]] += [s for s in move["from"] if s not in to[move["to"]]]
    return {"field": STAGE_FIELD, "start": starts(flow), "to": to}


def flow_data(flow, resolve):
    """what kind.v1 does not check, kept as data on the declaration: each stage's kind and stall hours, each move's who and
    act, and the stages each field may be edited in. resolve(word, name) -> the Base class's compiled value."""
    moves = {}
    for name, move in flow.moves.items():
        out = {"from": move["from"], "to": move["to"]}
        if "_who" in move:
            out["who"] = resolve("who", move["_who"])
        if "_act" in move:
            out["act"] = resolve("act", move["_act"])
            out["approval"] = "confirm"            # the core's confirm record: a person's press, bound to the revision and its sha256
        if "by" in move:
            out["by"] = move["by"]                 # made by that declared Tool: no generic tool (the core's stage check does not know who writes)
        moves[name] = out
    data = {"name": flow.name, "field": STAGE_FIELD, "stages": flow.stages, "moves": moves}
    edit = {name: e for name, (_, e) in flow.fields.items() if e is not None}
    if edit:
        data["edit"] = edit
    return data


def move_tools(flow, type_name, flow_data_, says_next=False):
    """one tool per move that needs no act: on a record of the Type in one of the move's starting stages (checked as it writes), it sets the stage and
    adds a "moved" fact (move, to, and why when the record says what comes next), so every record keeps its own history"""
    tools = []
    for name, move in flow_data_["moves"].items():
        if "act" in move:
            continue                                        # an act is a person's approval: no agent makes it
        if "by" in move:
            continue                                        # its own declared Tool makes it, with what it needs
        stages = " or ".join(move["from"])
        props = {"record": {"type": "string", "format": "uuid", "description": "the id of the %s" % type_name},
                 "rev": {"type": "integer", "description": "its rev, as get_node answers it"}}
        sets = {STAGE_FIELD: move["to"]}
        if says_next:                                       # a record that says what comes next says it on every move
            props["next"] = {"type": "string", "maxLength": 200, "description": "what comes next, or what was done"}
            sets["next"] = {"$in": "next"}
        # the stage it moves from, checked by the core as it writes: one stage is named; of several, the agent says which it
        # read (from). A stage that occurs inside another stage's name cannot be checked so (the core counts text): left to Kind/2
        others = [t for t in flow.stages]
        checkable = all(sum(s in t for t in others) == 1 for s in move["from"])
        expect = None
        if checkable and len(move["from"]) == 1:
            expect = {STAGE_FIELD: move["from"][0]}
        elif checkable:
            props["from"] = {"type": "string", "enum": list(move["from"]), "description": "the stage it is in now, as you read it"}
            expect = {STAGE_FIELD: {"$in": "from"}}
        edit = dict({"op": "edit", "id": {"$in": "record"}, "rev": {"$in": "rev"}}, **checked_set(sets, expect))
        # its kind, checked by the core as it writes, whatever the Kind's mode: a record of another kind in a stage of the same name stays
        edit["patch"] = [{"check": {"op": "eq", "args": [{FIELD: "kind"}, type_name]},
                          "say": "only a record of kind %s moves through %s" % (type_name, flow.name)}] + edit.get("patch", [])
        moved = {"kind": "moved", "move": name, "to": move["to"]}
        if says_next:
            moved["why"] = {"$in": "next"}
        tools.append({
            "kind": "Tool", "name": "%s_%s" % (snake(name), snake(flow.name)),
            "description": "Move a %s from %s to %s: name it and the rev you read%s." % (
                type_name, stages, move["to"], ", and say what comes next" if says_next else ""),
            "input_schema": {"type": "object", "properties": props, "required": sorted(props),
                             "additionalProperties": False},
            "calls": [edit,
                      {"op": "fact", "node": {"$in": "record"}, "body": moved, "source": "tool:%s_%s" % (snake(name), snake(flow.name))}],
            # the move's own fact: the record's history of moves, read by a View as facts(it, "moved"), time from the fact
            # no "on": the core ties a tool with "on" to the open record, and such a tool is held (G20). The record is named by
            # id; the core checks the caller may change it, the patch checks its kind and its stage (so a record of another kind,
            # or in another stage, is refused in any Kind mode), and a Kind/2 in refuse mode checks the move too
        })
        if flow.moves[name].get("lease"):    # its first call is the edit of the record moved: on take, that record at the rev it leaves is the lease
            tools[-1]["lease"] = flow.moves[name]["lease"]
    return tools
