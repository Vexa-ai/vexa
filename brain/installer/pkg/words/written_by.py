"""A Type may name the only tools that write its records. No other tool, automation or mapping may make or change one.

Here the author is told early, about what the packages in reach say. What decides is the rule the release carries with the kind:
the database refuses any other writer."""
import json

from pkg.read import Refused
from .names import snake, uses_closure


def install_only_creates(packages, package, bodies, where):
    """a record of a Type only the install writes (Meta written_by = "install": ViewWords) is made by no tool or automation"""
    for made in bodies:
        kind = made.get("kind") if isinstance(made, dict) else None
        try:
            found = packages.find(package, kind) if isinstance(kind, str) else None
        except Refused:
            found = None
        if found and found.what == "type" and found.spec.meta.get("written_by") == "install":
            raise Refused("%s: only the install writes a %s (seeded, as Installed); a tool or an automation makes none" % (where, kind))


# A person's own consent (Meetings' AgentReadsMyCalls) is written by that person's own Allow and Stop tools alone: no automation,
# which runs as a package's identity with the rights the person's collections give it, may make, edit, end or unend one. Generic:
# a Type says Meta written_by = ["<Tool>", ...], and every package's compile refuses any other writer of that kind it can see.
# What it sees, statically: a create (a tool's node op, an automation's create or keep_file_from, a mapping's node) of the kind; a
# write step of an automation whose target is the trigger's or the for_each's own record of the kind ("record", {"copy": "node"});
# the rows a request on such a record maps (a per_person mapping writes the record's id in each row's `on`), so a write to
# {"copy": "fact.fields.on"} in that package's automations on those rows; and a tool on the kind, or with a Ref to it, that writes
# that record. A write to an id copied from any other field is not followed: a record's id reaches another field only when an
# automation or a person writes it there.

GUARD_WRITES = ("set_field", "write_fact", "end", "unend", "grant", "tally", "link", "unlink")   # an automation's steps that change a record
GUARD_TARGET = ("on", "src")                                                                    # the field each names its record in
OPEN_RECORD = {"$open": "id"}


def writers_of(cls, where):
    """Meta written_by = ["<Tool>", ...] -> those names; refused unless it is a non-empty list of Tools the Type's own package
    declares (a name that is no Tool there would open the guard to nothing, or to a tool added later under that name)"""
    names = cls.meta["written_by"]
    if not (isinstance(names, list) and names and all(isinstance(n, str) for n in names)):
        raise Refused("%s: Meta written_by is \"install\" (Base only) or a list of the Tools of %s that alone write it"
                      % (where, cls.pkg.dir))
    missing = sorted(n for n in names if n not in cls.pkg.tools)
    if missing:
        raise Refused("%s: Meta written_by names %s, which %s declares no Tool of" % (where, ", ".join(missing), cls.pkg.dir))
    return names


def guarded_kinds(packages, package):
    """{kind: (the package folder that declares it, {its writer tools' names})} for every Type with Meta written_by = [...] in every
    package the compile can list (pkg.disk's files_of names them all), else in this package and those it uses"""
    packages = getattr(packages.files_of, "index", None) or packages      # one reading for all the targets of a run
    if getattr(packages, "guarded", None) is not None:
        return packages.guarded
    listed = getattr(packages.files_of, "names", None)
    folders = sorted(listed()) if listed else sorted({package.dir} | set(uses_closure(packages, package)))
    out = {}
    for folder in folders:
        try:
            spec = packages.get(folder)
        except Refused:
            continue                                       # a package that does not load is refused by its own compile
        for cls in spec.classes.values():
            if isinstance(cls.meta.get("written_by"), list):
                out[cls.name] = (folder, {snake(t) for t in writers_of(cls, "%s.%s" % (folder, cls.name))})
    packages.guarded = out                                 # once a compile
    return out


