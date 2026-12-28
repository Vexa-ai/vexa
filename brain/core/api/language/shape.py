"""The operations of a value: one fixed set, and what each takes.

An op tree is {"op": <name>, "args": [<value>, ...]}, one fixed op set, evaluated in this process. Args are values, so ops nest. No I/O,
no service name, no library: the one outside thing an op reads is the run's own clock (now_plus). Anything that does not compute (a wrong
type, an absent arg, a division by zero, a whole number past 2^53) is absent, (False, None): never a guess.

The guard is always on: a tree holds at most NODES nodes (each op and each arg is one) and is at most DEPTH ops deep (too_big). The
checker refuses a bigger tree; the evaluator answers it absent. So is the value guard, at run time: a text an op reads or makes is at
most STR_TOP characters, a list at most LIST_TOP items (concat, join, replace and split are measured before they build); past it the op is
absent. No op costs more than a sort of what it reads (unique goes by a canonical key).

This file holds the ops; core.py checks a tree and runs it."""

import datetime
import decimal
import re
import urllib.parse

from core.api.language import clock as language_clock
from core.api.language import compare
from core.api.language import convert
from core.api.language import forms
from core.api.language import op_size
from core.api.language import paths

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
        if n > op_size.NODES: return "an op tree holds at most %d nodes" % op_size.NODES
        if is_op(y):
            if d > op_size.DEPTH: return "an op tree is at most %d ops deep" % op_size.DEPTH
            if isinstance(y["args"], list): todo.extend((a, d + 1) for a in y["args"][:op_size.NODES])
    return None


# ---- the ops ------------------------------------------------------------------------------------------------------------
def _int(x):
    if not forms.is_int(x): raise op_size.No
    return x


def _top(r):
    if abs(r) > op_size.INT_TOP: raise op_size.No
    return r


def _str(x):
    if not isinstance(x, str) or len(x) > op_size.STR_TOP: raise op_size.No
    return x


def _list(x):
    if not isinstance(x, list) or len(x) > op_size.LIST_TOP: raise op_size.No
    return x


def _room(n, top=op_size.STR_TOP):       # the size an op is about to build, measured first
    if n > top: raise op_size.No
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
    _room(s.count(sep) + 1, op_size.LIST_TOP)
    return s.split(sep)


def _fold(f, xs):
    out = _int(xs[0])
    for y in xs[1:]: out = _top(f(out, _int(y)))
    return _top(out)


def _quot(a, b):                 # SQL's div: toward zero
    a, b = _int(a), _int(b)
    if b == 0: raise op_size.No
    q = abs(a) // abs(b)
    return _top(q if (a < 0) == (b < 0) else -q)


def _mod(a, b):                  # SQL's mod: the sign of the dividend, a = b * div(a, b) + mod(a, b)
    return _top(_int(a) - _int(b) * _quot(a, b))


def _nonempty(x):
    if not x: raise op_size.No
    return x


def _same_kind(xs):
    if not xs or not (all(forms.is_int(y) for y in xs) or all(isinstance(y, str) for y in xs)): raise op_size.No
    return xs


def _slice(x, start, end=None):
    if isinstance(x, str): x = _str(x)
    else: x = _list(x)
    return x[_int(start):(None if end is None else _int(end))]


def _at(xs, i):
    xs, i = _list(xs), _int(i)
    if not -len(xs) <= i < len(xs): raise op_size.No
    return xs[i]


def _field(x, path):             # a path inside a computed value (an item of a list); a get reads one from a root
    v = paths.walk(x, _str(path))
    if v is paths.MISSING: raise op_size.No
    return v


def _url_host(s):
    s = _str(s)
    if len(s) > 2048: raise op_size.No
    try: u = urllib.parse.urlsplit(s.strip()); h = u.hostname
    except ValueError: raise op_size.No from None
    if u.scheme not in ("http", "https") or not h or not convert.LINK_HOST.match(h): raise op_size.No
    return h


def _email_domain(s):
    d = convert.at_host(s)
    if d is None: raise op_size.No
    return d


def _conv(c):
    def f(x):
        ok, v = convert.convert(c, x)
        if not ok: raise op_size.No
        return v
    return f


