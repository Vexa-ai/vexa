"""What a tool or an automation creates is whole: every required field, at the key its Type asks for."""
import re

from pkg.read import Refused, cap_conditions, cap_when
from .type import made_type, type_body


def creates_missing_required(packages, package, bodies, where):
    """a create of a Type writes each field that Type requires (no Field has a default): a record made without one lands with
    the core's shape.warn {what: [required:<field>]} and, for a Flow's stage, sits in no stage tab. A body the step takes
    whole from an input is the caller's, and not checked here."""
    for made in bodies:
        kind = made.get("kind") if isinstance(made, dict) else None
        found = made_type(packages, package, kind) if isinstance(kind, str) else None
        if not found:
            continue
        fields = type_body(packages, found.spec, found.package)["fields"]
        missing = sorted(k for k, f in fields.items() if f.get("required") and k not in made)
        if missing:
            raise Refused("%s: a create of %s leaves out %s, which the Type requires (no field has a default: write it, a Flow's "
                          "stage its start stage)" % (where, found.name, ", ".join(missing)))


def keyed_creates(packages, package, body, where):
    """a create of a Type made from outside is made at that Type's key, or it never lands: keyed {key, space, prefix}, the prefix
    the Type's own (its colon added by the core), the space a group, never the trigger record, and the key the value it puts in
    the key field"""
    for step in [s.get("step", s) for s in body["steps"] + body.get("on_fail", [])]:
        if step.get("action") != "create":
            continue
        kind = (step.get("body") or {}).get("kind")
        try:
            found = packages.find(package, kind) if isinstance(kind, str) else None
        except Refused:
            found = None
        if not found or found.what != "type":
            continue
        type_ = type_body(packages, found.spec, found.package)
        type_.pop("_flow", None)
        if "key" not in type_:
            continue
        field, prefix = type_["key"]["field"], type_["key"]["prefix"]
        want = '{"key": <the %s it puts>, "space": <a group>, "prefix": "%s"}' % (field, prefix[:-1])
        key = step.get("key")
        if not prefix.endswith(":") or not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", prefix[:-1]):
            raise Refused("%s: %s's key prefix %r is no name and a colon, so no automation can make one" % (where, kind, prefix))
        if not (isinstance(key, dict) and {"key", "space", "prefix"} <= set(key) and "via" not in key):
            raise Refused("%s: a create of %s is made at its key in a group's key space: key = %s" % (where, kind, want))
        if key["prefix"] + ":" != prefix or key["space"] == "record" or key["key"] != step["body"].get(field):
            raise Refused("%s: a create of %s is made at %s<%s> in a group's key space: key = %s" % (where, kind, prefix, field, want))


def check_condition_lists(package):
    """every condition list the package's Entries and Tools put before the core, held to the core's MAX_CONDITIONS at build time (pkg.load);
    an Automation's when, its for_each's and its steps' are held in automation_body. An Entry's view.hide and view.upcoming among
    each become one all-list of a ne per value (Shell host.js ofType); its filters, one condition per field a person narrows by."""
    for class_name, entry in package.entries.items():
        owner, view = "%s.%s" % (package.line["name"], class_name), entry.get("view") or {}
        for part in ("hide", "upcoming"):
            if isinstance(view.get(part), dict) and isinstance(view[part].get("among"), list):
                cap_conditions(owner, "view.%s" % part, len(view[part]["among"]))
        if isinstance(view.get("filters"), list):
            cap_conditions(owner, "view.filters", len(view["filters"]))
    for class_name, tool in package.tools.items():
        owner = "%s.%s" % (package.line["name"], class_name)
        cap_when(owner, "when", tool.when)
        for step in tool.steps:
            if isinstance(getattr(step, "args", None), dict):
                cap_when(owner, "%s where" % getattr(step, "action", "step"), step.args.get("where"))
