"""Connections to the database."""

import collections
import contextlib
import queue
import threading
import time
from typing import Any, NamedTuple

from core.api.request import outside, refusal, time_limit

LENT: dict = {}             # a connection -> its Loan
LOCK = threading.Lock()
CUTTING: list = []          # the one thread that cuts off, once there is one
HERE = threading.local()    # .kept: the connection that the work on this thread goes on with
SURELY = 15                 # seconds: whoever would wait so long by our guess is told at once. More than they may wait, for it is only a guess
HOUR = 3600                 # a connection is not kept longer: at its other end the memory it takes only grows


class Loan(NamedTuple):
    until: float                # when what runs on it is cut off
    ending: Any                 # a lock: it is not given back while it is being cut off, or the next one would be cut off instead


@contextlib.contextmanager
def take_connection():
    """Waits for a free one, but no longer than the request has left. Only transaction.py calls it."""
    left = time_limit.time_left()
    if left <= 0: raise refusal.Refusal(503, "busy", "This took too long. Ask again, for less at once.")
    if getattr(HERE, "kept", None):
        yield HERE.kept
        return
    asked = time.monotonic()
    with outside.outside().database.connection(left) as connection:
        loan = Loan(asked + left, threading.Lock())
        with LOCK:
            if not CUTTING:
                cutting = threading.Thread(target=_cut_off, daemon=True, name="cut-off")
                cutting.start()                 # when it cannot begin, the next who asks begins it
                CUTTING.append(cutting)
            LENT[connection] = loan
        try: yield connection
        finally:
            with loan.ending, LOCK: del LENT[connection]


@contextlib.contextmanager
def keep_connection():
    """All writes inside go on one connection, one after the other: work of many small ones waits for a free one once, and not each time. Never around
    a question to somebody outside, for others wait for this connection."""
    before = getattr(HERE, "kept", None)            # one inside another goes on with the same, and leaves it to the outer one
    with take_connection() as connection:
        HERE.kept = connection
        try: yield
        finally: HERE.kept = before


class Pool:
    """At most so many connections at one time. Whoever asked first gets the next that comes back: else many short questions would keep one waiting for ever.
    `make` is told how many seconds it has."""

    def __init__(self, make, most):         # a place is a connection and the time it was made, or None where one may be made. The connections come first
        self._make, self._free, self._waiting, self._lock = make, collections.deque([None] * most), collections.deque(), threading.Lock()
        self._most, self._held = most, 0.0      # how many places; for how long one was held lately, in seconds

    @contextlib.contextmanager
    def connection(self, seconds):
        until, place = time.monotonic() + seconds, self._take(seconds)
        began = time.monotonic()
        try:
            if place is None: place = self._make(until - time.monotonic()), time.monotonic()
            yield place[0]
        finally:
            if place and not (place[0].idle() and time.monotonic() - place[1] < HOUR):
                if not place[0].idle(): self._close_free()
                place[0].close()
                place = None
            self._give(place, time.monotonic() - began)

    def _close_free(self):
        """One broke. When the database started anew all of them did, and each would refuse somebody: so the next ones are made new."""
        with self._lock: free, self._free = self._free, collections.deque([None] * len(self._free))
        for place in free:
            if place: place[0].close()

    def _take(self, seconds):
        asked, most = time.monotonic(), time_limit.queue_left()
        try: return self._wait(seconds if most is None else min(seconds, most), most is not None)
        finally: time_limit.has_queued(time.monotonic() - asked)

    def _wait(self, seconds, may_be_sent_away):
        with self._lock:
            if self._free: return self._free.popleft()
            if may_be_sent_away and self._guess() > SURELY: raise refusal.too_many_wait(self._guess())
            mine: queue.SimpleQueue = queue.SimpleQueue()
            self._waiting.append(mine)
        with contextlib.suppress(queue.Empty): return mine.get(timeout=seconds)
        with self._lock:
            if mine.empty():
                self._waiting.remove(mine)
                raise refusal.too_many_wait(self._guess())
        return mine.get()                   # at the last moment

    def _guess(self):
        """In how many seconds one who comes now would have a place."""
        return (len(self._waiting) + 1) * self._held / self._most

    def _give(self, place, held):
        with self._lock:
            self._held += (min(held, time_limit.REQUEST_SECONDS) - self._held) / 10      # an install of minutes says nothing of the others
            if self._waiting: self._waiting.popleft().put(place)
            elif place: self._free.appendleft(place)
            else: self._free.append(None)


def _cut_off() -> None:
    """Ends what runs past its time. The database bounds one statement by itself, but not many short ones, nor the wait for a connection.
    A write open for long also keeps every reader of changes waiting."""
    while True:
        time.sleep(0.1)
        now = time.monotonic()
        with LOCK: late = [(connection, loan) for connection, loan in LENT.items() if loan.until < now]
        for connection, loan in late:
            with loan.ending:
                if LENT.get(connection) is not loan: continue
                with contextlib.suppress(Exception): connection.cancel()     # it may just have ended by itself
