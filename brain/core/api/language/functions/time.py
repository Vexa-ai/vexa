"""Times. One is a text such as 2026-10-25T09:00:00Z, with its zone and at most 6 digits after the second, or whole seconds since 1970."""

import datetime
import re

from core.api.language.functions import ANYTHING, NOTHING, NUMBER, TEXT, TIME, YES_OR_NO, Operation, is_a

WRITTEN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|[+-](0[0-9]|1[0-5]):[0-5][0-9])")
BEGIN = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
MICROSECOND, SECOND, DAY = datetime.timedelta(microseconds=1), 1000000, 86400
YEAR_3000 = 32503680000                 # in seconds. A greater number is no time in seconds: most likely it is in thousandths
BACK_DAYS = 366                         # so far back now_plus reaches, as in core/sql/nodes/settings.sql#now_plus_days.most. How far ahead, the Setting says


def moment(text):
    """* The time a text says, or None."""
    if not isinstance(text, str) or not WRITTEN.fullmatch(text): return None
    try: return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError: return None


def text_of(time):
    """To the second, in the zone of Greenwich."""
    return time.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def microseconds(value):
    """Since 1970, exactly; NOTHING when it is no time."""
    if is_a(NUMBER, value): return value * SECOND
    said = moment(value)
    return NOTHING if said is None else (said - BEGIN) // MICROSECOND


def has_come(value, now):
    since = microseconds(value)
    return NOTHING if since is NOTHING or now is None else since <= (now - BEGIN) // MICROSECOND


def _future(work, said):
    come = has_come(work.value(said), work.now)
    return NOTHING if come is NOTHING else not come


def _now_plus(work, said):
    """Ahead only as far as the Setting says; without that Setting not at all."""
    seconds, days = work.value(said), work.settings.get("now_plus_days", 0)
    if work.now is None or not is_a(NUMBER, seconds) or not is_a(NUMBER, days): return NOTHING
    if not -BACK_DAYS * DAY <= seconds <= days * DAY: return NOTHING
    return text_of(work.now + datetime.timedelta(seconds=seconds))


def _epoch(value):
    since = microseconds(value)
    return NOTHING if since is NOTHING else since // SECOND


def _to_time(value):
    """The same time in the zone of Greenwich. What stands after the second is kept."""
    if is_a(NUMBER, value): return text_of(BEGIN + datetime.timedelta(seconds=value)) if 0 <= value < YEAR_3000 else NOTHING
    said = moment(value)
    try: return NOTHING if said is None else said.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    except OverflowError: return NOTHING


OPERATIONS = {
    "now": Operation(lambda work: NOTHING if work.now is None else text_of(work.now), (), TEXT, itself=True),
    "now_plus": Operation(_now_plus, (NUMBER,), TEXT, itself=True),
    "past": Operation(lambda work, said: has_come(work.value(said), work.now), (TIME,), YES_OR_NO, itself=True),
    "future": Operation(_future, (TIME,), YES_OR_NO, itself=True),
    "epoch": Operation(_epoch, (TIME,), NUMBER),
    "to_time": Operation(_to_time, (ANYTHING,), TEXT),
}
