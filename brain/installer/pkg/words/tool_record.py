"""A Tool, as the core stores it: the record its MCP door offers to agents."""
import ast
import types

from pkg import core_path
from pkg.read import Refused
from .creates import creates_missing_required
from .names import setup_key, snake
from .part import SEEN_BY_ALL, add, add_to_setup, seed
from .tool import FIELD, OPEN_RECORD_ID, OPEN_RECORD_REV, OWN_KEY, READ_STEPS, checked_set, made_here
from .written_by import guard_tool, guarded_kinds, install_only_creates


def add_tools(packages, package, parts, kinds=(), more=()):
    """each tool as a Tool node, the Flows' move tools with them, all filed in the package's own Setup with the package's
    Kinds. A tool the core could not run as declared (held, below) is carried in the release but written nowhere. The Setup is
    the release's own, at setup:<folder>/<version>, with a numeric version, so it can land once and a newer release lands
    after it (core/sql/packages/kinds.sql: forward only, and a landing is never taken back). Returns the written tools' names,
    and the held ones with why."""

    def find_type(name):
        found = packages.find(package, name)
        if found.what != "type":
            raise Refused("%s: %s is a %s; a tool works on a Type" % (package.dir, name, found.what))
        return found.name

    def find_link_code(name):
        """a LinkKind's code, or the core links it compiles to (a list); None when the name is no LinkKind"""
        found = packages.find(package, name)
        if found.what != "LinkKind":
            return None
        return found.spec["code"] if "code" in found.spec else list(found.spec["core"])

    names, seen, kept = [], set(), []
    bodies = [tool_node(tool, "%s.%s" % (package.dir, class_name), find_type, find_link_code,
                        seed_key="tool:%s/%s" % (package.dir, snake(class_name)))
              for class_name, tool in package.tools.items()] + list(more)
    guarded = guarded_kinds(packages, package)
    own = [("%s.%s" % (package.dir, class_name), tool) for class_name, tool in package.tools.items()]
    moves = [("%s.%s" % (package.dir, body["name"]), moved(body)) for body in more]
    for (where, tool), body in zip(own + moves, bodies):
        made = [c.get("body") for c in body["calls"] if c.get("op") == "node"]
        install_only_creates(packages, package, made, where)
        guard_tool(guarded, package, tool, body, where)
        creates_missing_required(packages, package, made, where)
    alone = [(body, held(body)) for body in bodies]           # each on its own first, then each against the others
    for body in bodies:
        if body["name"] in seen:
            raise Refused("%s: two tools named %s" % (package.dir, body["name"]))
        seen.add(body["name"])
        why = held(body, [(other, reasons) for other, reasons in alone if other is not body])
        if why:                                   # declared and carried, never offered
            add(parts, "tools/%s.json" % body["name"], body)
            kept.append({"name": body["name"], "gap": "G20", "why": why})
            continue
        names.append(body["name"])
        add(parts, "tools/%s.json" % body["name"], body,
            seed("tool:%s/%s" % (package.dir, body["name"]), 36, inside=["@seed:" + setup_key(package)], see=SEEN_BY_ALL))
    if names or kinds:                            # rules: what agents read as constraints in their instructions (core/api/mcp/endpoint.py)
        rules = package.line.get("rules")
        add_to_setup(parts, package, declares=rules and {"rules": list(rules)}, tools=sorted(names), kinds=sorted(kinds))
    return sorted(names), sorted(kept, key=lambda h: h["name"])


NEVER_LINKED_BY_A_TOOL = {"member", "see", "change", "landing", 1, 2, 3, 110}   # rights and landing: a person grants those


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
    if tool.on and any(c["op"] == "edit" and c["id"] != OPEN_RECORD_ID for c in calls):   # the core refuses such a Tool when it is
        raise Refused(where + ": a tool with on edits only the open record: do.edit(on=it, ...)")   # written (tools/problems.py)
    named = [c["id"] for c in calls if c["op"] == "edit" and isinstance(c["id"], dict)]   # the open record, or one an input names
    for n, record in enumerate(named):                  # each edit is checked against the revision read before the call: a second
        if record in named[:n]:                         # edit of the same record would always be stale (409)
            raise Refused("%s: do.edit changes %s twice; make it one edit" % (where, "it" if record == OPEN_RECORD_ID else "arg." + record["$in"]))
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


# A tool the core's MCP endpoint would offer and could not run as declared is held: carried in the release, and written nowhere.

