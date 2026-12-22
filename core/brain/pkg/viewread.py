"""pkg.viewread · the reference reader of a projection's shape (pkg/view.py): what each field of the read answers, given the record
as read and the time it is read at. The Shell answers the same shape in its own code (host.js); this one pins the meaning in
pkg's tests, so the two can be held to the same cases. The contract it follows is written in pkg/README.md ("A View's read").

    read(shape, node, now) -> {field: value}; a field whose value is missing is left out

node: the record as one read gives it, {"id", "body": {...}, "at", "facts": [{id, at, by, body: {kind, ...}}],
"ends": [{kind: <link code>, dir, id, body: {kind, ...}, at, ends?: [...]}]}; now: when it is read (a datetime with its zone,
or seconds since 1970 UTC).
"""
import json, math, re
from datetime import datetime, timedelta, timezone

TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})$")
MISSING = None


def seconds(v):
    """an ISO-8601 time with its zone ("2026-12-13T09:30:00Z", "...+02:00", fractions allowed) -> seconds since 1970 UTC;
    anything else (a number, a date alone, a time with no zone) -> None"""
    m = TIME.match(v) if isinstance(v, str) else None
    if not m: return None
    y, mo, d, h, mi, s, frac, zone = m.groups()
    try: t = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0), tzinfo=timezone.utc)
    except ValueError: return None
    if zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        t -= sign * timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
    return t.timestamp() + (float(frac) if frac else 0.0)


def _is_path(v):
    return isinstance(v, str) and (v == "@" or v.startswith("@/") or v.startswith("/p"))


def _at(ptr, scope):
    """a path: /p/0/<...> into the read (/p/0/body/<field> the record's field), @/<...> into the item, @ the item itself"""
    if ptr == "@": return scope.get("@")
    root, rest = (scope.get("@"), ptr[2:]) if ptr.startswith("@/") else ({"p": scope["p"]}, ptr[1:])
    x = root
    for seg in rest.split("/") if rest else []:
        if isinstance(x, dict): x = x.get(seg)
        elif isinstance(x, list) and seg.isdigit() and int(seg) < len(x): x = x[int(seg)]
        else: return MISSING
    return x


def _items(src, scope):
    """what $each goes over: a path to a list, {"$facts": "/p", kinds}, or {"$ends": "/p" or "@", kind, dir, code}"""
    if isinstance(src, str):
        v = _at(src, scope)
        return list(v) if isinstance(v, list) else []
    if "$facts" in src:
        return [f for f in scope["p"][0].get("facts") or [] if (f.get("body") or {}).get("kind") in src.get("kinds", ())]
    owner = scope["p"][0] if src["$ends"] == "/p" else scope.get("@") or {}
    code = src.get("code")
    return [e for e in owner.get("ends") or []
            if (not src.get("kind") or (e.get("body") or {}).get("kind") == src["kind"]) and (not src.get("dir") or e.get("dir") == src["dir"])
            and (code is None or (e.get("kind") in code if isinstance(code, list) else e.get("kind") == code))]


def sort_key(v):
    """what order_by sorts on: numbers, then times (by the moment), then text; anything else (missing, a boolean, a list) is None,
    and sorts last whichever way"""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v): return (0, v)
    if isinstance(v, str):
        t = seconds(v)
        return (1, t) if t is not None else (2, v)
    return None


def arrange(e, items, scope):
    """the kept items in order_by's order (desc: largest or newest first; equal ones keep their order; missing last), the first
    lim of them; an order, desc or lim of another shape keeps none"""
    order, desc, lim = e.get("order"), e.get("desc", False), e.get("lim")
    if ("order" in e and not (isinstance(order, str) and (order == "@" or order.startswith("@/")))) or not isinstance(desc, bool) \
            or ("lim" in e and (isinstance(lim, bool) or not isinstance(lim, int) or lim < 1)):
        return []
    if "order" in e:
        keyed = [(sort_key(_at(order, dict(scope, **{"@": x}))), x) for x in items]
        have = sorted([p for p in keyed if p[0] is not None], key=lambda p: p[0], reverse=desc)
        items = [x for _, x in have] + [x for k, x in keyed if k is None]
    return items[:lim] if "lim" in e else items


def _each(e, scope, now):
    rows, kept = [], []
    for item in _items(e["$each"], scope):
        inner = dict(scope, **{"@": item})
        if "where" in e and _value(e["where"], inner, now) is not True: continue
        kept.append(item)
    for item in arrange(e, kept, scope):
        inner = dict(scope, **{"@": item})
        if "pick" not in e: rows.append(item); continue
        row = {k: _value(v, inner, now) for k, v in e["pick"].items()}
        rows.append({k: v for k, v in row.items() if v is not MISSING})
    return rows


def _first(e, scope, now):
    """the first item it goes over; with newest (a pointer to each item's time), the item whose time is latest"""
    got = _items(e["$first"], scope)
    if e.get("newest"):
        timed = [(seconds(_at("@" + e["newest"], {"@": x})), x) for x in got]
        got = [x for t, x in sorted([p for p in timed if p[0] is not None], key=lambda p: p[0], reverse=True)]
    return _at("@" + e["of"], {"@": got[0]}) if got else MISSING


def _older(e, now):
    def answer(t, span):
        t = seconds(t)
        ok = isinstance(span, (int, float)) and not isinstance(span, bool) and math.isfinite(span) and span >= 0
        return e["default"] if t is None or not ok else now - t > span
    return answer


def _text(v):
    if v is MISSING: return MISSING
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, (dict, list)): return json.dumps(v, separators=(",", ":"), ensure_ascii=False)
    return v if isinstance(v, str) else (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))


def _value(e, scope, now):
    if _is_path(e): return _at(e, scope)
    if not isinstance(e, dict): return e
    if "$each" in e: return _each(e, scope, now)
    if "$str" in e: return _text(_at(e["$str"], scope))
    if "$first" in e: return _first(e, scope, now)
    if "$eq" in e:
        a, b = (_value(x, scope, now) for x in e["$eq"])
        return a is not MISSING and b is not MISSING and a == b
    if "$ne" in e:   # not $eq: a missing side is never equal
        a, b = (_value(x, scope, now) for x in e["$ne"])
        return not (a is not MISSING and b is not MISSING and a == b)
    if "$all" in e:   # every test true (a list of them, at least one)
        tests = e["$all"]
        return isinstance(tests, list) and bool(tests) and all(_value(t, scope, now) is True for t in tests)
    if "$older" in e:
        return _older(e, now)(_value(e["$older"], scope, now), _value(e["than"], scope, now))
    if "$any" in e:
        rows = _value(e["$any"], scope, now)
        if not isinstance(rows, list) or not rows: return e["default"]
        return any(_value(e["test"], dict(scope, **{"@": r}), now) is True for r in rows)
    return MISSING


def read(shape, node, now):
    """the read of one record: {field: value} for every field of the shape whose value is not missing"""
    now = now.timestamp() if isinstance(now, datetime) else float(now)
    scope = {"p": [node]}
    out = {k: _value(v, scope, now) for k, v in shape.items()}
    return {k: v for k, v in out.items() if v is not MISSING}
