"""``python -m admin_api`` — the production admin-api (compose CMD).

Builds the admin-api FastAPI surface (``vexa_identity.app.create_app``), binds the injectable DB
wiring to the compose Postgres from ``DB_*`` env (the 0.11 var names), and runs the idempotent
``ensure_schema()`` convergence on startup so the identity + meeting tables exist before the first
request. uvicorn-target: ``uvicorn admin_api.__main__:app`` / ``python -m admin_api``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
from urllib.parse import quote

# Dependency-free by design (no SQLAlchemy) so this module stays importable in the offline gate
# venv — see `schema/errors.py`.
from vexa_identity import allow_list
from vexa_identity.declared_settings import settings
from vexa_identity.schema.errors import SchemaInvariantError
from vexa_shared.settings_check import ConfigError

logger = logging.getLogger("admin_api.boot")

# #901: bounded initial-DB-connect retry. On a cold start the Postgres DNS name may not resolve
# yet (socket.gaierror) or the socket may refuse (ConnectionError); rather than throwing exit(3)
# on the first miss and leaning on the k8s restart loop (observed 2× in the first ~20s of the
# v0.12.17-rc.1 smoke), we retry with capped exponential backoff, then fail LOUD after the bound.
# Bounds are env-tunable but default to ~ (0.5+1+2+4+8)*→ under the 40×5s startup-probe budget.
# They are read when the connect starts, after the settings are checked.

# Transient boot-time connect failures worth retrying: DNS not-yet-resolvable (socket.gaierror is
# an OSError subclass) and refused/reset sockets (ConnectionError ⊂ OSError). SQLAlchemy wraps the
# driver error in OperationalError/InterfaceError, but the underlying OSError is chained as
# __cause__, so we unwrap and match on it — narrow enough that a real auth/config error (which is
# NOT an OSError) still fails fast without burning the retry budget.
_TRANSIENT_OS_ERRORS = (socket.gaierror, ConnectionError, TimeoutError, OSError)


def _is_transient_connect_error(exc: BaseException) -> bool:
    # #1186: a blocked UNIQUE index is a DATA problem, never a connectivity one. Retrying it ten
    # times just delays the same verdict, so it short-circuits ahead of the OSError chain walk
    # (the driver error it chains from could otherwise drag an OSError into the __context__).
    if isinstance(exc, SchemaInvariantError):
        return False
    seen = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, _TRANSIENT_OS_ERRORS):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


async def _connect_with_retry(
    connect,
    *,
    max_attempts: int | None = None,
    base_delay: float | None = None,
    max_delay: float | None = None,
    sleep=asyncio.sleep,
):
    """Await ``connect()`` (a zero-arg coroutine fn), retrying transient connect errors with capped
    exponential backoff. Re-raises the last error LOUD once ``max_attempts`` is exhausted (#901)."""
    if max_attempts is None:
        max_attempts = settings.integer("DB_CONNECT_MAX_ATTEMPTS", 10)
    if base_delay is None:
        base_delay = settings.number("DB_CONNECT_BASE_DELAY", 0.5)
    if max_delay is None:
        max_delay = settings.number("DB_CONNECT_MAX_DELAY", 8.0)
    for attempt in range(1, max_attempts + 1):
        try:
            return await connect()
        except BaseException as exc:  # noqa: BLE001 — re-raised below unless transient+budget left
            if attempt >= max_attempts or not _is_transient_connect_error(exc):
                if attempt >= max_attempts:
                    logger.error(
                        "admin-api DB connect failed after %d attempt(s) — giving up", attempt
                    )
                raise
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            logger.warning(
                "admin-api DB connect attempt %d/%d failed (%s: %s) — retrying in %.1fs",
                attempt, max_attempts, type(exc).__name__, exc, delay,
            )
            await sleep(delay)


def _database_url() -> str:
    """Async Postgres URL from the 0.11 DB_* env names (asyncpg driver for the async engine)."""
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    host = os.getenv("DB_HOST", "postgres")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "vexa")
    user = os.getenv("DB_USER", "postgres")
    # No fallback: the boot preflight has already refused an unset or published DB_PASSWORD.
    password = os.environ["DB_PASSWORD"]
    # Percent-encoded: a password may hold the characters an address reserves (``@ : / ? # %``).
    return f"postgresql+asyncpg://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{name}"


