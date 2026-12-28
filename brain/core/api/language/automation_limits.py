"""The Limits record applied to an automation: what it may ask for, and what it runs under.

limits/limits.py reads the record; no number is kept here."""

from core.api.language import check
from core.api.language import clock as language_clock
from core.api.language import when_written

RAISE = {"steps": "automation_steps", "on_fail": "automation_on_fail"}


def effective(b, lim, ceil):
    """the limits one automation runs under: the record's values, raised by the automation's own `needs` only where the record's
    ceilings allow. -> (values, None) or (None, why)"""
    out = dict(lim)
    for k, v in (b.get("needs") or {}).items():
        if k not in lim: return None, "needs.%s is not a name of the Limits record" % k
        top = (ceil or {}).get(k)
        if v > lim[k] and (top is None or v > top):
            return None, "needs.%s %d is above what the Limits record allows (%s)" % (k, v, "no raise" if top is None else top)
        out[k] = max(v, lim[k])
    return out, None


def _nows(x):
    """every {now, plus_days | plus_minutes} value under x"""
    if isinstance(x, dict):
        if language_clock.is_now(x): yield x
        for y in x.values(): yield from _nows(y)
    elif isinstance(x, list):
        for y in x: yield from _nows(y)


def fanned(b, k="steps"):
    """the each_linked targets of an automation's steps (k: steps or on_fail; an on_fail {when, step} entry counts its step)"""
    for st in b.get(k) or []:
        st = st.get("step", st) if isinstance(st, dict) else st
        on = st.get("on") if isinstance(st, dict) else None
        if isinstance(on, dict) and isinstance(on.get("each_linked"), dict): yield st, on["each_linked"]


def within(b, lim, ceil):
    """None when the automation (already valid by check_automation) fits the Limits record, else why"""
    e, why = effective(b, lim, ceil)
    if why: return why
    for _, el in fanned(b):
        if el.get("items", 1) > e["fanout_items"]: return "each_linked items %d is above fanout_items %d" % (el["items"], e["fanout_items"])
    for k, name in RAISE.items():
        if len(b.get(k) or []) > e[name]: return "%s has %d steps, more than %s %d" % (k, len(b[k]), name, e[name])
    for t in when_written.of(b):
        why = trigger_within(t, lim, e)
        if why: return why
    for x in _nows([b.get("steps"), b.get("on_fail")]):
        why = language_clock.now_too_far(x, lim)
        if why: return why
    return None


def trigger_within(t, lim, e):
    """None when a trigger fits the Limits record (lim) and the limits its automation runs under (e), else why"""
    if "every" in t and not lim["schedule_min_seconds"] <= t["every"] <= lim["schedule_max_seconds"]:
        return "every is %d seconds, outside %d to %d (the Limits record)" % (t["every"], lim["schedule_min_seconds"], lim["schedule_max_seconds"])
    d = (t.get("for_each") or {}).get("due")
    if d and check.lead_default(d) > e["due_lead_seconds"]: return "for_each due lead %d is above due_lead_seconds %d" % (check.lead_default(d), e["due_lead_seconds"])   # the same top the worker caps a read lead at
    return None


def mapping_within(m, e):
    """None when a mapping (already valid by check_mapping) fits the limits e its automation runs under (effective), else why"""
    if m.get("max_items", 0) > e["mapping_items"]: return "max_items %d is above mapping_items %d" % (m["max_items"], e["mapping_items"])
    n = (m.get("next") or {}).get("limit")
    if n is not None and n > e["request_pieces"]: return "next limit %d is above request_pieces %d" % (n, e["request_pieces"])
    return None
