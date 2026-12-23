"""How long a schema step may wait for a lock, and when it is tried again."""
from sqlalchemy import text
from sqlalchemy.engine import Connection

#: A convergence never queues live reads behind a lock it is waiting for. A waiting `ALTER TABLE` keeps its
#: place in the table's lock queue and every later reader — every `/internal/validate` — waits behind
#: it. Each lock is therefore asked for with this timeout (below validate's own 1 s read bound), and
#: a convergence that could not get one is rolled back and tried again after LOCK_RETRY_BACKOFF_S.
LOCK_TIMEOUT_MS = 500
LOCK_RETRY_BACKOFF_S = (0.5, 1, 2, 4, 8, 15)
_LOCK_NOT_AVAILABLE = "55P03"


def lock_not_available(e: Exception) -> bool:
    orig = getattr(e, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == _LOCK_NOT_AVAILABLE or "lock timeout" in str(e).lower()


def bound_locks(conn: Connection):
    if conn.dialect.name == "postgresql":
        conn.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT_MS}ms'"))
