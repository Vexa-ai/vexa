-- core/sql/60-tool-session.sql · schema step 49: an agent's session on the tool endpoint, and the node it has open.
--
-- The tool endpoint hands out a session id when an agent starts (initialize). The session remembers one thing: the node the agent
-- has open. Which tools the agent is offered depends on that node, so it has to outlive one process: a restart or another replica
-- reads the same session from here.
--
-- A session belongs to the caller that started it. Nobody reads the table directly (walls on, no policy); the three functions
-- below are the only way in, and each one answers only for the caller's own sessions. Another caller's session id answers as if
-- it did not exist.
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

-- Step 110 (20 Dec 2026): a person's erase also removes what is kept for them alone. A "machine" is a node that is no person and
-- stands for none: the credential service's identity or an identity the operator made of kind Identity (an automation's,
-- worker.identity_of), either with no member at all; or a group the operator made that has members, every node of whose member
-- closure is such an identity. core_erase_machines(h) -> the machines among h. plpgsql: its body is read when called, so it may
-- call functions that later files create.
CREATE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); c uuid := public.core_rule_connections(); r uuid[];
BEGIN
  WITH k AS (SELECT n.id, n.by, CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END AS kind
               FROM public.node n WHERE n.id = ANY (h)),
       lone AS (                                  -- an identity that stands for nobody: no member closure at all
         SELECT n.id FROM public.node n
          WHERE (n.id = c OR (n.by = op AND (CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END) = 'Identity'))
            AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = n.id AND m.kind = 1 AND m.node <> n.id))
  SELECT coalesce(array_agg(DISTINCT x), '{}') INTO r FROM (
    SELECT k.id AS x FROM k WHERE EXISTS (SELECT 1 FROM lone WHERE lone.id = k.id)
    UNION ALL
    SELECT k.id FROM k WHERE k.by = op AND k.kind = 'Group'
       AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id)
       AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id
                          AND NOT EXISTS (SELECT 1 FROM lone WHERE lone.id = m.node))) u WHERE x IS NOT NULL;
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_erase_machines(uuid[]) FROM PUBLIC;

-- Erase (core_erase_self) also forgets tool sessions: the erased caller's own, and every session that has one of the erased nodes
-- open. The body below is the one in 58-restrict.sql with that one DELETE added, next to the other side tables keyed by node.
-- Step 110: the erase set is complete for what is the caller's alone (a fixed point; each round only adds). A node is the caller's
-- alone when no one but the caller and machines may change it, and no one but the caller, machines and the operator itself may see
-- it or is a member of it (the operator's own see is the system's, as on every Grant; "all" and the operator's group, whose members
-- are people, count as someone else). Of those, the set is:
--   A. every one the caller may change for good, in no collection (before step 110: every node only the caller may change, in no
--      collection, whoever else could see it), so the caller's Grant goes too and the credential service drops its key;
--   B. every one the caller may see (a live see of their own, no change) that some machine may change, in no collection: what an
--      automation keeps for the caller alone;
--   C. then, until nothing is added, every one filed only in collections of the set.
--   A node another may change, see or is a member of is kept, as is a collection others share and what is filed in it.
--   Then a node of a kind declared erase.keep:<Kind> (a GlobalDeclaration) leaves the set: it stays, with no link to the caller.
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
  op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = me AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> me;

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> me AND s.src <> op AND s.src <> ALL (mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3)));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> me AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> me AND s.src <> op AND s.src <> ALL (mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as step 80 reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  t := ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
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
