"""What fires an automation: one trigger, or a list of them, and the slots of a schedule.

An automation with a list is read as one automation for each trigger: `views` gives those bodies, and every rule and every reader takes one
of them. At most one trigger of a list is a schedule."""

import datetime

from core.api.language import forms
from core.api.language import zones

LIST_TOP = 8      # the most triggers one automation has


def of(b):
    """the triggers of an automation's body, in order"""
    t = b.get("trigger") if isinstance(b, dict) else None
    if isinstance(t, list): return [x for x in t if isinstance(x, dict)]
    return [t] if isinstance(t, dict) else []


def views(b):
    """the body once for each trigger, each with that one trigger; a body with a single trigger is itself"""
    return [dict(b, trigger=t) for t in of(b)] if isinstance(b.get("trigger"), list) else [b]


def view(b, i):
    """the body with the trigger at index i of its list; None when the list has none there. A body with a single trigger is itself"""
    if not isinstance(b.get("trigger"), list): return b
    ts = of(b)
    return dict(b, trigger=ts[i]) if forms.is_int(i) and 0 <= i < len(ts) else None


def is_schedule(t): return isinstance(t, dict) and ("every" in t or "daily" in t)


def is_slot(key):
    """a work item's trigger key is a schedule slot's, not an event's"""
    return isinstance(key, str) and key.startswith(("every/", "daily/"))


def slot(t, now):
    """the newest slot of a schedule that has come by `now` (Unix seconds): (word, step, slot, at), or None when none has. The item of
    that slot is keyed <word>/<step>/<slot>, and `at` is the slot's start.
      {every: s}              every/<s>/<n>, n the whole periods since 1970
      {daily: "09:00", zone}  daily/0900/20261025, the slot's local date: one a day, however long that day is"""
    e = t.get("every")
    if isinstance(e, int): return "every", e, int(now // e), int(now // e) * e
    z = zones.zone(t.get("zone")) if "daily" in t else None
    if z is None: return None
    day, days = zones.local(now, z).date(), t.get("days") or (1, 2, 3, 4, 5, 6, 7)
    for back in range(9):                                         # nine days hold every weekday, and the day a zone once left out
        d = day - datetime.timedelta(days=back)
        at = zones.moment(d, t["daily"], z)
        if at <= now and d.isoweekday() in days: return "daily", t["daily"].replace(":", ""), int(d.strftime("%Y%m%d")), at
    return None


def check_daily(t):
    forms._keys(t, ("daily", "zone"), ("daily", "zone", "days", "for_each", "retry"), "trigger")
    forms._s(t["daily"], zones.CLOCK, "daily (a local time, HH:MM)")
    forms._s(t["zone"], zones.NAME, "zone (a name such as Europe/Lisbon)")
    if zones.zone(t["zone"]) is None: raise forms.Bad("zone is not a zone this server knows")
    if "days" in t:
        d = t["days"]
        if not isinstance(d, list) or not 1 <= len(d) <= 7 or not all(forms.is_int(x) and 1 <= x <= 7 for x in d) or len(set(d)) != len(d):
            raise forms.Bad("days is 1 to 7 distinct weekdays, Monday 1 to Sunday 7")


def check_list(ts):
    if not 2 <= len(ts) <= LIST_TOP or not all(isinstance(t, dict) for t in ts): raise forms.Bad("a list of triggers holds 2 to %d of them" % LIST_TOP)
    if any(t == u for i, t in enumerate(ts) for u in ts[:i]): raise forms.Bad("a list of triggers holds each once")
    if sum(1 for t in ts if is_schedule(t)) > 1: raise forms.Bad("a list of triggers holds at most one schedule")
