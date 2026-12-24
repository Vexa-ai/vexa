"""A step done once for each of many, and the result a step leaves for later ones.

  each     {"each_linked": {...}} the step once for each linked record, read as each.id and each.record.*
           {"list": <value>}      the step once for each member of a list, read as each.item
  save_as  a name; a later step reads the result at steps.<name>.*

An `each` path is read only inside its own step, a `steps` path only after the step that saved it. Neither says whose collection a
record is filed in, whom a grant is given to, or the connection, the call and the person a request goes by: those come from the sources
the other rules check."""

from core.api.language import check
from core.api.language import forms
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import values

EACH = ("write_fact", "set_field", "create", "link", "unlink", "end", "unend", "tally", "reduce", "request", "fetch_url", "keep_file_from")
SAVES = ("create", "request", "fetch_url", "keep_file_from", "agent")
WORDS = ("each", "save_as")
ROOTS = ("each", "steps")


def paths(x):
    """every path of a run that x reads: a copy's, a multiplied copy's, an operation's and a condition's"""
    if isinstance(x, list): return [p for y in x for p in paths(y)]
    if not isinstance(x, dict): return []
    if shape.is_op(x):
        return core.paths(x) + [p for a in (x["args"] if isinstance(x["args"], list) else []) if not shape.is_op(a) for p in paths(a)]
    out = [p for p in [x.get("copy")] + (x["by"] if isinstance(x.get("by"), list) else []) if isinstance(p, str)] if values.is_copy(x) else []
    if set(x) in ({"path", "op"}, {"path", "op", "value"}) and isinstance(x["path"], str): out.append(x["path"])
    return out + [p for v in x.values() for p in paths(v)]


def roots(x): return {p.split(".")[0] for p in paths(x)}


def plain(x):
    """the step without its two words, as each action's own check reads it"""
    return {k: v for k, v in x.items() if k not in WORDS} if any(k in x for k in WORDS) else x


def check_words(x, what):
    a = x.get("action")
    if "save_as" in x:
        if a not in SAVES: raise forms.Bad("%s: save_as is for %s" % (what, ", ".join(SAVES)))
        forms._s(x["save_as"], forms.FIELD, what + " save_as")
    if "each" not in x: return
    if a not in EACH: raise forms.Bad("%s: each is for %s" % (what, ", ".join(EACH)))
    if isinstance(x.get("on"), dict) and "each_linked" in x["on"]: raise forms.Bad("%s: each, or an each_linked target, not both" % what)
    e = x["each"]
    if not isinstance(e, dict): raise forms.Bad("%s: each is an object" % what)
    if "list" in e:
        forms._keys(e, ("list",), ("list",), what + " each"); check._value(e["list"], what + " each list")
    else:
        check._each_linked(e, what + " each")
        if "items" in e["each_linked"]: raise forms.Bad("%s: each has no items" % what)
    if "each" in roots(e): raise forms.Bad("%s: each does not read itself" % what)


def persons(x):
    """every part of a step that says whose collection or group it means"""
    if isinstance(x, list): return [y for v in x for y in persons(v)]
    if not isinstance(x, dict): return []
    return [v for k, v in x.items() if k in ("of", "account_group")] + [y for v in x.values() for y in persons(v)]


def check_reads(b):
    """each path of `each` and `steps` stands where it has a value"""
    if roots([b.get("trigger"), b.get("when")]) & set(ROOTS): raise forms.Bad("trigger and when read neither each nor steps")
    saved: set = set()
    for k in ("steps", "on_fail"):
        for i, entry in enumerate(b.get(k) or []):
            what = "%s[%d]" % (k, i); st = entry.get("step", entry); ps = paths(entry)
            if "each" not in st and any(p.split(".")[0] == "each" for p in ps): raise forms.Bad("%s reads each, and has none" % what)
            for p in ps:
                if p.split(".")[0] == "steps" and p.split(".")[1] not in saved: raise forms.Bad("%s reads %s before a step saved it" % (what, p))
            fixed = [st] if st["action"] == "grant" else [st.get(x) for x in ("connection", "call", "as")] + persons({k: v for k, v in st.items() if k != "body"})
            if roots(fixed) & set(ROOTS): raise forms.Bad("%s: a person, a grant, a connection and a call are not read from each or steps" % what)
            if "save_as" in st:
                if st["save_as"] in saved: raise forms.Bad("%s: %s is saved already" % (what, st["save_as"]))
                saved.add(st["save_as"])
