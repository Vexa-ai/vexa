"""A View's read: the projection the Shell and agents read."""

import ast
import re
from pkg.read import Refused, literal


TYPE_NAME = re.compile(r"[A-Z][A-Za-z0-9]{0,63}")   # a Type named as text in links(..., kind="Deal"): a class name, CamelCase


def _path(n, w, root):
    """it.a.b -> <root>/a/b; at -> @; at.a -> @/a"""
    parts = []
    while isinstance(n, ast.Attribute): parts.insert(0, n.attr); n = n.value
    if isinstance(n, ast.Name) and n.id == "at": return "/".join(["@"] + parts)
    if isinstance(n, ast.Name) and n.id == "it" and parts: return root + "/" + "/".join(parts)
    raise Refused("%s: a path starts at it.<field> or at (line %d)" % (w, getattr(n, "lineno", 0)))


def _source(n, w, find, used):
    """what each(...) goes over: a list field of the record, links(it, <LinkKind>, dir=, kind=<Type>), or facts(it, "<kind>", ...)"""
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "links":
        if len(n.args) != 2 or not (isinstance(n.args[0], ast.Name) and n.args[0].id == "it") or not isinstance(n.args[1], ast.Name):
            raise Refused(w + ": links(it, <LinkKind>, dir=\"out\" or \"in\", kind=<Type>)")
        kw = {k.arg: k.value for k in n.keywords}
        if set(kw) - {"dir", "kind"}: raise Refused(w + ": links(...) takes dir and kind")
        d = literal(kw["dir"], w) if "dir" in kw else None
        if d not in ("out", "in"): raise Refused(w + ": links(...) needs dir=\"out\" or dir=\"in\"")
        named = "kind" in kw and isinstance(kw["kind"], ast.Constant) and isinstance(kw["kind"].value, str)
        if "kind" in kw and not (isinstance(kw["kind"], ast.Name) or named):
            raise Refused(w + ": links(...) kind=<the Type at the other end>, its class or its name")
        if named and not TYPE_NAME.fullmatch(kw["kind"].value):
            raise Refused(w + ": links(...) kind=%r is no Type name (CamelCase, as the Type's class is named)" % kw["kind"].value)
        if find is None: raise Refused(w + ": links(...): no classes to check it against")
        link = find("link", n.args[1].id)
        out = {"$ends": "/p", "link": link, "code": find("link_code", n.args[1].id), "dir": d}
        if "kind" in kw:
            # kind="<Type>" names a Type by its name, with no import: a package reads a Type of a package above it (its deals on a call)
            out["kind"] = find("type_name", kw["kind"].value) if named else find("type", kw["kind"].id); used["ends"].add(out["kind"])
        else: used["ends_any"] = True   # no kind: whatever Type is at the other end (a package below naming one above: a person's actions)
        return out
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "facts":
        if not n.args or not (isinstance(n.args[0], ast.Name) and n.args[0].id == "it") or n.keywords:
            raise Refused(w + ": facts(it, \"<fact kind>\", ...)")
        kinds = [literal(a, w) for a in n.args[1:]]
        if not kinds or not all(isinstance(k, str) and k for k in kinds): raise Refused(w + ": facts(it, ...) names its fact kinds")
        used["facts"].update(kinds)
        return {"$facts": "/p", "kinds": kinds}
    return _path(n, w, "/p/0/body")


def _hop(n, w, find, used):
    """links(at, <LinkKind>, dir=, kind=<Type>).id, inside an each over links -> {"$first": {"$ends": "@", ...}, "of": "/id"}:
    the id of the first record linked to the item, read with one more GET of the items with their ends"""
    if not (isinstance(n, ast.Attribute) and n.attr == "id" and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
            and n.value.func.id == "links" and n.value.args and isinstance(n.value.args[0], ast.Name) and n.value.args[0].id == "at"):
        return None
    c = n.value
    inner = _source(ast.Call(func=c.func, args=[ast.Name(id="it", ctx=ast.Load())] + c.args[1:], keywords=c.keywords), w, find, used)
    if "kind" not in inner: raise Refused(w + ": links(at, ...).id needs kind=<the Type at the other end>")
    inner["$ends"] = "@"
    used.setdefault("hops", set()).add(inner["kind"])
    return {"$first": inner, "of": "/id"}


ARRANGE = ("where", "order_by", "desc", "lim")   # each(...)'s own keywords, never a picked field


LIM_MAX = 200


