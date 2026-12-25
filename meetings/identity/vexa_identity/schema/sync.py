"""Idempotent Postgres schema convergence — the parent's `ensure_schema()` discipline.

Derived from `libs/schema-sync/schema_sync/sync.py` (re-read, reimplemented clean): the
parent does NO alembic — it converges the DB to match SQLAlchemy model metadata without ever
dropping tables, columns, or data:

  empty DB        → create_all (FK order)
  partial DB      → add missing tables, then missing columns, then missing indexes
  current DB      → no-op (idempotent)

This v0.12 carve keeps `create_all(checkfirst=True)` + the additive column/index sync. We do
NOT need the `prerequisites=` two-base bridge the parent used (it split identity vs meeting
bases) because the v0.12 schema co-locates both in one `Base.metadata` — create_all already
emits tables in FK order.
"""
import asyncio
import logging
import time

from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.engine import Connection

from vexa_identity.schema import data_steps, hold_rights
from vexa_identity.schema.errors import SchemaInvariantError
from vexa_identity.schema.locks import LOCK_RETRY_BACKOFF_S, LOCK_TIMEOUT_MS, bound_locks, lock_not_available
from vexa_identity.schema.read_log_guard import READ_LOG_FUNCTION, READ_LOG_TRIGGERS
from vexa_shared.meeting_tables import legal_hold

logger = logging.getLogger("admin_api.schema.sync")

__all__ = ["SchemaInvariantError", "ensure_schema", "ensure_schema_sync"]

# SQLAlchemy type name → Postgres column type (for additive ALTER TABLE).
_TYPE_MAP = {
    "VARCHAR": lambda c: f"VARCHAR({c.type.length})" if getattr(c.type, "length", None) else "VARCHAR",
    "STRING": lambda c: f"VARCHAR({c.type.length})" if getattr(c.type, "length", None) else "VARCHAR",
    "TEXT": lambda c: "TEXT",
    "INTEGER": lambda c: "INTEGER",
    "BIGINT": lambda c: "BIGINT",
    "FLOAT": lambda c: "DOUBLE PRECISION",
    "BOOLEAN": lambda c: "BOOLEAN",
    "DATETIME": lambda c: "TIMESTAMP WITHOUT TIME ZONE",
    "TIMESTAMP": lambda c: "TIMESTAMP WITHOUT TIME ZONE",
    "JSONB": lambda c: "JSONB",
    "JSON": lambda c: "JSON",
    "LARGEBINARY": lambda c: "BYTEA",
    "ARRAY": lambda c: _array_type(c),
}


def _array_type(col):
    item_type_name = type(col.type.item_type).__name__.upper()
    inner = _TYPE_MAP.get(item_type_name, lambda c: item_type_name)(col)
    return f"{inner}[]"


def _pg_type(col):
    return _TYPE_MAP.get(type(col.type).__name__.upper(), lambda c: type(col.type).__name__.upper())(col)


def _col_default_sql(col):
    sd = col.server_default
    if sd is not None and hasattr(sd, "arg"):
        arg = sd.arg
        if callable(arg):
            return ""
        if hasattr(arg, "text"):
            return f" DEFAULT {arg.text}"
        return f" DEFAULT {arg}"
    return ""


def _sync_columns(conn: Connection, base):
    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())
    for table in base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        existing_cols = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing_cols:
                continue
            pg_type = _pg_type(col)
            nullable = "" if col.nullable else " NOT NULL"
            default = _col_default_sql(col)
            if not col.nullable and not default:
                if "INT" in pg_type:
                    default = " DEFAULT 0"
                elif "VARCHAR" in pg_type or pg_type == "TEXT":
                    default = " DEFAULT ''"
                elif "[]" in pg_type:
                    default = " DEFAULT '{}'"
                elif pg_type in ("JSONB", "JSON"):
                    default = " DEFAULT '{}'"
            stmt = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {pg_type}{nullable}{default}'
            logger.info("schema-sync add column: %s", stmt)
            conn.execute(text(stmt))


