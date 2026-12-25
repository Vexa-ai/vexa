-- Erase: the one door through append-only. A caller erases themselves, nobody else.
--   goes    every node that is theirs alone (below) with every fact on it; every fact they, or such a node, wrote elsewhere that is not the
--           change record;
--           every link that touches these nodes or the caller, with what is derived from them; their tool sessions
--   stays   the caller's node as a tombstone, body {"kind":"Erased"}: the change record of their acts on other people's nodes names that
--           id; and a receipt, one fact (source `erase`) with the act's hash and counts
--           a node that goes but wrote on a record that stays leaves a tombstone too, for the same reason: no link, no text, one `erase` fact
--           a setup of theirs that others put in force on their own group or collection: its rules stay in force there, from the copy the
--           database made then (packages/kinds.sql), and only the link to the setup goes
--           a record others could only read: whoever has been able to read it longest may change it from then on (core_erase_heir)
--   open    text the caller wrote into other people's nodes is not redacted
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
--   D  what the core keeps about the caller: their sign-in's record and their budget; and each record of a kind declared erase.person:<Kind>
--      whose named field holds the caller's id, when no other person sees or changes it. The setup that declares it declares the kind too
-- Any other node somebody else may change, see or is a member of stays, and so does what is filed in a shared collection. So does a node of a
-- kind declared erase.keep:<Kind>, with no link to the caller. A right that ran out counts for nobody. A group only the caller is in and may change
-- stands for the caller here.
CREATE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; self uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  -- a group only the caller is in and only the caller may change stands for the caller
  self := me || ARRAY(SELECT DISTINCT g.dst FROM public.link g WHERE g.src = me AND g.kind IN (1, 3) AND g.dst <> me
     AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node = me)
     AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node NOT IN (me, g.dst))
     AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = g.dst AND c.kind = 3 AND c.src NOT IN (me, g.dst) AND (c.until IS NULL OR c.until > now())));
  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = ANY (self) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self);

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                      AND o.src <> ALL (self || mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> op AND s.src <> ALL (self || mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3
                                                                            AND (l.until IS NULL OR l.until > now()))));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self) AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                          AND o.src <> ALL (self || mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> op AND s.src <> ALL (self || mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  t := ARRAY(SELECT x FROM unnest(t) x
             UNION
             SELECT n.id FROM public.node n                                                                               -- D
              WHERE n.id = ANY (CASE WHEN op IS NULL THEN '{}' ELSE ARRAY[public.core_key_id_of(op, 'identity:' || me), public.core_key_id_of(op, 'node-budget:' || me)] END)
             UNION
             SELECT h.node FROM public.landed_decl dc
               JOIN public.landed_kind lk ON lk.setup = dc.setup AND lk.scope = '00000000-0000-0000-0000-000000000001'
                                         AND lk.kname = substr(dc.key, length('erase.person:') + 1)
               JOIN public.record_head h ON h.kind = lk.kname
               JOIN public.node n ON n.id = h.node
              WHERE dc.key LIKE 'erase.person:%' AND public.b2_json(n.body) ->> (dc.value #>> '{}') = me::text AND n.id <> me AND n.id <> op
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.kind IN (1, 2, 3) AND (s.until IS NULL OR s.until > now()) AND s.src <> op AND s.src <> ALL (self)
                                   AND s.dst = ANY (ARRAY(SELECT n.id UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n.id AND c.kind = 5))
                                   AND s.src <> ALL (public.core_erase_machines(ARRAY[s.src]))));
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

-- The mark on a record that stays: how many facts an erase took out of it. Who may change the record reads it. Returns that number.
CREATE FUNCTION core_erased_rec(n uuid, facts bigint) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_build_object('op', 'removed', 'facts', facts), 'core:erase') RETURNING facts $$;

-- The maker's place on a record gives rights nobody else has: to end what the maker gave, and to put a setup in force on it. When the maker was
-- erased the place goes to the living person who has had the right to change the record longest, held by themselves and without an end. When
-- only a group holds it, nobody has the place: whoever may change the record then ends what the maker gave.
CREATE FUNCTION core_creator_pass(gone uuid[]) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n bigint := 0;
BEGIN
  FOR r IN SELECT c.node, (SELECT l.src FROM public.link l JOIN public.node h ON h.id = l.src
                            WHERE l.dst = c.node AND l.kind = 3 AND l.until IS NULL AND public.b2_json(h.body)->>'kind' = 'Person' AND l.src <> ALL (gone)
                              AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
                              AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)
                            ORDER BY l.seq LIMIT 1) AS heir
             FROM public.core_creator c WHERE c.holder = ANY (gone) AND c.node <> c.holder LOOP
    IF r.heir IS NULL THEN DELETE FROM public.core_creator c WHERE c.node = r.node;
    ELSE UPDATE public.core_creator c SET holder = r.heir WHERE c.node = r.node; END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;

