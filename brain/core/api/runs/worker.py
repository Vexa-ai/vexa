"""The Worker: five loops that go as long as the process does.

In one process of many they do the work, the one that leads. The others stand by, and one of them goes on when it falls away.
"""

import threading

from core.api.changes import leader, listener
from core.api.nodes import settings
from core.api.request import fault, time_limit
from core.api.runs import changed, schedule, threads, upkeep
from core.api.runs.load import NotNow
from core.api.runs.queue import NEW, STOPPING

CHANGED = threading.Event()     # something was written: the listener says so

# Each loop: its name, what it does, what wakes it, and the seconds between two looks when nothing does. The listener wakes the changes; five seconds are
# for the look it missed. A clock is late by a second at the most, and so is a run that another process queued. What upkeep ends may be a minute late.
# What changed and what is due is queued in any order: the queue itself lets an event go before the clock.
# A run goes on in a process that no longer leads, and while Automations are switched off: so signs of life come from every process.
LOOPS = (("changes", changed.read_on, CHANGED, 5.0), ("clock", schedule.due_now, None, 1.0), ("queue", threads.fill, NEW, 1.0),
         ("upkeep", upkeep.once_a_minute, None, 60.0), ("signs of life", threads.sign_of_life, None, 15.0))
IN_EVERY_PROCESS = (threads.sign_of_life,)                          # the others are for the one that leads
ALSO_SWITCHED_OFF = (upkeep.once_a_minute, threads.sign_of_life)    # the others go only while the Setting worker_on says so


def start():
    listener.follow(lambda nodes: CHANGED.set())
    for name, do, wakes, pause in LOOPS:
        threading.Thread(target=_loop, args=(name, do, wakes, pause), daemon=True, name=name).start()


def stop(seconds):
    """Nothing more is begun, and what goes is given back, so another process takes it at once. Most Steps end within five seconds."""
    STOPPING.set()
    CHANGED.set()
    NEW.set()
    threads.give_all_back(seconds)


def _loop(name, do, wakes, pause):
    while not STOPPING.is_set():
        if _turn(name, do): continue            # there is more: at once
        if wakes is None: STOPPING.wait(pause)
        else:
            wakes.wait(pause)
            wakes.clear()


def _turn(name, do):
    """One that breaks is said, and the loop goes on. Each look has the whole time for itself: with what the one before left, there soon is none."""
    time_limit.begin()
    try: return _look(do)
    except Exception as error: fault.say_fault(name, error, None)


def _look(do):
    """The one that leads works, and Automations only while the Setting says so. What changes meanwhile waits: no place moves on."""
    if do not in IN_EVERY_PROCESS and not leader.lead(): return False
    if do in ALSO_SWITCHED_OFF: return do()
    limits = settings.values(fresh=True)
    try: return limits["worker_on"] and do()
    except NotNow: return False         # switched off a moment ago
