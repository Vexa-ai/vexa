-- deploy/migrations/49.sql · step 48 -> 49 (core/sql/60-tool-session.sql): a new table tool_session and its three functions
-- (core_tool_session_new, core_tool_session_of, core_tool_session_open), and core_erase_self again with one more DELETE (an erase
-- forgets the tool sessions it leaves pointing at nothing). Same signatures, nothing is written by the step, so code of step 40 on
-- runs on it unchanged. Undo: core_erase_self as in 58-restrict.sql, DROP FUNCTION the three, DROP TABLE tool_session.
-- from_sql: c95fb04523f1ab10
-- compat_min: 40
SET ROLE core_owner;

CREATE TABLE tool_session (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- random, so an id cannot be guessed
  caller    uuid NOT NULL,                                -- who started it; nobody else may use it
  open_node uuid,                                         -- the node the agent has open; NULL when nothing is open
  made_at   timestamptz NOT NULL DEFAULT now(),
  used_at   timestamptz NOT NULL DEFAULT now()            -- set when it starts and each time it opens a node
);
CREATE INDEX tool_session_caller ON tool_session (caller, used_at);
ALTER TABLE tool_session ENABLE ROW LEVEL SECURITY;

-- A new session for the caller; its id. Before it is made, the caller's sessions idle for 30 days go, and the caller keeps at
-- most 1,000 sessions (the oldest go first), so an agent that starts again and again does not grow the table without end.
CREATE FUNCTION core_tool_session_new() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); made uuid;
BEGIN
  IF me IS NULL THEN RAISE EXCEPTION 'a session needs a caller' USING ERRCODE = '42501'; END IF;
  DELETE FROM public.tool_session s WHERE s.caller = me AND s.used_at < now() - interval '30 days';
  DELETE FROM public.tool_session s WHERE s.id IN (
    SELECT o.id FROM public.tool_session o WHERE o.caller = me ORDER BY o.used_at DESC, o.id OFFSET 999);
  INSERT INTO public.tool_session (caller) VALUES (me) RETURNING id INTO made;
  RETURN made;
END$$;
REVOKE ALL ON FUNCTION core_tool_session_new() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_new() TO core_app;

-- The node open in one of the caller's sessions. No answer at all: the session is not the caller's, or does not exist.
-- One answer with NULL: the session is the caller's and nothing is open.
CREATE FUNCTION core_tool_session_of(sid uuid) RETURNS TABLE (open_node uuid) LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.open_node FROM public.tool_session s WHERE s.id = sid AND s.caller = public.core_caller()
$$;
REVOKE ALL ON FUNCTION core_tool_session_of(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_of(uuid) TO core_app;

-- The caller opens a node in one of its sessions (NULL closes it). Only a node the caller may see can be open. True when the
-- session is the caller's and now has that node open; false when the session is not the caller's or does not exist.
CREATE FUNCTION core_tool_session_open(sid uuid, node uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF node IS NOT NULL AND NOT public.core_may_see(node) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  UPDATE public.tool_session s SET open_node = node, used_at = now()
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;
REVOKE ALL ON FUNCTION core_tool_session_open(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_open(uuid, uuid) TO core_app;

-- Erase (core_erase_self) also forgets tool sessions: the erased caller's own, and every session that has one of the erased nodes
-- open. The body below is the one in 58-restrict.sql with that one DELETE added, next to the other side tables keyed by node.
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- step 49: its sessions, and any with an erased node open
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;
