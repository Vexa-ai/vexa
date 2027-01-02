"""Work that must be done, and failed the first time."""

import threading
import time
from dataclasses import dataclass

from core.api.request import fault, outside, refusal, time_limit

FIRST, LONGEST = 1, 60      # seconds. The first time soon, for most faults are over by then; at most a minute, so that it is done soon after a long one
MOST = 20000                # pieces of work kept at once: some megabytes. More means that something is broken for all

LOCK = threading.Lock()
KEPT: dict = {}             # (part, key) -> Waiting


@dataclass
class Waiting:
    work: dict
    wait: float
    at: float                   # not before this


def do_later(work: dict) -> None:
    """Tries again, each time later, until it works or its time is over; then the log says so.

    `work`: `part`, `key`, `do` (says True when it is done), `until` (seconds since 1970). The same part and key again take the place of the
    first. They are done one after another, so a slow one holds up the rest.
    What must outlive a restart is written on its Node, and runs/upkeep.py goes on with it."""
    name = (work["part"], work["key"])
    with LOCK:
        if name not in KEPT and len(KEPT) >= MOST: raise refusal.Refusal(503, "busy", "Too much waits to be done again. Ask later.")
        if not KEPT: threading.Thread(target=_work, daemon=True, name="again").start()      # before it is kept: when none can begin, the next who comes begins it
        KEPT[name] = Waiting(work, FIRST, time.monotonic() + FIRST)


def _work():
    """Until nothing is left. Only this thread takes anything out, so there is never a second one."""
    while True:
        time.sleep(FIRST)
        with LOCK: found = list(KEPT.items())
        for name, waiting in found:
            if waiting.at > time.monotonic(): continue
            over = _once(waiting)
            with LOCK:
                if over and KEPT.get(name) is waiting: del KEPT[name]
                if not KEPT: return


def _once(waiting) -> bool:
    """One more try. True: nobody needs it any more."""
    work = waiting.work
    time_limit.begin()
    try:
        if work["do"](): return True
    except Exception as error: fault.say_fault(work["part"], error, None)
    if outside.outside().clock() < work["until"]:
        waiting.wait = min(waiting.wait * 2, LONGEST)
        waiting.at = time.monotonic() + waiting.wait
        return False
    fault.say_fault(work["part"], TimeoutError(), None)         # given up
    return True
