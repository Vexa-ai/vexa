"""MIGRATION-0014/0015: what this login must hold before the start makes the hold and read-log objects, and who
may use the tables once they are made.

``check_rights`` runs first in the convergence, before any statement that changes the database. When this
login lacks a right it needs, it raises ``SchemaRightMissing`` naming the right, the object and the statement
whoever holds it gives; the transaction is rolled back and nothing is changed.

``grant_hold_tables`` runs in the transaction that makes the tables, and gives rights only on the tables that
transaction made. It gives each login the rights it already holds on ``meetings``, read from that table's own
ACL with its owner, limited to the logins that can delete a meeting: deleting one removes a finished meeting's
words and keeps its row (UPDATE on ``meetings``, DELETE on ``transcriptions``), or DELETEs a plan's row
(meeting-api ``meeting/record/sql_delete.py``). A login that only reads meetings, or updates them and deletes no
words, gets nothing, since these tables show who read what and decide what is held. PUBLIC never gets a
right. A start that finds the tables made grants nothing, so a right an operator took away stays taken away;
of two starts at once, only the one whose transaction made a table grants on it.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from vexa_identity.schema.errors import SchemaRightMissing
from vexa_shared.meeting_tables import legal_hold

#: The functions the start makes or replaces. Replacing one needs its ownership.
FUNCTIONS = (
    "meeting_event_time(jsonb,timestamp without time zone,timestamp without time zone)",
    "meeting_held(integer,integer,text)",
    "account_held(integer)",
    "refuse_held_meeting_delete()",
    "read_log_keep_rows()",
)

#: The rights each new table may get, at most. read_log's DELETE is the expiry's
#: (meeting-api ``machinery/read_log/sql.py``: ``DELETE FROM read_log WHERE ... keep_until <= now()``);
#: its trigger still refuses a row removed before its keep_until.
TABLE_RIGHTS = {
    "legal_holds": ("SELECT", "INSERT", "UPDATE"),
    "retention_policies": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "read_log": ("SELECT", "INSERT", "DELETE"),
}

#: Logins on ``meetings`` that can delete a meeting, each with the rights it holds there, its owner included: a
#: login that may DELETE meetings (a plan's row), or that may UPDATE meetings and DELETE transcriptions (a finished
#: meeting's words removed and its row kept, meeting-api ``meeting/record/sql_delete.py``). Grantee 0 is PUBLIC
#: and is left out.
_MEETINGS_GRANTEES = """
WITH m AS (SELECT relowner, relacl FROM pg_class WHERE oid = to_regclass('meetings')),
acl AS (SELECT a.grantee, a.privilege_type FROM m, aclexplode(COALESCE(m.relacl, acldefault('r', m.relowner))) a
        UNION SELECT m.relowner, p FROM m, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p)
SELECT r.rolname, array_agg(DISTINCT acl.privilege_type)
FROM acl JOIN pg_roles r ON r.oid = acl.grantee
WHERE acl.grantee <> 0
GROUP BY r.rolname, r.oid
HAVING bool_or(acl.privilege_type = 'DELETE')
    OR (bool_or(acl.privilege_type = 'UPDATE') AND to_regclass('transcriptions') IS NOT NULL
        AND has_table_privilege(r.oid, to_regclass('transcriptions'), 'DELETE'))
ORDER BY r.rolname
"""
WITH m AS (SELECT relowner, relacl FROM pg_class WHERE oid = to_regclass('meetings')),
acl AS (SELECT a.grantee, a.privilege_type FROM m, aclexplode(COALESCE(m.relacl, acldefault('r', m.relowner))) a
        UNION SELECT m.relowner, p FROM m, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p)
SELECT r.rolname, array_agg(DISTINCT acl.privilege_type)
FROM acl JOIN pg_roles r ON r.oid = acl.grantee
WHERE acl.grantee <> 0
GROUP BY r.rolname
HAVING bool_or(acl.privilege_type = 'UPDATE') AND bool_or(acl.privilege_type = 'DELETE')
ORDER BY r.rolname
"""

#: The sequences owned by one table's columns (serial or identity).
_SEQUENCES = """
SELECT s.oid::regclass::text FROM pg_depend d JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
WHERE d.refobjid = to_regclass(:t) AND d.deptype IN ('a', 'i') ORDER BY 1
"""


