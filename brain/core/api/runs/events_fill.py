"""The worker's fill of outside events and queue items into their tables (core_events_fill_more). A turn is followed by a rest of REST
times its own length, REST_S at most, as the listener's drain rests: the fill has at most a quarter of one core of the database."""

import time

from core.api.request import transaction

REST, REST_S = 3, 5.0
_rest_until = [0.0]   # no turn before this monotonic time


def turn(wid, ms):
    """about ms milliseconds of the fill, unless it rests -> events and items copied"""
    if time.monotonic() < _rest_until[0]: return 0
    t = time.monotonic()
    with transaction.tx(wid) as c: n = c.execute("SELECT core_events_fill_more(%s)", (ms,)).fetchone()[0]
    _rest_until[0] = time.monotonic() + min(REST * (time.monotonic() - t), REST_S)
    return n