def build_production_app():
    """Configure the DB engine + assemble the app; converge the schema on startup."""
    # #526: refuse to boot a misconfigured deploy — a missing INTERNAL_API_SECRET makes the
    # fail-closed /internal/validate guard 503 every gateway validation hop, but the process would
    # otherwise come up green (the 2026-04-23 shape: 23 meetings failed while monitors stayed green).
    settings.preflight()

    from vexa_identity import db as app_db
    from vexa_identity.events import FLOWS_API_URL_ENV, deprecated_flows_url_env_in_use
    from vexa_identity.app import create_app
    from vexa_identity.schema.models import Base
    from vexa_identity.schema.sync import ensure_schema

    # The two sign-in lists are not free strings: a malformed entry matches nothing, silently. Refuse
    # the boot instead, naming the key and the entry, as the settings check does for a missing key.
    from vexa_identity.signin.admission import boot_problems, open_to_everyone
    from vexa_identity.signin import admin_account
    problems = boot_problems() + admin_account.boot_problems()
    if problems:
        raise ConfigError("admin-api refuses to boot — malformed sign-in configuration: "
                          + "; ".join(problems))
    from vexa_identity.bot_limits.capture_signal import capture_signal_default
    try:
        capture_signal_default()
    except ValueError as e:
        raise ConfigError(f"admin-api refuses to boot: {e}") from None
    from vexa_identity.person.calendars import feed_allowance
    try:
        feed_allowance()
    except ValueError as e:
        raise ConfigError(f"admin-api refuses to boot: {e}") from None
    if open_to_everyone():
        logger.warning("VEXA_SIGNIN_ALLOW contains '*': ANY email address may sign in to this "
                       "instance and get an account. Meant for dev/demo stacks only.")

    # FLOWS_API_URL was the one flows publish-edge key spelled without the VEXA_ prefix
    # meeting-api and agent-api already used — a staging worker had to open each service's
    # config.v1.json in turn to learn what to set. Honoured for one release; named at boot, never
    # per-request (events.py's _flows_base() reads it on every onboarding).
    _legacy_flows_var = deprecated_flows_url_env_in_use()
    if _legacy_flows_var:
        logger.warning(
            "%s is DEPRECATED — rename it to %s, the name every flows publisher now uses. "
            "Honoured this release, removed next.",
            _legacy_flows_var, FLOWS_API_URL_ENV,
        )

    # #635: per-pod pool ceiling from env so an operator can fit managed Postgres' max_connections
    # (the mitigation the 2026-04-21 outage required). Defaults 5/10 match meetings/shared/deploy/db-budget.json:7.
    app_db.configure(
        _database_url(),
        pool_size=settings.integer("DB_POOL_SIZE", 5),
        max_overflow=settings.integer("DB_MAX_OVERFLOW", 10),
    )
    app = create_app()

    @app.on_event("startup")
    async def _converge_schema() -> None:
        # Idempotent, never-drops convergence — safe to run on every boot (matches the parent's
        # ensure_schema() discipline). The async engine is the one db.configure() just bound.
        # #901: the first connect here is where a cold-start DNS race surfaces (socket.gaierror);
        # retry with bounded backoff so a not-yet-ready Postgres doesn't exit(3) into the restart
        # loop. After the bound it re-raises loud — a persistently unreachable DB still fails.
        #
        # #1186: convergence is also the readiness gate for the schema INVARIANTS. If a UNIQUE
        # index cannot be created (duplicate rows block it), ensure_schema raises
        # SchemaInvariantError out of this ASGI-lifespan startup hook; uvicorn aborts startup and
        # exits(3), so the port never binds, /health never answers, and the compose healthcheck /
        # k8s startupProbe+readinessProbe never pass. Deliberate: the spawn path documents relying
        # on uq_meeting_active_user_platform_native as its DB backstop, so a DB where that index is
        # absent must not be served by a process that assumes it. Not retried (see
        # _is_transient_connect_error) — it needs an operator, not a backoff.
        await _connect_with_retry(lambda: ensure_schema(app_db.get_engine(), Base))
        await _announce_admin_claim()
        await _warn_stored_open_signin()
        await _warn_admin_account_state()

    return app


