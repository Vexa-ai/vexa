"""A tool's steps: what each does, read from its class."""

import ast
import re
from dataclasses import dataclass, field
from pkg import contract_path
from pkg.read import Refused, call_parts, is_docstring, literal, now_value


@dataclass
class Step:
    action: str               # one of READ_STEPS or WRITE_STEPS
    args: dict                # the step's keywords, with arg.x and it already translated
    link_kind: str | None     # for do.link and do.unlink: the LinkKind class named


READ_STEPS = {
    "whoami": set(),
    "get": {"id", "key", "of", "space", "rev"},          # id, or key (of or space say whose key); rev: the body at that revision
    "get_many": {"ids", "keys", "of", "space"},          # at most 50 (core)
    "find": {"kind", "q", "where", "in_", "at", "lim", "cursor", "order", "desc"},   # lim 1..100 (core); order seq | at | record.<field>, desc False: oldest first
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
    "link": {"frm", "to", "at"},                         # at=arg.<x>: in which group, when `to` is a Collection with each = True. The brain asks it of every package installed at a group
    "unlink": {"frm", "to"},
    "fact": {"on", "body"},
    "edit": {"on", "set", "expect", "field", "value", "check", "say"},   # expect {field: value}: refused unless the field holds that value
                                                          # now; field=arg.f, value=arg.v: one field the agent names, from a values list;
                                                          # check=<an op tree>, say="<words>": refused with those words unless it is
                                                          # true. A set or expect value, and check, may be an op tree over field("<f>")
                                                          # (the edited record's own field) and arg.x (core/api/language/computed_fields.py)
    "end": {"on", "reason"},                             # on=it: ends the open record (the core checks change on it)
}


OWN_KEY = re.compile(r"[a-z][a-z0-9_-]{0,63}")          # an own_key: one short word, as the core's own keys (core/api/tools/call.py OWN_KEY)


_KEY_PATH = []   # keyed_by's path rule, read once from the pinned core's language.v2 (key_path); [None] when it has none


def key_path():
    """keyed_by's path rule: the pattern shared/contracts/language.v2/tool.schema.json gives a create's key.field.path, read
    from the pinned core (corepath), the one source the core's own rule is compiled from too. None when
    the pinned core's language has no key of inputs yet (before core/keyed-create): then keyed_by is refused."""
    if not _KEY_PATH:
        import json, os
        path = contract_path("language.v2", "tool.schema.json")
        pattern = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                node = json.load(f)
            for step in ("$defs", "create", "then", "properties", "key", "properties", "field", "properties", "path", "pattern"):
                node = node.get(step) if isinstance(node, dict) else None
            pattern = node if isinstance(node, str) else None
        _KEY_PATH.append(re.compile(pattern) if pattern else None)
    return _KEY_PATH[0]


KEY_WORDS = ("keyed", "keyed_by")


FIELD = "$field"


FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")   # one top-level field (core/api/language/computed_fields.py NAME)


OPEN_RECORD_ID = {"$open": "id"}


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
        raise Refused(where + ": keyed_by(...) waits for the pinned core's language.v2 key of inputs (core/keyed-create): its "
                      "schema names no field path yet")
    if len(node.args) != 2 or not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
                                   and rule.fullmatch(node.args[1].value)):
        raise Refused(where + ': keyed_by(arg.<a Ref>, "<field>"): the input and one field of the record it names, '
                      "[a-z_][a-z0-9_]* (a.b for a field inside one)")
    return {"field": {"arg": input_name(node.args[0]), "path": node.args[1].value}}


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
    """what the core checks again when the Tool is written (core/api/tools/problems.py read_step_problems), said here first"""
    a = step.args
    if step.action == "get" and ("id" in a) == ("key" in a):
        raise Refused(where + ": do.get(id=...) or do.get(key=...), one of them")
    if step.action == "get_many" and ("ids" in a) == ("keys" in a):
        raise Refused(where + ": do.get_many(ids=...) or do.get_many(keys=...), one of them")
    if step.action in ("get", "get_many") and "key" not in a and "keys" not in a and ("of" in a or "space" in a):
        raise Refused(where + ": of and space say whose key: they go with a key")
    if step.action == "find" and isinstance(a.get("lim"), int) and not 1 <= a["lim"] <= 100:
        raise Refused(where + ": do.find(lim=...) is 1 to 100")
    if step.action == "find" and "at" in a and "in_" not in a:
        raise Refused(where + ": do.find(at=...) says whose collection it is: it goes with in_")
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

    if "at" in args and action in ("link", "find") and not (isinstance(args["at"], dict) and set(args["at"]) == {"$in"}):
        raise Refused(where + ": at=arg.<x>: the group is the one the agent names, never one that the package writes")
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
        return {literal(k, where): translate(v, where) for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.List, ast.Tuple)):
        return [translate(v, where) for v in node.elts]
    return literal(node, where)