def _sync_indexes(conn: Connection, base, deferred: list | None = None):
    """Additive index convergence — tolerant for non-unique, FAIL CLOSED for unique (#1186).

    On Postgres a missing NON-UNIQUE index is not built here: it is appended to ``deferred`` and
    built after this transaction commits, ``CONCURRENTLY`` (``_build_deferred_indexes``). This
    transaction can hold ACCESS EXCLUSIVE on ``users`` and ``api_tokens`` (an additive ``ADD
    COLUMN``) until it commits, so an index built inside it would hold every ``/internal/validate``
    for the whole build. An INVALID leftover of a failed concurrent build under a non-unique model
    name is deferred the same way, to be dropped and rebuilt. UNIQUE indexes stay in-band: they are
    invariants the code relies on, and their failure stops the convergence (below). The exception is
    a unique index the model marks ``info={"concurrently": True}``: another constraint already keeps
    its rows unique, so it is deferred like a non-unique one.

    A non-unique index is a performance hint: losing one degrades latency, nothing else, so a
    failed CREATE stays tolerated at DEBUG. A UNIQUE index is an *invariant the application code
    relies on* — ``uq_meeting_active_user_platform_native`` is the documented DB backstop for the
    one-bot-per-room spawn guard (meeting-api ``bots/spawn/sql/seats.py``). Logging that one and
    continuing produced exactly the failure #1186 records: the index never existed in production
    because 4 stale duplicate rows blocked it, every restart re-attempted and re-swallowed it, and
    the WARNING log-rotated away inside a day while the service reported itself healthy.

    So a unique-index failure now raises ``SchemaInvariantError``, which aborts ``ensure_schema``
    and therefore the admin-api startup hook — the process never binds, /health never answers, the
    startup/readiness probes never pass. That is intentional: a database whose duplicate rows block
    a load-bearing unique index MUST NOT be served by a process that assumes the index exists. The
    operator's next step is in the message.

    Failures are collected across all tables before raising, so one restart surfaces every blocking
    index rather than one per fix-and-retry cycle.
    """
    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())
    invalid = _invalid_index_names(conn)
    unique_failures: list[tuple[str, str, str]] = []   # (table, index, underlying error)
    for table in base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        existing = {idx["name"] for idx in inspector.get_indexes(table.name) if idx["name"]}
        for index in table.indexes:
            unique = (bool(getattr(index, "unique", False))
                      and not (getattr(index, "info", None) or {}).get("concurrently"))
            if index.name and index.name in existing:
                if index.name not in invalid:
                    continue
                if unique or deferred is None:
                    logger.error(_invalid_index_message(table.name, str(index.name)))
                    continue
            if deferred is not None and not unique:
                deferred.append(index)
                continue
            # Per-index SAVEPOINT: a failed CREATE INDEX (e.g. a UNIQUE index on a table that still
            # holds rows violating it) must NOT poison the surrounding convergence transaction —
            # without the nested begin, the aborted txn would roll back the whole ensure_schema pass
            # before we can report WHICH index failed and why.
            try:
                with conn.begin_nested():
                    index.create(conn)
            except Exception as e:
                if unique:
                    logger.error(
                        "schema-sync: UNIQUE index %s on %s NOT created: %s",
                        index.name, table.name, e,
                    )
                    unique_failures.append((table.name, str(index.name), str(e)))
                    continue
                # Non-unique: most often a benign race (index already present under a different
                # detection path). The savepoint rolled back; the rest of the convergence applies.
                logger.debug("index %s not created: %s", index.name, e)
    if unique_failures:
        raise SchemaInvariantError(_unique_index_failure_message(unique_failures))


#: Reflection lists an index by name whether or not Postgres can use it, so the INVALID leftover of a
#: failed ``CREATE INDEX CONCURRENTLY`` would otherwise read as present and never be rebuilt.
_INVALID_INDEXES_SQL = (
    "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE NOT i.indisvalid AND n.nspname = current_schema()"
)


def _invalid_index_names(conn: Connection) -> set[str]:
    if getattr(getattr(conn, "dialect", None), "name", None) != "postgresql":
        return set()
    return {row[0] for row in conn.execute(text(_INVALID_INDEXES_SQL))}


def _invalid_index_message(table: str, index: str) -> str:
    return (f"schema-sync: index {index} on {table} exists but is INVALID (a failed CREATE INDEX "
            f"CONCURRENTLY); Postgres never uses it. Rebuild it: DROP INDEX CONCURRENTLY {index}; "
            f"then restart admin-api (or run python -m admin_api.migrate).")


#: The concurrent builds run on their own autocommit connection after the convergence commits.
#: One process builds at a time (every admin-api replica and the migrations Job converge): the
#: others find the advisory lock held and leave the work to it. A build first waits for every
#: transaction already writing the table; ``CONCURRENT_LOCK_TIMEOUT_MS`` bounds each of those waits,
#: so a long-open writer delays a boot by seconds, never indefinitely. The lock it takes (SHARE
#: UPDATE EXCLUSIVE) conflicts with no read or write, so nobody queues behind a build.
CONCURRENT_INDEX_LOCK_KEY = 0x76786131          # "vxa1"
CONCURRENT_LOCK_TIMEOUT_MS = 5000


def concurrent_index_sql(index, dialect) -> str:
    """The statement that builds ``index``, unique or not, CONCURRENTLY and only when it is missing."""
    from sqlalchemy.schema import CreateIndex  # noqa: PLC0415

    ddl = str(CreateIndex(index, if_not_exists=True).compile(dialect=dialect))
    create = "CREATE UNIQUE INDEX " if index.unique else "CREATE INDEX "
    prefix = create + "IF NOT EXISTS "
    if not ddl.startswith(prefix):
        raise ValueError(f"unexpected index DDL for {index.name}: {ddl[:80]}")
    return create + "CONCURRENTLY IF NOT EXISTS " + ddl[len(prefix):]