def _now_plus(s, clock=None):
    if abs(_int(s)) > op_size.NOW_TOP: raise op_size.No
    return ((clock or datetime.datetime.now(datetime.timezone.utc)) + datetime.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_of(e):
    if not 0 <= _int(e) < op_size.TIME_TOP: raise op_size.No
    return datetime.datetime.fromtimestamp(e, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(x):
    """a time as whole Unix seconds: an RFC 3339 text with a zone (a fraction rounded down), or whole Unix seconds as they are"""
    if not isinstance(x, str): return _top(_int(x))
    t = language_clock.epoch(_str(x))
    if t is None: raise op_size.No
    return _top(int(t // 1))


def canon(v, work):
    """a hashable key equal for two values exactly when compare._same holds: numbers by value (1 is 1.0), a bool never a number.
    Numbers key as text, so every key hashes through a str (randomised per process): crafted numbers cannot collide into one bucket
    (int hashes are not randomised: k * (2^61 - 1) all hash alike). A whole number past 2^53 is absent (the op set's whole-number rule).
    work: the evaluation's visits left; none left is absent"""
    work[0] -= 1
    if work[0] < 0: raise op_size.BudgetSpent
    if isinstance(v, bool): return ("b", v)
    if isinstance(v, int):
        if abs(v) > op_size.INT_TOP: raise op_size.No
        return ("n", str(v))
    if isinstance(v, float):
        return ("n", str(int(v))) if v.is_integer() and abs(v) <= op_size.INT_TOP else ("n", repr(v))   # 1.0 keys as 1; no int past 2^53 gets here
    if isinstance(v, str): return ("s", v)
    if v is None: return ("z",)
    if isinstance(v, list): return ("l", tuple(canon(y, work) for y in v))
    if isinstance(v, dict): return ("d", frozenset((k, canon(y, work)) for k, y in v.items()))
    raise op_size.No


def _unique(xs, work):           # first of each, in order; one pass over a set of canonical keys, within the evaluation's work budget
    seen, out = set(), []
    for y in _list(xs):
        k = canon(y, work)
        if k not in seen: seen.add(k); out.append(y)
    return out


def _bool(x):
    if not isinstance(x, bool): raise op_size.No
    return x


# ---- lists, text, whole numbers, exact decimals ------------------------------------------------------------------------
DEC_RX = re.compile(r"-?[0-9]{1,38}(\.[0-9]{1,18})?\Z")
_DEC = decimal.Context(prec=80, rounding=decimal.ROUND_HALF_EVEN, traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow,
                       decimal.Inexact])          # add, sub, mul and quantize are exact or absent: never rounded twice
_DIV = decimal.Context(prec=80, rounding=decimal.ROUND_HALF_EVEN, traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow])


def _dec(x):
    """an exact decimal from a whole number or a decimal text ("12.30", "-0.5"); a float is never one (it is not exact)"""
    if forms.is_int(x): x = str(_top(x))
    if not isinstance(x, str) or not DEC_RX.match(x): raise op_size.No
    return decimal.Decimal(x)


def _dec_out(d):
    """the decimal as text, at most DEC_DIGITS digits and DEC_SCALE after the point, trailing zeros after the point dropped"""
    try: d = d.quantize(decimal.Decimal(1).scaleb(-op_size.DEC_SCALE), context=_DIV) if d.as_tuple().exponent < -op_size.DEC_SCALE else d
    except decimal.DecimalException: raise op_size.No from None
    t = format(d, "f")
    if "." in t: t = t.rstrip("0").rstrip(".")
    if t in ("-0", ""): t = "0"
    if len(t.replace("-", "").replace(".", "")) > op_size.DEC_DIGITS: raise op_size.No
    return t


def _dec_fold(f, xs):
    try:
        out = _dec(xs[0])
        for y in xs[1:]: out = f(out, _dec(y))
        return _dec_out(out)
    except decimal.DecimalException: raise op_size.No from None


def _scale(n):
    if not 0 <= _int(n) <= op_size.DEC_SCALE: raise op_size.No
    return n


def _dec_div(a, b, scale):
    a, b, scale = _dec(a), _dec(b), _scale(scale)
    if not b: raise op_size.No
    try: return _dec_out(_DIV.divide(a, b).quantize(decimal.Decimal(1).scaleb(-scale), context=_DIV))
    except decimal.DecimalException: raise op_size.No from None


def _dec_round(a, scale):
    try: return _dec_out(_dec(a).quantize(decimal.Decimal(1).scaleb(-_scale(scale)), context=_DIV))
    except decimal.DecimalException: raise op_size.No from None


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
        _room(len(out), op_size.LIST_TOP)
    return out


def _index_of(x, y):             # the first place y is, -1 when it is not there; in a text, y is a text inside it
    if isinstance(x, str): return _str(x).find(_str(y))
    for i, z in enumerate(_list(x)):
        if compare._same(z, y): return i
    return -1


def _pluck(xs, path):            # the value at path in each item; an item without it gives null, so places stay
    out = []
    for y in _list(xs):
        v = paths.walk(y, _str(path))
        out.append(None if v is paths.MISSING else v)
    return out


def _pad_left(s, n, ch):
    s, n, ch = _str(s), _int(n), _str(ch)
    if len(ch) != 1: raise op_size.No
    return ch * max(_room(n) - len(s), 0) + s


def _clamp(x, lo, hi):
    x, lo, hi = _int(x), _int(lo), _int(hi)
    if lo > hi: raise op_size.No
    return min(max(x, lo), hi)
