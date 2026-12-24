"""How two values compare: numbers exactly, never a number with a text."""



def _finite(v): return v == v and v not in (float("inf"), float("-inf"))


def _digits(t):
    """a JSON number's text as (negative, digits, exponent) with no leading or trailing zero digit, so two texts of one value give one
    triple (0 and -0 both give (False, "", 0))"""
    t = t.lower(); neg = t.startswith("-"); m, _, e = t.lstrip("+-").partition("e"); i, _, f = m.partition(".")
    d = (i + f).lstrip("0"); x = int(e or 0) - len(f)
    if not d: return (False, "", 0)
    return (neg, d.rstrip("0"), x + len(d) - len(d.rstrip("0")))


def exact_number(s):
    """a where's number as find reads it (json.loads' parse_float and parse_int): one a double keeps unchanged, else ValueError. 1e400 and
    1e-400 leave the double's range, 1.00000000000000001 and 9007199254740993 lose digits: SQL and Python would read them apart"""
    v = float(s)
    if not _finite(v) or _digits(repr(v)) != _digits(s): raise ValueError("the number %s is not kept unchanged by a double" % s)
    return int(s) if s.lstrip("-").isdigit() else v


def _num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)


def _same(a, b):
    """JSON equality as SQL's jsonb = has it, at any depth: numbers by value (1 is 1.0), true is never 1, false never 0, null only null"""
    if _num(a) or _num(b): return _num(a) and _num(b) and a == b
    if isinstance(a, list) and isinstance(b, list): return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=False))
    if isinstance(a, dict) and isinstance(b, dict): return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _cmp(op, a, b):
    num = _num
    same = (num(a) and num(b)) or (type(a) is type(b))
    if op == "eq": return _same(a, b)
    if op == "ne": return not _same(a, b)
    if op in ("lt", "le", "gt", "ge"):
        if not (same and (num(a) or isinstance(a, str))): return False
        return {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]
    if op == "in": return isinstance(b, list) and any(_same(a, y) for y in b)
    if op == "contains":
        if isinstance(a, list): return any(_same(y, b) for y in a)
        return isinstance(a, str) and isinstance(b, str) and b in a
    if op == "starts_with": return isinstance(a, str) and isinstance(b, str) and a.startswith(b)
    return False
