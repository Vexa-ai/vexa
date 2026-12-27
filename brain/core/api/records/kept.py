"""What the core keeps for a while only: the answers kept for a resend, and the day counters of limits. Each goes after the term an
operator set (answers_keep_days, meters_keep_days); unset, all is kept. Called by the worker's upkeep, beside the work."""

from core.api.request import transaction


def upkeep(wid, lim, ms):
    """one turn: at most lim receipts and lim day counters past their term let go, and about ms milliseconds of the fill that copies
    the receipts kept as facts -> (receipts, counters, copied); a full batch means more is due"""
    with transaction.tx(wid) as c:
        return c.execute("SELECT core_receipts_end(%s), core_meters_end(%s), core_receipt_fill_more(%s)", (lim, lim, ms)).fetchone()
