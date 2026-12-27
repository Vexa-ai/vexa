"""What the core keeps for a while only: the answers kept for a resend, and the day counters of limits. Each goes after the term an
operator set (answers_keep_days, meters_keep_days); unset, all is kept. Called by the worker's upkeep, beside the work.

The same turn runs the copy of the answers kept as facts into their table. A turn of that fill is followed by a rest of REST times its
own length, REST_S at most, as the listener's drain rests: it has at most a quarter of one core of the database, whatever its batch costs."""

import time

from core.api.request import transaction

REST, REST_S = 3, 5.0
_rest_until = [0.0]   # no turn of the fill before this monotonic time


def upkeep(wid, lim, ms):
    """one turn: at most lim receipts and lim day counters past their term let go, and, unless the fill rests, about ms milliseconds of
    the fill -> (receipts, counters, copied); a full batch means more is due"""
    with transaction.tx(wid) as c:
        receipts, counters = c.execute("SELECT core_receipts_end(%s), core_meters_end(%s)", (lim, lim)).fetchone()
    copied = 0
    if time.monotonic() >= _rest_until[0]:
        t = time.monotonic()
        with transaction.tx(wid) as c:
            copied = c.execute("SELECT core_receipt_fill_more(%s)", (ms,)).fetchone()[0]
        _rest_until[0] = time.monotonic() + min(REST * (time.monotonic() - t), REST_S)
    return receipts, counters, copied