def _arrange(kw, w):
    """each(..., order_by=at.<field>, desc=True, lim=<n>) -> {"order": "@/<field>", "desc": bool, "lim": n}: the items sorted by
    that field of each (numbers, then times, then text; an item missing it last), newest or largest first with desc, the first n kept"""
    out = {}
    if "order_by" in kw:
        p = _path(kw["order_by"], w, "/p/0/body")
        if not p.startswith("@"): raise Refused(w + ": each(..., order_by=at.<field>): it sorts by a field of each item")
        out["order"] = p
    if "desc" in kw:
        if "order" not in out: raise Refused(w + ": each(..., desc=...) needs order_by=at.<field>")
        d = literal(kw["desc"], w)
        if not isinstance(d, bool): raise Refused(w + ": each(..., desc=...) is True or False")
        out["desc"] = d
    if "lim" in kw:
        n = literal(kw["lim"], w)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= LIM_MAX:
            raise Refused("%s: each(..., lim=...) is a whole number from 1 to %d" % (w, LIM_MAX))
        out["lim"] = n
    return out


def _over_at(n):
    """each(links(at, ...), ...): a list over the item's own links (a second hop)"""
    return _called(n, "links") and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "at"


def _hop_each(n, w, find, used, over):
    """each(links(at, <LinkKind>, dir=, kind=<Type>), ...) picked inside an each over links(it, ...) -> {"$each": {"$ends": "@",
    ...}}: the records linked to each linked record (Person -> WorksAt -> Company -> its other people), read with one more GET
    of the items with their ends of that kind, as links(at, ...).id is. Two hops at most: never inside another"""
    if over != "links": raise Refused(w + ": each(links(at, ...), ...) is picked only inside an each(links(it, ...), ...): two hops at most")
    c = n.args[0]
    src = _source(ast.Call(func=c.func, args=[ast.Name(id="it", ctx=ast.Load())] + c.args[1:], keywords=c.keywords), w, find, used)
    if "kind" not in src: raise Refused(w + ": each(links(at, ...), ...) needs kind=<the Type at the other end>")
    src["$ends"] = "@"
    used.setdefault("hops", set()).add(src["kind"])
    return src


def _read_expr(n, w, find=None, used=None, over=None):
    """over: what the enclosing each(...) goes over: None at the top, "links" for links(it, ...), "hop" for links(at, ...)"""
    used = used if used is not None else {"ends": set(), "facts": set()}
    hop = _hop(n, w, find, used)
    if hop and over == "hop": raise Refused(w + ": links(at, ...).id inside an each(links(at, ...), ...) would be a third hop: two at most")
    if hop: return hop
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "each":
        if len(n.args) != 1: raise Refused(w + ": each(it.<list>, <field>=..., ...)")
        if _over_at(n.args[0]): src, inner = _hop_each(n, w, find, used, over), "hop"
        else: src, inner = _source(n.args[0], w, find, used), ("links" if _called(n.args[0], "links") else "other")
        out = {"$each": src}
        kw = {k.arg: k.value for k in n.keywords if k.arg in ARRANGE}
        if "where" in kw: out["where"] = _equal(kw["where"], w)
        out.update(_arrange(kw, w))
        if any(_called(k.value, "any") for k in n.keywords): raise Refused(w + ": each(...) picks no any(...): `at` would name two items")
        out["pick"] = {k.arg: _read_expr(k.value, w, find, used, inner) for k in n.keywords if k.arg not in ARRANGE}
        return out
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "older": return _older(n, w, find, used)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "any": return _any(n, w, find, used)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "str":
        if len(n.args) != 1 or n.keywords: raise Refused(w + ": str(<path>)")
        return {"$str": _path(n.args[0], w, "/p/0/body")}
    if isinstance(n, (ast.Attribute, ast.Name)): return _path(n, w, "/p/0/body")
    return literal(n, w)


def _equal(n, w):
    """where=<a> == <b> or <a> != <b>, each a path (at.<field>, it.<field>, it.id the record's own id) or a literal ->
    {"$eq": [a, b]} or {"$ne": [a, b]} ($ne is not $eq: a missing side is never equal, so it is unequal); several joined with
    and -> {"$all": [...]}, true when every one is"""
    if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.And):
        return {"$all": [_equal(x, w) for x in n.values]}
    if not (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.Eq, ast.NotEq))):
        raise Refused(w + ": each(..., where=<a> == <b> or <a> != <b>, joined with and): comparisons of two values")
    def side(x):
        if isinstance(x, ast.Attribute) and x.attr == "id" and isinstance(x.value, ast.Name) and x.value.id == "it": return "/p/0/id"
        return _path(x, w, "/p/0/body") if isinstance(x, ast.Attribute) or (isinstance(x, ast.Name) and x.id == "at") else literal(x, w)
    return {"$eq" if isinstance(n.ops[0], ast.Eq) else "$ne": [side(n.left), side(n.comparators[0])]}


def _called(n, name):
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name


