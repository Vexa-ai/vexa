"""Who alone writes the Nodes of a Kind: some Tools of its own Package. And what a Fact of a name holds."""
from core.api.language.step import WRITES_IT
from installer.to_nodes.field import field, fields_only, for_the_core
from installer.to_nodes.names import SETUP, node, snake


def who_writes(word, names):
    """the names of those Tools as the core knows them; None when anybody may who may change the Node"""
    said = word.meta.get("written_by")
    if said is None: return None
    if not isinstance(said, list) or not said: word.refuse("written_by is a list of Tools of this Package")
    tools, said = {one.name for one in names.package.of("Tool")}, [getattr(one, "name", one) for one in said]
    unknown = [str(one) for one in said if one not in tools]           # a name nobody has would open the Kind to whoever takes it later
    if unknown: word.refuse("written_by names %s, and this Package has no such Tool" % ", ".join(unknown))
    return sorted(map(snake, said))


def node_facts(names):
    """a Fact of a name, with what it holds. The Brain only tells it"""
    out = []
    for word in names.package.of("NodeFact"):
        body = {"kind": "NodeFact", "name": snake(word.name), "package": names.package.name,
                "fields": {one: for_the_core(field(said, names)) for one, said in fields_only(word)}}
        if word.text: body["about"] = word.text
        out.append(node("node-fact:%s/%s" % (names.package.short, snake(word.name)), body, inside=[SETUP]))
    return out


def refuse_other_hands(tool, names, word):
    """What only a person confirms is confirmed by nobody while another Tool may write the same: so the Kind says whose hands alone write it"""
    for kind in sorted(kinds_written(tool)):
        of = names.package.words.get(kind)
        if of and of.word == "Kind" and of.meta.get("written_by") is None: word.refuse("only a person confirms it, so %s says written_by" % kind)


def kinds_written(tool):
    """what it changes it was given, and its `on` says of which Kind"""
    steps = [step for step in objects_in(tool["steps"]) if step.get("op") in WRITES_IT]
    said = [step.get("body", {}).get("kind") if step["op"] == "make" else tool.get("on") for step in steps]
    return {kind for kind in said if isinstance(kind, str)}


def objects_in(said):
    if isinstance(said, dict): yield said
    for one in said.values() if isinstance(said, dict) else said if isinstance(said, list) else (): yield from objects_in(one)
