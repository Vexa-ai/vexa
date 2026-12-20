"""In-place changes to tables that already exist — the half `schema.sql` cannot do.

`schema.sql` is `CREATE TABLE IF NOT EXISTS`: right for a fresh database, a no-op for one that
already holds the table. A column added to the models therefore reaches an existing deployment
only through a statement here, run once after the schema on every boot and idempotent by
construction.

ADR-0046 decision 4: `flow_version` gains `scope` (every existing row is the instance's) and
`cron`, and its key becomes (scope, name, version). Postgres has no `ADD PRIMARY KEY IF NOT
EXISTS`, so the key is swapped only after the catalogue says the current one lacks `scope`.

`friction_occurrence` gains `admitted` (the dedup's in-flight marker). Rows already there predate
that marker — their first report was admitted, or forgotten, synchronously — so they arrive as `1`;
the default is then dropped so the column matches a fresh install, where the code always writes it.

`execute` is any `(sql, params) -> rows` callable: the Postgres adapter's in production, a
recorder in the offline suite.

Lock timeout: `ALTER TABLE` and `ADD PRIMARY KEY` take ACCESS EXCLUSIVE. A statement waiting for
that lock holds its place in the table's lock queue, so every later reader and writer of the table
waits behind it (for example while a backup dump holds ACCESS SHARE on every table). Each schema
transaction therefore starts with `SET LOCAL lock_timeout`, read from
VEXA_MIGRATION_LOCK_TIMEOUT_MS (milliseconds, 1..10000, default 5000): a lock that cannot be taken
in time fails the transaction, which rolls back whole, instead of stalling live traffic. It is
LOCAL, so it ends with the migration transaction and never reaches the service's other sessions."""
from __future__ import annotations

import os
from typing import Callable, Mapping, Optional

LOCK_TIMEOUT_ENV = "VEXA_MIGRATION_LOCK_TIMEOUT_MS"
LOCK_TIMEOUT_DEFAULT_MS = 5000
LOCK_TIMEOUT_MAX_MS = 10000


def lock_timeout_ms(environ: Optional[Mapping[str, str]] = None) -> int:
    """The migration transactions' lock_timeout in milliseconds. Unset or empty is the default;
    anything but a plain integer in 1..LOCK_TIMEOUT_MAX_MS raises ValueError (a misread value must
    never mean an unbounded wait)."""
    raw = (os.environ if environ is None else environ).get(LOCK_TIMEOUT_ENV, "").strip()
    if not raw:
        return LOCK_TIMEOUT_DEFAULT_MS
    if not raw.isdigit() or not 1 <= int(raw) <= LOCK_TIMEOUT_MAX_MS:
        raise ValueError(f"{LOCK_TIMEOUT_ENV}={raw!r}: expected an integer number of milliseconds, "
                         f"1..{LOCK_TIMEOUT_MAX_MS}")
    return int(raw)


def lock_statement(environ: Optional[Mapping[str, str]] = None) -> str:
    """`SET LOCAL lock_timeout` for the current transaction (the value is a validated integer)."""
    return f"SET LOCAL lock_timeout = '{lock_timeout_ms(environ)}ms'"

ADD_COLUMNS = (
    "ALTER TABLE flow_version ADD COLUMN IF NOT EXISTS scope TEXT NOT NULL DEFAULT 'instance'",
    "ALTER TABLE flow_version ADD COLUMN IF NOT EXISTS cron TEXT",
    "ALTER TABLE friction_occurrence ADD COLUMN IF NOT EXISTS admitted INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE friction_occurrence ALTER COLUMN admitted DROP DEFAULT",
    # ADR-0050: the per-person keyed cap (a stack that ran the first cut of keyed_schedule)
    "ALTER TABLE keyed_schedule ADD COLUMN IF NOT EXISTS person TEXT NOT NULL DEFAULT ''",
    "CREATE INDEX IF NOT EXISTS keyed_person ON keyed_schedule (scope, person)",
    # subject-ticket.v1: the routine grant a person's flow presents on every run
    "ALTER TABLE flow_version ADD COLUMN IF NOT EXISTS subject_grant TEXT",
)

KEY_HAS_SCOPE = """SELECT COUNT(*) FROM information_schema.key_column_usage k
                   JOIN information_schema.table_constraints t
                     ON t.constraint_name = k.constraint_name AND t.table_name = k.table_name
                   WHERE t.table_name = 'flow_version' AND t.constraint_type = 'PRIMARY KEY'
                     AND k.column_name = 'scope'"""

SWAP_KEY = (
    "ALTER TABLE flow_version DROP CONSTRAINT IF EXISTS flow_version_pkey",
    "ALTER TABLE flow_version ADD PRIMARY KEY (scope, name, version)",
)


def apply(execute: Callable) -> dict:
    """Bring an existing database up to the models. Returns what it changed (no row data).
    Runs inside one transaction; its first statement bounds every lock wait in it."""
    execute(lock_statement())
    for stmt in ADD_COLUMNS:
        execute(stmt)
    rows = execute(KEY_HAS_SCOPE)
    if rows and int(rows[0][0] or 0) > 0:
        return {"key_swapped": False}
    for stmt in SWAP_KEY:
        execute(stmt)
    return {"key_swapped": True}
