"""The stages of a Flow: what the core checks at each write, what the page shows, and a Tool for each move that needs no more than a name."""
from installer.read.values import Call
from installer.to_nodes.field import is_field, field
from installer.to_nodes.names import snake

STAGE = "stage"
SORTS = ("active", "resting", "final")


def stages_of(word): return {name: said for name, said in word.own.items() if isinstance(said, Call) and said.word == "Stage"}


def moves_of(word): return {name: said for name, said in word.own.items() if isinstance(said, Call) and said.word == "Move"}


def starts_of(word): return [name for name, said in stages_of(word).items() if said.named.get("start")] or list(stages_of(word))[:1]


def from_of(move): return move.named["frm"] if isinstance(move.named["frm"], list) else [move.named["frm"]]


def is_free(move):
    """a move that an agent may make by naming the Node: no Tool of its own makes it"""
    return not move.named.get("by")


def tools_of(names):
    """by which names the core knows the Tools of this Package and of those it stands on, with those that Flows make"""
    words = [word for package in names.packages.values() for word in package.words.values()]
    return {snake(word.name) for word in words if word.word == "Tool"} | {tool for word in words if word.word == "Flow" for tool in tools_by_moves(word)}


def tools_by_moves(word): return ["%s_%s" % (snake(name), snake(word.name)) for name, move in moves_of(word).items() if is_free(move)]


def checked(word, names):
    """the Flow, when it holds together"""
    stages, moves = stages_of(word), moves_of(word)
    if not word.text: word.refuse("a Flow says in its text what it is for")
    other = [name for name, said in word.own.items() if name not in stages and name not in moves and not is_field(said)]
    if other: word.refuse("%s is a Stage, a Move or a Field" % ", ".join(other))
    for name, said in stages.items():
        if len(said.given) != 1 or said.given[0] not in SORTS or set(said.named) - {"start"}: word.refuse("%s = Stage(%s, start=True)" % (name, " or ".join(SORTS)))
    tools = {one.name for one in names.package.of("Tool")}
    for name, said in moves.items():
        if said.given or not {"frm", "to"} <= set(said.named) <= {"frm", "to", "by"}: word.refuse("%s = Move(frm=.., to=.., by=..)" % name)
        ends = [*from_of(said), said.named["to"]]
        if not set(ends) <= set(stages): word.refuse("%s goes between %s, and not all of these are stages" % (name, ", ".join(map(str, ends))))
        if said.named["to"] in from_of(said): word.refuse("%s goes nowhere" % name)
        if any(stages[one].given[0] == "final" for one in from_of(said)): word.refuse("%s leaves a final stage" % name)
        if said.named.get("by") and names.package.words.get(word.name) is word and said.named["by"] not in tools:      # a Flow of another Package was asked there
            word.refuse("%s is made by %s, and this Package has no such Tool" % (name, said.named["by"]))
    lost = set(stages) - reached(starts_of(word), moves)
    if lost: word.refuse("no move leads to %s" % ", ".join(sorted(lost)))
    return word


def reached(starts, moves):
    found, more = set(starts), True
    while more:
        new = {said.named["to"] for said in moves.values() if found & set(from_of(said))} - found
        found, more = found | new, bool(new)
    return found


def fields_of(word, names):
    """the fields that a Flow brings to a Kind: where it stands, and its own"""
    brought = {STAGE: {"values": list(stages_of(word)), "required": True}}
    for name, said in word.own.items():
        if not is_field(said): continue
        if name in brought: word.refuse("%s is there already, by the Flow itself" % name)
        brought[name] = field(said, names)
    return brought


def for_the_core(word):
    """`to`: for each stage, those one may come from"""
    to = {}
    for said in moves_of(word).values(): to.setdefault(said.named["to"], set()).update(from_of(said))
    return {"field": STAGE, "start": starts_of(word), "to": {stage: sorted(before) for stage, before in to.items()}}


def for_the_page(word):
    """the page draws the stages, in this order, and by their sort"""
    return {"field": STAGE, "stages": {name: {"kind": said.given[0]} for name, said in stages_of(word).items()}}


# ---- A Tool for each free move

def move_tools(word, kind, fields):
    """`says_next`: a Kind with a field `next` says at each move what comes next"""
    says_next = "next" in fields
    return [move_tool(word, kind, name, said, says_next) for name, said in moves_of(word).items() if is_free(said)]


def move_tool(word, kind, name, move, says_next):
    get = lambda path: {"op": "get", "args": [path]}
    before, after = from_of(move), move.named["to"]
    inputs = {"record": {"type": "string", "description": "the id of the %s" % kind}}
    fields, moved = {STAGE: after}, {"kind": "moved", "move": name, "to": after}
    if says_next:
        inputs["next"] = {"type": "string", "maxLength": 200, "description": "what comes next, or what was done"}
        fields["next"] = moved["why"] = get("inputs.next")
    # both are asked in the write itself: a Node of another Kind may have a stage of the same name
    check = [{"that": {"op": "eq", "args": [get("target.kind"), kind]}, "say": "only a %s goes this way" % kind},
             {"that": {"op": "in", "args": [get("target.stage"), before]}, "say": "it is not at %s now" % " or ".join(before)}]
    return {"kind": "Tool", "name": "%s_%s" % (snake(name), snake(word.name)),
            "description": "Move a %s from %s to %s%s." % (kind, " or ".join(before), after, ", and say what comes next" if says_next else ""),
            "input_schema": {"type": "object", "properties": inputs, "required": sorted(inputs), "additionalProperties": False},
            "steps": [{"op": "edit", "node": get("inputs.record"), "fields": fields, "check": check},
                      {"op": "add_fact", "node": get("inputs.record"), "body": moved}]}
