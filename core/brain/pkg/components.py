"""pkg.components · the components a page may name, written in Python in the Shell package.

A page (a View) is drawn by the Shell, so the Shell declares what a page may hold. Each component is a class:

    class Frame(Component):
        \"\"\"The page's outer frame: a title, and the components inside it.\"\"\"
        title = Text(required=True)
        eyebrow = Text()
        holds = True                       # it holds other components

    class Kv(Component):
        rows = Items("label", "value", required=True)

A prop is Text(...), optionally with values=[...]; Items(<field>, ...): a list of rows, each with those fields; or Type(...): a
Type the page names by its class, Type(flow=True) when it must be on a Flow (a Board reads that Flow's stages from the Type's
Kind/2). Any of them may be required=True. `holds = True` says the component holds other components. The component's name in a page is its class name with
the first letter lowered: Kv is `kv`. More (numbers, events, repeating per row) comes when a View needs it.

The file is read as a syntax tree and never run. Two things use what is read here: pkg/view.py checks every page against it,
and the compiler writes it out as the JSON the panel reads in the browser (contract composition.v1), a generated part of the
Shell's release that is never edited by hand.
"""
import ast

from .load import Refused, literal as _lit


PROP_TYPES = {"Text": "text", "Items": "items", "Type": "type"}


def read_component(classdef, where):
    """class X(Component): ... -> (name in a page, {"props", "kids"})"""
    props, holds = {}, False
    for line in classdef.body:
        if isinstance(line, ast.Expr) and isinstance(line.value, ast.Constant) and isinstance(line.value.value, str):
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(where + ": a Component holds a docstring, its props, and holds = True when it holds components")
        name, value = line.targets[0].id, line.value
        if name == "holds":
            holds = _lit(value, where) is True
        else:
            props[name] = read_prop(name, value, where)
    return page_name(classdef.name), {"props": props, "kids": holds}


def read_prop(name, value, where):
    marker = getattr(getattr(value, "func", None), "id", None)
    if marker not in PROP_TYPES:
        raise Refused("%s: %s: a prop is Text(...), Items(<field>, ...) or Type(...)" % (where, name))

    prop = {"type": PROP_TYPES[marker]}
    keywords = {k.arg: _lit(k.value, where) for k in value.keywords}
    if keywords.pop("required", False):
        prop["required"] = True
    if marker == "Items":
        prop["fields"] = [_lit(a, where) for a in value.args]
        if not prop["fields"]:
            raise Refused("%s: %s: Items names the fields of a row" % (where, name))
        if keywords.pop("open", False) is True:   # a row may hold more fields: those another prop names (a table's columns)
            prop["open"] = True
        if keywords.pop("text", False) is True:   # it may be one line of text instead of rows (a Page's facts, as they were first written)
            prop["text"] = True
    elif value.args:
        raise Refused("%s: %s: %s takes keywords only" % (where, name, marker))
    if marker == "Type":
        if keywords.pop("flow", False) is True:
            prop["flow"] = True
    elif "values" in keywords:
        prop["enum"] = keywords.pop("values")
    if keywords:
        raise Refused("%s: %s: %s does not take %s" % (where, name, marker, ", ".join(sorted(keywords))))
    return prop


def page_name(class_name):
    return class_name[0].lower() + class_name[1:]


def contract(components):
    """the components as the panel reads them in the browser"""
    return {"v": "composition.v1", "components": components}
