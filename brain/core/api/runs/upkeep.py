"""What does time bring? Rows that are over go, and what waited for its day is done. This goes on also while Automations are off."""

from core.api.connections import disconnect
from core.api.erase.erase import erase_when_due, waiting_for_a_keeper
from core.api.request import fault, time_limit
from core.api.request.forms import THE_WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.queue import STOPPING
from core.api.runs.tell import tell_failed
from shared.postgres import room

AT_ONCE = 1000              # rows of one part in one write, so that no lock is held for long
FEWEST = 10                 # when not even so few go, more is wrong than their number, and it is done a minute later


def once_a_minute():
    """One part that fails holds up no other. All of them go on next time where they stopped."""
    for part in (_what_is_over, _accounts, _connections, _room):
        if STOPPING.is_set(): return
        time_limit.begin()
        try: part()
        except Exception as error: fault.say_fault("upkeep", error, None)


def _what_is_over():
    """In the database: one part after the other, each in writes of its own, so that a slow one takes no other with it. Which there are, and in what order, it says itself."""
    with as_caller(THE_WORKER) as base: parts = [part for (part,) in base.execute("SELECT * FROM core_upkeep_parts()")]
    for part in parts:
        if STOPPING.is_set(): return
        try:
            if not _one_part(part): return
        except Refusal as no: fault.say_fault("upkeep " + part, no, None)


def _one_part(part):
    """As many times as there is more. False: another process is at it."""
    most, did = AT_ONCE, AT_ONCE
    while did >= most and not STOPPING.is_set():
        time_limit.begin()
        try:
            with as_caller(THE_WORKER) as base: [(did,)] = base.execute("SELECT core_upkeep(%s, %s)", (part, most))
        except Refusal as no:
            if no.status != 503 or most // 4 < FEWEST: raise
            most = did = most // 4      # cut off, all of it was undone. With fewer rows it gets on
            continue
        if did is None: return False
    return True


def _accounts():
    """Those whose day has come. The Keepers hear how many were tried in vain to the last, are not done after a day, or had a key outside that nobody could confirm is gone."""
    not_right = erase_when_due()
    if not_right: tell_failed("erase_failed", not_right)
    if waiting_for_a_keeper(): tell_failed("erase_waits", waiting_for_a_keeper())


def _connections():
    """What an erased person had at a service and nobody could end yet, the Keepers hear by its name, each day until it is gone."""
    still_open = disconnect.go_on_ending()
    if still_open: tell_failed("key_open", len(still_open), still_open)


def _room():
    """Before the disk of the database is full the Keepers hear of it: later nothing can be written, not even this."""
    with as_caller(THE_WORKER) as base: [asked] = base.execute(room.ASKED)
    free = room.percent_free(*asked)
    if free is not None and free < room.FEWEST: tell_failed("disk_low", max(1, free))
