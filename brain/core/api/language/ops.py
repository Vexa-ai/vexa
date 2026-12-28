"""One operation tree: checked when it is declared, and computed within its bounds."""

from core.api.language import clock as language_clock
from core.api.language import compare
from core.api.language import forms
from core.api.language import op_size
from core.api.language import functions
from core.api.language import shape
from core.api.language import times as time
from core.api.language import paths as language_paths

ARITY = {
    "add": (2, op_size.N), "sub": (2, 2), "mul": (2, op_size.N), "div": (2, 2), "mod": (2, 2), "min": (2, op_size.N), "max": (2, op_size.N),
    "lower": (1, 1), "upper": (1, 1), "trim": (1, 1), "concat": (1, op_size.N), "split": (2, 2), "join": (2, 2), "replace": (3, 3),
    "slice": (2, 3), "starts_with": (2, 2),
    "url_host": (1, 1), "email_domain": (1, 1), "to_int": (1, 1), "to_text": (1, 1),
    "now_plus": (1, 1), "time_of": (1, 1), "epoch": (1, 1),
    "len": (1, 1), "first": (1, 1), "last": (1, 1), "at": (2, 2), "sum": (1, 1), "count": (1, 1), "max_of": (1, 1), "min_of": (1, 1),
    "unique": (1, 1),
    "list": (1, op_size.N), "reverse": (1, 1), "sort": (1, 1), "flatten": (1, 1), "compact": (1, 1), "index_of": (2, 2), "contains": (2, 2),
    "pluck": (2, 2), "ends_with": (2, 2), "pad_left": (3, 3), "abs": (1, 1), "clamp": (3, 3),
    "dec": (1, 1), "dec_add": (2, op_size.N), "dec_sub": (2, 2), "dec_mul": (2, op_size.N), "dec_div": (3, 3), "dec_round": (2, 2), "dec_cmp": (2, 2),
    "dec_int": (1, 1),
    "get": (1, 1), "field": (2, 2), "if": (3, 3), "coalesce": (1, op_size.N), "eq": (2, 2), "lt": (2, 2), "gt": (2, 2), "in": (2, 2), "not": (1, 1),
    "and": (2, op_size.N), "or": (2, op_size.N),
}


def _shape(x, what):
    name, args = x["op"], x["args"]
    if not isinstance(name, str) or name not in ARITY: raise forms.Bad("%s: op %r is not one of the fixed set" % (what, name))
    lo, hi = ARITY[name]
    if not isinstance(args, list) or not lo <= len(args) <= hi:
        raise forms.Bad("%s: %s takes %s" % (what, name, "%d args" % lo if lo == hi else "%d to %d args" % (lo, hi)))
    return name, args


def check(x, what, leaf, path_rx):
    why = shape.too_big(x)
    if why: raise forms.Bad("%s: %s" % (what, why))
    _check(x, what, leaf, path_rx)


def _check(x, what, leaf, path_rx):
    name, args = _shape(x, what)
    if name == "get": forms._s(args[0], path_rx, what + " get path"); return     # a literal path, checked as a copy's
    if name in ("field", "pluck"): forms._s(args[1], forms.MPATH, what + " %s path" % name)             # a literal path too: what a tree reads shows in the tree
    for i, want in {**time.LITERAL_ARGS.get(name, {}), **functions.LITERAL_ARGS.get(name, {})}.items():      # a path, a unit or a part is a literal, so what a tree reads shows in it
        if i < len(args) and want == "path": forms._s(args[i], forms.MPATH, "%s %s path" % (what, name))
        elif i < len(args) and want == "name": forms._s(args[i], functions.NAME, "%s %s name" % (what, name))
        elif i < len(args) and args[i] not in want: raise forms.Bad("%s: %s's arg %d is one of %s" % (what, name, i, ", ".join(sorted(want))))
    for i, a in enumerate(args):
        if shape.is_op(a): _check(a, "%s.%s[%d]" % (what, name, i), leaf, path_rx)
        else: leaf(a, "%s.%s[%d]" % (what, name, i))


def typecheck_body(b):
    """why a Mapping or Automation body being written holds an op tree whose types never compute (functions.typecheck), or None. Run on
    new writes only (records/operations.py refused_body), never on a kept body: a stored tree with a wrong type runs absent, and the
    worker does not stop over it"""
    todo = [b]
    while todo:
        x = todo.pop()
        if shape.is_op(x):
            if shape.too_big(x): continue                                  # the checker answers that one
            try: functions.typecheck(x, "op tree")
            except forms.Bad as e: return str(e)
        elif isinstance(x, dict): todo.extend(x.values())
        elif isinstance(x, list): todo.extend(x)
    return None


