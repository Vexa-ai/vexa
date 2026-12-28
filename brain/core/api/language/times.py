"""The operations on time, and those that count or add up a list.
core.py reads ARITY and OPS from here at import and checks no name is in both. Each op takes evaluated args (values), answers a
value, and raises op_size.No for anything that does not compute (absent, never a guess). No I/O, no service name; the one clock
is the run's own (now_plus in shape.py): no op here reads a clock, so none of them makes a tree uses_clock.

Time. A time arg is what epoch reads: an RFC 3339 text with a zone, or whole Unix seconds. Every time is UTC but in the three ops that
name a zone, which answer or take the local day and clock (clock.py). Every time an op makes or reads is from 1970 to before the year
3000 (TIME_TOP, time_of's bound); a text answer is RFC 3339 UTC to the second, as time_of writes it.
  time_add(t, seconds)        t plus whole seconds (either way), as a time text
  time_add_months(t, months)  t plus whole months (either way, at most MONTHS_TOP); the day is held to the month's last day
                              (Jan 31 + 1 month = Feb 28 or 29), as SQL's timestamp + interval 'n months'
  time_diff(a, b)             a minus b in whole seconds
  time_trunc(t, unit)         t cut down to the start of its unit, as a time text; unit one of UNITS (week: ISO, from Monday)
  time_part(t, part)          one whole number of t; part one of PARTS (weekday: ISO, Monday 1 to Sunday 7; isoweek: ISO 8601 week number)
  local_day(t, zone)          the local date of t in that zone, "2026-10-25"
  local_clock(t, zone)        the local time of t in that zone, "09:30"
  local_time(day, clock, zone)  the moment of that local date and time, as a time text (a skipped or repeated hour: clock.py)

Aggregates over a list of items, each read at one path (field's path: a dotted name inside the item). They are SQL's aggregates over a
column: an item where the path is missing or null is skipped, as SQL skips NULL.
  count_by(xs, path)          how many items have a value there
  sum_by(xs, path)            the sum of the whole numbers there (0 when none); any other value there: absent
  max_by(xs, path)            the greatest value there (all whole numbers, or all texts); none: absent
  min_by(xs, path)            the least
  latest_by(xs, path)         the item whose time there is the latest (the first of equals); an item whose value there is no time is
                              skipped; none: absent
  group_count(xs, path)       [{"key": k, "count": n}, ...], one per distinct value there (null and missing grouped as null, as SQL's
                              GROUP BY), in the order first seen; a key is a text, a number, a bool or null, else absent

Path, unit and part are checked here at run time (a bad one is absent). LITERAL_ARGS names them, so the checker refuses a tree whose
path, unit or part is not a literal of the right form before it runs (core.py _check reads it)."""

import datetime

from core.api.language import clock
from core.api.language import forms
from core.api.language import op_size
from core.api.language import shape
from core.api.language import paths
from core.api.language import clock as zones

MONTHS_TOP = 12 * 1000
UNITS = ("minute", "hour", "day", "week", "month", "year")
PARTS = ("year", "month", "day", "hour", "minute", "second", "weekday", "yearday", "isoweek")
UTC = datetime.timezone.utc
# the args that must be a literal: {op: {index: "path" (forms.MPATH, as field's) or a tuple of the words it may be}}
LITERAL_ARGS = {"time_trunc": {1: UNITS}, "time_part": {1: PARTS}, "count_by": {1: "path"}, "sum_by": {1: "path"}, "max_by": {1: "path"},
                "min_by": {1: "path"}, "latest_by": {1: "path"}, "group_count": {1: "path"}}


# ---- time ---------------------------------------------------------------------------------------------------------------
def _secs(t):
    """a time arg as whole Unix seconds within 1970 .. TIME_TOP"""
    e = shape._epoch(t)
    if not 0 <= e < op_size.TIME_TOP: raise op_size.No
    return e


def _dt(t): return datetime.datetime.fromtimestamp(_secs(t), UTC)


def _text(e):
    if not 0 <= e < op_size.TIME_TOP: raise op_size.No
    return datetime.datetime.fromtimestamp(e, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_add(t, s): return _text(_secs(t) + shape._top(shape._int(s)))


def _month_days(y, m):
    nxt = datetime.date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - datetime.timedelta(days=1)).day


def _time_add_months(t, n):
    d, n = _dt(t), shape._int(n)
    if abs(n) > MONTHS_TOP: raise op_size.No
    k = d.year * 12 + d.month - 1 + n
    y, m = divmod(k, 12)
    if not 1970 <= y < 3000: raise op_size.No
    m += 1
    return _text(int(d.replace(year=y, month=m, day=min(d.day, _month_days(y, m))).timestamp()))


