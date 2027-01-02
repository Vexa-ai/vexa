"""How long a request may take, and how long it may wait on purpose."""

import threading
import time

HERE = threading.local()    # .until: when the work begun on this thread is cut off. .queue, .first: in_the_queue
STOPPING = False
REQUEST_SECONDS = 30        # a wall, no Setting: whoever still waits for longer has gone; the database ends a statement then too
QUEUE_SECONDS = 10          # in all its waits for a connection together a request stands no longer in the queue: a page that hangs tells nobody anything
WAIT_SECONDS = 25           # a wall too: shorter than what stands between keeps a quiet connection open. As in shared/contracts/jobs/jobs.schema.json#wait/maximum


def begin(seconds: float | None = None) -> None:
    """A piece of work begins on this thread: a request, a look of somebody who waits, a run. Each one begins anew."""
    HERE.until = time.monotonic() + (REQUEST_SECONDS if seconds is None else seconds)


def time_left() -> float:
    """How much is left. Then it is cut off. Where nobody said that work began, each write has the whole time for itself."""
    until = getattr(HERE, "until", None)
    if until is None: return float(REQUEST_SECONDS)
    return max(0.0, until - time.monotonic())


def in_the_queue(seconds: float | None, first: bool = False) -> None:
    """How long the work on this thread may still stand in the queue for a connection. None: as long as it has time, as the Worker does. first: only until it has one. From then on it may
    have written something, and is not sent away between two writes."""
    HERE.queue, HERE.first = seconds, first


def queue_left() -> float | None: return getattr(HERE, "queue", None)


def has_queued(seconds: float) -> None:
    """It has its connection, after so long."""
    if queue_left() is not None: HERE.queue = None if HERE.first else max(0.0, HERE.queue - seconds)


def may_wait(seconds: float) -> float:
    """How long it may really wait: at most WAIT_SECONDS, and not at all once the process is stopping."""
    return 0.0 if STOPPING else max(0.0, min(seconds, WAIT_SECONDS))


def leave() -> None:
    """The process is stopping. A signal calls this, and may take no lock: so it is a plain value."""
    global STOPPING
    STOPPING = True