def _default(n, w, op):
    """the default=<True or False> an op answers when what it reads is missing (False when not written)"""
    kw = {k.arg: k.value for k in n.keywords}
    if set(kw) - {"default"}: raise Refused("%s: %s(...) takes default=True or default=False only" % (w, op))
    d = literal(kw["default"], w) if "default" in kw else False
    if not isinstance(d, bool): raise Refused("%s: %s(..., default=...) is True or False" % (w, op))
    return d


def _time(n, w, find, used):
    """the time older() reads: a path (it.<field>, at.<field>) or facts(it, "<kind>", ...).<field>, the newest such fact's field
    -> {"$first": {"$facts": "/p", "kinds": [...]}, "of": "/<field>", "newest": "/at"}"""
    parts, x = [], n
    while isinstance(x, ast.Attribute): parts.insert(0, x.attr); x = x.value
    if _called(x, "facts"):
        if not parts: raise Refused(w + ": older(facts(it, \"<kind>\").at, ...): name the fact's field that holds the time")
        return {"$first": _source(x, w, find, used), "of": "/" + "/".join(parts), "newest": "/at"}
    if isinstance(n, (ast.Attribute, ast.Name)): return _path(n, w, "/p/0/body")
    raise Refused(w + ": older(<time>, ...): the time is it.<field>, at.<field> or facts(it, \"<kind>\").<field>")


def _older(n, w, find, used):
    """older(<time>, <span>, default=False) -> {"$older": <time>, "than": <span>, "default": bool}: true when the time is more
    than span seconds before now; span a number of seconds or a path to one"""
    if len(n.args) != 2: raise Refused(w + ": older(<time>, <seconds or a path to them>, default=False)")
    span = n.args[1]
    if isinstance(span, (ast.Attribute, ast.Name)): span = _path(span, w, "/p/0/body")
    elif isinstance(span, (ast.Constant, ast.UnaryOp)):
        span = literal(span, w)
        if isinstance(span, bool) or not isinstance(span, (int, float)) or not 0 <= span < float("inf"):
            raise Refused(w + ": older(..., <span>): span is a number of seconds, 0 or more")
    else: raise Refused(w + ": older(..., <span>): span is a number of seconds or a path to one")
    return {"$older": _time(n.args[0], w, find, used), "than": span, "default": _default(n, w, "older")}


def _test(n, w, find, used):
    """what any(...) asks of each item: older(...) or <a> == <b> (`at` is the item)"""
    if _called(n, "older"): return _older(n, w, find, used)
    if isinstance(n, ast.Compare): return _equal(n, w)
    raise Refused(w + ": any(<list>, <test>): the test is older(...) or <a> == <b>")


def _any(n, w, find, used):
    """any(<list>, <test>, default=False) -> {"$any": {"$each": ...}, "test": ..., "default": bool}: true when the test holds for
    at least one item; the list is each(...) (its picked rows), or links(...), facts(...) or it.<list> (the items as they are)"""
    if len(n.args) != 2: raise Refused(w + ": any(<list>, <test>, default=False)")
    lst = n.args[0]
    if _called(lst, "any") or _called(lst, "older"): raise Refused(w + ": any(<list>, ...): the list is each(...), links(...), facts(...) or it.<list>")
    items = _read_expr(lst, w, find, used) if _called(lst, "each") else {"$each": _source(lst, w, find, used)}
    if not (isinstance(items, dict) and "$each" in items): raise Refused(w + ": any(<list>, ...): the list is each(...), links(...), facts(...) or it.<list>")
    return {"$any": items, "test": _test(n.args[1], w, find, used), "default": _default(n, w, "any")}


def projection(spec, w, find=None):
    """the read as a projection recipe: the record by its key, with the ends and fact kinds its fields go over, then
    one field per line. find(what, class name): "link" -> the link's name, "type" -> the Type's name"""
    used = {"ends": set(), "facts": set()}
    shape = {k: _read_expr(v, "%s.%s" % (w, k), find, used) for k, v in spec["read"].items()}
    read = {"ids": "/param/key", "ends": sorted(used["ends"])}
    if used.get("ends_any"): read["ends_any"] = True
    if used["facts"]: read["facts"] = sorted(used["facts"])
    if used.get("hops"): read["hops"] = sorted(used["hops"])
    return {"params": {"key": {"shape": "object_ref", "required": True}}, "reads": [{"as": "p", "read": read}], "shape": shape}


GROUP_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,39}:[a-z0-9][a-z0-9_/-]{0,79}$")   # a group's key, as a Group class declares it


