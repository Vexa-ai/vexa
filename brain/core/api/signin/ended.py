"""A session ended before its time: a sign-out, the sign-out of the browser that approved a code, an OAuth grant revoked.

The ending is one row by the session's own id, holding the end of that session's life (sql/access/signin.sql), so every replica
stops it; after that end the row goes. Each replica reads a session's row at most every FRESH seconds. «Not ended» is believed for at most
TRUSTED seconds after it was read: past that, while the database cannot be read, the session is refused. «Ended» is never forgotten
before the session's own end by this process, which also refuses at once whatever it ended itself."""

import time

from core.api.records import keys
from core.api.request import expiring
from core.api.request import transaction

FRESH = 15                      # an answer read from the database is read again after this many seconds
TRUSTED = 60                    # «not ended» holds this long without a new read; then, with the database unreadable, the session is refused
ENDED = expiring.Expiring()     # ended, as this process knows it: until the session's own end
LIVE = expiring.Expiring()      # read as not ended: until TRUSTED after the read; the value is when it was read


def ended(session):
    """whether the session (or OAuth grant) `session` was ended, on any replica; an id that is not one has ended"""
    if not isinstance(session, str) or not session: return True
    if session in ENDED: return True
    now = time.time()
    read_at = LIVE.get(session)
    if read_at is not None and now - read_at < FRESH: return False
    try:
        with transaction.tx(keys.OPERATOR) as c: gone = bool(c.execute("SELECT core_session_ended(%s)", (session,)).fetchone()[0])
    except Exception:
        return read_at is None                   # the database away: the last «not ended» while it is TRUSTED, else refused
    if gone: ENDED.add(session, now + TRUSTED); LIVE.drop(session)
    else: LIVE.put(session, now + TRUSTED, now)
    return gone


def end(session, until):
    """ends `session` here at once and on every replica, until `until` (its own expiry, epoch seconds) -> False when that could not be
    written (twice): the caller then says so rather than claim the session is over. Ending it again writes nothing new"""
    if not isinstance(session, str) or not session: return True
    ENDED.put(session, until)
    LIVE.drop(session)
    for _ in range(2):
        try:
            with transaction.tx(keys.OPERATOR) as c: c.execute("SELECT core_session_end(%s, to_timestamp(%s))", (session, until))
            return True
        except Exception: time.sleep(0.2)
    return False
