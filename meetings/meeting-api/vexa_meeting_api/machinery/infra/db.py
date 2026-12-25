"""Shared async-engine construction for meeting-api (#635).

The service (``boot/wiring.py``) and the operator command ``maintenance/erased_feed_sweep.py`` open a
Postgres pool. This module is the single seam that reads the pool env (``DB_POOL_SIZE`` / ``DB_MAX_OVERFLOW``) and applies
it, so every composition honors the same per-pod pool ceiling ``meetings/shared/deploy/db-budget.json`` audits — the
knob is no longer wired in one path and silently defaulted in the others.

``pool_pre_ping=True`` is preserved (it was on every site before #635). Defaults 5/10 match
``meetings/shared/deploy/db-budget.json``. Imported lazily by the boot paths so merely importing a service module
never pulls SQLAlchemy into the offline gate venv.
"""
from __future__ import annotations

from vexa_meeting_api.machinery.infra.declared_settings import settings


def engine_pool_kwargs() -> dict:
    """The pool kwargs every meeting-api ``create_async_engine`` call spreads.

    Deterministic (env → dict), so a unit test can assert the wiring without a live Postgres.
    """
    return {
        "pool_size": settings.integer("DB_POOL_SIZE", 5),
        "max_overflow": settings.integer("DB_MAX_OVERFLOW", 10),
        "pool_pre_ping": True,
    }


def _force_custom_plans(dbapi_connection, _record) -> None:
    """Plan every statement of a new connection for its own parameters (#800).

    Every meeting-api statement arrives as an asyncpg prepared statement, and after warm-up Postgres
    may switch a parameterized plan to its GENERIC form. For the JSONB containment branches of
    list_meetings the generic plan cannot use the parameter to pick the GIN path and falls back to
    the backward created_at walk (observed live: sub-ms custom plans vs 100s+ generic plans on the
    same statement). The planning cost is noise against the queries this pool runs.

    A ``SET`` on the open connection, not a startup parameter: a pooler in front of Postgres
    (PgBouncer) refuses a connection whose startup packet carries a parameter it does not know. It
    runs on the driver's own connection, outside the adapter's transaction, so no rollback undoes it.

    Behind a transaction-mode pooler it reaches the one server connection that ran it; there,
    ``ALTER ROLE <user> SET plan_cache_mode = force_custom_plan`` covers every one.
    """
    dbapi_connection.run_async(lambda conn: conn.execute("SET plan_cache_mode = force_custom_plan"))


def build_engine(database_url: str, **pool):
    """Construct the async engine with the env-steered pool (the single seam). ``pool`` replaces pool settings
    for a login that serves one small task."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import create_async_engine

    # hide_parameters: a failed statement's error, and so the log, never quotes what somebody said.
    engine = create_async_engine(database_url, hide_parameters=True, **{**engine_pool_kwargs(), **pool})
    event.listen(engine.sync_engine, "connect", _force_custom_plans)
    return engine


def database_probe(database_url: str, *, serves_when: str = "SELECT true"):
    """A question the database answers at once: ``await ask()`` raises when it does not, or when its answer to
    ``serves_when`` is not true, so a process whose schema is not made yet gets no traffic. A second column of
    the answer, when there is one, is the plain reason it is not, and becomes the error's text.

    On a connection of its own, one for the process: a busy pool is not a database that is gone.
    """
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(database_url, pool_size=1, max_overflow=0)

    async def ask() -> None:
        async with engine.connect() as connection:
            row = (await connection.execute(text(serves_when))).first()
            if row is None or row[0] is not True:
                reason = row[1] if row is not None and len(row) > 1 and row[1] else None
                raise NotReady(reason or "the database lacks what this process needs")

    return ask


class NotReady(LookupError):
    """The database answers, and says this process cannot serve yet; the text is safe to show and log."""
