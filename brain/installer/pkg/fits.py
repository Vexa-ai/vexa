"""is a node compatible with the installed app? It is when it passes its Type's declared shape.

fits(body, type_body) -> list of reasons it does not fit; [] means it fits. Pure: no brain, no core. The same rules run in
the install (the compatibility report) and in the Shell (read-only display), so the core never needs to learn them.

Only a Type that declares `strict: true` is checked. A Type without strict shapes counts every node as fitting until its
package ships them (point 5).
"""

RULES = ("required", "values", "max", "shape", "many")   # every key of a field's spec these checks read: install.fit_shape_of
                                                         # digests exactly these (tests/fastplan_test.py holds the two together)
BOOKKEEPING = {"kind"}     # every node carries its kind; it is never a declared field


def _scalar(name, v, spec):
    out = []
    if "values" in spec and v not in spec["values"]:
        out.append("%s: %r is not one of %s" % (name, v, spec["values"]))
    if "max" in spec and isinstance(v, str) and len(v) > spec["max"]:
        out.append("%s: %d characters, at most %d" % (name, len(v), spec["max"]))
    return out


def _shaped(name, v, fields):
    """v against a Shape's fields ({field: spec}), the way a node is checked against its Type's."""
    if not isinstance(v, dict): return ["%s: an object is declared, got %s" % (name, type(v).__name__)]
    out = []
    for f, sp in fields.items():
        if isinstance(sp, dict) and sp.get("required") and v.get(f) in (None, "", []): out.append("%s.%s: required, missing" % (name, f))
    for f, x in v.items():
        if f not in fields: out.append("%s: undeclared %s" % (name, f)); continue
        if x is not None and isinstance(fields[f], dict): out += _value("%s.%s" % (name, f), x, fields[f])
    return out


def _value(name, v, spec):
    shape = spec.get("shape")
    if isinstance(shape, list) and shape and isinstance(shape[0], dict):        # List(Shape): a list of objects
        if not isinstance(v, list): return ["%s: a list is declared, got %s" % (name, type(v).__name__)]
        return [w for i, it in enumerate(v) for w in _shaped("%s[%d]" % (name, i), it, shape[0])]
    if isinstance(shape, dict) and shape:                                       # an object with declared fields
        return _shaped(name, v, shape)
    if spec.get("many"):
        if not isinstance(v, list): return ["%s: a list is declared, got %s" % (name, type(v).__name__)]
        return [w for i, it in enumerate(v) for w in _scalar("%s[%d]" % (name, i), it, spec)]
    return _scalar(name, v, spec)


def fits(body, type_body):
    if not type_body.get("strict"): return []
    fields = type_body.get("fields") or {}
    out = []
    for name, spec in fields.items():
        if spec.get("required") and body.get(name) in (None, "", []):
            out.append("%s: required, missing" % name)
    for name, v in body.items():
        if name in BOOKKEEPING: continue
        if name not in fields: out.append("%s: not a field of %s" % (name, type_body.get("name"))); continue
        if v is not None: out += _value(name, v, fields[name])
    return out


def report(types, nodes_of):
    """types: [Type body]; nodes_of(kind) -> [{"id", "body"}]. Per strict kind: how many nodes, which do not fit and why."""
    rep = {}
    for t in types:
        if not t.get("strict"): continue
        ns = nodes_of(t["name"]); bad = []
        for n in ns:
            why = fits(n["body"], t)
            if why: bad.append({"id": n["id"], "why": why})
        rep[t["name"]] = {"nodes": len(ns), "misfit": len(bad),
                          "share": round(len(bad) / len(ns), 4) if ns else 0.0, "misfits": bad}
    return rep


GATE = 0.10    #, point 4: a release that makes more than 10% of a kind's nodes read-only needs an owner's yes


def over_gate(rep): return sorted(k for k, r in rep.items() if r["share"] > GATE)


def unreconciled(types, nodes_of):
    """Per Type, strict or not: the records holding fields the Type does not declare, and which fields. They are live and
    drawn; the package's rules ask the agent that touches one to move each field to a declared field, a link or a fact."""
    rep = {}
    for t in types:
        fields = set(t.get("fields") or {}) | BOOKKEEPING
        ns = nodes_of(t["name"]); extra = {}; held = 0
        for n in ns:
            keys = [k for k, v in (n["body"] or {}).items() if k not in fields and v not in (None, "", [], {})]
            if keys: held += 1
            for k in keys: extra[k] = extra.get(k, 0) + 1
        if held:
            rep[t["name"]] = {"records": held, "of": len(ns),
                              "fields": dict(sorted(extra.items(), key=lambda kv: -kv[1])[:15])}
    return rep
