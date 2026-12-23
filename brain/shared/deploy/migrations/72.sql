-- deploy/migrations/72.sql · step 71 -> 72 (core/sql/63-operator-group.sql, 14 Dec 2026): the operator is a role, not a person, **NODATA**.
-- core_is_operator(me) re-bodied, same signature, owner, settings and grants (CREATE OR REPLACE keeps them): a member of the operator's
-- group (any depth, as step 53), acting for itself (never under core.cause, as step 53), AND either the install root (core_operator():
-- the seed key space, the lanes' and brain-api's own identity, which nobody signs in as) or named by the transaction's core.elevated.
-- brain-api alone sets core.elevated (set_config(..., true): this transaction only), and only to the caller of a sign-in session that
-- stepped up with a fresh provider sign-in (core/api/signin.py elevated(): the operator is a role,
-- not an account). Every right step 53 gave a member (landing on "all", vouching, limits and caps, publishing,
-- core_identities, core_account_rights, the member links of the operator's group) now needs that mark for any member but the root.
-- Unchanged: core_operator_member (who is in the group: the trust of a writer, core_declared's tv/sv, op_writer, the last-member keep).
-- NODATA: one function body; no table, column, index, trigger, grant or row (code of step 56 on runs on it unchanged). What it changes
-- in power, on purpose: a member other than the root loses its rights until it steps up. A person who is a member, directly or through
-- a nested group, holds the role's rights only in a stepped-up session; the root holds them as before.
-- Undo: the step-53 body (SELECT core_is_operator_scope(me) AND core_operator_member(me)).
-- Numbered 72 when applied: the next step after the live 71. The parked data step that held 72 on main (the
-- order index's one fill) moves to 73 and chains from this step; it writes no core/sql, so its from_sql is this step's hash.
-- from_sql: 6c7c8dc5b13f98ac
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_is_operator(me uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_is_operator_scope(me) AND public.core_operator_member(me)
     AND (me = public.core_operator() OR coalesce(current_setting('core.elevated', true), '') = me::text)
$$;