def paths(x, d=1):
    """every path a get in the tree reads (the scanners that look for copies read these as copies); a tree past the guard reads "?"
    (it is refused anyway)"""
    if not shape.is_op(x) or not isinstance(x["args"], list): return []
    if d > op_size.DEPTH: return ["?"]
    if x["op"] == "get": return [p for p in x["args"][:1] if isinstance(p, str)]
    return [p for a in x["args"] for p in paths(a, d + 1)]


def uses_clock(x, d=1):
    if not shape.is_op(x) or not isinstance(x["args"], list): return False
    return d > op_size.DEPTH or x["op"] == "now_plus" or any(language_clock.is_now(a) or uses_clock(a, d + 1) for a in x["args"])   # a {now} arg reads it too


def run(x, leaf, get, clock=None):
    if shape.too_big(x): return op_size.ABSENT
    try: return _run(x, leaf, get, clock, [op_size.UNIQUE_WORK, COST_TOP])
    except op_size.BudgetSpent: return op_size.ABSENT


def _run(x, leaf, get, clock, work):
    try: name, args = _shape(x, "op")
    except forms.Bad: return op_size.ABSENT
    ev = lambda a: _run(a, leaf, get, clock, work) if shape.is_op(a) else leaf(a)
    if name == "get":
        v = get(args[0]) if isinstance(args[0], str) else language_paths.MISSING
        return op_size.ABSENT if v is language_paths.MISSING else (True, v)
    if name in functions.SPECIAL:  # let, var, case, is_null, the list macros: they read only the args they need
        try: return functions.SPECIAL[name](args, lambda a, gg: _run(a, leaf, gg, clock, work) if shape.is_op(a) else leaf(a), get, work)
        except (op_size.No, RecursionError): return op_size.ABSENT
    if name == "coalesce":                       # the first arg present and not null
        for a in args:
            ok, v = ev(a)
            if ok and v is not None: return True, v
        return op_size.ABSENT
    if name == "if":                             # only the branch taken is read
        ok, c = ev(args[0])
        return ev(args[1] if c else args[2]) if ok and isinstance(c, bool) else op_size.ABSENT
    if name in ("and", "or"):                   # three-valued (Kleene, as SQL's AND / OR with NULL): and is false when an arg is false,
        vals = []                                # else absent when an arg is absent, else true; or is true when an arg is true, else
        for a in args:                           # absent when one is absent, else false. Absent is not read as false, so not() over
            ok, v = ev(a)                        # it stays absent and a deny guard is not met on missing or capped data. A present
            if ok and not isinstance(v, bool): return op_size.ABSENT     # arg that is not true or false: absent
            vals.append(v if ok else None)
        decide = name == "or"                    # the value that settles it: true for or, false for and
        if decide in vals: return True, decide
        return op_size.ABSENT if None in vals else (True, not decide)
    vals = []
    for a in args:
        ok, v = ev(a)
        if not ok: return op_size.ABSENT
        vals.append(v)
    _charge(vals, work)  # every op pays for the size of what it reads, so nesting is never free
    try:
        r = shape._now_plus(vals[0], clock) if name == "now_plus" else shape._unique(vals[0], work) if name == "unique" else OPS[name](*vals)
        if (isinstance(r, str) and len(r) > op_size.STR_TOP) or (isinstance(r, list) and len(r) > op_size.LIST_TOP): raise op_size.No
        return True, r
    except (op_size.No, RecursionError): return op_size.ABSENT
COST_TOP = 1000000                               # units of work one evaluation may spend on what its ops read (_charge); an expression-cost guard


