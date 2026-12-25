"""`python -m admin_api.upgrade_from_0_10` — take a 0.10 database straight to this release's schema.

Run by hand, once, before the first admin-api of this release starts. Nothing starts it on its own.

  (no flag)   reads only: names what the upgrade will add, and what blocks it.
  --apply     builds the unique indexes this release relies on, CONCURRENTLY, so `meetings` stays
              writable; then runs the same additive convergence admin-api runs at boot
              (`schema/sync.py`); then reads the row counts back.

It adds tables, columns and indexes, and fills the columns it adds. It deletes no row, drops no table
or column, and changes no value that 0.10 wrote. Rows that block a unique index are therefore the
operator's to resolve: the tool lists them, prints the statement that would close them, and stops.

Exit 0: done, or nothing blocks. 1: the database cannot be read or converged. 2: rows block it.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass, field

from sqlalchemy import inspect, text

from vexa_identity.__main__ import _connect_with_retry, _database_url
from vexa_identity.migrate import _engine
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import concurrent_index_sql, ensure_schema

log = logging.getLogger("admin_api.upgrade_from_0_10")

#: How many colliding keys the report spells out; the count it prints is always the full one.
SHOWN = 50

_INDEX_VALID = text(
    "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relname = :name AND n.nspname = current_schema()"
)


@dataclass
class Report:
    new_tables: list[str] = field(default_factory=list)
    new_columns: list[str] = field(default_factory=list)
    unique_indexes: list = field(default_factory=list)      # missing, buildable now
    collisions: dict[str, list[dict]] = field(default_factory=dict)
    invalid_indexes: list[str] = field(default_factory=list)
    rows: dict[str, int] = field(default_factory=dict)      # every table the database holds
    unscoped_keys: int = 0                                  # keys whose scopes are empty

    @property
    def blocked(self) -> bool:
        return bool(self.collisions or self.invalid_indexes)


_UNSCOPED_KEYS = text("SELECT count(*) FROM api_tokens WHERE scopes IS NULL OR cardinality(scopes) = 0")


def _predicate(index) -> str:
    where = index.dialect_options["postgresql"]["where"]
    return "true" if where is None else str(where.compile(compile_kwargs={"literal_binds": True}))


def _colliding_keys(conn, index) -> list[dict]:
    """Keys that more than one row covered by the index holds, with those rows' ids, newest first."""
    cols = [c.name for c in index.columns]
    keys = ", ".join(cols)
    # NULLs are distinct to a unique index, so a row with one never collides.
    present = " AND ".join(f"{c} IS NOT NULL" for c in cols)
    return [dict(r) for r in conn.execute(text(
        f"SELECT {keys}, array_agg(id ORDER BY id DESC) AS ids FROM {index.table.name} "
        f"WHERE {_predicate(index)} AND {present} GROUP BY {keys} HAVING count(*) > 1 ORDER BY {keys}"
    )).mappings()]


def read(conn, base=Base) -> Report:
    """What the database holds against this release's models. Issues SELECTs only."""
    report = Report()
    insp = inspect(conn)
    present = set(insp.get_table_names())
    for name in sorted(present):
        report.rows[name] = conn.execute(text(f'SELECT count(*) FROM "{name}"')).scalar()
    if "api_tokens" in present and "scopes" in {c["name"] for c in insp.get_columns("api_tokens")}:
        report.unscoped_keys = conn.execute(_UNSCOPED_KEYS).scalar()
    for table in base.metadata.sorted_tables:
        if table.name not in present:
            report.new_tables.append(table.name)
            continue
        columns = {c["name"] for c in insp.get_columns(table.name)}
        report.new_columns += [f"{table.name}.{c.name}" for c in table.columns if c.name not in columns]
        for index in sorted((i for i in table.indexes if i.unique), key=lambda i: i.name):
            if not {c.name for c in index.columns} <= columns:
                continue        # its column arrives with the convergence, which builds it too
            valid = conn.execute(_INDEX_VALID, {"name": index.name}).scalar()
            if valid:
                continue
            if valid is False:
                report.invalid_indexes.append(index.name)
            keys = _colliding_keys(conn, index)
            if keys:
                report.collisions[index.name] = keys
            elif valid is None:
                report.unique_indexes.append(index)
    return report


def _build(conn, indexes) -> None:
    """`conn` is in AUTOCOMMIT: Postgres refuses CONCURRENTLY inside a transaction."""
    for index in indexes:
        log.info("add index %s", index.name)
        conn.execute(text(concurrent_index_sql(index, conn.dialect)))


def _say(report: Report) -> None:
    log.info("tables to add: %s", ", ".join(report.new_tables) or "none")
    log.info("columns to add: %s", ", ".join(report.new_columns) or "none")
    log.info("unique indexes to add: %s", ", ".join(i.name for i in report.unique_indexes) or "none")
    if report.unscoped_keys:
        log.warning("API keys with no scopes: %d. This release refuses every request such a key makes, and the "
                    "upgrade gives them none", report.unscoped_keys)
    else:
        log.info("API keys with no scopes: 0")
    for name in report.invalid_indexes:
        log.error("BLOCKED: index %s is INVALID, left by an interrupted build. Remove it, then run this "
                  "again: DROP INDEX CONCURRENTLY %s;", name, name)
    for name, keys in report.collisions.items():
        log.error("BLOCKED: %d key(s) are held by more than one row that unique index %s covers",
                  len(keys), name)
        for key in keys[:SHOWN]:
            log.error("  %s", ", ".join(f"{k}={v}" for k, v in key.items()))
        if name == "uq_meeting_active_user_platform_native":
            stale = [i for key in keys for i in key["ids"][1:]]
            log.error("These meetings are all marked as running. Check them, then close the ones that "
                      "are not. To keep the newest of each key:\n"
                      "  UPDATE meetings SET status = 'failed' WHERE id IN (%s);",
                      ", ".join(map(str, stale)))


async def upgrade(url: str, *, apply: bool) -> int:
    engine = _engine(url)
    try:
        async def _read() -> Report:
            async with engine.connect() as conn:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
                return await conn.run_sync(read)

        before = await _connect_with_retry(_read)
        _say(before)
        if before.blocked:
            log.error("STOP: nothing was changed")
            return 2
        if not apply:
            log.info("nothing blocks the upgrade; run again with --apply")
            return 0
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.run_sync(_build, before.unique_indexes)
        await ensure_schema(engine, Base)
        after = await _read()
    finally:
        await engine.dispose()

    missing = after.new_tables + after.new_columns + [i.name for i in after.unique_indexes]
    fewer = {t: (n, after.rows.get(t, 0)) for t, n in before.rows.items() if after.rows.get(t, 0) < n}
    if missing or after.blocked:
        log.error("STOP: still missing after the upgrade: %s", ", ".join(missing) or "see above")
        return 1
    if fewer:
        # The tool deletes nothing, so another process still writes this database.
        log.warning("rows decreased while the upgrade ran, so another process deletes from this "
                    "database: %s", fewer)
    log.info("done: %d table(s), %d column(s) and %d unique index(es) added; every earlier table kept",
             len(before.new_tables), len(before.new_columns), len(before.unique_indexes))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m admin_api.upgrade_from_0_10",
                                     description="Take a 0.10 database to this release's schema.")
    parser.add_argument("--apply", action="store_true", help="make the additions (default: read only)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="[upgrade] %(message)s")
    try:
        return asyncio.run(upgrade(_database_url(), apply=args.apply))
    except Exception as exc:  # noqa: BLE001 — an operator tool reports one line and a non-zero exit
        log.error("STOP: %s: %s", type(exc).__name__, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