def _time_diff(a, b): return shape._top(_secs(a) - _secs(b))


def _word(x, words):
    if not isinstance(x, str) or x not in words: raise op_size.No
    return x


def _time_trunc(t, unit):
    d, u = _dt(t), _word(unit, UNITS)
    if u == "minute": d = d.replace(second=0)
    elif u == "hour": d = d.replace(minute=0, second=0)
    else:
        d = d.replace(hour=0, minute=0, second=0)
        if u == "week": d -= datetime.timedelta(days=d.isoweekday() - 1)
        elif u == "month": d = d.replace(day=1)
        elif u == "year": d = d.replace(month=1, day=1)
    return _text(int(d.timestamp()))


def _time_part(t, part):
    d, p = _dt(t), _word(part, PARTS)
    if p == "weekday": return d.isoweekday()
    if p == "yearday": return d.timetuple().tm_yday
    if p == "isoweek": return int(d.strftime("%V"))
    return {"year": d.year, "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute, "second": d.second}[p]


def _zone(name):
    z = zones.zone(name)
    if z is None: raise op_size.No
    return z


def _local_day(t, zone): return zones.local(_secs(t), _zone(zone)).strftime("%Y-%m-%d")


def _local_clock(t, zone): return zones.local(_secs(t), _zone(zone)).strftime("%H:%M")


def _local_time(day, clock, zone):
    d = zones.date_of(day)
    if d is None or not 1970 <= d.year < 3000 or not isinstance(clock, str) or not zones.CLOCK.match(clock): raise op_size.No
    return _text(zones.moment(d, clock, _zone(zone)))


# ---- aggregates ---------------------------------------------------------------------------------------------------------
def _column(xs, path):
    """the values at path in each item, missing and null left out (SQL skips NULL)"""
    path = shape._str(path)
    if not forms.MPATH.fullmatch(path): raise op_size.No
    out = []
    for item in shape._list(xs):
        v = paths.walk(item, path)
        if v is not paths.MISSING and v is not None: out.append(v)
    return out


def _sum_by(xs, path):
    total = 0
    for v in _column(xs, path): total = shape._top(total + shape._int(v))
    return total


def _extreme(f):
    def op(xs, path):
        vals = _column(xs, path)
        if not vals or not (all(forms.is_int(v) for v in vals) or all(isinstance(v, str) for v in vals)): raise op_size.No
        return f(vals)
    return op


def _latest_by(xs, path):
    path = shape._str(path)
    if not forms.MPATH.fullmatch(path): raise op_size.No
    best, at = None, None
    for item in shape._list(xs):
        v = paths.walk(item, path)
        if v is paths.MISSING or v is None or isinstance(v, bool): continue
        e = clock.epoch(v) if isinstance(v, str) or forms.is_int(v) else None
        if e is None: continue
        if at is None or e > at: best, at = item, e
    if at is None: raise op_size.No
    return best


def _key(v):
    """a group's key: a scalar, keyed as shape.canon keys it (1 and 1.0 one key, a bool never a number)"""
    if v is None or isinstance(v, (bool, str)) or forms.is_int(v) or isinstance(v, float): return shape.canon(v, [1])
    raise op_size.No


def _group_count(xs, path):
    path = shape._str(path)
    if not forms.MPATH.fullmatch(path): raise op_size.No
    groups, order = {}, []
    for item in shape._list(xs):
        v = paths.walk(item, path)
        v = None if v is paths.MISSING else v
        k = _key(v)
        if k not in groups: groups[k] = {"key": v, "count": 0}; order.append(k)
        groups[k]["count"] += 1
    return [groups[k] for k in order]


ARITY: dict = {
    "time_add": (2, 2), "time_add_months": (2, 2), "time_diff": (2, 2), "time_trunc": (2, 2), "time_part": (2, 2),
    "local_day": (2, 2), "local_clock": (2, 2), "local_time": (3, 3),
    "count_by": (2, 2), "sum_by": (2, 2), "max_by": (2, 2), "min_by": (2, 2), "latest_by": (2, 2), "group_count": (2, 2),
}
OPS: dict = {
    "time_add": _time_add, "time_add_months": _time_add_months, "time_diff": _time_diff, "time_trunc": _time_trunc, "time_part": _time_part,
    "local_day": _local_day, "local_clock": _local_clock, "local_time": _local_time,
    "count_by": lambda xs, path: len(_column(xs, path)), "sum_by": _sum_by, "max_by": _extreme(max), "min_by": _extreme(min),
    "latest_by": _latest_by, "group_count": _group_count,
}
