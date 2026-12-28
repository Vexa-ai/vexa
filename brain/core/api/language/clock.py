"""The run's clock: the moment a step names, periods, and times read from text."""

import datetime
import re

from core.api.language import forms

LONG_FRAC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{7,}(Z|[+-]\d{2}:\d{2})$")   # predicate.v1: at most 6 fraction digits


def is_now(x): return isinstance(x, dict) and "now" in x and "copy" not in x


PERIOD_KEYS = ("period", "prefix")
PERIOD_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PERIOD_FORM = "%Y-%m-%dT%H:%MZ"   # the slot's start in UTC to the minute, e.g. 2026-12-21T00:00Z
PERIOD_SLOT = re.compile(r"^every/([0-9]+)/([0-9]+)(/|$)")   # a schedule item's trigger: every/<seconds>/<slot>[/<node> | /retry/<n>]


def is_period(x):
    """{period: true} or {period: true, prefix: <text>}: a create's key in an every() automation, the start of the slot the run belongs
    to; the checker accepts it there only, and refuses it as a value anywhere else"""
    return isinstance(x, dict) and x.get("period") is True and set(x) <= set(PERIOD_KEYS)


def check_period(x, what):
    if "prefix" in x: forms._s(x["prefix"], PERIOD_PREFIX, what + " prefix")


def period_key(k, ctx):
    """(ok, key) for a {period} key: the start of the slot this run's work item was queued for, from the item itself (its trigger
    every/<seconds>/<slot> and its input's slot and at, which agree), formatted PERIOD_FORM, after prefix and a colon when given.
    Not the clock: a late run, a retry of the slot and a second claim of the item all get the same key. ok False when the item is
    not a schedule slot's or its fields disagree"""
    ib = ctx.get("item_body") if isinstance(ctx, dict) else None
    inp = ib.get("input") if isinstance(ib, dict) else None
    m = PERIOD_SLOT.match(ib["trigger"]) if isinstance(ib, dict) and isinstance(ib.get("trigger"), str) else None
    if not (m and isinstance(inp, dict) and forms.is_int(inp.get("slot")) and forms.is_int(inp.get("at"))): return (False, None)
    e, slot = int(m.group(1)), int(m.group(2))
    if e < 60 or e % 60 or inp["slot"] != slot or inp["at"] != slot * e: return (False, None)
    t = datetime.datetime.fromtimestamp(inp["at"], datetime.timezone.utc).strftime(PERIOD_FORM)
    return True, ("%s:%s" % (k["prefix"], t) if "prefix" in k else t)


NOW_KEYS = ("now", "plus_days", "plus_minutes")


def check_now(x, what):
    """{now: "time"}, {now: "time", plus_days: N} or {now: "time", plus_minutes: N}: raises Bad unless x is one of them.
    plus_days, the time N whole days ahead (at least 1): a bounded window end (an argument such as timeMax), so an event that repeats with
    no end cannot expand without limit. plus_minutes, N whole minutes ahead (at least 1), e.g. the end of a wait of a few minutes; not
    with plus_days. The tops are the Limits record's (now_plus_days, now_plus_minutes: within, now_too_far)."""
    forms._keys(x, ("now",), NOW_KEYS, what)
    if x["now"] != "time": raise forms.Bad("%s: now is time" % what)
    if "plus_days" in x and "plus_minutes" in x: raise forms.Bad("%s: plus_days or plus_minutes, not both" % what)
    if "plus_days" in x and not (forms.is_int(x["plus_days"]) and x["plus_days"] >= 1): raise forms.Bad("%s: plus_days is a whole number of days, at least 1 (its top: the Limits record)" % what)
    if "plus_minutes" in x and not (forms.is_int(x["plus_minutes"]) and x["plus_minutes"] >= 1): raise forms.Bad("%s: plus_minutes is a whole number of minutes, at least 1 (its top: the Limits record)" % what)


def now_too_far(x, lim):
    """why a checked {now, ...} value reaches past the Limits record's tops, or None"""
    if x.get("plus_days", 0) > lim["now_plus_days"]: return "plus_days %d is above now_plus_days %d" % (x["plus_days"], lim["now_plus_days"])
    if x.get("plus_minutes", 0) > lim["now_plus_minutes"]: return "plus_minutes %d is above now_plus_minutes %d" % (x["plus_minutes"], lim["now_plus_minutes"])
    return None


def clock_of(ctx):
    """the one clock of the run ctx belongs to (runs/step_kinds/run.py run sets it, Unix seconds, under a key no path can name), as a UTC time;
    outside a run: this process's own clock"""
    t = ctx.get("_clock") if isinstance(ctx, dict) else None
    return datetime.datetime.now(datetime.timezone.utc) if t is None else datetime.datetime.fromtimestamp(t, datetime.timezone.utc)


def now_time(v, clock=None):
    """the time a {now, ...} value names, from clock (the run's, clock_of; none: this process's own), RFC 3339 UTC to the second; None
    when v is not a valid one: check_now's forms, and at most 366 days ahead either way it is given"""
    if not (isinstance(v, dict) and v.get("now") == "time" and set(v) <= set(NOW_KEYS)) or ("plus_days" in v and "plus_minutes" in v): return None
    d, m = v.get("plus_days", 0), v.get("plus_minutes", 0)
    if "plus_days" in v and not (forms.is_int(d) and 1 <= d <= 366): return None
    if "plus_minutes" in v and not (forms.is_int(m) and 1 <= m <= 366 * 1440): return None
    return ((clock or datetime.datetime.now(datetime.timezone.utc)) + datetime.timedelta(days=d, minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(x):
    """a time as Unix seconds (float): whole Unix seconds as they are, or an RFC 3339 time with a zone; else None"""
    if forms.is_int(x): return float(x)
    if isinstance(x, str) and LONG_FRAC.match(x): return None   # more than 6 fraction digits is no time (predicate.v1), as core_epoch reads it
    t = _time(x) if isinstance(x, str) else None
    return t.timestamp() if t else None


def now(): return datetime.datetime.now(datetime.timezone.utc).timestamp()


def _time(v):
    if not isinstance(v, str) or not forms.TIME.match(v): return None
    try: t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError: return None
    return t if t.tzinfo else None


EPOCH, MS = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc), datetime.timedelta(microseconds=1000)


def now_text(): return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


import datetime
import re
import zoneinfo

NAME = re.compile(r"^[A-Z][A-Za-z0-9_+-]{0,31}(/[A-Z][A-Za-z0-9_+-]{0,31}){0,2}\Z")
CLOCK = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]\Z")
DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def zone(name):
    """the zone of that name, or None"""
    if not isinstance(name, str) or not NAME.match(name): return None
    try: return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError): return None


def local(seconds, z):
    """the local date and time of a moment (Unix seconds) in the zone z"""
    return datetime.datetime.fromtimestamp(seconds, z)


def moment(day, clock, z):
    """the moment (Unix seconds) of a local date and "HH:MM" in the zone z"""
    h, m = clock.split(":")
    return int(datetime.datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=z).timestamp())   # fold 0: the first of two, past a gap


def date_of(text):
    """the date a text such as "2026-10-25" names, or None"""
    if not isinstance(text, str) or not DAY.match(text): return None
    try: return datetime.date.fromisoformat(text)
    except ValueError: return None