def _build_deferred_indexes(conn: Connection, indexes: list) -> None:
    """Build each deferred index CONCURRENTLY. ``conn`` must be in AUTOCOMMIT.

    A failed build is logged with the statement to run by hand and does not fail the convergence:
    a deferred index is a performance hint. Postgres leaves an INVALID index behind a failed
    concurrent build; the next convergence drops and rebuilds it."""
    if not indexes:
        return
    if not conn.execute(text("SELECT pg_try_advisory_lock(:k)"),
                        {"k": CONCURRENT_INDEX_LOCK_KEY}).scalar():
        logger.warning("schema-sync: another process is building indexes concurrently; leaving %s "
                       "to it", ", ".join(str(i.name) for i in indexes))
        return
    try:
        conn.execute(text(f"SET lock_timeout = '{CONCURRENT_LOCK_TIMEOUT_MS}ms'"))
        invalid = _invalid_index_names(conn)
        for index in indexes:
            sql = concurrent_index_sql(index, conn.dialect)
            try:
                if index.name in invalid:
                    conn.execute(text(f'DROP INDEX CONCURRENTLY IF EXISTS "{index.name}"'))
                started = time.monotonic()
                conn.execute(text(sql))
                logger.info("schema-sync: built index %s on %s concurrently in %.2fs",
                            index.name, index.table.name, time.monotonic() - started)
            except DBAPIError as e:
                # A unique violation quotes the colliding key, which may be a credential's hash.
                reason = type(e.orig).__name__ if index.unique else getattr(e, "orig", e)
                logger.error("schema-sync: index %s on %s NOT built (%s); the next convergence "
                             "retries it. By hand: DROP INDEX CONCURRENTLY IF EXISTS %s; %s",
                             index.name, index.table.name, reason, index.name, sql)
    finally:
        conn.execute(text("RESET lock_timeout"))
        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": CONCURRENT_INDEX_LOCK_KEY})


def _unique_index_failure_message(failures: list[tuple[str, str, str]]) -> str:
    """Operator-facing text: which index, on what table, the underlying error, what to do next."""
    lines = [
        "schema-sync FAILED CLOSED: {n} UNIQUE index(es) could not be created, and admin-api "
        "will not start without them — application code treats these as invariants, not as "
        "performance hints.".format(n=len(failures)),
    ]
    for table, index, err in failures:
        lines.append(f"  - UNIQUE index {index} on table {table}: {err}")
    lines.append(
        "Remediation: duplicate rows block this unique index; resolve them (find the rows that "
        "collide on the index's key columns and delete or terminate the extras), then restart. "
        "See https://github.com/Vexa-ai/vexa/issues/1186"
    )
    return "\n".join(lines)


# MIGRATION-0005 — the meetings-list EVENT-time ordering (#1222).
#
# The list orders by COALESCE(data->>'scheduled_at', start_time, created_at) with non-terminal
# rows pinned first. That COALESCE must live in an expression INDEX (the list's union branches are
# top-N index walks, #800), and an index expression must be IMMUTABLE — a bare text→timestamptz
# cast is only STABLE (it reads DateStyle/TimeZone). This wrapper declares the cast IMMUTABLE,
# which is sound here because `scheduled_at` is written as ISO-8601 (calendar sync + the meetings
# API validate it) and any unparsable value falls through the exception guard instead of failing
# row writes via index maintenance. Naive-UTC `timestamp` return to match the column types.
#
# CREATE OR REPLACE, run BEFORE create_all/_sync_indexes: the two ix_meeting_*_event_order index
# expressions (models.py) reference it, and both the fresh-DB and the additive path must find it.
# Prod builds it out-of-band first — see MIGRATION-0005-meeting-event-order.md.
_MEETING_EVENT_TIME_FN = """
CREATE OR REPLACE FUNCTION meeting_event_time(
    data jsonb, start_time timestamp, created_at timestamp
) RETURNS timestamp
LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $fn$
BEGIN
    RETURN COALESCE(
        ((data ->> 'scheduled_at')::timestamptz AT TIME ZONE 'UTC'),
        start_time,
        created_at
    );
EXCEPTION WHEN OTHERS THEN
    RETURN COALESCE(start_time, created_at);
END
$fn$
"""


