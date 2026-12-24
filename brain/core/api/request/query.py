"""The parameters of a request's address, read one by one: a yes or no, a list of names, a whole number. What does not fit is a 400."""

from core.api.request import errors


def flag(q, k):
    v = q.get(k, [None])[0]
    if v not in (None, "", "0", "1"): raise errors.Fail(400, "%s is 1 or 0" % k)
    return v == "1"


def names(q, k, allowed=None, most=100):
    """a list parameter, repeated (k=a&k=b) or comma-separated (k=a,b) alike: at most `most` names of at most 100 characters,
    each one of `allowed` when given; a repeat counts once"""
    v = list(dict.fromkeys(x for s in q.get(k, []) for x in str(s).split(",") if x))
    if len(v) > most or any(len(x) > 100 for x in v): raise errors.Fail(400, "%s: at most %d names of at most 100 characters" % (k, most))
    if allowed is not None and any(x not in allowed for x in v): raise errors.Fail(400, "%s: each one of %s" % (k, str(allowed)))
    return v


def number(q, k, lo, hi, default):
    v = q.get(k, [None])[0]
    if v in (None, ""): return default
    try: v = int(v)
    except ValueError as exc: raise errors.Fail(400, "%s must be a number" % k) from exc
    if not lo <= v <= hi: raise errors.Fail(400, "%s must be %d..%d" % (k, lo, hi))
    return v
