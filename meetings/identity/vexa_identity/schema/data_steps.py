"""The one-off steps that fill or correct rows after a schema change.

Each runs at every convergence and changes nothing the second time. All but `fill_token_hashes` run in the
transaction of the change they follow; that one runs after the commit, in small batches.
"""
import logging
import os

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from vexa_identity.people.key_hash import token_hash_sql
from vexa_identity.schema.locks import LOCK_TIMEOUT_MS
from vexa_identity.schema.models import DEFAULT_ORG_ID

logger = logging.getLogger("admin_api.schema.sync")


# MIGRATION-0004-backfill-token-scopes — grandfather pre-scope (0.10-era) API tokens.
#
# 0.10's api_tokens had no `scopes` column; keys were unscoped = allow-all. The `scopes ARRAY(Text)
# NOT NULL server_default '{}'` column, added by the additive `ADD COLUMN`, fills every pre-existing
# row with an empty array, which the read path (`get_current_user`, `/internal/validate`) treats as
# no access. Those rows, and only those, are converged to the full valid-scope set, in the same
# transaction that adds the column, mirroring 0.10's allow-all.
#
# A row whose `scopes` column already exists is never rewritten. An empty array there is a key with
# no access, and it keeps none: the read path denies `{}` and NULL alike, so rewriting it would grant
# access the key never had.
#
# See MIGRATION-0004-backfill-token-scopes.md. Kept in step with token_scope.VALID_SCOPES.
# Bound as a Python list (not a '{...}' literal): asyncpg maps a list → text[], and rejects the
# literal string ("a sized iterable container expected"); psycopg accepts either. A list is the
# one form both drivers take.
_FULL_TOKEN_SCOPES = ["bot", "tx", "browser"]


def tokens_predate_scopes(conn: Connection) -> bool:
    """True when ``api_tokens`` exists without a ``scopes`` column: this pass adds it."""
    inspector = inspect(conn)
    if "api_tokens" not in set(inspector.get_table_names()):
        return False
    return "scopes" not in {c["name"] for c in inspector.get_columns("api_tokens")}


def backfill_token_scopes(conn: Connection, predate_scopes: bool):
    if not predate_scopes:
        return
    result = conn.execute(text(
        "UPDATE api_tokens SET scopes = :full WHERE scopes = '{}'::text[]"
    ), {"full": _FULL_TOKEN_SCOPES})
    if result.rowcount:
        logger.info("schema-sync backfill token scopes (MIGRATION-0004): %d pre-scope row(s) "
                    "grandfathered to %s", result.rowcount, _FULL_TOKEN_SCOPES)


# MIGRATION-0008 — the org as a first-class object. The convergence above makes `orgs` and
# `org_members` (new tables) and adds `users.org_id` with a constant default (a catalog change on
# Postgres >= 11: no rewrite, no per-row UPDATE). This makes sure the default org EXISTS, so every
# `users.org_id` points at a real row. Idempotent: ON CONFLICT DO NOTHING, and the CRM binding is
# stamped only while it is still unset, so an operator's later choice is never overwritten.
DEFAULT_ORG_NAME = "Default"


def ensure_default_org(conn: Connection):
    inspector = inspect(conn)
    if "orgs" not in set(inspector.get_table_names()):
        return
    crm = (os.environ.get("CRM_ORG_ID") or "").strip() or None
    conn.execute(text(
        "INSERT INTO orgs (id, name, policy_source, crm_org_id, data, created_at) "
        "VALUES (:id, :name, '_global', :crm, '{}'::jsonb, now()) ON CONFLICT (id) DO NOTHING"
    ), {"id": DEFAULT_ORG_ID, "name": DEFAULT_ORG_NAME, "crm": crm})
    if crm:
        conn.execute(text("UPDATE orgs SET crm_org_id = :crm WHERE id = :id AND crm_org_id IS NULL"),
                     {"id": DEFAULT_ORG_ID, "crm": crm})


# MIGRATION-0011 — every sign-in credential ends with the cookie that carries it.
#
# A session minted before sessions had a lifetime, and the `terminal-login` KEY a browser was signed
# in with before sessions existed (or on a deployment without them), have `expires_at` NULL: a
# standing credential, though the browser cookie that carried it lived 30 days. Each gets the end its
# cookie had — `created_at` + 30 days, which may already be past (that cookie is gone) — and a row
# with no `created_at` gets 30 days from this convergence. Only rows with no end are touched, so the
# pass is idempotent and an operator's own expiry is never moved. Self-serve keys (any other name)
# are the person's to bound, and are left alone.
LOGIN_LIFETIME_SECONDS = 60 * 60 * 24 * 30
SIGN_IN_TOKEN_NAME = "terminal-login"


def bound_sign_in_credentials(conn: Connection):
    if conn.dialect.name != "postgresql":
        return
    inspector = inspect(conn)
    if "api_tokens" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("api_tokens")}
    if not {"kind", "expires_at", "created_at", "name", "scopes"} <= cols:
        return
    result = conn.execute(text(
        "UPDATE api_tokens "
        "SET expires_at = COALESCE(created_at, now() AT TIME ZONE 'utc') + make_interval(secs => :life) "
        "WHERE expires_at IS NULL AND (kind = 'session' "
        "OR (kind = 'key' AND name = :name AND 'browser' = ANY(scopes)))"
    ), {"life": LOGIN_LIFETIME_SECONDS, "name": SIGN_IN_TOKEN_NAME})
    if result.rowcount:
        logger.info("schema-sync (MIGRATION-0011): %d sign-in credential(s) with no end now end with "
                    "their cookie (created_at + 30 days)", result.rowcount)


# MIGRATION-0013 — the hash of every key and session stored before `api_tokens.token_hash` existed.
#
# One UPDATE per row, so it never runs under the convergence's lock: it runs after the commit, on the
# autocommit connection, one short transaction per TOKEN_HASH_BATCH rows. A row another transaction
# holds is skipped, not waited for. Only rows with no hash are selected, so a second run, or several
# replicas at once, change nothing twice. A row it leaves (skipped, or written by the previous
# release afterwards) still validates and is hashed when it is next used (`validation/api_keys.py`).
TOKEN_HASH_BATCH = 1000
_FILL_TOKEN_HASHES = text(
    f"UPDATE api_tokens SET token_hash = {token_hash_sql('token')} WHERE id IN ("
    "SELECT id FROM api_tokens WHERE id > :after AND token_hash IS NULL AND token IS NOT NULL "
    "ORDER BY id LIMIT :batch FOR UPDATE SKIP LOCKED) RETURNING id")


def fill_token_hashes(conn: Connection) -> int:
    """Hash every row that has none; returns how many. ``conn`` must be in AUTOCOMMIT."""
    filled = after = 0
    conn.execute(text(f"SET lock_timeout = '{LOCK_TIMEOUT_MS}ms'"))
    try:
        while True:
            ids = conn.execute(_FILL_TOKEN_HASHES,
                               {"after": after, "batch": TOKEN_HASH_BATCH}).scalars().all()
            if not ids:
                return filled
            filled, after = filled + len(ids), max(ids)
    finally:
        conn.execute(text("RESET lock_timeout"))