-- Records whose maker was erased and still has the place, and what gives it on. Nothing calls the repair: it changes who may end a right, so
-- whoever runs this brain decides, after the check.
CREATE FUNCTION core_creator_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_creator c WHERE c.node <> c.holder
     AND (NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
          OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase')) $$;
CREATE FUNCTION core_creator_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_creator_pass(ARRAY(SELECT DISTINCT c.holder FROM public.core_creator c
           WHERE NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
              OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase'))) $$;

-- Who may change record n once nobody is left who may: of those who can read it now, the person, or the group with somebody in it, that has been
-- able to for the longest; in a group's own case the person who has been in it longest. A right without an end comes before one with an end.
-- Nobody new gets to read it. A record only everyone can read goes to the operators' group. NULL: no such reader.
CREATE FUNCTION core_erase_heir(n uuid) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT l.src FROM public.link l JOIN public.node s ON s.id = l.src
            WHERE ((l.kind = 1 AND l.dst = n)
                   OR (l.kind IN (2, 3) AND l.dst = ANY (ARRAY(SELECT n UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5))))
              AND l.src <> n AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid AND (l.until IS NULL OR l.until > now())
              AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)
              AND (public.b2_json(s.body)->>'kind' = 'Person'
                   OR EXISTS (SELECT 1 FROM public.closure m JOIN public.node p ON p.id = m.node WHERE m.anc = l.src AND m.kind = 1
                                 AND public.b2_json(p.body)->>'kind' = 'Person' AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = m.node)))
            ORDER BY l.kind = 1 DESC, l.until IS NOT NULL, l.seq LIMIT 1),
         CASE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = '00000000-0000-0000-0000-000000000001' AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                              AND l.dst = ANY (ARRAY(SELECT n UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5)))
              THEN public.core_operator_group() END) $$;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; named uuid[]; held uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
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
  ALTER TABLE public.fact DISABLE TRIGGER fact_meter_i;     -- a sum written below is already in the counter
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  ALTER TABLE public.link DISABLE TRIGGER rules_land;       -- a landing is never taken back, but by the erase of one of its ends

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

  held := ARRAY(SELECT DISTINCT l.dst FROM public.link l WHERE (l.src = me OR l.src = ANY (t)) AND l.kind = 3 AND l.dst <> me AND l.dst <> ALL (t));
  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  INSERT INTO public.link (src, dst, kind)
    SELECT h.src, h.dst, 3 FROM (SELECT public.core_erase_heir(g.dst) AS src, g.dst FROM unnest(held) g(dst)
             WHERE NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = g.dst AND c.kind = 3 AND c.until IS NULL
                      AND (c.src = '00000000-0000-0000-0000-000000000001'
                           OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = c.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id))
                           OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = c.src AND m.kind = 1)))) h
     WHERE h.src IS NOT NULL ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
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
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'));
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me;            -- what was in force on what goes
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me;
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.fact ENABLE TRIGGER fact_meter_i;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_erase_self(text), core_erase_hooks() TO core_app;
