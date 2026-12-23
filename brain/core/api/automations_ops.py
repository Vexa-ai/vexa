"""automations_ops.py · the op-tree value (14 Dec 2026): {"op": <name>, "args": [<value>, ...]}, one fixed op set, evaluated in this
process. Args are values, so ops nest. No I/O, no service name, no library: the one outside thing an op reads is the worker's own clock
(now_plus). Each op maps one-to-one to a SQL function later. Anything that does not compute (a wrong type, an absent arg, a division by
zero, a whole number past 2^53) is absent, (False, None): never a guess.

The guard is always on: a tree holds at most
NODES nodes (each op and each arg is one) and is at most DEPTH ops deep. The checker refuses a bigger tree; the evaluator answers it absent.
So is the value guard, at run time: a text an op reads or makes is at most STR_TOP characters, a list at most LIST_TOP items (concat, join,
replace and split are measured before they build); past it the op is absent. Every op is linear in what it reads (unique by a canonical key).

  is_op(x)                         x is the form: an object whose keys are exactly op and args
  too_big(x)    -> None | why      the guard
  check(x, what, leaf, path_rx)    raises automations.Bad unless x is a valid tree; leaf(arg, what) checks an arg that is not an op
  run(x, leaf, get, clock) -> (ok, value)  leaf(arg) -> (ok, value) for an arg that is not an op; get(path) -> the value there or
                                   automations.MISSING; clock: the time now_plus counts from (default: this process's clock, now;
                                   automations.value passes the run's own, one per run)
  uses_clock(x)                    the tree reads the clock (now_plus): its value is new on every run
  paths(x)                         the paths its get ops read"""
import datetime, decimal, re, urllib.parse
import automations

NODES, DEPTH = 64, 8
INT_TOP = 2 ** 53                       # whole numbers, as the multiplied value: every result at most 2^53 either way
NOW_TOP = 366 * 86400                   # now_plus: at most 366 days either way (now_time's own bound)
UNIQUE_WORK = 100000                    # unique: at most this many element visits (nested ones too) over a whole evaluation
STR_TOP, LIST_TOP = 65536, 10000        # the cost guard on values (always on, as NODES): a text an op reads or makes is at most STR_TOP
                                        # characters, a list at most LIST_TOP items; concat, join, replace and split are measured BEFORE
                                        # they build, so no tree can grow a value past these, however it nests
DEC_DIGITS, DEC_SCALE = 38, 18           # an exact decimal: at most 38 digits in all and 18 after the point (SQL's numeric(38, 18) reads it)
TIME_TOP = 32503680000                  # time_of: whole Unix seconds before the year 3000 (epoch_ms's bound)
N: int = NODES - 1                      # the most args an op can hold
ARITY = {
    "add": (2, N), "sub": (2, 2), "mul": (2, N), "div": (2, 2), "mod": (2, 2), "min": (2, N), "max": (2, N),
    "lower": (1, 1), "upper": (1, 1), "trim": (1, 1), "concat": (1, N), "split": (2, 2), "join": (2, 2), "replace": (3, 3),
    "slice": (2, 3), "starts_with": (2, 2),
    "url_host": (1, 1), "email_domain": (1, 1), "to_int": (1, 1), "to_text": (1, 1),
    "now_plus": (1, 1), "time_of": (1, 1), "epoch": (1, 1),
    "len": (1, 1), "first": (1, 1), "last": (1, 1), "at": (2, 2), "sum": (1, 1), "count": (1, 1), "max_of": (1, 1), "min_of": (1, 1),
    "unique": (1, 1),
    "list": (1, N), "reverse": (1, 1), "sort": (1, 1), "flatten": (1, 1), "compact": (1, 1), "index_of": (2, 2), "contains": (2, 2),
    "pluck": (2, 2), "ends_with": (2, 2), "pad_left": (3, 3), "abs": (1, 1), "clamp": (3, 3),
    "dec": (1, 1), "dec_add": (2, N), "dec_sub": (2, 2), "dec_mul": (2, N), "dec_div": (3, 3), "dec_round": (2, 2), "dec_cmp": (2, 2),
    "dec_int": (1, 1),
    "get": (1, 1), "field": (2, 2), "if": (3, 3), "coalesce": (1, N), "eq": (2, 2), "lt": (2, 2), "gt": (2, 2), "in": (2, 2), "not": (1, 1),
    "and": (2, N), "or": (2, N),
}
ABSENT = (False, None)


