"""toolsession_problems.py · what is wrong with a declared tool's offer fields and read steps, in plain words (the pieces of toolsession.problems_in_tool). Every toolsession global is read as toolsession.NAME at call time, because the offline checks reassign them."""
import toolsession


def offer_fields(tool, on):
    problems = []
    if on is not None and not (isinstance(on, str) and 0 < len(on) <= 100):
        problems.append("on is a kind name")
    if "needs_change" in tool and not isinstance(tool["needs_change"], bool):
        problems.append("needs_change is true or false")
    opens = tool.get("opens")
    if "opens" in tool and not (isinstance(opens, bool) or (isinstance(opens, str) and toolsession.OPENS_FIELD.match(opens))):
        problems.append("opens is true or false, or the name of a field of the first answer's record")
    if tool.get("lease") is not None and tool["lease"] not in toolsession.LEASES:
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
    if op == "get_many" and isinstance(step.get("ids"), list) and len(step["ids"]) > toolsession.GET_MANY_MAX:
        problems.append("a get_many names at most %d nodes" % toolsession.GET_MANY_MAX)
    if op == "get_many" and isinstance(step.get("keys"), list) and len(step["keys"]) > toolsession.GET_MANY_MAX:
        problems.append("a get_many names at most %d nodes" % toolsession.GET_MANY_MAX)
    return problems


def find_step_problems(op, step):
    problems = []
    if op == "find" and isinstance(step.get("lim"), int) and not 1 <= step["lim"] <= toolsession.FIND_LIM_MAX:
        problems.append("a find's lim is 1 to %d" % toolsession.FIND_LIM_MAX)
    if op == "find" and isinstance(step.get("where"), dict) and not toolsession.is_placeholder(step["where"]):
        why = toolsession.automations.check_where(step["where"])
        if why:
            problems.append("a find's where: %s" % why)
    return problems


def connection_step_problems(op, step):
    problems = []
    if op == "connection" and not ("node" in step and (isinstance(step.get("call"), str) or toolsession.is_placeholder(step.get("call")))):
        problems.append("a connection step names a node and a call (a reader call the door's settings name, or a person's own service's)")
    if op == "connection" and isinstance(step.get("lim"), int) and not 1 <= step["lim"] <= 500:
        problems.append("a connection step's lim is 1 to 500")
    return problems
