"""What begins an Automation: something that was written, or the clock."""

import datetime
import re
import zoneinfo

from core.api.language import check_value as form
from core.api.language import condition
from core.api.language.functions import NUMBER, is_a
from core.api.language.functions.time import BEGIN, has_come
from core.api.language.value import is_operation, value_of

MOST = 8                                                                  # triggers of one Automation
YEAR = 31622400                                                           # seconds: a clock that starts something is no slower
TIME_OF_DAY = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
ZONE = re.compile(r"[A-Z][A-Za-z0-9_+-]{0,31}(/[A-Z][A-Za-z0-9_+-]{0,31}){0,2}")
DAYS_LOOKED_AT = 9                                                        # they hold every day of the week, and a day that a zone once left out


def triggers_of(said): return said if isinstance(said, list) else [said]


def is_clock(trigger): return "every" in trigger or "daily" in trigger


# ---- The clock

def schedule_of(trigger, now, after=None):
    """* The newest start that has come and the next one, or None when no clock starts it. after: a start up to this time was looked at already."""
    clock = next((one for one in triggers_of(trigger) if is_clock(one)), None)
    if clock is None: return None
    slot, at, coming = _every(clock, now) if "every" in clock else _daily(clock, now)
    if at is not None and after is not None and at <= after: slot = at = None
    return {"slot": slot, "at": at, "next": coming, "for_each": clock.get("for_each"), "retry": clock.get("retry")}


def with_its_time(trigger, settings):
    """* This trigger, with the number that a Setting says now in `every`. No number: there is no such Setting."""
    return {**trigger, "every": value_of(trigger["every"], {"settings": settings})} if "every" in trigger else trigger


def is_due(for_each, so_far):
    """* Is it time for this one Node of a clock with for_each. so_far: its `record`, `now` and `settings`."""
    if not condition.holds(for_each.get("when"), so_far): return False
    due = for_each.get("due")
    if due is None: return True
    lead, furthest = value_of(due["lead"], so_far), so_far["settings"].get("due_lead_seconds", 0)
    lead = min(max(lead, 0), furthest) if is_a(NUMBER, lead) else 0
    return has_come(value_of({"op": "get", "args": ["record.%s" % due["field"]]}, so_far), so_far["now"] + datetime.timedelta(seconds=lead)) is True


def _every(clock, now):
    """Whole spans since 1970, so whoever asks, and whenever, counts the same."""
    span = datetime.timedelta(seconds=clock["every"])
    slot = (now - BEGIN) // span
    return slot, BEGIN + slot * span, BEGIN + (slot + 1) * span


def _daily(clock, now):
    """One start a day of that zone, however long that day is. Its number is the date."""
    zone, day = zoneinfo.ZoneInfo(clock["zone"]), datetime.timedelta(days=1)
    today = now.astimezone(zone).date()
    slot = at = None
    for back in range(DAYS_LOOKED_AT):
        start = _start_on(today - back * day, clock, zone)
        if start and start <= now:
            slot, at = int((today - back * day).strftime("%Y%m%d")), start
            break
    coming = (_start_on(today + ahead * day, clock, zone) for ahead in range(DAYS_LOOKED_AT))
    return slot, at, next(start for start in coming if start and start > now)


def _start_on(day, clock, zone):
    """None on a day of the week that is not named. A time the clocks jump over is as far past the jump; one that comes twice is the first of the two."""
    if day.isoweekday() not in clock.get("days", range(1, 8)): return None
    hour, minute = map(int, clock["daily"].split(":"))
    return datetime.datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).astimezone(datetime.timezone.utc)


# ---- What is wrong in it

def check(said, place):
    """One, or a list of them, each judged for itself."""
    if not isinstance(said, list): return _one(said, place)
    form.list_of(_one, least=2, most=MOST, each_once=True)(said, place)
    if sum(isinstance(one, dict) and is_clock(one) for one in said) > 1: place.say("has more than one clock")


def _one(said, place):
    if not isinstance(said, dict): place.say("is an object")
    elif is_clock(said): _clock(said, place)
    elif said.get("on") in tuple(WRITTEN): _written(said, place)
    else: place.say("is on create, change, fact or end, or it is a clock: every or daily")


def _written(said, place):
    """grant: also what lies in a person's own Collection, while their Grant for this Connection lives."""
    needs, may = WRITTEN[said["on"]]
    form.object_of({"on": form.one_of(said["on"]), "kind": form.kind, **needs}, {**may, "grant": _connection})(said, place)
    if said.get("fact_kind") == "hook" and "grant" in said: place.at("grant").say("does not go with hook: the event names its own person")


def _clock(said, place):
    more = {"retry": form.number_from(60), "for_each": _for_each}
    if "every" in said: form.object_of({"every": form.either(_is_setting, form.value, form.number_from(1, YEAR))}, more)(said, place)
    else: form.object_of({"daily": form.text_like(TIME_OF_DAY, "a time such as 09:00"), "zone": _zone}, {**more, "days": _days})(said, place)
    if "retry" in said and "for_each" in said: place.at("retry").say("does not go with for_each: each Node comes again by itself")


def _is_setting(said): return is_operation(said) and said["op"] == "setting"


def _zone(said, place):
    form.text_like(ZONE, "a zone such as Europe/Lisbon")(said, place)
    if not isinstance(said, str) or not ZONE.fullmatch(said): return
    try: zoneinfo.ZoneInfo(said)
    except (ValueError, OSError, zoneinfo.ZoneInfoNotFoundError): place.say("is no zone that is known here")


def _for_each(said, place):
    """Every Node of a Kind that the Automation sees. within: those a Group may change. grant: those of each person whose Grant lives."""
    form.object_of({"kind": form.kind}, {"when": condition.check_search, "due": _due, "within": form.node_written_out, "grant": _connection})(
        said, place.reading(frozenset(("record",))))
    if isinstance(said, dict) and "within" in said and "grant" in said: place.say("has within or a grant, not both")


_connection = form.text_like(form.NAME, "the name of a Connection")
_days = form.list_of(form.number_from(1, 7), most=7, each_once=True)
_due = form.object_of({"field": form.field, "lead": form.either(is_operation, form.value, form.number_from(0))})
# What may be written that begins one: the words it needs, and those it may have.
WRITTEN = {
    "create": ({}, {}), "change": ({}, {"field": form.field}), "fact": ({"fact_kind": form.field}, {}), "end": ({}, {})}
