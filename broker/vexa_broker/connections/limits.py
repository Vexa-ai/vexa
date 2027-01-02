"""How many, and how long: what a Keeper of the Brain may set, as this broker heard it last.

They are Settings of the Brain (core/sql/nodes/settings.sql). The Brain says them with the list of Connections, which is asked for every 5 s
(Connections.look), so a new value holds within seconds. While the Brain is away the last ones hold. The usual ones here hold until it has answered once, and for a
broker with no Brain. None: no limit.
"""

USUAL = {"connections_most": 20, "hook_events_days": 14, "drafts_an_hour": 20,   # as in core/sql/nodes/settings.sql#*
         "own_calls_a_minute": 30, "own_calls_at_once_person": 4, "own_calls_at_once": 8,   # as in core/sql/nodes/settings.sql#*
         "job_questions_most": None, "jobs_a_month_most": None, "service_calls_a_second": 20, "connect_minutes": 10,   # as in core/sql/nodes/settings.sql#*
         "paying_key_day_most_cents": None}   # as in shared/contracts/broker/broker.schema.json#limits/required, as in core/sql/nodes/settings.sql#*
MAY_BE_NOUGHT = ("connections_most", "paying_key_day_most_cents")       # nought says «nothing at all» here. Of any other it is a mistake
_said: dict = {}


def hear(said) -> None:
    """What is not in its form is passed over, and the value before it stays."""
    for name in USUAL if isinstance(said, dict) else ():
        value = said.get(name, -1)
        if type(value) is int and (value > 0 or value == 0 and name in MAY_BE_NOUGHT) or value is None and USUAL[name] is None:
            _said[name] = value


def limit(name):
    return _said.get(name, USUAL[name])


def connect_seconds():
    """how long somebody may take to say yes at a service: what goes out with them holds so long"""
    return limit("connect_minutes") * 60