class No(Exception):
    pass


class BudgetSpent(Exception):
    """the evaluation's work or cost budget ran out (seam A, security C2): never caught by an op, only by run(), so the whole tree is
    absent and no case, is_null, filter, coalesce or and/or can turn a spent budget into an answer"""


def is_op(x): return isinstance(x, dict) and set(x) == {"op", "args"}


def size(x, cap):
    """how many nodes the tree has (each op and each arg), counted up to cap + 1 (it stops there)"""
    n, todo = 0, [x]
    while todo and n <= cap:
        y = todo.pop(); n += 1
        if is_op(y) and isinstance(y["args"], list): todo.extend(y["args"][:cap + 1])
    return n


def too_big(x):
    """why the tree is past the guard (more than NODES nodes, or more than DEPTH ops deep), or None; stops at the first node past it"""
    n, todo = 0, [(x, 1)]
    while todo:
        y, d = todo.pop(); n += 1
        if n > NODES: return "an op tree holds at most %d nodes" % NODES
        if is_op(y):
            if d > DEPTH: return "an op tree is at most %d ops deep" % DEPTH
            if isinstance(y["args"], list): todo.extend((a, d + 1) for a in y["args"][:NODES])
    return None


def _shape(x, what):
    name, args = x["op"], x["args"]
    if not isinstance(name, str) or name not in ARITY: raise automations.Bad("%s: op %r is not one of the fixed set" % (what, name))
    lo, hi = ARITY[name]
    if not isinstance(args, list) or not lo <= len(args) <= hi:
        raise automations.Bad("%s: %s takes %s" % (what, name, "%d args" % lo if lo == hi else "%d to %d args" % (lo, hi)))
    return name, args


def check(x, what, leaf, path_rx):
    why = too_big(x)
    if why: raise automations.Bad("%s: %s" % (what, why))
    _check(x, what, leaf, path_rx)


def _check(x, what, leaf, path_rx):
    name, args = _shape(x, what)
    if name == "get": automations._s(args[0], path_rx, what + " get path"); return     # a literal path, checked as a copy's
    if name in ("field", "pluck"): automations._s(args[1], automations.MPATH, what + " %s path" % name)             # a literal path too: what a tree reads shows in the tree
    for i, want in {**_time.LITERAL_ARGS.get(name, {}), **_more.LITERAL_ARGS.get(name, {})}.items():      # a path, a unit or a part is a literal, so what a tree reads shows in it
        if i < len(args) and want == "path": automations._s(args[i], automations.MPATH, "%s %s path" % (what, name))
        elif i < len(args) and want == "name": automations._s(args[i], _more.NAME, "%s %s name" % (what, name))
        elif i < len(args) and args[i] not in want: raise automations.Bad("%s: %s's arg %d is one of %s" % (what, name, i, ", ".join(sorted(want))))
    for i, a in enumerate(args):
        if is_op(a): _check(a, "%s.%s[%d]" % (what, name, i), leaf, path_rx)
        else: leaf(a, "%s.%s[%d]" % (what, name, i))


def typecheck_body(b):
    """why a Mapping or Automation body being written holds an op tree whose types never compute (automations_ops_more.typecheck), or
    None. Run on new writes only (server.refused_body), never on a kept body: a stored tree with a wrong type ran absent before and still
    does, and the worker does not stop over it"""
    todo = [b]
    while todo:
        x = todo.pop()
        if is_op(x):
            if too_big(x): continue                                  # the checker answers that one
            try: _more.typecheck(x, "op tree")
            except automations.Bad as e: return str(e)
        elif isinstance(x, dict): todo.extend(x.values())
        elif isinstance(x, list): todo.extend(x)
    return None


