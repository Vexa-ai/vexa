"""Whether a legal hold covers a meeting, as Postgres answers it: one definition for every service and for the
trigger that guards the row itself.

A hold names a meeting, an account or a workspace, and covers what is there now and what comes later. Each
function takes ``HOLD_LOCK`` shared before it looks, and keeps it to the end of its transaction. Placing a hold
takes the same lock alone. So a deletion that has looked is over before the hold is placed, and one that looks
later sees it.
"""
from __future__ import annotations

#: Above every 32-bit number, because an account's own id is a lock key too.
HOLD_LOCK = 0x7665786168

MEETING_HELD = f"""
CREATE OR REPLACE FUNCTION meeting_held(p_meeting integer, p_account integer, p_workspace text)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $fn$
BEGIN
    PERFORM pg_advisory_xact_lock_shared({HOLD_LOCK});
    RETURN EXISTS (
        SELECT 1 FROM legal_holds h WHERE h.lifted_at IS NULL AND (
            (h.scope = 'meeting' AND h.target = p_meeting::text)
            OR (h.scope = 'account' AND h.target = p_account::text)
            OR (h.scope = 'workspace' AND h.target = p_workspace)));
END $fn$
"""

#: The account, or any one meeting of it.
ACCOUNT_HELD = f"""
CREATE OR REPLACE FUNCTION account_held(p_account integer)
RETURNS boolean LANGUAGE plpgsql VOLATILE AS $fn$
BEGIN
    PERFORM pg_advisory_xact_lock_shared({HOLD_LOCK});
    RETURN EXISTS (
        SELECT 1 FROM legal_holds h
        WHERE h.lifted_at IS NULL AND h.scope = 'account' AND h.target = p_account::text
    ) OR EXISTS (
        SELECT 1 FROM legal_holds h JOIN meetings m ON m.user_id = p_account AND (
            (h.scope = 'meeting' AND h.target = m.id::text)
            OR (h.scope = 'workspace' AND h.target = m.data ->> 'workspace_id'))
        WHERE h.lifted_at IS NULL);
END $fn$
"""

REFUSE_HELD_DELETE = """
CREATE OR REPLACE FUNCTION refuse_held_meeting_delete()
RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
    IF meeting_held(OLD.id, OLD.user_id, OLD.data ->> 'workspace_id') THEN
        RAISE EXCEPTION 'meeting % is under a legal hold', OLD.id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
END $fn$
"""

#: Whether this login can serve deletions: the functions every deletion asks are made, and it can read the holds
#: and the ages. Two columns: ready, and when not, one plain reason naming what is missing and the statement that
#: gives it. A service that deletes is not ready before: it would refuse every deletion meanwhile. Catalog reads
#: only; the question takes no lock and reads no row.
HOLD_TABLES_READABLE = """
WITH t AS (SELECT to_regclass('legal_holds') AS holds, to_regclass('retention_policies') AS ages),
why AS (SELECT CASE
    WHEN to_regprocedure('meeting_held(integer,integer,text)') IS NULL OR to_regprocedure('account_held(integer)') IS NULL
         OR t.holds IS NULL OR t.ages IS NULL
        THEN 'the legal hold functions or tables are not made yet; identity''s start makes them (MIGRATION-0014)'
    WHEN NOT has_table_privilege(t.holds, 'SELECT') OR NOT has_table_privilege(t.ages, 'SELECT')
        THEN format('the login %1$s cannot read %2$s; the owner of the tables gives: '
                    'GRANT SELECT, INSERT, UPDATE ON legal_holds TO %1$I; '
                    'GRANT SELECT, INSERT, UPDATE, DELETE ON retention_policies TO %1$I; '
                    'GRANT USAGE, SELECT ON SEQUENCE %3$s TO %1$I',
                    current_user,
                    concat_ws(' and ', CASE WHEN NOT has_table_privilege(t.holds, 'SELECT') THEN 'legal_holds' END,
                                       CASE WHEN NOT has_table_privilege(t.ages, 'SELECT') THEN 'retention_policies' END),
                    pg_get_serial_sequence('legal_holds', 'id'))
    END AS reason FROM t)
SELECT reason IS NULL, reason FROM why
"""

#: What the schema step makes before the tables, in this order. Making them again changes nothing.
HOLD_FUNCTIONS = (MEETING_HELD, ACCOUNT_HELD, REFUSE_HELD_DELETE)

#: Made once, when ``meetings`` has no trigger of this name: making it locks the table.
HOLD_TRIGGER_NAME = "meetings_legal_hold"
HOLD_TRIGGER = f"""
CREATE TRIGGER {HOLD_TRIGGER_NAME} BEFORE DELETE ON meetings
FOR EACH ROW EXECUTE FUNCTION refuse_held_meeting_delete()
"""
