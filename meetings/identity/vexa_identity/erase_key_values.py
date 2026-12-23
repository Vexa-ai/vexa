"""``python -m admin_api.erase_key_values`` — erase the stored values of API keys and sessions.

Every lookup goes by ``api_tokens.token_hash``. The values stay in ``api_tokens.token`` for one
reason: the previous release finds a key only by its value. This command, part 2 of MIGRATION-0013,
removes them. An operator runs it; no start, deploy or migration job does.

THERE IS NO WAY BACK. A value cannot be computed from its hash. Every key and session keeps working on
this release, and none of them works on the previous one again.

* Default is a DRY RUN: it counts and writes nothing.
* ``--apply`` first makes the database stop keeping values (``token`` becomes nullable, and a trigger
  replaces the value of every new row by its hash, whichever release writes it), then erases the
  stored ones in batches, each in one short transaction.
* It can be run again: a second run finds nothing to erase, and a run that stopped part-way continues.

It refuses while the unique index on the hash is missing, because the values' own unique index
guards nothing once they are gone. The output is counts only, never a value or a hash.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from vexa_identity.schema.sync import (LOCK_RETRY_BACKOFF_S, LOCK_TIMEOUT_MS, _bound_locks,
                                       _lock_not_available, fill_token_hashes)
from vexa_identity.people.key_hash import token_hash_sql

log = logging.getLogger("admin_api.erase_key_values")

NO_WAY_BACK = ("erasing the stored values has NO WAY BACK: afterwards no existing key or session "
               "works on the previous release")

_HASH_INDEX_READY = text(
    "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
    "WHERE i.indrelid = to_regclass('api_tokens') AND c.relname = 'ux_api_tokens_token_hash' "
    "AND i.indisunique AND i.indisvalid")
_SURVEY = text("SELECT count(*), count(token) FROM api_tokens")

_STOP_KEEPING_VALUES = (
    "ALTER TABLE api_tokens ALTER COLUMN token DROP NOT NULL",
    f"""
CREATE OR REPLACE FUNCTION api_tokens_keep_hash_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
    NEW.token_hash := {token_hash_sql('NEW.token')};
    NEW.token := NULL;
    RETURN NEW;
END
$fn$
""",
    "DROP TRIGGER IF EXISTS api_tokens_keep_hash_only ON api_tokens",
    "CREATE TRIGGER api_tokens_keep_hash_only BEFORE INSERT OR UPDATE OF token ON api_tokens "
    "FOR EACH ROW WHEN (NEW.token IS NOT NULL) EXECUTE FUNCTION api_tokens_keep_hash_only()",
)

#: The hash is written with the erase, in one statement: no row ever has neither.
_ERASE = text(
    f"UPDATE api_tokens SET token_hash = {token_hash_sql('token')}, token = NULL WHERE id IN ("
    "SELECT id FROM api_tokens WHERE id > :after AND token IS NOT NULL "
    "ORDER BY id LIMIT :batch FOR UPDATE) RETURNING id")


class Refused(Exception):
    """The database is not ready for the erase; nothing was written."""


def survey(conn: Connection) -> dict:
    if not conn.execute(_HASH_INDEX_READY).scalar():
        raise Refused("the unique index ux_api_tokens_token_hash is missing or invalid; run "
                      "`python -m admin_api.migrate` of this release first")
    rows, values = conn.execute(_SURVEY).one()
    return {"rows": rows, "stored_values": values}


def stop_keeping_values(conn: Connection) -> None:
    _bound_locks(conn)
    for statement in _STOP_KEEPING_VALUES:
        conn.execute(text(statement))


def erase(conn: Connection, batch: int) -> int:
    """Erase every stored value; returns how many. ``conn`` must be in AUTOCOMMIT."""
    # Hashed first: a key in use is then found by hash before its value goes.
    fill_token_hashes(conn)
    erased = after = 0
    conn.execute(text(f"SET lock_timeout = '{LOCK_TIMEOUT_MS}ms'"))
    try:
        while True:
            ids = conn.execute(_ERASE, {"after": after, "batch": batch}).scalars().all()
            if not ids:
                return erased
            erased, after = erased + len(ids), max(ids)
    finally:
        conn.execute(text("RESET lock_timeout"))


async def run(database_url: str, *, do_apply: bool, batch: int = 1000) -> dict:
    from sqlalchemy.ext.asyncio import create_async_engine  # noqa: PLC0415

    engine = create_async_engine(database_url, pool_size=1, max_overflow=0, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            report: dict = {"mode": "apply" if do_apply else "dry-run",
                            "before": await conn.run_sync(survey)}
        if not do_apply:
            return report
        for wait in (*LOCK_RETRY_BACKOFF_S, None):
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(stop_keeping_values)
                break
            except DBAPIError as e:
                if wait is None or not _lock_not_available(e):
                    raise
                await asyncio.sleep(wait)
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            report["erased"] = await conn.run_sync(erase, batch)
            report["after"] = await conn.run_sync(survey)
        return report
    finally:
        await engine.dispose()


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m admin_api.erase_key_values",
                                     description=f"Erase stored key values. {NO_WAY_BACK}.")
    parser.add_argument("--apply", action="store_true",
                        help="erase the values, with no way back (default: dry run, counts only)")
    parser.add_argument("--batch", type=int, default=1000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="[erase-key-values] %(message)s")
    log.warning(NO_WAY_BACK)
    from vexa_identity.__main__ import _database_url  # noqa: PLC0415

    try:
        report = asyncio.run(run(_database_url(), do_apply=args.apply, batch=args.batch))
    except Refused as e:
        log.error("STOP: %s", e)
        return 1
    except DBAPIError as e:
        log.error("STOP: the database refused (%s); running the command again continues",
                  type(e.orig).__name__)
        return 1
    print(json.dumps(report, sort_keys=True))
    if args.apply and report["after"]["stored_values"]:
        log.error("STOP: %d value(s) are still stored", report["after"]["stored_values"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