def paths(x, d=1):
    """every path a get in the tree reads (the scanners that look for copies read these as copies); a tree past the guard reads "?"
    (it is refused anyway)"""
    if not is_op(x) or not isinstance(x["args"], list): return []
    if d > DEPTH: return ["?"]
    if x["op"] == "get": return [p for p in x["args"][:1] if isinstance(p, str)]
    return [p for a in x["args"] for p in paths(a, d + 1)]


def uses_clock(x, d=1):
    if not is_op(x) or not isinstance(x["args"], list): return False
    return d > DEPTH or x["op"] == "now_plus" or any(automations.is_now(a) or uses_clock(a, d + 1) for a in x["args"])   # a {now} arg reads it too


def run(x, leaf, get, clock=None):
    if too_big(x): return ABSENT
    try: return _run(x, leaf, get, clock, [UNIQUE_WORK, COST_TOP])
    except BudgetSpent: return ABSENT


def _run(x, leaf, get, clock, work):
    try: name, args = _shape(x, "op")
    except automations.Bad: return ABSENT
    ev = lambda a: _run(a, leaf, get, clock, work) if is_op(a) else leaf(a)
    if name == "get":
        v = get(args[0]) if isinstance(args[0], str) else automations.MISSING
        return ABSENT if v is automations.MISSING else (True, v)
    if name in _more.SPECIAL:                    # seam A: let, var, case, is_null, the list macros: they read only the args they need
        try: return _more.SPECIAL[name](args, lambda a, gg: _run(a, leaf, gg, clock, work) if is_op(a) else leaf(a), get, work)
        except (No, RecursionError): return ABSENT
    if name == "coalesce":                       # the first arg present and not null
        for a in args:
            ok, v = ev(a)
            if ok and v is not None: return True, v
        return ABSENT
    if name == "if":                             # only the branch taken is read
        ok, c = ev(args[0])
        return ev(args[1] if c else args[2]) if ok and isinstance(c, bool) else ABSENT
    if name in ("and", "or"):                   # three-valued (Kleene, as SQL's AND / OR with NULL): and is false when an arg is false,
        vals = []                                # else absent when an arg is absent, else true; or is true when an arg is true, else
        for a in args:                           # absent when one is absent, else false. Absent is not read as false, so not() over
            ok, v = ev(a)                        # it stays absent and a deny guard is not met on missing or capped data. A present
            if ok and not isinstance(v, bool): return ABSENT     # arg that is not true or false: absent
            vals.append(v if ok else None)
        decide = name == "or"                    # the value that settles it: true for or, false for and
        if decide in vals: return True, decide
        return ABSENT if None in vals else (True, not decide)
    vals = []
    for a in args:
        ok, v = ev(a)
        if not ok: return ABSENT
        vals.append(v)
    _charge(vals, work)                          # seam A, security: every op pays for the size of what it reads, so nesting is never free
    try:
        r = _now_plus(vals[0], clock) if name == "now_plus" else _unique(vals[0], work) if name == "unique" else OPS[name](*vals)
        if (isinstance(r, str) and len(r) > STR_TOP) or (isinstance(r, list) and len(r) > LIST_TOP): raise No
        return True, r
    except (No, RecursionError): return ABSENT


TEXT_UNIT = 256                                  # characters of a text that cost one unit of work
COST_TOP = 1000000                               # units of work one evaluation may spend on what its ops read (_charge); an expression-cost guard


