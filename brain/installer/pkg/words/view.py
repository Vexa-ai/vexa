"""A Type's View written in Python, read as a syntax tree (never run), compiled to what the Shell and agents read:
one projection (the read) and one composition.v1 page (how people see that read).

    class StoryView(View):
        on = Story
        rules = each(it.rules, text=str(at))                         # the read: one field per line, built from the record
        done = each(it.done, who=str(at.when), text=str(at.check))
        page = ui.frame(eyebrow=it.number, title=it.name, kids=[     # people: Shell components by name, as the Shell lists them
            ui.section(title="Rules", kids=[ui.thread(items=view.rules, empty="None")])])

In the read, `it.<field>` is the record's field and `at` the item `each` is on (`at.when` its field); each(...) and str(...) are
the projection's $each and $str. each(links(it, <LinkKind>, dir="out", kind=<Type>), ...) goes over the records linked to it
(`at.id`, `at.body.name`); kind="<Type>" names the Type by its name instead, for a Type the package does not import (one above
it), and reads the same ends_kinds; with no kind the read takes every end (ends_any). Inside it,
`<f>=links(at, <LinkKind>, dir=, kind=<Type>).id` is the id of the first record linked to that item (one more hop: the Transcript About a call), and each(facts(it, "<fact kind>"), ...) over its facts (`at.body.text`, `at.source`, `at.at`, `at.by`).
each(..., where=<a> == <b>, ...) keeps only the items where the two are equal (the projection's $each where and $eq): a fact
counts only when its writer is the person a field names, `where=at.by == it.owner`; `!=` keeps those unequal ($ne), and
comparisons joined with `and` keep the items where every one holds ($all). each(..., order_by=at.<field>, desc=True, lim=<n>)
sorts the kept items by that field (numbers, then times, then text; missing last), largest or newest first with desc, and keeps
the first n: the newest note is order_by=at.body.at, desc=True, lim=1. Inside an each over links(it, ...), a pick
each(links(at, <LinkKind>, dir=, kind=<Type>), ...) lists the records linked to each item: two hops (Also at: the people of
the company they work at, where=at.id != it.id).
older(<time>, <seconds or a path>, default=False) and any(<list>, <test>, default=False) are the read-time compares $older and
$any, true or false at the time of the read (their JSON contract: pkg/README.md; the reference reader: doubles/page_reader.py). In the page, `it.<field>` is the record (its name at /name, every other field at /fields/<field>) and
`view.<field>` the read's field; `it.written_at` is when the record was last written (the core's own time, no field of it). A component is ui.<name>(kids=[...], **props), checked against the Shell's composition.v1.
"""
import ast
import re

from pkg.read import Refused, literal
from pkg.words.view_read import _path, _source, _hop, _arrange, _over_at, _hop_each, _read_expr, _equal, _called, _default, _time, _older, _test, _any, projection, total_read, _conn_value, connection_read, TYPE_NAME, ARRANGE, LIM_MAX, GROUP_KEY, CONN_KEYS   # cut into view_read.py


def read_view_class(classdef, word, package, where):
    package.views[classdef.name] = view(classdef, where)


TOP = ("name", "written_at")   # the read call answers the name, and when the record was last written (its own at), at the top of the


                               # record; every other field is under /fields


def view(st, w):
    """class X(View): -> {"on", "read": {field: ast}, "page": ast}"""
    spec = {"read": {}}
    for b in st.body:
        if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant): continue
        if not (isinstance(b, ast.Assign) and len(b.targets) == 1 and isinstance(b.targets[0], ast.Name)):
            raise Refused(w + ": a View holds on = <Type>, its read fields, and page = ui.<component>(...)")
        k = b.targets[0].id
        if k == "on":
            if not isinstance(b.value, ast.Name): raise Refused(w + ": on = <the Type class itself>")
            spec["on"] = b.value.id
        elif k == "page": spec["page"] = b.value
        elif isinstance(b.value, ast.Call) and getattr(b.value.func, "id", None) in ("connection", "mine", "own", "total"):
            spec.setdefault("conn", {})[k] = b.value
        else: spec["read"][k] = b.value
    if "on" not in spec: raise Refused(w + ": a View names the Type it shows: on = <Type>")
    return spec


