"""A Tool: what an agent or a person can do, offered to them by its name."""
from installer.read.values import Path
from installer.to_nodes.check import checked, refuse_what_never_fits
from installer.to_nodes.field import field, fields_only, for_who_fills_in, kind_named, type_of
from installer.to_nodes.kind import required_in
from installer.to_nodes.names import SETUP, node, snake
from installer.to_nodes.step import Language
from installer.to_nodes.tool_steps import by_version_read, changes_the_open_node
from installer.to_nodes.who_writes import refuse_other_hands


def tool_nodes(names, moves):
    """every Tool of the Package. `moves`: those that its Flows make (flow.py)"""
    out, required_of = [], required_in(names)
    for body, word in [(tool_body(word, names), word) for word in names.package.of("Tool")] + moves:
        body = checked(by_version_read(body, word), word, required_of)
        refuse_what_never_fits(body, word)
        out.append(node("tool:%s/%s" % (names.package.short, body["name"]), body, inside=[SETUP]))
    return out


def tool_body(word, names):
    if not word.text: word.refuse("a Tool says in its text what it does: an agent chooses by it")
    said, inputs = word.said, {name: field(one, names) for name, one in fields_only(word)}
    language = Language(names, {name for name, spec in inputs.items() if type_of(spec) == "number"})
    required = [name for name, spec in inputs.items() if spec.get("required")]
    body = {"kind": "Tool", "name": snake(word.name), "description": word.text,
            "input_schema": {"type": "object", "properties": {name: for_who_fills_in(spec) for name, spec in inputs.items()}, "required": required, "additionalProperties": False},
            "steps": language.steps(said.get("steps"), word.where, maybe=set(inputs) - set(required))}
    if said.get("on") is not None: body["on"] = kind_named(said["on"], names, word.where)
    if said.get("when") is not None: body["when"] = language.condition(said["when"], word.where)
    if "on" in body and any(map(changes_the_open_node, body["steps"])): body["needs_change"] = True
    if said.get("opens"): body["opens"] = opened(said["opens"], language, word)
    for line, lease in (("takes", "take"), ("puts_down", "end")):
        if said.get(line):
            if "lease" in body: word.refuse("takes the job and puts it down")
            body["lease"] = lease
    if said.get("confirm"):
        body["confirm"] = True
        refuse_other_hands(body, names, word)
    return body


def opened(said, language, word):
    """True: its first answer is the Node that is then open. Loan.book: the Node that this field of it names"""
    return True if said is True else said.parts[-1] if isinstance(said, Path) else language.value(said, word.where)