def total_read(call, w, find):
    """total(it, <LinkKind>, dir="in", field="<a number field>", of="<kind>", group="<a group's key>"[, readers="<a group's key>"])
    -> a composition.v1 read
    of the core's sum: the field summed over the records linked to this one by that link (dir in: those linking to it), of that
    kind alone, counting only what that group wrote (the core requires one; named by its key, never an id: the host finds its id).
    The answer is {sum, counted, skipped}: skipped counts the records whose field is no number, so a page never takes a part for
    the whole. The core leaves out what the person may not see, so the sum is whole only for the group's members and for the
    members of readers, a group the package names because its see covers every collection the sum walks (that grant is data,
    made by whoever may grant it; the package only names the group)."""
    lk = call.args[1] if len(call.args) == 2 else None
    code = lk.value if isinstance(lk, ast.Constant) and type(lk.value) is int and 100 <= lk.value <= 999 else None   # a package link's bare code
    if len(call.args) != 2 or not (isinstance(call.args[0], ast.Name) and call.args[0].id == "it") or not (isinstance(lk, ast.Name) or code is not None):
        raise Refused(w + ': total(it, <LinkKind> or its code 100-999, dir="in", field="<field>", of="<kind>", group="<key>")')
    if find is None: raise Refused(w + ": total(...): no classes to check it against")
    kw = {k.arg: literal(k.value, w) for k in call.keywords}
    bad = [k for k in kw if k not in ("dir", "field", "of", "group", "readers")]
    if bad: raise Refused("%s: total(...) takes dir, field, of, group and readers, not %s" % (w, ", ".join(bad)))
    grp = kw.get("group")
    if not (isinstance(grp, str) and GROUP_KEY.match(grp)):
        raise Refused(w + ': total(...) names the group whose writes count by its key, group="billing:group" (the core sums nothing without one)')
    rd = kw.get("readers")
    if rd is not None and not (isinstance(rd, str) and GROUP_KEY.match(rd) and rd != grp):
        raise Refused(w + ': total(...): readers names another group by its key, readers="ledger:readers"')
    d, f, of = kw.get("dir", "in"), kw.get("field"), kw.get("of")
    if d not in ("in", "out"): raise Refused(w + ": total(...): dir is in or out")
    if not (isinstance(f, str) and f.replace("_", "").isalnum() and f[:1].isalpha()): raise Refused(w + ": total(...): field is a field name")
    if of is not None and not (isinstance(of, str) and of.isalnum() and of[:1].isupper()): raise Refused(w + ": total(...): of is a kind name")
    kind = code if code is not None else find("link_code", lk.id)   # the code the core stores
    if not isinstance(kind, int): raise Refused(w + ": total(...) sums over one package link (a code 100-999), never the core's own")
    args = {"node": {"subject": True}, "kind": kind, "dir": d, "field": f, "group": {"key": grp}}
    if of is not None: args["of"] = of
    if rd is not None: args["readers"] = {"key": rd}
    return {"call": "sum", "args": args, "watch": True}


CONN_KEYS = ("node", "args", "pick", "each", "shape", "live", "watch")


def _conn_value(n, w):
    """a connection read's value: row.<field> is the picked row's field, it.id the record itself, else a literal"""
    if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "row": return {"row": "/" + n.attr}
    if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "it":
        if n.attr != "id": raise Refused(w + ": connection(...) reads it.id only")
        return {"subject": True}
    if isinstance(n, ast.Dict): return {literal(k, w): _conn_value(v, w) for k, v in zip(n.keys, n.values)}
    return literal(n, w)


def connection_read(call, w):
    """connection("<connection>", "<call>", node=row.key, args={...}, pick="<drawer id>", each="/list", shape={field: "/ptr"},
    live="<call>") -> a composition.v1 read through the core's door, bound to one record (the Shell's compose.js checks it).
    live: the call streamed instead (the /stream door) while the picked row's status is active."""
    if len(call.args) != 2: raise Refused(w + ': connection("<connection>", "<call>", ...)')
    conn, name = literal(call.args[0], w), literal(call.args[1], w)
    kw = {k.arg: k.value for k in call.keywords}
    bad = [k for k in kw if k not in CONN_KEYS]
    if bad: raise Refused("%s: connection(...) takes %s, not %s" % (w, ", ".join(CONN_KEYS), ", ".join(bad)))
    args = {"connection": conn, "call": name}
    if "node" in kw: args["node"] = _conn_value(kw["node"], w)
    if "args" in kw: args["args"] = _conn_value(kw["args"], w)
    r = {"call": "connection", "args": args}
    if "pick" in kw: r["pick"] = literal(kw["pick"], w)
    if "each" in kw or "shape" in kw:
        if not ("each" in kw and "shape" in kw): raise Refused(w + ": each and shape come together")
        r["each"] = {"of": literal(kw["each"], w), "shape": literal(kw["shape"], w)}
    if "live" in kw: args["live"] = literal(kw["live"], w)
    if "watch" in kw: r["watch"] = literal(kw["watch"], w)
    return r