def _type_prop(n, w, c, k, spec, find_type):
    """a Type prop: the class itself, checked to be a Type (on a Flow when the prop says flow=True), written as its name"""
    if not isinstance(n, ast.Name): raise Refused("%s: ui.%s(%s=...) names a Type by its class" % (w, c, k))
    if find_type is None: raise Refused("%s: ui.%s(%s=%s): no Types to check it against" % (w, c, k, n.id))
    name, on_flow = find_type(n.id)
    if spec.get("flow") and not on_flow: raise Refused("%s: ui.%s(%s=%s): %s is on no Flow" % (w, c, k, n.id, name))
    return name


# components a person presses to act (a write, a move, a form): a phone="out" node never holds one
PRESSES = {"press", "command", "moves", "create", "edit", "adopt", "addfact", "steer", "teach", "rate", "rulepress", "suggest",
           "writedoc", "prompt", "job", "filing"}


def _presses(node):
    return isinstance(node, dict) and (node.get("c") in PRESSES or any(_presses(k) for k in node.get("kids") or []))


def _page_expr(n, w, components, read, find_type=None):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", None) == "ui":
        c = n.func.attr
        if c not in components: raise Refused("%s: ui.%s is no component the Shell declares (%s)" % (w, c, ", ".join(sorted(components))))
        if n.args: raise Refused("%s: ui.%s takes keywords only" % (w, c))
        out, props = {"c": c}, {}
        for k in n.keywords:
            if k.arg == "phone":   # under 640 px (the Shell's phone width): out, fold or only; any component, never a prop of it
                v = literal(k.value, w) if isinstance(k.value, ast.Constant) else None
                if v not in ("out", "fold", "only"): raise Refused("%s: ui.%s(phone=...) is out, fold or only" % (w, c))
                out["phone"] = v
                continue
            if k.arg == "kids":
                if not components[c].get("kids"): raise Refused("%s: ui.%s holds no kids" % (w, c))
                if not isinstance(k.value, (ast.List, ast.Tuple)): raise Refused("%s: ui.%s(kids=[...]) is a list" % (w, c))
                out["kids"] = [_page_expr(x, w, components, read, find_type) for x in k.value.elts]
            else:
                if k.arg not in (components[c].get("props") or {}): raise Refused("%s: ui.%s has no prop %s" % (w, c, k.arg))
                spec = components[c]["props"][k.arg]
                if isinstance(spec, dict) and spec.get("type") == "type":
                    props[k.arg] = _type_prop(k.value, w, c, k.arg, spec, find_type)
                else:
                    props[k.arg] = _page_expr(k.value, w, components, read, find_type)
                    if isinstance(spec, dict) and "enum" in spec and not isinstance(props[k.arg], dict) and props[k.arg] not in spec["enum"]:
                        raise Refused("%s: ui.%s(%s=%r) is not one of %s" % (w, c, k.arg, props[k.arg], ", ".join(spec["enum"])))
        if isinstance(props.get("items"), list):   # a links item's query: checked here, drawn by queryOf
            for i, row in enumerate(props["items"]):
                if isinstance(row, dict) and "query" in row: _query(row["query"], "%s: ui.%s items[%d]" % (w, c, i))
        missing = [p for p, sp in (components[c].get("props") or {}).items() if isinstance(sp, dict) and sp.get("required") and p not in props]
        if missing: raise Refused("%s: ui.%s needs %s" % (w, c, ", ".join(missing)))
        if props: out["p"] = props
        if out.get("phone") == "fold" and not (c == "section" and props.get("look") != "bare"):   # only a title is pressed open
            raise Refused("%s: ui.%s(phone=\"fold\"): only a titled section folds on a phone (a press on its title opens it)" % (w, c))
        if out.get("phone") == "out" and _presses(out):   # a phone would lose the only way to do it
            raise Refused("%s: ui.%s(phone=\"out\") holds a press: a phone would have no way to do it" % (w, c))
        return {k: out[k] for k in ("c", "p", "kids", "phone") if k in out}
    if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "it":
        return {"read": "it", "of": "/" + n.attr if n.attr in TOP else "/fields/" + n.attr}
    if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "row":
        return {"row": "/" + n.attr}
    # view.<connection read>.<field>, or view.<connection read>["/a/0/b"]: a pointer into that read's answer
    conn = read.get("$conn") or ()
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute) and getattr(n.value.value, "id", None) == "view" \
            and n.value.attr in conn:
        return {"read": n.value.attr, "of": "/" + n.attr}
    if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and getattr(n.value.value, "id", None) == "view" \
            and n.value.attr in conn:
        ptr = literal(n.slice, w)
        if not (isinstance(ptr, str) and ptr.startswith("/")): raise Refused("%s: view.%s[...] takes a pointer, \"/a/0/b\"" % (w, n.value.attr))
        return {"read": n.value.attr, "of": ptr}
    # view.<field>["/0/b"]: a pointer into one field of the read (a linked record's list: the planned call's agenda)
    if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and getattr(n.value.value, "id", None) == "view" \
            and n.value.attr in read:
        ptr = literal(n.slice, w)
        if not (isinstance(ptr, str) and ptr.startswith("/")): raise Refused("%s: view.%s[...] takes a pointer, \"/0/b\"" % (w, n.value.attr))
        return {"read": "pv", "of": "/0/" + n.value.attr + ptr}
    if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and getattr(n.value.value, "id", None) == "view":
        raise Refused("%s: view.%s is no field of the read" % (w, n.value.attr))
    if isinstance(n, ast.Attribute) and getattr(n.value, "id", None) == "view":
        if n.attr in (read.get("$conn") or ()): return {"read": n.attr, "of": ""}
        if n.attr not in read: raise Refused("%s: view.%s is no field of the read" % (w, n.attr))
        return {"read": "pv", "of": "/0/" + n.attr}
    if isinstance(n, ast.Dict): return {literal(k, w): _page_expr(v, w, components, read, find_type) for k, v in zip(n.keys, n.values)}
    if isinstance(n, (ast.List, ast.Tuple)): return [_page_expr(v, w, components, read, find_type) for v in n.elts]
    return literal(n, w)