def _quote(conn: Connection, name: str) -> str:
    return conn.execute(text("SELECT quote_ident(:n)"), {"n": name}).scalar()


def check_rights(conn: Connection) -> None:
    """Raise ``SchemaRightMissing`` for every right this login lacks for the objects it makes; change nothing."""
    if conn.dialect.name != "postgresql":
        return
    me = conn.execute(text("SELECT current_user, current_schema()")).one()
    login, schema = _quote(conn, me[0]), _quote(conn, me[1])
    missing: list[str] = []
    if not conn.execute(text("SELECT has_schema_privilege(current_schema(), 'CREATE')")).scalar():
        missing.append(f"CREATE on schema {schema} (to make the tables and functions): "
                       f"GRANT CREATE ON SCHEMA {schema} TO {login};")
    for signature in FUNCTIONS:
        owner = conn.execute(text(
            "SELECT r.rolname, pg_has_role(current_user, p.proowner, 'USAGE') FROM pg_proc p "
            "JOIN pg_roles r ON r.oid = p.proowner WHERE p.oid = to_regprocedure(:f)"), {"f": signature}).first()
        if owner is not None and not owner[1]:
            missing.append(f"ownership of function {signature}, owned by {owner[0]} (to replace it): "
                           f"ALTER FUNCTION {signature} OWNER TO {login};")
    trigger_missing = conn.execute(text(
        "SELECT to_regclass('meetings') IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pg_trigger "
        "WHERE tgrelid = to_regclass('meetings') AND tgname = :n)"), {"n": legal_hold.HOLD_TRIGGER_NAME}).scalar()
    if trigger_missing and not conn.execute(text("SELECT has_table_privilege('meetings', 'TRIGGER')")).scalar():
        missing.append(f"TRIGGER on table meetings (to make the trigger {legal_hold.HOLD_TRIGGER_NAME}), "
                       f"given by the owner of meetings: GRANT TRIGGER ON meetings TO {login};")
    if missing:
        raise SchemaRightMissing(
            f"schema-sync stopped before any change: the login {me[0]} lacks {len(missing)} right(s) that "
            "MIGRATION-0014/0015 need. Nothing was changed. Give each, then start again:\n  - "
            + "\n  - ".join(missing))


#: The tables this transaction made, told by the xmin of the row type made with each table: an ADD or DROP
#: COLUMN rewrites the table's pg_class row and leaves its type's row as it was.
_MADE_HERE = """
SELECT c.relname FROM pg_class c JOIN pg_type ty ON ty.oid = c.reltype
WHERE c.oid IN (SELECT to_regclass(t) FROM unnest(CAST(:tables AS text[])) t)
  AND ty.xmin::text = (pg_current_xact_id()::text::bigint % 4294967296)::text
"""


def made_here(conn: Connection) -> set[str]:
    """Which of the hold and read-log tables this transaction made. A table another start made and committed
    meanwhile is not among them."""
    if conn.dialect.name != "postgresql":
        return set()
    return set(conn.execute(text(_MADE_HERE), {"tables": list(TABLE_RIGHTS)}).scalars())


def grant_hold_tables(conn: Connection, made: set[str]) -> list[str]:
    """Give the rights on the tables this start ``made``; return the statements run."""
    if conn.dialect.name != "postgresql" or not made:
        return []
    me = conn.execute(text("SELECT current_user")).scalar()
    statements: list[str] = []
    for grantee, held in conn.execute(text(_MEETINGS_GRANTEES)).all():
        if grantee == me:
            continue
        who = _quote(conn, grantee)
        for table in sorted(made):
            rights = [r for r in TABLE_RIGHTS[table] if r in held]
            if not rights:
                continue
            statements.append(f"GRANT {', '.join(rights)} ON {table} TO {who}")
            if "INSERT" in rights:
                for sequence in conn.execute(text(_SEQUENCES), {"t": table}).scalars():
                    statements.append(f"GRANT USAGE, SELECT ON SEQUENCE {sequence} TO {who}")
    for statement in statements:
        conn.execute(text(statement))
    return statements
