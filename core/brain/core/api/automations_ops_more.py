"""automations_ops_more.py · the op set's binding, branching, null, object, type and list-macro ops (seam A, 16 Dec 2026), and the
signature, null rule and cost of every op of the one fixed set, with the type check the checker runs on a tree before it is kept.

automations_ops reads ARITY, OPS, SPECIAL and LITERAL_ARGS from here at import (no name in two parts), and calls typecheck(x, what) from
check(), so a tree whose literal args or nested results are the wrong type is refused at install (pkg's --dry-run meets the core's check)
instead of running absent. No I/O, no service name, no clock.

Plain ops (every arg evaluated; any absent arg makes the op absent):
  ne(a, b), le(a, b), ge(a, b)    the comparisons eq, lt and gt already have (automations._cmp)
  null_if(a, b)                   null when a is b (automations._same), else a
  has(obj, key)                   the object has the key
  keys(obj)                       its keys, sorted
  merge(obj, obj, ...)            one object, a later key over an earlier one (shallow)
  type_of(x)                      "null", "bool", "number", "text", "list" or "object"
  to_bool(x)                      true/false as they are, the texts "true"/"false", the whole numbers 1/0; else absent
  avg(xs)                         the exact mean of whole numbers and decimal texts, as a decimal text (DEC_SCALE places, half even);
                                  null items skipped, as SQL's avg; none: absent
  count_distinct(xs)              how many different values, null skipped (canonical keys, within the evaluation's work budget)

Special ops (SPECIAL: they decide which args are read, so an absent arg in a branch not taken does not matter):
  let(name, value, body)          body, where var(name) is value; name a literal [a-z][a-z0-9_]{0,31}; an inner let of the same name hides it
  var(name)                       the value a let or a macro bound to name; the checker refuses a var outside its binder
  case(c1, v1, c2, v2, ..., d)    the v of the first c that is true; a c that is false is passed; a c that is absent or not a bool:
                                  absent, as if's condition; none true: d
  is_null(x)                      true when x is null or absent; reads an absent arg, as coalesce does
  map(xs, name, body)             body for each item (as var(name)); any absent: absent
  filter(xs, name, cond)          the items whose cond is true; false or absent drops it (SQL WHERE)
  all(xs, name, cond)             and over the items, three-valued as and (an empty list: true)
  any(xs, name, cond)             or over the items (an empty list: false)
  sort_by(xs, name, key)          the items in the order of key (all whole numbers or all texts), equal keys kept in order
The macros are fixed: a binder, one body, a list of at most LIST_TOP items; each item costs one unit of the evaluation's work budget
(UNIQUE_WORK, shared with unique), so a macro nested in a macro is bounded by that budget, not by the product of the lists."""
import re
import automations
import automations_ops as O

NAME = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
NUM = lambda v: automations.is_int(v) or isinstance(v, float)


# ---- plain ops ----------------------------------------------------------------------------------------------------------
def _obj(x):
    if not isinstance(x, dict) or len(x) > O.LIST_TOP: raise O.No
    return x


def _merge(*xs):
    out = {}
    for x in xs:
        out.update(_obj(x)); O._room(len(out), O.LIST_TOP)
    return out


def _type_of(x):
    if x is None: return "null"
    if isinstance(x, bool): return "bool"
    if NUM(x): return "number"
    t = {str: "text", list: "list", dict: "object"}.get(type(x))
    if t is None: raise O.No
    return t


def _to_bool(x):
    if isinstance(x, bool): return x
    if x in ("true", "false"): return x == "true"
    if automations.is_int(x) and x in (0, 1): return x == 1
    raise O.No


def _avg(xs):
    vals = [O._dec(y) for y in O._list(xs) if y is not None]
    if not vals: raise O.No
    try: return O._dec_out(O._DIV.divide(_dec_sum(vals), len(vals)).quantize(O.decimal.Decimal(1).scaleb(-O.DEC_SCALE), context=O._DIV))
    except O.decimal.DecimalException: raise O.No from None


def _dec_sum(vals):
    """the exact sum in automations_ops' decimal context (_DEC traps Inexact: never rounded), not Python's default context"""
    out = vals[0]
    for v in vals[1:]: out = O._DEC.add(out, v)
    return out


def _count_distinct(xs, work):
    return len({O.canon(y, work) for y in O._list(xs) if y is not None})


# ---- special ops: (args, run, get, work) -> (ok, value); run(arg, get) evaluates one arg with that get --------------------
class _Scope:
    """the get a body runs with: the paths of the one it was given, and the names bound around it"""
    def __init__(self, base, env): self.base, self.env = base, env
    def __call__(self, p): return self.base(p)


