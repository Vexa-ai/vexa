"""How many runs go at one time, each on a thread of its own."""

import threading
import time

from core.api.nodes import settings
from core.api.request import fault, time_limit
from core.api.request.outside import this_moment
from core.api.request.refusal import Refusal
from core.api.runs.outcome import finish, is_busy, try_later
from core.api.runs.queue import NEW, STOPPING, hold_on, take_run
from core.api.runs.run import do_run

LOCK = threading.Lock()
GOING = {}                      # thread -> the run it has


def fill():
    """Takes runs until every thread has one, or nothing waits."""
    limits = settings.values(fresh=True)
    while not STOPPING.is_set() and busy() < limits["run_threads"]:
        time_limit.begin()
        run = take_run(limits["run_seconds"])
        if run is None: return
        thread = threading.Thread(target=_do, args=(run,), daemon=True, name="run")
        with LOCK:              # both at once: who stops waits only for threads that were started
            GOING[thread] = run
            thread.start()


def sign_of_life():
    """For each run that goes here. One that has gone for as long as it may gets none, whatever its thread waits for."""
    with LOCK: going = [run for run in GOING.values() if this_moment() < run.until]
    if going: hold_on(going)


def busy():
    with LOCK: return len(GOING)


def give_all_back(seconds):
    """Waits so long for the runs to reach the end of the Step they are at; each then gives itself back. What still goes after that may go
    again at once: its next write finds that the run is no longer its own, and writes nothing. It may have asked a service already, so it was a try, and keeps its clock."""
    end = time.monotonic() + seconds
    with LOCK: going = dict(GOING)
    for thread in going: thread.join(max(0.0, end - time.monotonic()))
    for thread, run in going.items():
        if not thread.is_alive(): continue
        try: try_later(run, this_moment())
        except Refusal as no: fault.say_fault("queue", no, None)      # then it is taken again when its lease ends


def _do(run):
    """A fault of our own ends the run as failed, so it is seen, and is not begun over and over. When only the database is away nothing is said of it:
    its lease ends, and it goes on after its last Step."""
    try:
        time_limit.begin()
        do_run(run)
    except Exception as error:
        fault.say_fault("run", error, None)
        if not is_busy(error): _end_failed(run)
    finally:
        with LOCK: GOING.pop(threading.current_thread(), None)
        NEW.set()


def _end_failed(run):
    try: finish(run, "failed", "fault")
    except Refusal as no: fault.say_fault("run", no, None)