def _charge(vals, work):
    """spend the full size of the evaluated args, at every depth (each value, list item and object entry one unit; a text one more unit
    per TEXT_UNIT characters), from the evaluation's cost budget (COST_TOP; work[1]). The walk stops the moment the budget is spent and
    raises BudgetSpent, so a value far bigger than the budget costs no more than the budget to find out. Each op reads its args at most
    a constant number of times, so a tree's whole cost, however nested (a macro's body runs once per item and pays each time), is
    bounded by the budget: a tree past it is absent, fast (a list of lists of 10,000 costs 10,000, not 2)"""
    todo = list(vals)
    while todo:
        v = todo.pop()
        work[1] -= 1 + (len(v) // op_size.TEXT_UNIT if isinstance(v, str) else 0)
        if work[1] < 0: raise op_size.BudgetSpent
        if isinstance(v, list): todo.extend(v)
        elif isinstance(v, dict): todo.extend(v.values())
    return True


OPS = {
    "add": lambda *a: shape._fold(lambda x, y: x + y, a), "sub": lambda a, b: shape._top(shape._int(a) - shape._int(b)),
    "mul": lambda *a: shape._fold(lambda x, y: x * y, a), "div": shape._quot, "mod": shape._mod,
    "min": lambda *a: min(shape._int(x) for x in a), "max": lambda *a: max(shape._int(x) for x in a),
    "lower": lambda s: shape._str(s).lower(), "upper": lambda s: shape._str(s).upper(), "trim": lambda s: shape._str(s).strip(),
    "concat": shape._concat, "split": shape._split, "join": shape._join, "replace": shape._replace,
    "slice": shape._slice, "starts_with": lambda s, p: shape._str(s).startswith(shape._str(p)),
    "url_host": shape._url_host, "email_domain": shape._email_domain, "to_int": shape._conv("int"), "to_text": shape._conv("string"),
    "now_plus": shape._now_plus, "time_of": shape._time_of, "epoch": shape._epoch,
    "len": lambda x: len(shape._slice(x, 0)),
    "first": lambda xs: shape._nonempty(shape._list(xs))[0], "last": lambda xs: shape._nonempty(shape._list(xs))[-1], "at": shape._at,
    "sum": lambda xs: shape._fold(lambda x, y: x + y, [0] + shape._list(xs)),
    "count": lambda xs: sum(1 for y in shape._list(xs) if y is not None),
    "field": shape._field, "max_of": lambda xs: max(shape._same_kind(shape._list(xs))), "min_of": lambda xs: min(shape._same_kind(shape._list(xs))),
    "unique": None,                                       # run by _run with the evaluation's work budget
    "eq": lambda a, b: compare._cmp("eq", a, b), "lt": lambda a, b: compare._cmp("lt", a, b),
    "gt": lambda a, b: compare._cmp("gt", a, b), "in": lambda a, b: compare._cmp("in", a, shape._list(b)),
    "not": lambda b: not shape._bool(b),
    "list": lambda *a: list(a), "reverse": lambda xs: shape._list(xs)[::-1], "sort": shape._sort, "flatten": shape._flatten,
    "compact": lambda xs: [y for y in shape._list(xs) if y is not None], "index_of": shape._index_of,
    "contains": lambda x, y: shape._index_of(x, y) >= 0, "pluck": shape._pluck, "ends_with": lambda s, p: shape._str(s).endswith(shape._str(p)),
    "pad_left": shape._pad_left, "abs": lambda x: abs(shape._int(x)), "clamp": shape._clamp,
    "dec": lambda a: shape._dec_fold(None, [a]), "dec_add": lambda *a: shape._dec_fold(shape._DEC.add, a),
    "dec_sub": lambda a, b: shape._dec_fold(shape._DEC.subtract, [a, b]), "dec_mul": lambda *a: shape._dec_fold(shape._DEC.multiply, a),
    "dec_div": shape._dec_div, "dec_round": shape._dec_round, "dec_cmp": lambda a, b: (shape._dec(a) > shape._dec(b)) - (shape._dec(a) < shape._dec(b)), "dec_int": shape._dec_int,
}
# the table is joined from three files; a name in two of them, or an op without its arity or signature, stops the import (not an assert:
# python -O would drop it, and one op would silently replace another)
if set(time.ARITY) & set(ARITY) or set(time.OPS) != set(time.ARITY): raise RuntimeError("time's ops clash with the plain ones")
ARITY.update(time.ARITY); OPS.update(time.OPS)
if set(functions.ARITY) & set(ARITY) or set(functions.OPS) != set(functions.ARITY) or not set(functions.SPECIAL) <= set(functions.ARITY):
    raise RuntimeError("the functions' ops clash with the others")
ARITY.update(functions.ARITY); OPS.update(functions.OPS)
if functions.unsigned(ARITY): raise RuntimeError("ops without a signature: %s" % functions.unsigned(ARITY))
if set(OPS) | {"get", "if", "coalesce", "and", "or"} != set(ARITY): raise RuntimeError("the op table and its arities differ")