def after_commit(conn: Connection, deferred: list):
    """What must not run under the convergence's lock. ``conn`` must be in AUTOCOMMIT. The hashes
    come before their index, so the index is built once, over filled rows."""
    try:
        filled = data_steps.fill_token_hashes(conn)
        if filled:
            logger.info("schema-sync (MIGRATION-0013): hashed %d stored key(s)", filled)
    except DBAPIError as e:
        logger.error("schema-sync: stored keys NOT all hashed (%s); each is hashed when it is next "
                     "used, and the next convergence retries", type(e.orig).__name__)
    _build_deferred_indexes(conn, deferred)


def _sync_functions(conn: Connection):
    conn.execute(text(_MEETING_EVENT_TIME_FN))
    for function in legal_hold.HOLD_FUNCTIONS:
        conn.execute(text(function))
    conn.execute(text(READ_LOG_FUNCTION))


def _guard_held_meetings(conn: Connection):
    """MIGRATION-0014: the trigger that refuses to delete a held meeting's row. Looked for first, because
    making it locks ``meetings``, and a start that has nothing to do takes no lock."""
    there = conn.execute(text("SELECT 1 FROM pg_trigger WHERE tgrelid = to_regclass('meetings') "
                              "AND tgname = :name"), {"name": legal_hold.HOLD_TRIGGER_NAME}).first()
    if there is None:
        conn.execute(text(legal_hold.HOLD_TRIGGER))


def _guard_read_log(conn: Connection):
    """MIGRATION-0015: the triggers that keep the read log's rows. Each is looked for first, because making one
    locks the table, and a start that has nothing to do takes no lock."""
    there = {row[0] for row in conn.execute(text("SELECT tgname FROM pg_trigger WHERE tgrelid = to_regclass('read_log')"))}
    for name, made in READ_LOG_TRIGGERS.items():
        if name not in there:
            conn.execute(text(made))


def _ensure_schema_sync(conn: Connection, base, deferred: list | None = None):
    bound_locks(conn)
    hold_rights.check_rights(conn)                     # MIGRATION-0014/0015 rights; raises before any change
    _sync_functions(conn)                              # MIGRATION-0005 fn (indexes reference it), 0014, 0015
    predate_scopes = data_steps.tokens_predate_scopes(conn)
    base.metadata.create_all(conn, checkfirst=True)   # missing tables, FK order
    _sync_columns(conn, base)                          # additive columns
    made = hold_rights.made_here(conn)                 # MIGRATION-0014/0015 the tables this transaction made
    _guard_held_meetings(conn)                         # MIGRATION-0014 the legal hold's trigger
    _guard_read_log(conn)                              # MIGRATION-0015 the read log's triggers
    for statement in hold_rights.grant_hold_tables(conn, made):   # MIGRATION-0014/0015 who may use them
        logger.info("schema-sync: %s", statement)
    data_steps.backfill_token_scopes(conn, predate_scopes)       # MIGRATION-0004 data backfill
    data_steps.ensure_default_org(conn)                          # MIGRATION-0008 the default org row
    data_steps.bound_sign_in_credentials(conn)                   # MIGRATION-0011 sign-in credentials end
    _sync_indexes(conn, base, deferred)                # additive indexes (most: deferred)


def _deferred_list(engine) -> list | None:
    return [] if getattr(getattr(engine, "dialect", None), "name", None) == "postgresql" else None


async def ensure_schema(engine, base):
    """Converge the DB to `base.metadata`. Never drops. Idempotent. async-engine entry."""
    for wait in (*LOCK_RETRY_BACKOFF_S, None):
        deferred = _deferred_list(engine)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(_ensure_schema_sync, base, deferred)
        except DBAPIError as e:
            if wait is None or not lock_not_available(e):
                raise
            logger.warning("schema-sync: a lock was not available in %d ms; retrying in %ss",
                           LOCK_TIMEOUT_MS, wait)
            await asyncio.sleep(wait)
            continue
        if deferred is not None:
            try:
                async with engine.connect() as conn:
                    conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
                    await conn.run_sync(after_commit, deferred)
            except Exception as e:  # noqa: BLE001 — neither step is needed for a correct answer
                logger.error("schema-sync: the steps after the commit did not finish: %s", e)
        return


def ensure_schema_sync(engine, base):
    """Sync-engine entry (same convergence and retry) — used by the testcontainers evals."""
    for wait in (*LOCK_RETRY_BACKOFF_S, None):
        deferred = _deferred_list(engine)
        try:
            with engine.begin() as conn:
                _ensure_schema_sync(conn, base, deferred)
        except DBAPIError as e:
            if wait is None or not lock_not_available(e):
                raise
            logger.warning("schema-sync: a lock was not available in %d ms; retrying in %ss",
                           LOCK_TIMEOUT_MS, wait)
            time.sleep(wait)
            continue
        if deferred is not None:
            try:
                with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                    after_commit(conn, deferred)
            except Exception as e:  # noqa: BLE001 — neither step is needed for a correct answer
                logger.error("schema-sync: the steps after the commit did not finish: %s", e)
        return
