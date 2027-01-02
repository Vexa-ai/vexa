"""How long the broker remembers what is over: a year. main.py runs it once a minute, and a person's erase ends their rows at once (connect/accounts.py)."""
from __future__ import annotations

import time
from typing import Optional

from .connect import consent
from .hooks.receive import record_path

KEEP_S = 365 * 86400                    # a year, in seconds
#: audit lines looked at in one round, so that nobody who writes one waits
ROUND = 5000


def end_rows(b, now: Optional[float] = None) -> None:
    """What ended more than a year ago goes. What lives is never touched, however old it is."""
    before = (time.time() if now is None else now) - KEEP_S
    # the lines stand in the order of their time, so the oldest are the first
    b.sql("DELETE FROM audit WHERE seq IN (SELECT seq FROM audit ORDER BY seq LIMIT ?) AND at < ?", (ROUND, before))
    b.sql(f"DELETE FROM connections WHERE (status='deleted' OR {consent.PENDING}) AND MAX(created, touched) < ?", (before,))  # nosec B608: PENDING is an SQL literal written in consent.py
    b.sql("DELETE FROM sensor_grants WHERE expires < ?", (before,))
    for row in b.sql("SELECT id FROM hooks WHERE revoked > 0 AND revoked < ?", (before,), rows=True):
        b.remove(record_path(row["id"]))      # it may have stayed where the store did not answer
        b.sql("DELETE FROM hooks WHERE id=?", (row["id"],))