async def _warn_admin_account_state() -> None:
    """Say at boot what the admin account is (signin/admin_account.py): none configured (nobody writes
    `_global`), or a named address that already belongs to an everyday account — which is NOT turned
    into the admin account, so the operator learns it here rather than from a refusal. Never fails
    the boot, and never names more than the addresses the operator already wrote."""
    from sqlalchemy import func
    from sqlalchemy.future import select

    from vexa_identity.signin import admin_account
    from vexa_identity import db as app_db
    from vexa_identity.schema.models import User

    names, _ = admin_account.designated()
    if not names:
        logger.info("%s is empty: there is no admin account, so nobody writes _global on this "
                    "deployment (everybody reads it).", admin_account.ENV_KEY)
        return
    try:
        async with app_db.session() as db:
            rows = (await db.execute(
                select(User.email, User.data).where(func.lower(User.email).in_(names)))).all()
    except Exception as exc:  # noqa: BLE001 — a warning, never a boot failure
        logger.warning("could not read the admin account's row at boot (%s)", type(exc).__name__)
        return
    conflicts = [str(e).lower() for e, d in rows if not admin_account.is_stamped(d)]
    if conflicts:
        logger.warning(admin_account.conflicts_message(conflicts))


async def _warn_stored_open_signin() -> None:
    """A `*` in the admin-edited sign-in list — stored before the setting refused it — is ignored
    (`allow_list.effective`): opening the instance to everyone is the operator's opt-in through
    VEXA_SIGNIN_ALLOW. Say so at boot, so the stored value is not mistaken for an open instance or
    left in place unnoticed. Never fails the boot."""
    from vexa_identity import db as app_db
    from vexa_identity.deployment_settings.settings import read_platform_setting

    try:
        async with app_db.session() as db:
            stored = (await read_platform_setting(allow_list.SETTING_KEY, db)).get(
                allow_list.SETTING_FIELD, "")
    except Exception as exc:  # noqa: BLE001 — the admission ignores it either way
        logger.warning("could not read the sign-in setting at boot (%s)", type(exc).__name__)
        return
    if allow_list.stored_wildcard(stored):
        logger.warning("the admin-edited sign-in list (Settings → sign-in) holds '*'; it is IGNORED — "
                       "opening sign-in to everyone is an operator-only opt-in through "
                       "VEXA_SIGNIN_ALLOW. Remove the entry from the setting.")


async def _announce_admin_claim() -> None:
    """On an instance nobody has claimed, issue the one-time admin claim code and log it — the only
    way the first administrator is made without VEXA_ADMIN_EMAILS (signin/claim_code.py). Never fails
    the boot: a code that could not be issued is logged, and restarting admin-api issues one."""
    import socket
    from datetime import datetime, timezone

    from vexa_identity.signin import claim_code
    from vexa_identity import db as app_db
    from vexa_identity.signin.admin_claim import issue_admin_claim_code

    try:
        async with app_db.session() as db:
            code, note = await issue_admin_claim_code(
                db, host=socket.gethostname(), now=datetime.now(timezone.utc))
    except Exception as exc:  # noqa: BLE001 — logged loud; the claim screen stays closed meanwhile
        logger.error("admin claim code NOT issued (%s: %s) — restart admin-api to issue one",
                     type(exc).__name__, exc)
        return
    if code:
        logging.getLogger("admin_api.claim").warning(claim_code.announcement(code))
    else:
        logger.info("admin claim: no code issued — %s", note)


# uvicorn ``admin_api.__main__:app`` resolves this. Exposed LAZILY via PEP 562 so merely importing
# this module never wires a DB engine (SQLAlchemy/asyncpg are NOT in the offline gate venv). The app
# is built — DB configured, schema-convergence startup hook registered — only when uvicorn touches
# ``__main__.app`` at boot.
def __getattr__(name: str):
    if name == "app":
        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main() -> None:
    import uvicorn

    uvicorn.run(
        build_production_app(),
        host=os.getenv("HOST", "0.0.0.0"),
        port=settings.integer("PORT", 8001),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )


if __name__ == "__main__":
    main()