def page(spec, w, pname, components, find_type=None, find_read=None):
    """the page as composition.v1: the record (it) and the read (pv) watched, the components as written. components: the
    Shell's, {name in a page: {props, kids}}; find_type(class name) -> (the Type's name, whether it is on a Flow)"""
    if "page" not in spec: return None
    reads = {"it": {"call": "read", "args": {"key": {"subject": True}}, "watch": True}}
    if spec["read"]:
        reads["pv"] = {"call": "projection", "args": {"name": pname, "params": {"key": {"subject": True}}}, "watch": True}
    for k, call in (spec.get("conn") or {}).items():
        reads[k] = (mine_read(call, "%s.%s" % (w, k), find_read) if call.func.id == "mine"
                    else own_read(call, "%s.%s" % (w, k), find_read) if call.func.id == "own"
                    else total_read(call, "%s.%s" % (w, k), find_read) if call.func.id == "total"
                    else connection_read(call, "%s.%s" % (w, k)))
    known = dict(spec["read"]); known["$conn"] = tuple(spec.get("conn") or ())
    return {"v": "composition.v1", "reads": reads, "page": _page_expr(spec["page"], w, components, known, find_type)}


def mine_read(call, w, find):
    """mine("<account collection>", <Type>, <field>=str(at.<path>) | links(at, <LinkKind>, dir=, kind=<Type>).id, ...) -> a
    composition.v1 read of the records of that Type filed in the viewer's OWN account collection (account-group:<me>, then the
    collection at its key in that group's space, as the core's automations file them: in_={"account": ...}), one row each.
    A View cannot read another person's account: the viewer is the person whose collection it is."""
    if len(call.args) != 2 or not isinstance(call.args[1], ast.Name):
        raise Refused(w + ': mine("<account collection>", <Type>, <field>=..., ...)')
    acc = literal(call.args[0], w)
    if not (isinstance(acc, str) and acc.replace("_", "").replace("-", "").isalnum() and acc[:1].isalpha()):
        raise Refused(w + ": mine(...) names an account collection, like \"meetings\"")
    if find is None: raise Refused(w + ": mine(...): no classes to check it against")
    used = {"ends": set(), "facts": set()}
    pick = {k.arg: _read_expr(k.value, "%s.%s" % (w, k.arg), find, used) for k in call.keywords}
    if not pick: raise Refused(w + ": mine(...) picks at least one field")
    if used["ends"] - set(used.get("hops", ())) or used["facts"]:
        raise Refused(w + ": mine(...) picks str(at.<path>) and links(at, ...).id only")
    r = {"call": "mine", "args": {"account": acc, "kind": find("type", call.args[1].id), "each": {"pick": pick}}}
    if used.get("hops"): r["args"]["each"]["hops"] = sorted(used["hops"])
    return r


