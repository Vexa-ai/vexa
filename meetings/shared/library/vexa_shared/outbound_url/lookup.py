"""A host name looked up with a limit on the wait, beside the thread that asks.

The system's lookup cannot be cut short: it returns when its resolver gives up. It therefore runs on threads of
its own, so nothing else in the process waits for one, and the caller has its answer after ``LOOKUP_LIMIT_S`` at
the latest. A name whose lookup is still running is not looked up a second time, so one name holds one thread."""
from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillRunning
from typing import Dict, List, Tuple

from vexa_shared.outbound_url.addresses import Resolver

#: From the moment the lookup is asked for. Over 5 s, so a lookup whose first question was lost still answers:
#: the system's resolver asks again after that long.
LOOKUP_LIMIT_S = 8.0

_THREADS = 32

_pool = ThreadPoolExecutor(_THREADS, thread_name_prefix="host-lookup")
_running: Dict[Tuple[Resolver, str], Tuple[Future, float]] = {}
_starting = threading.Lock()


def look_up(host: str, resolver: Resolver) -> List[str]:
    """The addresses ``resolver`` gives for ``host``, or ``[]`` when it has not answered in time. Blocking."""
    lookup, ends = _lookup_of(host, resolver)
    try:
        return lookup.result(max(0.0, ends - time.monotonic()))
    except StillRunning:
        return []


async def look_up_async(host: str, resolver: Resolver) -> List[str]:
    """``look_up`` for a caller on an event loop, which goes on meanwhile."""
    lookup, ends = _lookup_of(host, resolver)
    answer = asyncio.wrap_future(lookup)
    # `wait` leaves the lookup alone when this caller stops waiting: others may be waiting for it too.
    await asyncio.wait({answer}, timeout=max(0.0, ends - time.monotonic()))
    return answer.result() if answer.done() else []


def _lookup_of(host: str, resolver: Resolver) -> Tuple[Future, float]:
    """The one running lookup of ``host``, started if there is none, and when its callers stop waiting."""
    key = (resolver, host)
    with _starting:
        running = _running.get(key)
        if running is None:
            ends = time.monotonic() + LOOKUP_LIMIT_S
            running = _running[key] = (_pool.submit(_ask, host, resolver, ends), ends)
            running[0].add_done_callback(lambda _: _running.pop(key, None))
        return running


def _ask(host: str, resolver: Resolver, ends: float) -> List[str]:
    """Runs on a lookup thread. A lookup that got its thread too late has nobody waiting for it."""
    return resolver(host) if time.monotonic() < ends else []