def _charge(vals, work):
    """spend the full size of the evaluated args, at every depth (each value, list item and object entry one unit; a text one more unit
    per TEXT_UNIT characters), from the evaluation's cost budget (COST_TOP; work[1]). The walk stops the moment the budget is spent and
    raises BudgetSpent, so a value far bigger than the budget costs no more than the budget to find out. Each op reads its args at most
    a constant number of times, so a tree's whole cost, however nested (a macro's body runs once per item and pays each time), is
    bounded by the budget: a tree past it is absent, fast (security, seam A: a list of lists of 10,000 costs 10,000, not 2)"""
    todo = list(vals)
    while todo:
        v = todo.pop()
        work[1] -= 1 + (len(v) // TEXT_UNIT if isinstance(v, str) else 0)
        if work[1] < 0: raise BudgetSpent
        if isinstance(v, list): todo.extend(v)
        elif isinstance(v, dict): todo.extend(v.values())
    return True


# ---- the ops ------------------------------------------------------------------------------------------------------------
def _int(x):
    if not automations.is_int(x): raise No
    return x


def _top(r):
    if abs(r) > INT_TOP: raise No
    return r


def _str(x):
    if not isinstance(x, str) or len(x) > STR_TOP: raise No
    return x


def _list(x):
    if not isinstance(x, list) or len(x) > LIST_TOP: raise No
    return x


def _room(n, top=STR_TOP):       # the size an op is about to build, measured first
    if n > top: raise No
    return n


def _concat(*a):
    parts = [_str(x) for x in a]; _room(sum(map(len, parts)))
    return "".join(parts)


def _join(xs, sep):
    parts, sep = [_str(x) for x in _list(xs)], _str(sep)
    _room(sum(map(len, parts)) + len(sep) * max(len(parts) - 1, 0))
    return sep.join(parts)


def _replace(s, old, new):
    s, old, new = _str(s), _nonempty(_str(old)), _str(new)
    _room(len(s) + s.count(old) * (len(new) - len(old)))
    return s.replace(old, new)


def _split(s, sep):
    s, sep = _str(s), _nonempty(_str(sep))
    _room(s.count(sep) + 1, LIST_TOP)
    return s.split(sep)


def _fold(f, xs):
    out = _int(xs[0])
    for y in xs[1:]: out = _top(f(out, _int(y)))
    return _top(out)


def _quot(a, b):                 # SQL's div: toward zero
    a, b = _int(a), _int(b)
    if b == 0: raise No
    q = abs(a) // abs(b)
    return _top(q if (a < 0) == (b < 0) else -q)


def _mod(a, b):                  # SQL's mod: the sign of the dividend, a = b * div(a, b) + mod(a, b)
    return _top(_int(a) - _int(b) * _quot(a, b))


def _nonempty(x):
    if not x: raise No
    return x


def _same_kind(xs):
    if not xs or not (all(automations.is_int(y) for y in xs) or all(isinstance(y, str) for y in xs)): raise No
    return xs


def _slice(x, start, end=None):
    if isinstance(x, str): x = _str(x)
    else: x = _list(x)
    return x[_int(start):(None if end is None else _int(end))]


def _at(xs, i):
    xs, i = _list(xs), _int(i)
    if not -len(xs) <= i < len(xs): raise No
    return xs[i]


def _field(x, path):             # a path inside a computed value (an item of a list); a get reads one from a root
    v = automations.walk(x, _str(path))
    if v is automations.MISSING: raise No
    return v


def _url_host(s):
    s = _str(s)
    if len(s) > 2048: raise No
    try: u = urllib.parse.urlsplit(s.strip()); h = u.hostname
    except ValueError: raise No from None
    if u.scheme not in ("http", "https") or not h or not automations.LINK_HOST.match(h): raise No
    return h


def _email_domain(s):
    d = automations.at_host(s)
    if d is None: raise No
    return d


def _conv(c):
    def f(x):
        ok, v = automations.convert(c, x)
        if not ok: raise No
        return v
    return f


def _now_plus(s, clock=None):
    if abs(_int(s)) > NOW_TOP: raise No
    return ((clock or datetime.datetime.now(datetime.timezone.utc)) + datetime.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_of(e):
    if not 0 <= _int(e) < TIME_TOP: raise No
    return datetime.datetime.fromtimestamp(e, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(x):
    """a time as whole Unix seconds: an RFC 3339 text with a zone (a fraction rounded down), or whole Unix seconds as they are"""
    if not isinstance(x, str): return _top(_int(x))
    t = automations.epoch(_str(x))
    if t is None: raise No
    return _top(int(t // 1))


def canon(v, work):
    """a hashable key equal for two values exactly when automations._same holds: numbers by value (1 is 1.0), a bool never a number.
    Numbers key as text, so every key hashes through a str (randomised per process): crafted numbers cannot collide into one bucket
    (int hashes are not randomised: k * (2^61 - 1) all hash alike). A whole number past 2^53 is absent (the op set's whole-number rule).
    work: the evaluation's visits left; none left is absent"""
    work[0] -= 1
    if work[0] < 0: raise BudgetSpent
    if isinstance(v, bool): return ("b", v)
    if isinstance(v, int):
        if abs(v) > INT_TOP: raise No
        return ("n", str(v))
    if isinstance(v, float):
        return ("n", str(int(v))) if v.is_integer() and abs(v) <= INT_TOP else ("n", repr(v))   # 1.0 keys as 1; no int past 2^53 gets here
    if isinstance(v, str): return ("s", v)
    if v is None: return ("z",)
    if isinstance(v, list): return ("l", tuple(canon(y, work) for y in v))
    if isinstance(v, dict): return ("d", frozenset((k, canon(y, work)) for k, y in v.items()))
    raise No


def _unique(xs, work):           # first of each, in order; one pass over a set of canonical keys, within the evaluation's work budget
    seen, out = set(), []
    for y in _list(xs):
        k = canon(y, work)
        if k not in seen: seen.add(k); out.append(y)
    return out


def _bool(x):
    if not isinstance(x, bool): raise No
    return x


# ---- seam A (16 Dec 2026): lists, text, whole numbers, exact decimals; additive, the ops above unchanged -------------------
DEC_RX = re.compile(r"-?[0-9]{1,38}(\.[0-9]{1,18})?\Z")
_DEC = decimal.Context(prec=80, rounding=decimal.ROUND_HALF_EVEN, traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow,
                       decimal.Inexact])          # add, sub, mul and quantize are exact or absent: never rounded twice
_DIV = decimal.Context(prec=80, rounding=decimal.ROUND_HALF_EVEN, traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow])


def _dec(x):
    """an exact decimal from a whole number or a decimal text ("12.30", "-0.5"); a float is never one (it is not exact)"""
    if automations.is_int(x): x = str(_top(x))
    if not isinstance(x, str) or not DEC_RX.match(x): raise No
    return decimal.Decimal(x)


def _dec_out(d):
    """the decimal as text, at most DEC_DIGITS digits and DEC_SCALE after the point, trailing zeros after the point dropped"""
    try: d = d.quantize(decimal.Decimal(1).scaleb(-DEC_SCALE), context=_DIV) if d.as_tuple().exponent < -DEC_SCALE else d
    except decimal.DecimalException: raise No from None
    t = format(d, "f")
    if "." in t: t = t.rstrip("0").rstrip(".")
    if t in ("-0", ""): t = "0"
    if len(t.replace("-", "").replace(".", "")) > DEC_DIGITS: raise No
    return t


def _dec_fold(f, xs):
    try:
        out = _dec(xs[0])
        for y in xs[1:]: out = f(out, _dec(y))
        return _dec_out(out)
    except decimal.DecimalException: raise No from None


def _scale(n):
    if not 0 <= _int(n) <= DEC_SCALE: raise No
    return n


def _dec_div(a, b, scale):
    a, b, scale = _dec(a), _dec(b), _scale(scale)
    if not b: raise No
    try: return _dec_out(_DIV.divide(a, b).quantize(decimal.Decimal(1).scaleb(-scale), context=_DIV))
    except decimal.DecimalException: raise No from None


def _dec_round(a, scale):
    try: return _dec_out(_dec(a).quantize(decimal.Decimal(1).scaleb(-_scale(scale)), context=_DIV))
    except decimal.DecimalException: raise No from None


def _dec_int(a):                 # toward zero, as _quot
    return _top(int(_dec(a)))


def _sort(xs):
    xs = _list(xs)
    return sorted(_same_kind(xs)) if xs else []


def _flatten(xs):
    out = []
    for y in _list(xs):
        if isinstance(y, list): out.extend(_list(y))
        else: out.append(y)
        _room(len(out), LIST_TOP)
    return out


def _index_of(x, y):             # the first place y is, -1 when it is not there; in a text, y is a text inside it
    if isinstance(x, str): return _str(x).find(_str(y))
    for i, z in enumerate(_list(x)):
        if automations._same(z, y): return i
    return -1


def _pluck(xs, path):            # the value at path in each item; an item without it gives null, so places stay
    out = []
    for y in _list(xs):
        v = automations.walk(y, _str(path))
        out.append(None if v is automations.MISSING else v)
    return out


def _pad_left(s, n, ch):
    s, n, ch = _str(s), _int(n), _str(ch)
    if len(ch) != 1: raise No
    return ch * max(_room(n) - len(s), 0) + s


def _clamp(x, lo, hi):
    x, lo, hi = _int(x), _int(lo), _int(hi)
    if lo > hi: raise No
    return min(max(x, lo), hi)


OPS = {
    "add": lambda *a: _fold(lambda x, y: x + y, a), "sub": lambda a, b: _top(_int(a) - _int(b)),
    "mul": lambda *a: _fold(lambda x, y: x * y, a), "div": _quot, "mod": _mod,
    "min": lambda *a: min(_int(x) for x in a), "max": lambda *a: max(_int(x) for x in a),
    "lower": lambda s: _str(s).lower(), "upper": lambda s: _str(s).upper(), "trim": lambda s: _str(s).strip(),
    "concat": _concat, "split": _split, "join": _join, "replace": _replace,
    "slice": _slice, "starts_with": lambda s, p: _str(s).startswith(_str(p)),
    "url_host": _url_host, "email_domain": _email_domain, "to_int": _conv("int"), "to_text": _conv("string"),
    "now_plus": _now_plus, "time_of": _time_of, "epoch": _epoch,
    "len": lambda x: len(_slice(x, 0)),
    "first": lambda xs: _nonempty(_list(xs))[0], "last": lambda xs: _nonempty(_list(xs))[-1], "at": _at,
    "sum": lambda xs: _fold(lambda x, y: x + y, [0] + _list(xs)),
    "count": lambda xs: sum(1 for y in _list(xs) if y is not None),
    "field": _field, "max_of": lambda xs: max(_same_kind(_list(xs))), "min_of": lambda xs: min(_same_kind(_list(xs))),
    "unique": None,                                       # run by _run with the evaluation's work budget
    "eq": lambda a, b: automations._cmp("eq", a, b), "lt": lambda a, b: automations._cmp("lt", a, b),
    "gt": lambda a, b: automations._cmp("gt", a, b), "in": lambda a, b: automations._cmp("in", a, _list(b)),
    "not": lambda b: not _bool(b),
    "list": lambda *a: list(a), "reverse": lambda xs: _list(xs)[::-1], "sort": _sort, "flatten": _flatten,
    "compact": lambda xs: [y for y in _list(xs) if y is not None], "index_of": _index_of,
    "contains": lambda x, y: _index_of(x, y) >= 0, "pluck": _pluck, "ends_with": lambda s, p: _str(s).endswith(_str(p)),
    "pad_left": _pad_left, "abs": lambda x: abs(_int(x)), "clamp": _clamp,
    "dec": lambda a: _dec_fold(None, [a]), "dec_add": lambda *a: _dec_fold(_DEC.add, a),
    "dec_sub": lambda a, b: _dec_fold(_DEC.subtract, [a, b]), "dec_mul": lambda *a: _dec_fold(_DEC.multiply, a),
    "dec_div": _dec_div, "dec_round": _dec_round, "dec_cmp": lambda a, b: (_dec(a) > _dec(b)) - (_dec(a) < _dec(b)), "dec_int": _dec_int,
}
import automations_ops_time as _time            # seam A: the time and aggregate ops live there, one fixed set with these
assert not (set(_time.ARITY) & set(ARITY)) and set(_time.OPS) == set(_time.ARITY)
ARITY.update(_time.ARITY); OPS.update(_time.OPS)
import automations_ops_more as _more            # seam A: binding, branching, null, object, type and the list macros; every op's signature
assert not (set(_more.ARITY) & set(ARITY)) and set(_more.OPS) == set(_more.ARITY) and set(_more.SPECIAL) <= set(_more.ARITY)
ARITY.update(_more.ARITY); OPS.update(_more.OPS)
assert not _more.unsigned(ARITY), _more.unsigned(ARITY)
assert set(OPS) | {"get", "if", "coalesce", "and", "or"} == set(ARITY)
