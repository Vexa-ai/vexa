"""An Automation: what a Package does by itself. All of one Package act as one Account, made with it and named after it, so adding or renaming
one keeps the Rights it was given."""
from installer.read.values import Call
from installer.to_nodes.check import checked
from installer.to_nodes.connection import refuse_unheard
from installer.to_nodes.kind import has_all_fields
from installer.to_nodes.names import SETUP, node
from installer.to_nodes.step import Language
from installer.to_nodes.trigger import trigger


def automations(names):
    """[(the name of its Node, its body)]"""
    return [(names.node_name(names.name_of(word), word.where), automation_body(word, names)) for word in names.package.of("Automation")]


def automation_body(word, names):
    said, language = word.said, Language(names)
    missing = [line for line in ("scope", "trigger", "steps") if said.get(line) is None]
    if missing or not word.text: word.refuse("an Automation says %s" % ", ".join(missing or ["in its text what it is called"]))
    if not isinstance(said["steps"], list): word.refuse("steps = [do.<step>(..), ..]")
    if not isinstance(said.get("on_fail") or [], list): word.refuse("on_fail = [do.<step>(..), ..]")
    for step in said["steps"] + (said.get("on_fail") or []):
        if not isinstance(step, Call): word.refuse("a Step is do.<step>(..)")
        if step.word == "do.make": has_all_fields(step.named.get("body"), names, word)
    body = {"kind": "Automation", "name": word.text, "run_as": names.runs_as, "scope": language.value(said["scope"], word.where),
            "trigger": trigger(said["trigger"], language, word.where), "steps": language.steps(said["steps"], word.where)}
    if said.get("when") is not None: body["when"] = language.condition(said["when"], word.where)
    if said.get("on_fail"): body["on_fail"] = language.steps(said["on_fail"], word.where)
    refuse_unheard(body, names, word)
    return checked(body, word)


# ---- The Nodes

def automation_nodes(names, bodies):
    out = [node(name, body, inside=[SETUP], links=group_of(word, names)) for word, (name, body) in zip(names.package.of("Automation"), bodies, strict=True)]
    return [acting_as(names)] + out if out else []


def group_of(word, names):
    """-> the link by which it lies in one Group of its Package, where it then works (core/sql/work/README.md)"""
    group = word.said.get("lies_in")
    if group is None: return []
    if names.word(group, word.where, "Group").name not in {own.name for own in names.package.of("Group")} or group.package != names.package.name:
        word.refuse("lies_in is a Group that this Package brings")
    return [("lies_in", names.mark(group, word.where))]


def acting_as(names):
    """The Account they act as"""
    own = names.package.short
    return node("automation-identity:@seed:automations:" + own, {"kind": "Identity", "name": names.package.name + " automations", "automation": "@seed:automations:" + own}, inside=[SETUP])
