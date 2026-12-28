"""The grammar of periods and intervals an automation may say."""

import ast
import json
import re
from dataclasses import dataclass, field
from pkg.read import Refused, cap_when, core_automations, is_docstring, literal, now_value
from .creates import creates_missing_required, keyed_creates
from .group import group_members
from .names import SPACE_REF, automation_key_of, names_in, setup_key
from .part import BROKER, add, seed
from .written_by import install_only_creates


DAY = 86400


def is_period(x):
    return isinstance(x, dict) and x.get("period") is True and set(x) <= {"period", "prefix"}


def period_steps(body):
    """(part, index, step) of each create keyed by period, in steps and on_fail"""
    for part in ("steps", "on_fail"):
        for i, st in enumerate(body.get(part) or []):
            st = st.get("step", st) if isinstance(st, dict) and "when" in st and "step" in st else st
            if isinstance(st, dict) and st.get("action") == "create" and is_period(st.get("key")):
                yield part, i, st


def periods(x):
    """how many {period} values are anywhere in x"""
    if isinstance(x, dict):
        return (1 if is_period(x) else 0) + sum(periods(v) for v in x.values())
    if isinstance(x, list):
        return sum(periods(v) for v in x)
    return 0


def period_refusal(body):
    """why a period here is not a create's key under every() of whole minutes (the core's own rule 28, said at build); None when
    each one is"""
    keys = list(period_steps(body))
    if periods(body) > len(keys):
        return "period is a create's key only: key=period or key=keyed(\"<text>\", period)"
    e = body.get("trigger", {}).get("every") if isinstance(body.get("trigger"), dict) else None
    for part, i, _ in keys:
        if not isinstance(e, int) or isinstance(e, bool):
            return "%s[%d]: a create keyed by period runs only under an every() trigger" % (part, i)
        if e % 60:
            return "%s[%d]: a create keyed by period needs every() of whole minutes (its key is the slot's start to the minute)" % (part, i)
    return None


WRITES = ("write_fact", "set_field", "create", "link", "unlink", "end", "unend", "grant", "tally", "verify")


OUTSIDE = ("request", "fetch_url", "keep_file_from")   # the steps that reach outside (keep_file_from also keeps what it got, keyed as a create)


REPEATABLE = ("write_fact", "set_field", "create", "link", "unlink", "end", "unend")   # write nothing new when run again (pattern_refusal)


def interval_of(spec):
    """the seconds an Automation is expected to run in (health, kept on the Installed record): its own `interval = <seconds>`
    when it sets one, else derived from its trigger: every(N, ...) runs each N seconds, so N. A change, create or fact trigger
    runs when something happens, which says nothing of how often: it sets its interval"""
    if "interval" in spec.lines:
        return literal(spec.lines["interval"], spec.where)
    trigger = spec.lines["trigger"]
    if isinstance(trigger, ast.Call) and getattr(trigger.func, "id", None) == "every" and len(trigger.args) == 1:
        return literal(trigger.args[0], spec.where)
    if isinstance(trigger, ast.Call) and getattr(trigger.func, "id", None) == "daily" and len(trigger.args) == 1:
        days = next((literal(k.value, spec.where) for k in trigger.keywords if k.arg == "days"), None)
        return DAY * longest_gap(days)
    raise Refused(spec.where + ": an Automation declares its expected interval (health): interval = <seconds>; "
                  "only an every(<seconds>) or daily(\"HH:MM\") trigger derives it")


def longest_gap(days):
    """the most days between two runs of a daily trigger on these weekdays: 1 on every day, 7 on one day a week"""
    week = sorted({d for d in days if isinstance(d, int)}) if isinstance(days, list) else []
    return max((b - a for a, b in zip(week, week[1:] + [d + 7 for d in week[:1]])), default=1)


def is_period_name(args):
    return len(args) == 1 and isinstance(args[0], ast.Name) and args[0].id == "period"


def pattern_refusal(body):
    """the patterns that keep a run whole on today's core, where each step commits alone and a failed run is run again from its
    first step; None when it keeps them.
    - every write writes nothing new when it runs again: a create keyed by what it makes, a link or unlink (the core answers one
      already there, or gone, with nothing), a set_field (the same value again, or older under `newer`), an end or unend; so a run
      may hold several of these in a row, as Meetings' hook automations do (create the call, then its Transcript, then link them);
    - a fact names the outside event it records (`event_id`, copied from the trigger), so a reader counts the same id once
      (matrix: "each event has its outside id, and the same id twice is one event");
    - any other write (tally, grant, verify) stands alone between outside calls: the next is another
      automation, set off by this one's write;
    - a schedule reads what is there now: without for_each its only steps are requests, whose mapping writes the answer."""
    for part in ("steps", "on_fail"):
        steps = [s.get("step", s) if isinstance(s, dict) and "when" in s and "step" in s else s for s in body.get(part, [])]
        segment = []                                               # the writes since the last outside call
        for step in steps:
            action = step.get("action")
            if action in OUTSIDE:
                segment = []
            elif action in WRITES:
                keyed = action != "create" or (isinstance(step.get("key"), dict) and ("prefix" in step["key"] or is_period(step["key"])))
                segment.append(action if keyed else "create (not keyed)")
                alone = [a for a in segment if a not in REPEATABLE]
                if alone and len(segment) > 1:
                    return ("%s: %s with another write and no outside call between them; it is not safe to run again, so it stands "
                            "alone: the other write is another automation, set off by this one's" % (part, alone[0]))
            if action == "write_fact" and not names_event(step.get("body")):
                return ("%s: a write_fact is written again when the run runs again; name the event it records "
                        "(\"event_id\": copy(fact.event_id)), or make the record with a keyed create" % part)
            if action == "create" and isinstance(step.get("key"), dict) and "new" in step["key"]:
                return "%s: a create keyed by a new id makes a second record when the same thing arrives again; key it by what it is" % part
    trigger = body.get("trigger", {})
    if ("every" in trigger or "daily" in trigger) and "for_each" not in trigger:
        steps = [s.get("step", s) if isinstance(s, dict) and "when" in s and "step" in s else s for s in body.get("steps", [])]
        acting = [s.get("action") for s in steps if s.get("action") not in OUTSIDE + ("require",)
                  and not (s.get("action") == "create" and is_period(s.get("key")))]   # a create keyed by its slot: one record per slot
        if acting:
            return ("a schedule with no for_each acts on its slot, so a missed slot is lost; read the records with for_each, "
                    "or only request, and let the mapping write")
    return None


def names_event(body):
    """a fact body that names the outside event it records: event_id copied from the trigger's own fact"""
    v = body.get("event_id") if isinstance(body, dict) else None
    return isinstance(v, dict) and set(v) == {"copy"} and v["copy"] in ("fact.event_id", "fact.body.event_id")
