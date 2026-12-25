"""Finish the hashes of the stored keys and their index, trying again for a few minutes (MIGRATION-0013).

The convergence tries both once, after its commit. A row somebody holds is then left without a hash, and an open
transaction leaves the index missing or INVALID. A start of the service can live with that and does not wait. The
migration step runs once per deploy, so it tries again here, and says at the end what it left.

Between two tries no transaction is open and no lock is held. A try waits no longer for a lock, and stops
nobody else for longer, than the first one did.
"""
import asyncio
import logging
import time
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from vexa_identity.schema import sync
from vexa_identity.schema.models import APIToken

logger = logging.getLogger("admin_api.schema.sync")

#: No new try starts later than this after the first look. The step then ends well within the ten minutes a
#: deploy usually gives it, and within the five `helm upgrade` waits for a hook.
TRY_FOR_S = 180
PAUSE_S = 10

INDEX = next(i for i in APIToken.__table__.indexes if i.name == "ux_api_tokens_token_hash")

_ROWS_LEFT = text("SELECT count(*) FROM api_tokens WHERE token_hash IS NULL AND token IS NOT NULL")
_INDEX_STATE = text("SELECT indisvalid, indisunique FROM pg_index WHERE indexrelid = to_regclass(:name)")


#: What the step reads of the index: done, and the one state no try here can repair, which only an operator can
#: replace.
UNIQUE = "valid and unique"
NOT_UNIQUE = "valid but not unique"


@dataclass(frozen=True)
class KeyHashes:
    """How far the step is. ``rows_left`` is None when the database could not be read."""
    rows_left: int | None
    index: str

    @property
    def complete(self) -> bool:
        return self.rows_left == 0 and self.index == UNIQUE

    def __str__(self) -> str:
        rows = "an unknown number of" if self.rows_left is None else self.rows_left
        return (f"key hashes {'COMPLETE' if self.complete else 'INCOMPLETE'}: {rows} row(s) without a hash; "
                f"index {INDEX.name} is {self.index}")


def _read(conn: Connection) -> KeyHashes:
    row = conn.execute(_INDEX_STATE, {"name": INDEX.name}).first()
    if row is None:
        index = "missing"
    elif not row.indisvalid:
        index = "INVALID"
    else:
        index = UNIQUE if row.indisunique else NOT_UNIQUE
    return KeyHashes(conn.execute(_ROWS_LEFT).scalar(), index)


def _try_again(conn: Connection, left: KeyHashes) -> None:
    sync.after_commit(conn, [] if left.index == UNIQUE else [INDEX])


async def _run(engine, step, *args):
    """One step on a connection of its own, in AUTOCOMMIT; an error is logged and gives None."""
    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            return await conn.run_sync(step, *args)
    except Exception as e:  # noqa: BLE001 — the service answers right without the hashes and the index
        logger.error("schema-sync: the key hashes could not be read or finished (%s)", type(e).__name__)
        return None




def _replace_by_hand() -> str:
    """The statements that replace the index, each run on its own (CONCURRENTLY runs in no transaction).
    The new index is built before the old one goes, so lookups never lose an index; a duplicate hash
    would make the build fail, so it is counted first, without printing any hash."""
    name, table = INDEX.name, INDEX.table.name
    columns = ", ".join(c.name for c in INDEX.columns)
    return (f"run each statement on its own, in this order: "
            f"(1) SELECT count(*) FROM (SELECT {columns} FROM {table} WHERE {columns} IS NOT NULL "
            f"GROUP BY {columns} HAVING count(*) > 1) d; -- go on only if it is 0 "
            f"(2) CREATE UNIQUE INDEX CONCURRENTLY {name}_new ON {table} ({columns}); "
            f"(3) DROP INDEX CONCURRENTLY {name}; "
            f"(4) ALTER INDEX {name}_new RENAME TO {name};")


async def finish_key_hashes(engine, *, sleep=asyncio.sleep, clock=time.monotonic) -> KeyHashes:
    """Try again until every key has its hash and the index is usable, or the time is up. Never raises.

    An index that is valid but not unique stays so whatever is tried: it is reported once with the
    statements that replace it, and the tries go on only while keys are left without a hash."""
    until = clock() + TRY_FOR_S
    reported = False
    while True:
        left = await _run(engine, _read) or KeyHashes(None, "unknown")
        if left.index == NOT_UNIQUE and not reported:
            logger.error("schema-sync: index %s exists but is not unique, and no convergence makes it so; "
                         "by hand: %s", INDEX.name, _replace_by_hand())
            reported = True
        if left.complete or (left.index == NOT_UNIQUE and left.rows_left == 0) or clock() + PAUSE_S > until:
            return left
        logger.warning("schema-sync: %s; trying again in %d s", left, PAUSE_S)
        await sleep(PAUSE_S)
        await _run(engine, _try_again, left)
