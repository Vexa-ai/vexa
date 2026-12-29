-- Erase: the one door through append-only. A caller erases themselves, nobody else.
--   goes    every node that is theirs alone (below) with every fact on it; every fact they, or such a node, wrote elsewhere that is not the
--           change record;
--           every link that touches these nodes or the caller, with what is derived from them; their tool sessions
--   stays   the caller's node as a tombstone, body {"kind":"Erased"}: the change record of their acts on other people's nodes names that
--           id; and a receipt, one fact (source `erase`) with the act's hash and counts
--           a node that goes but wrote on a record that stays leaves a tombstone too, for the same reason: no link, no text, one `erase` fact
--           a setup of theirs that others put in force on their own group or collection: its rules stay in force there, from the copy the
--           database made then (packages/kinds.sql), and only the link to the setup goes
--           a record nobody else may change for good: it stays readable to whom it is now and changeable by nobody, with no link to the
--           caller left on it, and nobody gets a new right; the health report counts such records (core_stranded_count)
--   open    text the caller wrote into other people's nodes is not redacted
-- It locks only the rows of what it erases; the guards on fact and link are lifted by a row of core_erasing, for this erase's transaction
-- only (access/guard.sql). The first operator is refused.
SET ROLE core_owner;

-- The mark on a record that stays: how many facts an erase took out of it. Who may change the record reads it. Returns that number.
CREATE FUNCTION core_erased_rec(n uuid, facts bigint) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_build_object('op', 'removed', 'facts', facts), 'core:erase') RETURNING facts $$;

-- An erase stops the person first, in a transaction of its own, before anything outside the brain is told to end what is theirs: from the
-- mark 'begin' on, every door of the API refuses them as ended, so no connection, hook or sign-in is made between those calls and the erase.
-- 'resume' takes the stop back when the erase did not run. Only the person marks themselves; the erase itself reads neither.
CREATE FUNCTION core_erase_stop(stop boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); now_op text;
BEGIN
  IF me IS NULL OR me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION 'only a person stops themselves for an erase' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF public.core_erased(me) THEN RETURN false; END IF;
  now_op := (SELECT f.body->>'op' FROM public.fact f WHERE f.node = me AND f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume')
              ORDER BY f.at DESC, f.id DESC LIMIT 1);
  IF (now_op = 'begin') = stop THEN RETURN false; END IF;
  IF NOT stop AND now_op IS NULL THEN RETURN false; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (me, jsonb_build_object('op', CASE WHEN stop THEN 'begin' ELSE 'resume' END), 'erase');
  RETURN true;
