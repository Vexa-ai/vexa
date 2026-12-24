-- Erase: the one door through append-only. A caller erases themselves, nobody else.
--   goes    every node that is theirs alone (below) with every fact on it; every fact they wrote elsewhere that is not the change record;
--           every link that touches these nodes or the caller, with what is derived from them; their tool sessions
--   stays   the caller's node as a tombstone, body {"kind":"Erased"}: the change record of their acts on other people's nodes names that
--           id; and a receipt, one fact (source `erase`) with the act's hash and counts
--           a setup of theirs that others put in force on their own group or collection: its rules stay in force there, from the copy the
--           database made then (packages/kinds.sql), and only the link to the setup goes
--   open    text the caller wrote into other people's nodes is not redacted
-- It is refused as a whole when a node that goes is named as the writer of a row that stays.
-- It takes SHARE ROW EXCLUSIVE on fact and link: the append-only trigger is lifted for this transaction only. The first operator is refused.
SET ROLE core_owner;

-- A "machine" is an identity that is no person's: an automation, the worker.
-- The machines among h. A machine is an identity that is no person's and stands for nobody:
--   · the connections identity, or an identity the operator made of kind Identity (an automation's), with no member at all
--   · a group the operator made, with members, all of them such identities at any depth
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

-- A node is the caller's alone when only the caller and machines may change it, and only they and the operator itself see it or are
-- members of it. Of those, these go:
--   A  each one the caller may change for good, in no collection
--   B  each one the caller may see and some machine may change, in no collection: what an automation keeps for the caller
--   C  then, until nothing is added, each one filed only in collections already taken
--   D  the operator's two records about the caller: their sign-in's, with the verified email, and their budget, a limit and what was counted
-- Any other node somebody else may change, see or is a member of stays, and so does what is filed in a shared collection. So does a node of a
-- kind declared erase.keep:<Kind>, with no link to the caller.
CREATE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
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
  IF op IS NOT NULL THEN                                                                                                  -- D
    t := ARRAY(SELECT x FROM unnest(t) x UNION
               SELECT n.id FROM public.node n WHERE n.id IN (public.core_key_id_of(op, 'identity:' || me), public.core_key_id_of(op, 'node-budget:' || me)));
  END IF;
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as a landing reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
END$$;

-- The webhooks an erase of the caller must switch off first, whatever the caller sees now: those the caller made, on any group, and every one
-- on a group that goes. The API writes each hook of a group as a fact on it (source `connections`, kind `group-hook`).
CREATE FUNCTION core_erase_hooks() RETURNS TABLE (node uuid, hook text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE me uuid := public.core_caller(); t uuid[] := public.core_erase_set(me);
BEGIN
  RETURN QUERY SELECT DISTINCT f.node, f.body->>'hook_id' FROM public.fact f
    WHERE f.body->>'kind' = 'group-hook' AND f.source = 'connections' AND (f.by = me OR f.by = ANY (t) OR f.node = ANY (t));
END$$;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  t := public.core_erase_set(me);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  ALTER TABLE public.link DISABLE TRIGGER rules_land;       -- a landing is never taken back, but by the erase of one of its ends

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
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me;            -- what was in force on what goes
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_erase_self(text), core_erase_hooks() TO core_app;
