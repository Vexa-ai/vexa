"""Which run is next, and who holds it?

A run is a row of `run` (core/sql/work). A Worker holds it by a lease, for a time. Every word about it is said with that lease, so a Worker that
lost it changes nothing.
"""

import datetime
import threading
from typing import NamedTuple

from core.api.nodes import settings
from core.api.request import a_minute, time_limit
from core.api.request.forms import ALL, THE_WORKER
from core.api.request.outside import this_moment
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

NEW = threading.Event()         # a run was queued here, or a thread came free: the queue is looked at now
STOPPING = threading.Event()    # the process ends: nothing more is taken, and no further Step is begun
HELD_FOR = 180                  # seconds: so long a run is ours after a sign of life. Longer than a disk or a restart of the database stands still: then nobody can give one
TOLD_AGAIN = 2.0                # seconds between two tries to say a word: a lock of another write is mostly gone by then


class Run(NamedTuple):
    id: str
    automation: str
    lease: str
    until: datetime.datetime    # so long it may go, if its process lives
    input: dict                 # what queue_run was told, and `cause`
    queued: datetime.datetime
    tries: int                  # this one is counted
    step: int | None            # the last Step that was done, by whichever Worker
    kept: dict | None           # what that Step left for the next ones
    began: datetime.datetime    # when a Worker first had it: the one clock of the run, also when it is tried again


def begin_run(automation, cause, order_key, start, starter, why=None):
    """Something changed, or the clock struck. It counts on whoever began the chain and on the Group; who began too many in this minute begins no more.
    automation: as load.py gives it. why: it cannot be judged, so it does not run."""
    starters = [starter] + ([automation.group] if automation.group != ALL else [])
    if not why and any(a_minute.is_full("runs", one, settings.value_of("chain_a_minute")) for one in starters): why = "too_often"
    is_new = queue_run(automation.id, cause, order_key, start, {"state": "failed" if why == "fault" else "refused", "why": why} if why else None)
    if is_new and not why:                                  # what is met a second time counts nothing
        for one in starters: a_minute.count("runs", one)


def queue_run(automation, cause, order_key=None, start=None, result=None):
    """True: it waits now. False: this cause was queued before, and nothing happens a second time.

    start: what the run begins with: references, never a text of anybody. With `slot` the clock began it, and the database keeps in the same write that
    this slot was queued. result: it does not run, and this is how it ended."""
    with as_caller(THE_WORKER) as base:
        [(new,)] = base.execute("SELECT core_queue_run(%s, %s, %s, %s)", (automation, {**(start or {}), "cause": cause}, order_key, result))
    if new and result is None: NEW.set()
    return new


def take_run(longest):
    """The next one, or None: nothing waits. Those about one Node go one at a time, and an event goes before the clock. longest: how many seconds it may go."""
    with as_caller(THE_WORKER) as base:
        rows = base.execute("SELECT run, automation, lease, until, input, queued, tries, step, kept, began FROM core_claim_run(%s)", (HELD_FOR,))
    return Run(*rows[0])._replace(until=this_moment() + datetime.timedelta(seconds=longest)) if rows else None


def hold_on(runs):
    """These still go. A process that was killed says so no more, and another takes its runs three minutes later."""
    with as_caller(THE_WORKER) as base: base.execute("SELECT core_hold_runs(%s::uuid[], %s::uuid[], %s)", ([run.id for run in runs], [run.lease for run in runs], HELD_FOR))


def still_mine(run):
    """What a write asks first, inside itself. Then nobody can take the run over until that write is done."""
    return lambda base: base.execute("SELECT core_still_mine(%s, %s)", (run.id, run.lease))[0][0]


def tell(run, word):
    """word(base): something is said about a run. It has time of its own, however long the Step before it took. A busy database is told again as long as
    the run is ours, so what was done is never called failed, or done twice, because of a short pause."""
    while True:
        time_limit.begin()
        try:
            with as_caller(THE_WORKER) as base: return word(base)
        except Refusal as no:
            if no.status != 503 or STOPPING.is_set() or this_moment() >= run.until: raise
        STOPPING.wait(TOLD_AGAIN)


def give_back(run):
    """It waits again and goes on after its last Step, and this was no try. False: it was no longer ours."""
    return tell(run, lambda base: base.execute("SELECT core_give_back(%s, %s)", (run.id, run.lease))[0][0])
