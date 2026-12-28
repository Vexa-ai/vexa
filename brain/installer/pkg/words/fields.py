"""What a Field, a List, a Ref and a Shape say, as written."""
import ast

from pkg.read import BASE, ClassSpec, Refused, assigned_name, body_lines, call_parts, is_docstring, literal, once


def read_shape(classdef, word, package, where):
    shape = read_fields_class(classdef, word, package, where)
    if shape.meta:
        raise Refused(where + ": a Shape holds Field, List and Ref lines only")
    package.shapes[classdef.name] = shape


def read_node_fact(classdef, word, package, where):
    if package.dir != BASE:
        raise Refused("%s: NodeFact %s is declared in Base only" % (where, classdef.name))
    fact = read_fields_class(classdef, word, package, where)
    if set(fact.meta) - {"written_by"} or fact.meta.get("written_by") not in (None, "install"):
        raise Refused(where + ": a NodeFact's Meta holds written_by = \"install\" only")
    package.node_facts[classdef.name] = fact


def read_fields_class(classdef, base, package, where):
    spec = ClassSpec(classdef.name, base, package)
    for line in classdef.body:
        line_where = "%s.%s line %d" % (package.dir, classdef.name, line.lineno)
        if is_docstring(line):
            spec.doc = line.value.value
        elif isinstance(line, ast.ClassDef) and line.name == "Meta":
            spec.meta = read_meta(line, line_where)
        elif isinstance(line, ast.Assign) and assigned_name(line):
            spec.members.append(read_member(assigned_name(line), line.value, line_where))
        elif isinstance(line, ast.Pass):
            continue
        else:
            raise Refused(line_where + ": a class holds a docstring, fields, access and a Meta")
    return spec


def read_member(attr, value, where):
    if isinstance(value, ast.Constant) and value.value is None:
        return (attr, "drop", None)                                       # drop an inherited field
    if attr == "flow" and isinstance(value, ast.Name):
        return (attr, "flow", value.id)                                   # the Flow the Type's records move through
    word = getattr(getattr(value, "func", None), "id", None)
    if word == "Access":
        return (attr, "access", read_access(value, where))
    if word == "Field":
        _, args, keywords = call_parts(value, where)
        return (attr, "field", (args[0] if args else attr, keywords))
    if word in ("List", "Ref"):
        if len(value.args) != 1 or not isinstance(value.args[0], ast.Name):
            raise Refused("%s: %s(<a class>, ...)" % (where, word))
        keywords = {k.arg: literal(k.value, where) for k in value.keywords}
        return (attr, "field", (attr, dict(keywords, **{"_" + word.lower(): value.args[0].id})))
    raise Refused("%s: %s: a field is Field(...), List(<Shape>) or Ref(<Type>); access is Access(...)" % (where, attr))


def read_access(call, where):
    audiences = {}
    for keyword in call.keywords:
        if keyword.arg not in ("see", "change") or not isinstance(keyword.value, ast.Name):
            raise Refused(where + ": Access(see=<an Audience>, change=<an Audience>)")
        audiences["_" + keyword.arg] = [keyword.value.id]
    return audiences


def read_meta(classdef, where):
    once(classdef, where)
    meta = {}
    for line in body_lines(classdef):
        meta[assigned_name(line)] = literal(line.value, where)
    return meta


def field_spec(packages, package, keywords, where, inside=()):
    """A field as the core reads it. Ref(T) becomes of: <T's name>; List(S) becomes shape: [<S's fields>]."""
    spec = {word: value for word, value in keywords.items() if word != "text"}   # text= says why a field is text: the schema checks read it (schema/)
    if "_ref" in spec:
        found = packages.find(package, spec.pop("_ref"))
        if found.what != "type":
            raise Refused("%s: Ref(%s) names a %s; Ref takes a Type" % (where, found.name, found.what))
        spec["of"] = found.name
    if "_list" in spec:
        found = packages.find(package, spec.pop("_list"))
        if found.what != "shape":
            raise Refused("%s: List(%s) names a %s; List takes a Shape" % (where, found.name, found.what))
        if found.name in inside:
            raise Refused("%s: Shape %s holds itself" % (where, found.name))
        spec["shape"] = [shape_fields(packages, found, inside + (found.name,))]
    return spec


def shape_fields(packages, found, inside=()):
    """a Shape's fields: {key: spec}"""
    where = "%s.%s" % (found.package.dir, found.name)
    fields = {}
    for attr, what, payload in found.spec.members:
        if what != "field":
            raise Refused("%s: %s: a Shape holds fields only" % (where, attr))
        key, keywords = payload
        fields[key] = field_spec(packages, found.package, keywords, where, inside)
    return fields


def loosens(base, child):
    """why a child's field loosens its base's, or None: a max may only shrink, values may only narrow"""
    if "max" in base and not (isinstance(child.get("max"), int) and child["max"] <= base["max"]):
        return "max %s -> %s" % (base["max"], child.get("max"))
    if "values" in base and not set(child.get("values") or [None]) <= set(base["values"]):
        return "values %s -> %s" % (base["values"], child.get("values"))
    return None


def kind_field(spec):
    """a Type's field -> a Kind/2 field: {type, max, values, required}; what Kind/2 cannot say (a note, a Ref's Type, a
    Shape's fields) stays on the Type"""
    out = {}
    if spec.get("many") or isinstance(spec.get("shape"), list):
        out["type"] = "array"
    elif isinstance(spec.get("shape"), dict):
        out["type"] = "object"
    elif spec.get("integer") or spec.get("number"):
        out["type"] = "number"                 # core_kind_shape: a JSON number; its max is a string's length, so min/max stay on the Type
    elif "max" in spec or "of" in spec:
        out["type"] = "string"
        if "max" in spec:
            out["max"] = spec["max"]
    if "values" in spec and out.get("type") != "array":
        out["values"] = list(spec["values"])
    if spec.get("required"):
        out["required"] = True
    return out
