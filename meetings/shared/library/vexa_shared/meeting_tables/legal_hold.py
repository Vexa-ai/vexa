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

#: True once the schema step has made the functions every deletion asks. A service that deletes is not ready
#: before: it would refuse every deletion meanwhile. The question takes no lock.
HOLD_FUNCTIONS_MADE = ("SELECT to_regprocedure('meeting_held(integer,integer,text)') IS NOT NULL "
                       "AND to_regprocedure('account_held(integer)') IS NOT NULL")

#: What the schema step makes before the tables, in this order. Making them again changes nothing.
HOLD_FUNCTIONS = (MEETING_HELD, ACCOUNT_HELD, REFUSE_HELD_DELETE)

#: Made once, when ``meetings`` has no trigger of this name: making it locks the table.
HOLD_TRIGGER_NAME = "meetings_legal_hold"
HOLD_TRIGGER = f"""
CREATE TRIGGER {HOLD_TRIGGER_NAME} BEFORE DELETE ON meetings
FOR EACH ROW EXECUTE FUNCTION refuse_held_meeting_delete()
"""