def _bind(get, name, value):
    if not isinstance(name, str) or not NAME.match(name): raise O.No
    return _Scope(get.base if isinstance(get, _Scope) else get, dict(getattr(get, "env", {}), **{name: value}))


def _let(args, run, get, work):
    ok, v = run(args[1], get)
    return run(args[2], _bind(get, args[0], v)) if ok else O.ABSENT


def _var(args, run, get, work):
    env = getattr(get, "env", {})
    return (True, env[args[0]]) if isinstance(args[0], str) and args[0] in env else O.ABSENT


def _case(args, run, get, work):
    if len(args) % 2 == 0: return O.ABSENT
    for c, v in zip(args[:-1:2], args[1:-1:2], strict=True):
        ok, b = run(c, get)
        if not ok or not isinstance(b, bool): return O.ABSENT      # an absent condition is absent, as if's
        if ok and b: return run(v, get)
    return run(args[-1], get)


def _is_null(args, run, get, work):
    ok, v = run(args[0], get)
    return True, (not ok) or v is None


def _items(args, run, get, work):
    """the list a macro runs over, and the body run for each item; each item spends one unit of the work budget"""
    ok, xs = run(args[0], get)
    if not ok: raise O.No
    xs = O._list(xs)
    def body(y):
        work[0] -= 1
        if work[0] < 0: raise O.BudgetSpent
        return run(args[2], _bind(get, args[1], y))
    return xs, body


def _map(args, run, get, work):
    xs, body = _items(args, run, get, work)
    out = []
    for y in xs:
        ok, v = body(y)
        if not ok: return O.ABSENT
        out.append(v)
    return True, out


def _filter(args, run, get, work):
    xs, body = _items(args, run, get, work)
    out = []
    for y in xs:
        ok, v = body(y)
        if ok and not isinstance(v, bool): return O.ABSENT
        if ok and v: out.append(y)
    return True, out


def _quant(decide):
    def op(args, run, get, work):          # three-valued, as and / or: the deciding value wins, else absent if one is absent
        xs, body = _items(args, run, get, work)
        seen_absent = False
        for y in xs:
            ok, v = body(y)
            if ok and not isinstance(v, bool): return O.ABSENT
            if ok and v == decide: return True, decide
            seen_absent |= not ok
        return O.ABSENT if seen_absent else (True, not decide)
    return op


def _sort_by(args, run, get, work):
    xs, body = _items(args, run, get, work)
    keys = []
    for y in xs:
        ok, k = body(y)
        if not ok: return O.ABSENT
        keys.append(k)
    if keys: O._same_kind(keys)
    return True, [y for _, _, y in sorted(zip(keys, range(len(xs)), xs, strict=True), key=lambda t: (t[0], t[1]))]


def _count_distinct_special(args, run, get, work):
    ok, xs = run(args[0], get)
    return (True, _count_distinct(xs, work)) if ok else O.ABSENT


N = O.N
ARITY: dict = {
    "ne": (2, 2), "le": (2, 2), "ge": (2, 2), "null_if": (2, 2), "has": (2, 2), "keys": (1, 1), "merge": (2, N), "type_of": (1, 1),
    "to_bool": (1, 1), "avg": (1, 1), "count_distinct": (1, 1),
    "let": (3, 3), "var": (1, 1), "case": (3, N), "is_null": (1, 1),
    "map": (3, 3), "filter": (3, 3), "all": (3, 3), "any": (3, 3), "sort_by": (3, 3),
}
SPECIAL: dict = {
    "let": _let, "var": _var, "case": _case, "is_null": _is_null, "count_distinct": _count_distinct_special,
    "map": _map, "filter": _filter, "all": _quant(False), "any": _quant(True), "sort_by": _sort_by,
}
OPS: dict = {
    "ne": lambda a, b: automations._cmp("ne", a, b), "le": lambda a, b: automations._cmp("le", a, b),
    "ge": lambda a, b: automations._cmp("ge", a, b), "null_if": lambda a, b: None if automations._same(a, b) else a,
    "has": lambda o, k: O._str(k) in _obj(o), "keys": lambda o: sorted(_obj(o)), "merge": _merge, "type_of": _type_of,
    "to_bool": _to_bool, "avg": _avg,
    **{n: None for n in SPECIAL},                      # run by automations_ops._run through SPECIAL
}
LITERAL_ARGS = {"let": {0: "name"}, "var": {0: "name"}, "map": {1: "name"}, "filter": {1: "name"}, "all": {1: "name"}, "any": {1: "name"},
                "sort_by": {1: "name"}}