def own_read(call, w, find):
    """own(<field>=str(at.<path>) | links(at, <LinkKind>, dir=, kind=<Type>).id, ...) -> a composition.v1 read of the signed-in
    viewer's OWN record (the Person the session is), one row: at is that record, its picks as mine() has them, and links(at, ...).id
    the id of the first record of that Type linked to it (the viewer's BillingAccount). Never anyone else's record: the Shell
    anchors it on whoami, and takes no key, account or kind from the page."""
    if call.args: raise Refused(w + ": own(<field>=str(at.<path>) | links(at, <LinkKind>, dir=, kind=<Type>).id, ...) takes keywords only")
    if find is None: raise Refused(w + ": own(...): no classes to check it against")
    used = {"ends": set(), "facts": set()}
    pick = {k.arg: _read_expr(k.value, "%s.%s" % (w, k.arg), find, used) for k in call.keywords}
    if not pick: raise Refused(w + ": own(...) picks at least one field")
    def flat(v):   # one value of the viewer's record: str(at.<path>), at.<path>, or links(at, ...).id; never a list or a compare
        if isinstance(v, str): return v.startswith("@")
        if isinstance(v, dict) and set(v) == {"$str"}: return isinstance(v["$str"], str) and v["$str"].startswith("@")
        return isinstance(v, dict) and set(v) == {"$first", "of"} and v["of"] == "/id"
    if used["ends"] - set(used.get("hops", ())) or used["facts"] or used.get("ends_any") or not all(flat(v) for v in pick.values()):
        raise Refused(w + ": own(...) picks str(at.<path>) and links(at, ..., kind=<Type>).id only")
    hops = sorted(used.get("hops", ()))
    if len(hops) > 8: raise Refused(w + ": own(...) hops to 8 kinds at most")
    r = {"call": "own", "args": {"each": {"pick": pick}}}
    if hops: r["args"]["each"]["hops"] = hops
    return r


QUERY_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,39}$")   # a link query's name, as the Shell's queryOf draws it
QUERY_MAX = 8


def _query(q, w):
    """a links item's query, compiled: {name: a text or a number, or a read's field ({read, of})}, 1 to 8 pairs, each name plain.
    The Shell (compose.js queryOf) URL-encodes each pair after the item's address, which stays its own, and draws no link at all
    when a value is missing or blank: a query never moves the host or the path"""
    if not isinstance(q, dict) or not 0 < len(q) <= QUERY_MAX:
        raise Refused("%s: a link's query is {name: value}, 1 to %d pairs" % (w, QUERY_MAX))
    for k, v in q.items():
        if not (isinstance(k, str) and QUERY_NAME.match(k)): raise Refused("%s: query name %r is no plain name" % (w, k))
        ref = isinstance(v, dict) and set(v) == {"read", "of"}
        if not (ref or (isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip())):
            raise Refused("%s: query %s is a text, a number or a read's field (view.<read>[\"/0/<field>\"])" % (w, k))
    return q


