"""What the Keepers of the Brain, or of a Group, have set. The list of all Settings, with their usual values, is in core/sql/nodes/settings.sql."""

import json
import threading

from core.api.nodes.asked import id_of, text, whole
from core.api.request import time_limit
from core.api.request.forms import ALL, SIGNING_IN
from core.api.request.refusal import Refusal
from core.api.request.remembered import Memory
from core.api.request.transaction import as_caller, must_have_none

# Group, or None for the whole Brain -> {key: value}. A write asks for fresh ones before it begins, and finds them kept inside it: no write lasts a minute.
COUNTS_WITHIN = 5       # seconds: so late, at most, a new value counts in every process. The listener tells of most of them at once (heard)
_FRESH, _KEPT = Memory(COUNTS_WITHIN), Memory(60)
_ASKED: dict = {}       # Group, or None -> what the database is asked at this moment, and by one thread only
_LOCK = threading.Lock()
FOR_THE_BROKER = ("connections_most", "hook_events_days", "drafts_an_hour", "own_calls_a_minute", "own_calls_at_once_person",
                  "own_calls_at_once", "job_questions_most", "jobs_a_month_most", "service_calls_a_second", "connect_minutes",
                  "paying_key_day_most_cents")      # as in shared/contracts/broker/broker.schema.json#limits/required
BROKER_ASKS = 5         # seconds: how often the Broker asks for those, as in shared/contracts/broker/broker.schema.json#limits_asked_every


def get_settings(caller, at=None):
    """* The Settings of a Group, or of «all», with what each means and what is set. Without a Group: only how much of my limits I have used."""
    at = None if at is None else id_of(at, "at")
    with as_caller(caller) as base:
        limits = base.execute("SELECT what, most, used, until FROM core_used(%s)", (at,))
        given = {"settings": [], "limits": [_limit(*row) for row in limits]}
        if at is not None:
            given["settings"] = lines(base, at)
    return given


def lines(base, at):
    """The Settings as they hold at a Group, an Account or «all», in an open write."""
    return [_setting(*row) for row in base.execute(
        "SELECT key, value, usual, type, \"least\", most, says, own_value, is_limit, risks, set_at, set_by, set_when FROM core_settings_seen(%s)", (at,))]


def set_setting(caller, key, value=None, at=None, take_back=False, whom=None):
    """* Sets one, or takes back what `at` had of its own; `whom`: a limit for this one in the Group `at`. Who may, and whether the value fits, the database says. -> and in how many seconds, at most, it
    counts everywhere. A job that is under way goes on by what it was told when it was taken."""
    key, at, whom = text(key, "key"), None if at is None else id_of(at, "at"), None if whom is None else id_of(whom, "for")
    with as_caller(caller) as base:
        put(base, key, value, at, take_back, whom)
    forget()
    return {"key": key, "at": at, **({} if take_back else {"value": value}), "counts_within_seconds": COUNTS_WITHIN + (BROKER_ASKS if key in FOR_THE_BROKER else 0)}


def put(base, key, value, at, take_back, whom):
    """The same in an open write. Whoever calls it calls `forget` when the write is over."""
    base.execute("SELECT core_set_setting(key => %s, value => %s::jsonb, at => %s, whom => %s)",
                 (key, None if take_back else json.dumps(value), at, whom))


def forget():
    """In this process a new value holds from the next write on. The others hear of it (heard)."""
    global _FRESH, _ASKED
    with _LOCK: _FRESH, _ASKED = Memory(COUNTS_WITHIN), {}      # what was asked before the change is no answer for whoever comes after it


def heard(nodes):
    """For the listener, in every process: these Nodes changed; None: it cannot be said which. A Setting is a Fact on the Group or the Account it is for. One that a
    Group has from the Group above it is not named here, and counts when the few seconds are over."""
    if nodes is None or not nodes.isdisjoint({ALL, *list(_ASKED), *list(_FRESH.kept)}): forget()       # in this order: an answer that comes just now goes from the one to the other


def values(at=None, fresh=False):
    """{key: value} of all Settings, for a Group or for the whole Brain. For the API itself. `fresh`: ask again when they are older than a few seconds.
    Whoever needs them inside a write says it before the write begins: inside it no second one may be opened."""
    while (kept := (_FRESH if fresh else _KEPT).get(at)) is None:
        must_have_none()
        with _LOCK:
            asked = _ASKED.get(at)
            mine = asked is None
            if mine: asked = _ASKED[at] = _Asked()
        if mine: return _ask(at, asked)
        if not asked.over.wait(time_limit.time_left()): raise Refusal(503, "busy", "This took too long. Ask again, for less at once.")
        if asked.values is not None: return asked.values        # else whoever asked had no answer: the next one asks
    return kept


class _Asked:
    """A question that is on its way. Whoever needs the same waits for its answer: many ask in the same moment, each time when the few seconds are over."""

    def __init__(self): self.over, self.values = threading.Event(), None


def _ask(at, asked):
    began, stood = _FRESH, _KEPT.get(at)
    try:
        with as_caller(SIGNING_IN) as base:      # they are needed before it is known who came
            asked.values = {key: value for key, value in base.execute("SELECT key, value FROM core_settings_seen(%s)", (at,))}
        with _LOCK:
            if began is _FRESH: _FRESH.keep(at, asked.values)           # else one was set meanwhile, and this may be from before it
            # Whoever asked for a write finds it inside that write all the same, unless a newer one stands there by now
            if began is _FRESH or (now := _KEPT.get(at)) is None or now is stood: _KEPT.keep(at, asked.values)
        return asked.values
    finally:
        with _LOCK:
            if _ASKED.get(at) is asked: del _ASKED[at]
        asked.over.set()


def values_for(caller):
    """* The same, for the Steps of a Tool and for a list: as they hold in the Group the caller says they work in, if they see that one. Else for the whole Brain: a Group is a word
    in the request, and its Settings are told only to who sees it."""
    if caller.group is None: return values(fresh=True)
    with as_caller(caller) as base: [(sees,)] = base.execute("SELECT core_may_see(%s)", (caller.group,))
    return values(caller.group if sees else None, fresh=True)


def value_of(key, at=None):
    """One of them. A Setting that is not in the list is a fault, and never «no limit»."""
    return values(at, fresh=True)[key]


def lines_of(most, usual):
    """How many lines a page has, when so many were asked for."""
    return whole(most, "most", 1, value_of("page_most"), usual)


def _limit(what, most, used, until):
    limit = {"what": what, "most": most, "used": used}
    return {**limit, "until": until.isoformat()} if until else limit


def _setting(key, value, usual, type, least, most, says, own_value, is_limit, risks, set_at, set_by, set_when):
    setting = {"key": key, "value": value, "usual": usual, "type": type, "says": says, "own_value": own_value, "is_limit": is_limit, "risks": risks}
    bounds = {name: bound for name, bound in (("least", least), ("most", most)) if bound is not None}
    return {**setting, **bounds, **({"set_at": set_at, "set_by": set_by, "set_when": set_when.isoformat()} if set_at else {})}