BINDS = {"let": (0, 2), "map": (1, 2), "filter": (1, 2), "all": (1, 2), "any": (1, 2), "sort_by": (1, 2)}   # op: (its name arg, the arg it binds in)


# ---- the signature of every op: (arg types, the type of a further arg or None, result type, null rule, cost) -------------------
# Types: int (a whole number), num (int or float), text, bool, list, obj, time (an RFC 3339 text or whole Unix seconds), dec (a decimal
# text or a whole number), any; a literal arg: path, word (one of a closed set), name (a binder's). A result typed any is checked nowhere.
# Null rule: strict (an absent or wrongly typed arg: absent), lazy (only the args the op reads count), kleene (three-valued and/or),
# reads_absent (an absent arg is an answer: is_null, coalesce), skips_null (null items of a list are left out, as SQL's aggregates).
# Cost: 1 (constant), n (linear in the size of what it reads), n log n, n*body (each item runs the body, within the work budget).
S = lambda args, more, res, null="strict", cost="1": (tuple(args), more, res, null, cost)
SIGNATURES = {
    "add": S(["int", "int"], "int", "int"), "sub": S(["int", "int"], None, "int"), "mul": S(["int", "int"], "int", "int"),
    "div": S(["int", "int"], None, "int"), "mod": S(["int", "int"], None, "int"), "min": S(["int", "int"], "int", "int"),
    "max": S(["int", "int"], "int", "int"), "abs": S(["int"], None, "int"), "clamp": S(["int", "int", "int"], None, "int"),
    "lower": S(["text"], None, "text", cost="n"), "upper": S(["text"], None, "text", cost="n"), "trim": S(["text"], None, "text", cost="n"),
    "concat": S(["text"], "text", "text", cost="n"), "split": S(["text", "text"], None, "list", cost="n"),
    "join": S(["list", "text"], None, "text", cost="n"), "replace": S(["text", "text", "text"], None, "text", cost="n"),
    "slice": S(["any", "int", "int"], None, "any", cost="n"), "starts_with": S(["text", "text"], None, "bool", cost="n"),
    "ends_with": S(["text", "text"], None, "bool", cost="n"), "pad_left": S(["text", "int", "text"], None, "text", cost="n"),
    "url_host": S(["text"], None, "text", cost="n"), "email_domain": S(["text"], None, "text", cost="n"),
    "to_int": S(["any"], None, "int", cost="n"), "to_text": S(["any"], None, "text", cost="n"), "to_bool": S(["any"], None, "bool"),
    "type_of": S(["any"], None, "text"),
    "now_plus": S(["int"], None, "text"), "time_of": S(["int"], None, "text"), "epoch": S(["time"], None, "int", cost="n"),
    "time_add": S(["time", "int"], None, "text"), "time_add_months": S(["time", "int"], None, "text"), "time_diff": S(["time", "time"], None, "int"),
    "time_trunc": S(["time", "word"], None, "text"), "time_part": S(["time", "word"], None, "int"),
    "len": S(["any"], None, "int"), "first": S(["list"], None, "any"), "last": S(["list"], None, "any"), "at": S(["list", "int"], None, "any"),
    "sum": S(["list"], None, "int", cost="n"), "count": S(["list"], None, "int", "skips_null", "n"),
    "max_of": S(["list"], None, "any", cost="n"), "min_of": S(["list"], None, "any", cost="n"), "unique": S(["list"], None, "list", cost="n"),
    "list": S(["any"], "any", "list", cost="n"), "reverse": S(["list"], None, "list", cost="n"), "sort": S(["list"], None, "list", cost="n log n"),
    "flatten": S(["list"], None, "list", cost="n"), "compact": S(["list"], None, "list", "skips_null", "n"),
    "index_of": S(["any", "any"], None, "int", cost="n"), "contains": S(["any", "any"], None, "bool", cost="n"),
    "pluck": S(["list", "path"], None, "list", cost="n"),
    "count_by": S(["list", "path"], None, "int", "skips_null", "n"), "sum_by": S(["list", "path"], None, "int", "skips_null", "n"),
    "max_by": S(["list", "path"], None, "any", "skips_null", "n"), "min_by": S(["list", "path"], None, "any", "skips_null", "n"),
    "latest_by": S(["list", "path"], None, "any", "skips_null", "n"), "group_count": S(["list", "path"], None, "list", "skips_null", "n"),
    "avg": S(["list"], None, "text", "skips_null", "n"), "count_distinct": S(["list"], None, "int", "skips_null", "n"),
    "dec": S(["dec"], None, "text"), "dec_add": S(["dec", "dec"], "dec", "text"), "dec_sub": S(["dec", "dec"], None, "text"),
    "dec_mul": S(["dec", "dec"], "dec", "text"), "dec_div": S(["dec", "dec", "int"], None, "text"), "dec_round": S(["dec", "int"], None, "text"),
    "dec_cmp": S(["dec", "dec"], None, "int"), "dec_int": S(["dec"], None, "int"),
    "get": S(["path"], None, "any"), "field": S(["any", "path"], None, "any", cost="n"),
    "has": S(["obj", "text"], None, "bool"), "keys": S(["obj"], None, "list", cost="n log n"), "merge": S(["obj", "obj"], "obj", "obj", cost="n"),
    "if": S(["bool", "any", "any"], None, "any", "lazy"), "case": S(["bool", "any", "any"], "any", "any", "lazy"),
    "coalesce": S(["any"], "any", "any", "reads_absent"), "is_null": S(["any"], None, "bool", "reads_absent"),
    "null_if": S(["any", "any"], None, "any", cost="n"),
    "eq": S(["any", "any"], None, "bool", cost="n"), "ne": S(["any", "any"], None, "bool", cost="n"), "lt": S(["any", "any"], None, "bool"),
    "le": S(["any", "any"], None, "bool"), "gt": S(["any", "any"], None, "bool"), "ge": S(["any", "any"], None, "bool"),
    "in": S(["any", "list"], None, "bool", cost="n"), "not": S(["bool"], None, "bool"),
    "and": S(["bool", "bool"], "bool", "bool", "kleene"), "or": S(["bool", "bool"], "bool", "bool", "kleene"),
    "let": S(["name", "any", "any"], None, "any", "lazy"), "var": S(["name"], None, "any"),
    "map": S(["list", "name", "any"], None, "list", cost="n*body"), "filter": S(["list", "name", "bool"], None, "list", "lazy", "n*body"),
    "all": S(["list", "name", "bool"], None, "bool", "kleene", "n*body"), "any": S(["list", "name", "bool"], None, "bool", "kleene", "n*body"),
    "sort_by": S(["list", "name", "any"], None, "list", cost="n*body"),
}
ACCEPTS = {"int": {"int"}, "num": {"int", "float"}, "text": {"text"}, "bool": {"bool"}, "list": {"list"}, "obj": {"obj"},
           "time": {"text", "int"}, "dec": {"text", "int"}}


