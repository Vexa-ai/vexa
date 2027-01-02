"""Does a Tool fit: by the Kind and the state of the open Node, and by what the caller may do with it."""

from core.api.language.condition import holds
from core.api.language.value import paths_of

ANY_KIND = "Node"   # `on: "Node"`: whatever is open


def why_not(tool, node, now):
    """* Why it does not fit, in a sentence, or None when it does. What cannot be told for sure does not fit. Without `on` it is for no open Node, and always
    fits: one that reads what is open without saying so is refused when it is written. tool: the text of a Tool. node: session.OpenNode, or None."""
    on = tool.get("on")
    if on is None:
        return None
    if node is None:
        return "It is for a %s, and none is open." % on
    if on not in (ANY_KIND, node.kind):
        return "It is for a %s, and a %s is open." % (on, node.kind)
    if tool.get("needs_change") and not node.may_change:
        return "You may see what is open, but not change it."
    if tool.get("when") and not holds(tool["when"], {"record": {**node.body, "facts": node.facts}, "now": now}):
        return "What is open is not at the stage this is for."
    return None


def facts_read(tool):
    """The kinds of Fact its `when` reads, from `record.facts.<kind>.<field>`."""
    paths = [path.split(".") for path in paths_of(tool.get("when") or {})]
    return {path[2] for path in paths if path[:2] == ["record", "facts"] and len(path) > 3}


def unlike_open(tool, node, inputs, others):
    """What is wrong with the inputs that must name another Node of the Kind that is open: [{name, why}]. others: {id: its Kind}, of those the caller sees."""
    wrong = []
    for name in tool.get("like_open") or ():
        if name not in inputs:
            continue
        named = str(inputs[name]).lower()
        if named == node.id:
            wrong.append({"name": name, "why": "is the one that is open, not another"})
        elif others.get(named) != node.kind:
            wrong.append({"name": name, "why": "is no %s that you see" % node.kind})
    return wrong