WRITE_OPS = {"node", "edit", "link", "unlink", "fact", "end"}       # the ops of the core's write() a tool uses (core/api/records/operations.py OPS)
_GENERIC = []


def generic_names():
    """the core's own MCP tool names (core/api/tools/generic_tools.py GENERIC), read from its source: a declared tool never shadows one"""
    if not _GENERIC:
        path = core_path("api", "tools", "generic_tools.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "GENERIC" and isinstance(node.value, ast.Dict):
                _GENERIC.extend(k.value for k in node.value.keys)
        offer = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", None) == "MCP_OFFER"]
        if offer:                                     # /mcp offers only MCP_OFFER of GENERIC (a declared tool may take any other name)
            _GENERIC[:] = [n for n in _GENERIC if n in set(offer[-1])]
        if not _GENERIC:
            raise Refused("pkg reads the core's generic tool names from core/api/tools/generic_tools.py GENERIC, and found none")
    return set(_GENERIC)


def moved(body):
    """A Flow's move tool as guard_tool reads a tool: its input `record` is a record of the kind its edit checks"""
    kinds = [check["args"][1] for call in body["calls"] if call.get("op") == "edit" for step in call.get("patch") or ()
             for check in [step.get("check") or {}] if check.get("op") == "eq" and len(check.get("args") or ()) == 2]
    record = types.SimpleNamespace(name="record", is_ref=bool(kinds), ref_type=kinds[0] if kinds else None)
    return types.SimpleNamespace(inputs=[record])


def held(body, others=()):
    """why the core could not run this Tool node as declared today; [] when it can. others: the package's other Tool bodies,
    each with why it is held, so a tool that makes a record on a Flow is held while every tool that moves that record is"""
    why = []
    if body["name"] in generic_names():
        why.append("the core offers its own %s in its place" % body["name"])
    other = sorted({c["op"] for c in body["calls"]} - WRITE_OPS - set(READ_STEPS))
    if other:
        why.append("%s is no op of the core's write" % ", ".join(other))
    why += stranded(body, others)
    return why


def stranded(body, others):
    """A record on a Flow that no offered tool moves on would wait in its first stage for ever: a Question asked and never
    answered. And the record lands where the caller's defaults put it, which the person it is for may not see. So the tool
    that makes it is held as long as every tool on its kind is."""
    why = []
    for call in body["calls"]:
        made = call.get("body") if call["op"] == "node" else None
        if not isinstance(made, dict) or "stage" not in made or not isinstance(made.get("kind"), str):
            continue
        movers = sorted(other["name"] for other, reasons in others if other.get("on") == made["kind"])
        if movers and all(reasons for other, reasons in others if other.get("on") == made["kind"]):
            why.append("it makes a %s no offered tool moves on (%s held), in the caller's defaults, which the person it is for "
                       "may not see" % (made["kind"], ", ".join(movers)))
    return why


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
        elif spec.get("number"):                       # a JSON number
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
        return [{k: v for k, v in dict(call, kind=kind).items() if k != "at" or kind == "in"} for kind in call["kind"]]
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
        # writes (core/api/tools/call.py check: enum), so a tool never writes a field its Type does not declare, nor stage or kind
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
    if "at" in a and "in" not in code_names(code):
        raise Refused(where + ": at=... goes with a link that files a record in a Collection (Filed), no other")
    return dict({"op": step.action, "src": a["frm"], "dst": a["to"], "kind": code}, **({"at": a["at"]} if "at" in a else {}))


def code_names(code):
    return code if isinstance(code, list) else [code]


def own_tool_key(seed_key, own_key):
    """the key of an own_key create: tool:<this Tool's id>:<own_key>, the only key the core lets a tool step make (core/api/tools/call.py
    step_limits), in the caller's own space (no space: core_node_key derives the id from the caller). The install puts the
    Tool's id in for @seed{<its key>} (release/ids.py)."""
    return "tool:@seed{%s}:%s" % (seed_key, own_key)


def guarded(edit, a, where):
    """an edit's check (do.edit(check=<an op tree>, say="<words>")) as its first patch entry {check, say}: the core refuses the edit
    (409 guard_failed, with say) unless it computes true against the record at the revision the edit names (core/api/language/computed_fields.py)"""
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


def writes_to_open_record(calls):
    """a tool needs the right to change the open record when it edits or ends it, adds a fact to it, or links from it or ends a link
    from it (a link of a package's code needs change on its source, to add and to end: core/sql/access/guard.sql link_rights)"""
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
    # call.leave_out_unsent); anywhere else an optional input must be sent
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