END$$;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; held uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- the mark first, before any row is locked. The mark lets the guards through for this transaction: facts may go, a sum written below is
  -- already in the counter, links end without the caller's rights and a landing goes with one of its ends; and a record may lose its
  -- last change right until the links are deleted
  INSERT INTO public.core_erasing (xid, person, last_change) VALUES (pg_current_xact_id(), me, true);
  -- then the search's locks of the ties that go (search_grant), in one order and before any row is locked: a writer that holds one and
  -- then waits for a row of these records ends first, and two erases at once take them in one order
  t := public.core_erase_set(me);
  PERFORM public.core_grant_ties_lock(ARRAY(SELECT public.core_grant_tie(l.src, l.dst) FROM public.link l   -- the grants' ties, as guard.sql keys them
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3)));
  PERFORM 1 FROM public.node WHERE id = me FOR NO KEY UPDATE;   -- one erase of a person at a time; what refers to the person goes on
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF public.core_erased(me) THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- The records that go are locked by row, in id order, and the set is worked out again under the locks until every record in it was
  -- locked before it was read. A write that adds a link or a fact on one of them waits for this transaction (its foreign key needs the
  -- row) and then finds the record gone. Writes on every other record go on beside.
  held := ARRAY[me]; t := public.core_erase_set(me);
  WHILE NOT t <@ held LOOP
    PERFORM 1 FROM public.node WHERE id = ANY (t) AND id <> ALL (held) ORDER BY id FOR UPDATE;
    held := held || t;
    t := public.core_erase_set(me);
  END LOOP;
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content or who did them, counted by what and of which kind, with the
  -- first and the last time: one entry for each such kind of act, however long the history
  SELECT coalesce(jsonb_agg(jsonb_build_object('op', a.op, 'kind', a.kind, 'count', a.n, 'first', a.first, 'last', a.last)
                            ORDER BY a.first), '[]')
    INTO acts FROM (
      SELECT coalesce(f.body->>'op', 'fact') AS op, f.body->'kind' AS kind, count(*) AS n, min(f.at) AS first, max(f.at) AS last
        FROM (SELECT x.by, x.body, x.at FROM public.fact x WHERE x.node = ANY (t) OR x.node = me
              UNION ALL SELECT r.by, r.said, coalesce(r.ended, r.at) FROM public.run r WHERE r.automation = ANY (t) AND r.said IS NOT NULL
              UNION ALL SELECT k.by, k.body, k.at FROM public.run_kept k WHERE (k.node = ANY (t) OR k.node = me) AND k.body->>'kind' <> 'run') f
       WHERE f.by <> me GROUP BY 1, 2) a;

  -- the nodes that go and are named as the writer of a row that stays: the text goes now, under a change right of the caller's that the
  -- delete of the links takes away again; the row itself is a tombstone
  named := ARRAY(SELECT x FROM unnest(t) x
                  WHERE EXISTS (SELECT 1 FROM public.node o WHERE o.by = x AND o.id <> ALL (t))
                     OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = x AND l.src <> ALL (t || me) AND l.dst <> ALL (t || me))
                     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = x AND f.node <> ALL (t || me)
                                AND (f.source = 'core' OR left(f.source, 5) = 'core:')));
  FOREACH n IN ARRAY named LOOP
    INSERT INTO public.link (src, dst, kind) VALUES (me, n, 3) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
    UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = n;
  END LOOP;

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  -- the search's locks of the ties the set gained under its row locks, in the same order
  PERFORM public.core_grant_ties_lock(ARRAY(SELECT public.core_grant_tie(l.src, l.dst) FROM public.link l   -- the grants' ties, as guard.sql keys them
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3)));
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  UPDATE public.core_erasing SET last_change = false WHERE xid = pg_current_xact_id();
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;   -- node_rev_gone takes the earlier texts of their edits with them
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.receipt WHERE caller = me OR caller = ANY (t);   -- the answers kept for their requests
  -- What they wrote on records that stay. A limit is a rule of that record and stays (work/limits.sql). What they used stays counted, as one
  -- sum without the acts, so an erase frees no limit. Each such record says that facts were taken out, so that who keeps a copy reads it again.
  -- None of the three names the person: they stand in the name of "all".
  WITH gone AS (DELETE FROM public.fact f WHERE (f.by = me OR f.by = ANY (t)) AND f.source <> 'core' AND left(f.source, 5) <> 'core:'
                   AND NOT (f.body->>'meter' IS NOT NULL AND f.body ? 'limit') RETURNING f.node, f.body),
       used AS (INSERT INTO public.fact (node, body, source)
                SELECT g.node, jsonb_build_object('meter', g.body->>'meter', 'use', sum((g.body->>'use')::bigint)), 'meter' FROM gone g
                 WHERE g.body->>'meter' IS NOT NULL AND g.body->>'use' IS NOT NULL GROUP BY g.node, g.body->>'meter' HAVING sum((g.body->>'use')::bigint) <> 0),
       told AS (SELECT public.core_erased_rec(g.node, count(*)) AS facts FROM gone g GROUP BY g.node)
  SELECT coalesce(sum(t.facts), 0) INTO nf2 FROM told t;
  UPDATE public.fact SET by = '00000000-0000-0000-0000-000000000001'
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.run_kept WHERE node = ANY (t);     -- an automation's runs, and what is kept of them (work/runs.sql)
  DELETE FROM public.run WHERE automation = ANY (t);
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and what a setup that goes had put in force at a place, or where the erased person put it
  DELETE FROM public.landed_name n WHERE n.scope = ANY (t) OR n.scope = me
     OR EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = n.scope AND d.name = n.package AND d.setup = ANY (t)
                AND (d.by = me OR d.scope IN (SELECT p.id FROM public.core_place p)));
  DELETE FROM public.landed_kind k WHERE k.scope = ANY (t) OR k.scope = me OR (k.setup = ANY (t) AND (k.scope IN (SELECT p.id FROM public.core_place p)
     OR EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = k.scope AND d.setup = k.setup AND d.by = me)));
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND (by = me OR scope IN (SELECT p.id FROM public.core_place p)));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.release_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named)) OR holder = me OR scope = ANY (t) OR scope = me;
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  DELETE FROM public.run_due d WHERE d.automation = ANY (t) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = d.automation);
  DELETE FROM public.consent_used u WHERE u.who = me;

  DELETE FROM public.core_erasing WHERE xid = pg_current_xact_id();

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_erase_self(text), core_erase_hooks(), core_erase_stop(boolean) TO core_app;
