"""One listener in a process. It asks the database which Nodes changed, and tells whoever follows.

Nothing hangs on a write for this: no trigger, no message, no lock. A look that was missed, because the connection broke, costs time and never a
change: after each new connection everybody is told to look for themselves.
"""

import threading
import time

from core.api.request import fault, outside, time_limit
from core.api.request.forms import THE_WORKER
from core.api.request.transaction import on_connection

NAMED = 1000                # so many changes in one look are named; more, and everybody looks, for then most of them are meant anyway
PAUSE = 0.25                # seconds between two looks. A copy that was not heard of for a second does not lead
LONGEST_BREAK = 5.0         # seconds between two tries to reach the database: so late, at most, one hears that it is back

LOCK = threading.Lock()
FOLLOWING: list = []        # told which Nodes changed, each a function
AT_EACH_LOOK: list = []     # get the connection of the listener before each look, None when it broke: leader.py
STATE = {"begun": False, "on": False, "heard": None}


def listen() -> dict:
    """* Looks for what is new four times a second, and wakes those who wait. The first call starts it.

    -> `on`, the last look was answered; and how many seconds ago the database last answered."""
    with LOCK:
        if not STATE["begun"]:
            threading.Thread(target=_run, daemon=True, name="listener").start()
            STATE["begun"] = True               # after it: one that could not begin is begun by the next who asks
    heard = STATE["heard"]
    return {"on": STATE["on"], "heard": None if heard is None else time.monotonic() - heard}


def follow(do):
    """* `do` hears which Nodes changed, a set of ids; None when it cannot be said which. It must come back at once."""
    with LOCK: FOLLOWING.append(do)
    listen()


def _run():
    wait = 0.1
    while True:
        began = time.monotonic()
        try:
            with outside.outside().database.own_connection() as connection: _listen_on(connection)
        except Exception as error: fault.say_fault("listener", error, None)
        STATE["on"] = False
        for do in list(AT_EACH_LOOK): do(None)
        wait = 0.1 if time.monotonic() - began > 30 else min(wait * 2, LONGEST_BREAK)
        time.sleep(wait)


def _listen_on(connection):
    """Until the connection breaks."""
    after = None
    while True:
        looked = time.monotonic()
        time_limit.begin()
        for do in list(AT_EACH_LOOK): do(connection)
        with on_connection(connection, THE_WORKER) as base:
            [(upto, nodes, whole, more)] = base.execute("SELECT upto, nodes, whole, more FROM core_changed_nodes(%s, %s)", (after, NAMED))
        STATE.update(on=True, heard=time.monotonic())
        if after is None or whole: _tell(None)          # the first look: nobody knows what was missed before it
        elif nodes: _tell(set(nodes))
        after = upto
        if not more: time.sleep(max(0.0, looked + PAUSE - time.monotonic()))


def _tell(nodes):
    with LOCK: following = list(FOLLOWING)
    for do in following:
        try: do(nodes)
        except Exception as error: fault.say_fault("changes", error, None)      # the others hear all the same