def _literal_type(a):
    if isinstance(a, bool): return "bool"
    if automations.is_int(a): return "int"
    if isinstance(a, float): return "float"
    if isinstance(a, str): return "text"
    if a is None: return "null"
    if isinstance(a, list): return "list"
    return "any"                                       # {copy}, {now}, {new} and the other value forms: what they give is checked elsewhere


def arg_type(sig, i):
    args, more = sig[0], sig[1]
    return args[i] if i < len(args) else more


def typecheck(x, what, env=frozenset()):
    """the type x gives; raises automations.Bad when a literal arg or a nested op's result is of a type the op never takes, a var names
    nothing bound around it, or a case has an even number of args. An op with no signature (one added later) is read as any -> any"""
    if not O.is_op(x): return _literal_type(x)
    name, args = x["op"], x["args"]
    sig = SIGNATURES.get(name)
    if name == "case" and len(args) % 2 == 0: raise automations.Bad("%s: case takes pairs of a condition and a value, then a default" % what)
    if name == "var" and args[0] not in env: raise automations.Bad("%s: var %r is bound by no let or macro around it" % (what, args[0]))
    for i, a in enumerate(args):
        want = arg_type(sig, i) if sig else "any"
        if want in ("path", "word", "name"): continue                 # literals, checked by automations_ops._check
        inner = env | {args[BINDS[name][0]]} if name in BINDS and i == BINDS[name][1] else env
        got = typecheck(a, "%s.%s[%d]" % (what, name, i), inner)
        if want in ACCEPTS and got != "any" and got not in ACCEPTS[want]:
            raise automations.Bad("%s: %s's arg %d is %s, never %s" % (what, name, i, "an " + want if want[0] in "aeiou" else "a " + want, got))
    return sig[2] if sig else "any"


def unsigned(arity):
    """the ops of the fixed set with no signature here (each must have one; automations_ops asserts it)"""
    return sorted(set(arity) - set(SIGNATURES))