def guard_tool(guarded, package, tool, body, where):
    """a tool that writes a record of a guarded kind, unless it is one of that kind's own writers"""
    def allowed(kind):
        owner, tools = guarded[kind]
        return owner == package.dir and body["name"] in tools
    refs = {i.name: i.ref_type for i in tool.inputs if i.is_ref}
    on = body.get("on")
    for i, call in enumerate(body["calls"]):
        made = call.get("body") if call["op"] == "node" else None
        kind = made.get("kind") if isinstance(made, dict) else None
        if isinstance(kind, str) and kind in guarded and not allowed(kind):
            raise Refused("%s: step %d makes a %s, which only %s writes (Meta written_by)" % (where, i, kind, writers_text(guarded[kind])))
        target = call.get("id") if call["op"] in ("edit", "end", "unend") else call.get("node") if call["op"] == "fact" \
            else call.get("src") if call["op"] in ("link", "unlink") else None
        if target == OPEN_RECORD and on in guarded and not allowed(on):
            raise Refused("%s: step %d writes the open %s, which only %s writes (Meta written_by)" % (where, i, on, writers_text(guarded[on])))
        named = refs.get(target["$in"]) if isinstance(target, dict) and set(target) == {"$in"} else None
        if named in guarded and not allowed(named):
            raise Refused("%s: step %d writes the %s its input names, which only %s writes (Meta written_by)"
                          % (where, i, named, writers_text(guarded[named])))


def guard_behaviour(guarded, package, automations, mappings):
    """automations: [(key, body)]; mappings: {"@seed:mapping:<dir>/<slug>": body}. Refused when one makes, or writes to, a record
    of a guarded kind: no automation or mapping is ever one of its writers"""
    for ref, m in mappings.items():
        if m["node"].get("kind") in guarded:
            raise Refused("%s: mapping %s makes a %s, which only %s writes (Meta written_by)"
                          % (package.dir, ref, m["node"]["kind"], writers_text(guarded[m["node"]["kind"]])))
    carried = {}                                              # a row kind -> the guarded kind whose id its rows carry in `on`
    for key, body in automations:
        trigger = body.get("trigger") or {}
        own = [k for k in (trigger.get("kind"), (trigger.get("for_each") or {}).get("kind")) if k in guarded]
        for st in steps_of(body):
            if st.get("action") == "request" and own and st.get("on") in ("record", {"copy": "node"}):
                m = mappings.get(st.get("mapping"))
                if not m:
                    raise Refused("%s: %s requests on its %s with a mapping not its package's own, whose rows the guard cannot "
                                  "follow (Meta written_by)" % (package.dir, key, own[0]))
                carried[m["node"]["kind"]] = own[0]
    for key, body in automations:
        trigger = body.get("trigger") or {}
        own = [k for k in (trigger.get("kind"), (trigger.get("for_each") or {}).get("kind")) if k in guarded]
        targets = {json.dumps("record"), json.dumps({"copy": "node"})} if own else set()
        if trigger.get("on") == "fact" and trigger.get("fact_kind") == "mapped" and trigger.get("kind") in carried:
            own.append(carried[trigger["kind"]])
            targets.add(json.dumps({"copy": "fact.fields.on"}))
        for st in steps_of(body):
            made = st.get("body") if st.get("action") in ("create", "keep_file_from") else None
            kind = made.get("kind") if isinstance(made, dict) else None
            if kind in guarded:
                raise Refused("%s: %s makes a %s, which only %s writes (Meta written_by)" % (package.dir, key, kind, writers_text(guarded[kind])))
            if st.get("action") in GUARD_WRITES and any(json.dumps(st.get(f)) in targets for f in GUARD_TARGET if f in st):
                raise Refused("%s: %s writes (%s) a %s, which only %s writes (Meta written_by)"
                              % (package.dir, key, st["action"], own[0], writers_text(guarded[own[0]])))


def steps_of(body):
    return [s.get("step", s) for s in body.get("steps", []) + body.get("on_fail", []) if isinstance(s, dict)]


def writers_text(guard):
    owner, tools = guard
    return "%s's %s" % (owner, ", ".join(sorted(tools)))
