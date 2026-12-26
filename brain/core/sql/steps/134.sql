-- What         the automations of a group's own package run at that group, and what a later release gives or takes on a collection holds in the box of it
-- Rows         none is written, changed or deleted by the step
-- Access       nobody gains or loses a right on anything that is there: no group has a release in force yet. New: the worker, and nobody else, may
--              read the automations that a group's own release put in force, and file their runs; each acts as the identity of that release
-- Way back     a new step with the functions of step 133, and the six made here dropped. The automations of groups then stop; what they wrote
--              stays, and so does what waits in the queue, which is refused when it is claimed
-- from_sql: 539df5f31cb653e4
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND NOT public.core_keeps_place(l.src, l.dst)
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id)
                              AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = i.id AND e.source = 'erase' AND e.body->>'op' = 'erase')
                              AND (NOT public.core_keeps_place(i.id) OR EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = i.id)))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1 AND NOT public.core_keeps_place(m.src)))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst
                              WHERE l.src = item AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
                                AND (d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                                     OR EXISTS (SELECT 1 FROM public.core_place p JOIN public.core_creator c ON c.node = item AND c.holder = p.keeper WHERE p.id = d.scope))))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_not_at_a_group(b jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t jsonb; st jsonb;
BEGIN
  FOR t IN SELECT x FROM jsonb_array_elements(CASE jsonb_typeof(b->'trigger') WHEN 'array' THEN b->'trigger' ELSE jsonb_build_array(coalesce(b->'trigger', '{}')) END) x LOOP
    IF t->>'fact_kind' = 'hook' THEN RETURN 'a service sets it off: what services send is heard for everyone, not for one group'; END IF;
    IF t ? 'grant' OR t->'for_each' ? 'grant' THEN RETURN 'it goes through the records of everybody who agreed, not through one group''s'; END IF;
    IF (t ? 'on' OR t ? 'for_each') AND jsonb_typeof(b->'scope') IS DISTINCT FROM 'string' THEN
      RETURN 'its scope is no collection of the group'; END IF;
  END LOOP;
  FOR st IN SELECT x FROM jsonb_path_query(b, 'strict $.** ? (@.type() == "object" && exists (@.action))', silent => true) x LOOP
    IF st->>'action' IN ('snapshot', 'put_copies') THEN RETURN 'it copies sealed records'; END IF;
    IF st->>'action' IN ('fetch_url', 'keep_file_from') THEN RETURN 'it reads the open web'; END IF;
    IF st->>'action' IN ('request', 'agent') AND coalesce(st->>'as', 'self') IN ('self', b->>'run_as') THEN RETURN 'it calls a service for nobody: at a group a person agrees to it first'; END IF;
  END LOOP;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_automation_acts_as(hand uuid, a uuid, who text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n JOIN public.core_creator c ON c.node = n.id AND c.holder = hand CROSS JOIN LATERAL public.b2_json(n.body) b
                  WHERE n.id = CASE WHEN pg_input_is_valid(who, 'uuid') THEN who::uuid END AND n.by = hand AND b->>'kind' = 'Identity' AND public.core_ended_at(n.id) IS NULL
                    AND (n.id = public.core_key_id_of(hand, 'automation-identity:' || a)
                         OR (b->'shared' ? a::text AND n.id = public.core_key_id_of(hand, 'automation-identity:' || (b->>'automation'))))) $$;

CREATE OR REPLACE FUNCTION core_group_automations(one uuid DEFAULT NULL) RETURNS TABLE (id uuid, rev int, by uuid, at timestamptz, body text, place uuid, hand uuid, scope text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads these' USING ERRCODE = '42501'; END IF;
  RETURN QUERY
    SELECT DISTINCT ON (n.id) n.id, n.rev, n.by, n.at, n.body, p.id, p.keeper,
           CASE WHEN o.sc IS NOT NULL AND public.core_kept_apart(o.sc) THEN (SELECT x.box::text FROM public.core_boxes x WHERE x.of = o.sc AND x.place = p.id) ELSE o.b->>'scope' END,
           CASE WHEN public.core_automation_acts_as(p.keeper, n.id, o.b->>'run_as') THEN public.core_not_at_a_group(o.b) ELSE 'it acts as somebody else: its identity was not made for it' END
      FROM public.core_place p JOIN public.landed d ON d.scope = p.id JOIN public.node s ON s.id = d.setup JOIN public.link l ON l.dst = d.setup AND l.kind = 5 AND l.until IS NULL
      JOIN public.node n ON n.id = l.src JOIN public.core_creator c ON c.node = n.id AND c.holder = p.keeper
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b, public.b2_json(s.body)->'holds' AS holds) j
      CROSS JOIN LATERAL (SELECT j.b, CASE WHEN pg_input_is_valid(j.b->>'scope', 'uuid') THEN (j.b->>'scope')::uuid END AS sc) o
     WHERE (one IS NULL OR n.id = one) AND n.by = p.keeper AND s.by = p.keeper AND o.b->>'kind' = 'Automation' AND (j.holds ? (o.b->>'run_as') OR j.holds ? n.id::text)
       AND public.core_ended_at(p.id) IS NULL AND public.core_ended_at(d.setup) IS NULL AND public.core_ended_at(n.id) IS NULL
     ORDER BY n.id;
END$$;

CREATE OR REPLACE FUNCTION core_groups_touched(lo numeric, hi numeric, after bigint, upto bigint, scopes uuid[], OUT changed boolean, OUT touched uuid[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads this' USING ERRCODE = '42501'; END IF;
  WITH w AS MATERIALIZED (SELECT f.node, bool_or(f.source = 'core' AND f.body->>'op' LIKE 'node.%') AS moved FROM public.fact f
                           WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0) AND (upto IS NULL OR f.id <= upto) GROUP BY f.node)
  SELECT EXISTS (SELECT 1 FROM w WHERE w.moved AND (EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = w.node)
                                                    OR EXISTS (SELECT 1 FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE c.node = w.node))),
         ARRAY(SELECT c.anc FROM w JOIN public.closure c ON c.node = w.node AND c.kind = 5 WHERE c.anc = ANY (scopes) UNION SELECT w.node FROM w WHERE w.node = ANY (scopes))
    INTO changed, touched;
END$$;

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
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

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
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
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and at a place that stays, what a release put there and that goes now with its maker
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.fact ENABLE TRIGGER fact_meter_i;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_kind_near(k text, n uuid, going uuid DEFAULT NULL, also uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001'; said uuid[];
BEGIN
  said := ARRAY(SELECT lk.scope FROM public.landed_kind lk WHERE lk.kname = k UNION SELECT also WHERE also IS NOT NULL);
  IF said = '{}' OR said = ARRAY[everyone] THEN RETURN said; END IF;
  RETURN (WITH i AS (SELECT n AS id UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5
                     UNION SELECT going WHERE going IS NOT NULL UNION SELECT c.anc FROM public.closure c WHERE c.node = going AND c.kind = 5),
    own AS (SELECT i.id AS way, i.id FROM i WHERE i.id <> n
            UNION SELECT i.id, p.id FROM i JOIN public.core_creator c ON c.node = i.id JOIN public.core_place p ON p.keeper = c.holder),
    up AS (SELECT own.way, own.id FROM own UNION SELECT own.way, c.anc FROM own JOIN public.closure c ON c.node = own.id AND c.kind = 1 UNION SELECT i.id, everyone FROM i),
    near AS (SELECT u.way, u.id FROM up u WHERE u.id = ANY (said)
              AND NOT EXISTS (SELECT 1 FROM up x WHERE x.way = u.way AND x.id = ANY (said) AND public.core_place_below(x.id, u.id)))
    SELECT ARRAY(SELECT near.id FROM near WHERE near.id <> everyone
                 UNION SELECT everyone FROM near WHERE near.id = everyone
                    AND ((near.way <> n AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = near.way AND (c.holder = public.core_operator()
                              OR NOT EXISTS (SELECT 1 FROM public.core_creator o WHERE o.node = n AND o.holder = c.holder)
                             AND NOT EXISTS (SELECT 1 FROM near x JOIN public.closure m ON m.anc = x.id AND m.kind = 1 AND m.node = c.holder WHERE x.id <> everyone))))
                         OR NOT EXISTS (SELECT 1 FROM near x JOIN public.core_place p ON p.id = x.id))));
END$$;

CREATE OR REPLACE FUNCTION core_kind_waits(b text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_place) THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.landed_kind lk JOIN public.core_place p ON p.id = lk.scope WHERE lk.kname = public.b2_json(b)->>'kind');
END$$;

CREATE OR REPLACE FUNCTION core_place_mine(above uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); said uuid := nullif(current_setting('core.at', true), '')::uuid; g uuid[]; everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF said IS NOT NULL THEN
    IF NOT (said = me OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.kind = 1 AND c.anc = said))
       OR NOT (above = everyone OR above = said OR public.core_place_below(said, above)) THEN
      RAISE EXCEPTION 'not a place you work in, or not one where this holds' USING ERRCODE = '42501';
    END IF;
    RETURN said;
  END IF;
  g := ARRAY[public.core_place_made(me)];                                -- an identity that a package brought to a group works in that group
  IF g[1] <> everyone AND me <> public.core_keeper(g[1]) AND (above = everyone OR above = g[1] OR public.core_place_below(g[1], above)) THEN RETURN g[1]; END IF;
  g := ARRAY(SELECT l.dst FROM public.link l WHERE l.src = me AND l.kind = 1 AND (above = everyone OR above = l.dst OR public.core_place_below(l.dst, above)));
  g := ARRAY(SELECT x FROM unnest(g) x WHERE NOT EXISTS (SELECT 1 FROM unnest(g) y JOIN public.closure c ON c.node = y AND c.kind = 1 AND c.anc = x));
  IF cardinality(g) > 1 THEN RAISE EXCEPTION 'you work in several places where this holds: say which' USING ERRCODE = 'VX006', DETAIL = to_jsonb(g)::text; END IF;
  RETURN coalesce(g[1], CASE WHEN above = everyone THEN me END);
END$$;

CREATE OR REPLACE FUNCTION core_box_read(c uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c IS NULL OR NOT public.core_may_see(c) OR NOT public.core_kept_apart(c) THEN c        -- one that is hidden is answered as one that is not there
              ELSE (SELECT b.box FROM public.core_boxes b WHERE b.of = c AND b.place = public.core_place_mine(public.core_place_made(c))) END $$;

CREATE OR REPLACE FUNCTION core_box(c uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); here uuid; k uuid; b uuid; said text;
BEGIN
  IF NOT public.core_may_see(c) OR NOT public.core_kept_apart(c) THEN RETURN c; END IF;     -- the laws answer for it
  here := public.core_place_mine(public.core_place_made(c));
  IF here IS NULL THEN RAISE EXCEPTION 'this is kept by places you work in none of' USING ERRCODE = '42501'; END IF;
  k := public.core_place_keeper(here);
  SELECT x.box INTO b FROM public.core_boxes x WHERE x.of = c AND x.place = here;
  IF FOUND THEN RETURN b; END IF;
  SELECT (public.b2_json(n.body) - 'each')::text INTO said FROM public.node n WHERE n.id = c;
  PERFORM set_config('core.caller', k::text, true);
  SELECT n.id INTO b FROM public.core_node_key('box:' || c, said) n;
  IF here <> k AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = here AND l.dst = b AND l.kind = 3) THEN INSERT INTO public.link (src, dst, kind) VALUES (here, b, 3); END IF;
  IF here = public.core_place_made(c) THEN                               -- whom the release let into the collection, its automation too, it lets into the box beside it
    INSERT INTO public.link (src, dst, kind) SELECT l.src, b, l.kind FROM public.link l WHERE l.dst = c AND l.kind IN (2, 3) AND l.until IS NULL
      AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = l.src AND x.dst = b AND x.kind = l.kind);
  END IF;
  PERFORM set_config('core.caller', me::text, true);
  PERFORM public.core_nodes_stay(ARRAY[c, here, b]);
  INSERT INTO public.core_boxes (of, place, box) VALUES (c, here, b) ON CONFLICT DO NOTHING;
  RETURN b;
END$$;

CREATE OR REPLACE FUNCTION core_boxes_let(here uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_array(l.src, b.box, l.kind)), '[]') FROM public.core_boxes b JOIN public.link l ON l.dst = b.of AND l.kind IN (2, 3) AND l.until IS NULL
   WHERE b.place = here AND public.core_place_made(b.of) = here $$;

CREATE OR REPLACE FUNCTION core_boxes_follow(here uuid, was jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE now_ jsonb := public.core_boxes_let(here);
BEGIN
  DELETE FROM public.link l USING jsonb_array_elements(was) w WHERE NOT now_ @> jsonb_build_array(w) AND l.src = (w->>0)::uuid AND l.dst = (w->>1)::uuid AND l.kind = (w->>2)::int AND l.src <> here;
  INSERT INTO public.link (src, dst, kind) SELECT (w->>0)::uuid, (w->>1)::uuid, (w->>2)::int FROM jsonb_array_elements(now_) w
   WHERE NOT was @> jsonb_build_array(w) AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = (w->>0)::uuid AND x.dst = (w->>1)::uuid AND x.kind = (w->>2)::int);
END$$;

CREATE OR REPLACE FUNCTION core_release_needs(me uuid, pkg text, uses jsonb, recs public.core_release_record[], about jsonb, made uuid[])
RETURNS TABLE (what text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  -- the identity an automation runs as is found through a name with no record of its own
  WITH used AS (SELECT u.key AS name, u.value AS id, min(r.sent) AS by FROM unnest(recs) r, jsonb_each_text(r.names) u WHERE u.key NOT LIKE '@seed:automations:%' GROUP BY 1, 2)
  SELECT 'needs', used.name, format('%s names %s, which nobody declares', used.by, used.name) FROM used
   WHERE used.id IS NULL OR (used.id::uuid <> ALL (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = used.id::uuid AND ((SELECT public.core_is_operator(public.core_caller())) OR public.core_may_see(n.id))))
  UNION ALL SELECT 'needs', u.key, format('%s uses %s %s, and this brain has %s', pkg, u.key, u.value, coalesce(h.v, 'none'))
    FROM jsonb_each_text(uses) u CROSS JOIN LATERAL (SELECT CASE WHEN about ? u.key THEN CASE WHEN NOT (about->u.key->>'ends')::boolean THEN about->u.key->>'version' END
                                                                 ELSE public.core_release_nearest(me, 'installed:' || lower(u.key))->>'version' END AS v) h
   WHERE h.v IS NULL OR NOT public.core_release_satisfies(h.v, u.value)
  UNION ALL SELECT 'needs', pkg, format('%s uses %s: end them together', o.package, pkg)
    FROM (SELECT x.package, x.release->'uses' AS uses FROM public.core_release_others(me, about) x WHERE (about->pkg->>'ends')::boolean
          UNION ALL SELECT a.key, a.value->'uses' FROM jsonb_each(about) a WHERE (about->pkg->>'ends')::boolean AND NOT (a.value->>'ends')::boolean) o
   WHERE jsonb_typeof(o.uses) IN ('object', 'array') AND o.uses ? pkg
$$;

CREATE OR REPLACE FUNCTION core_release_never_runs(me uuid, recs public.core_release_record[], made uuid[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a record; sc uuid; who uuid; hooks text[]; c uuid; grouped boolean := EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = me);
BEGIN
  what := 'never_runs';
  FOR a IN SELECT r.* FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' ORDER BY r.o LOOP
    name := coalesce(a.body->>'name', a.sent);
    sc := CASE WHEN pg_input_is_valid(a.body->>'scope', 'uuid') THEN (a.body->>'scope')::uuid END;
    who := CASE WHEN pg_input_is_valid(a.body->>'run_as', 'uuid') THEN (a.body->>'run_as')::uuid END;
    IF grouped AND NOT coalesce(who = ANY (made) OR EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = who) OR EXISTS (SELECT 1 FROM public.core_creator o WHERE o.node = who AND o.holder = me), false) THEN
      why := format('its identity %s is none that a package made here', coalesce(a.body->>'run_as', '')); RETURN NEXT; CONTINUE;
    ELSIF grouped AND NOT coalesce(sc = ANY (made) OR EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = sc) OR cardinality(public.core_may_see_any(ARRAY[sc])) > 0, false) THEN
      why := format('its scope %s is no record here', coalesce(a.body->>'scope', 'is not said, and')); RETURN NEXT; CONTINUE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.grants) g WHERE r.id = sc AND g->>'kind' = '3' AND g->>'holder' = who::text) THEN
      IF sc IS NULL OR (sc <> ALL (made) AND public.core_ended_at(sc) IS NOT NULL) OR NOT (sc = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc)) THEN
        why := format('its scope %s is no record here', coalesce(a.body->>'scope', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF who IS NULL OR NOT (who = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = who)) THEN
        why := format('its identity %s is no record here', coalesce(a.body->>'run_as', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc) THEN CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = sc AND l.kind = 3 AND l.until IS NULL
                          AND (l.src = who OR EXISTS (SELECT 1 FROM public.link m WHERE m.src = who AND m.dst = l.src AND m.kind = 1))) THEN
        why := format('its identity %s may not change its scope %s, so it could never write there', who, sc); RETURN NEXT; CONTINUE;
      END IF;
    END IF;
    CONTINUE WHEN a.body#>>'{trigger,on}' IS DISTINCT FROM 'fact' OR a.body#>>'{trigger,kind}' IS DISTINCT FROM 'Connection';
    hooks := ARRAY(SELECT l->>'value' FROM public.core_release_leaves(a.body->'when') l
                    WHERE l->>'path' = 'fact.connection' AND l->>'op' = 'eq' AND jsonb_typeof(l->'value') = 'string');
    IF cardinality(hooks) <> 1 THEN
      why := 'a connection sets it off, and it names none, or more than one'; RETURN NEXT; CONTINUE;
    END IF;
    c := public.core_release_key(me, 'connection:' || hooks[1]);
    CONTINUE WHEN c = ANY (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c);
    IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = c AND l.dst = sc AND l.kind = 5)
       AND NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.links) l WHERE r.id = c AND l->>'kind' = '5' AND l->>'dst' = sc::text) THEN
      why := format('the connection %s is not filed in its scope, so its events never reach it', hooks[1]); RETURN NEXT;
    END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL,
                           at uuid DEFAULT '00000000-0000-0000-0000-000000000001') RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE asks uuid := public.core_caller(); me uuid; answer jsonb; looked boolean := false; r record; still jsonb; let jsonb;
BEGIN
  BEGIN
    IF NOT public.core_may_publish(at) THEN PERFORM public.core_place_enter(at); END IF;           -- says who may
    -- one at a time at a group, and one at a time for a person, however many groups they made
    IF at <> '00000000-0000-0000-0000-000000000001' AND NOT (pg_try_advisory_xact_lock(20261217, hashtext('apply@' || at)) AND pg_try_advisory_xact_lock(20261217, hashtext('apply by ' || asks)))
      THEN PERFORM public.core_apply_busy(); END IF;
    me := public.core_place_enter(at); let := public.core_boxes_let(at);
    answer := public.core_apply_here(releases, looked_at, only_try, only_these);
    IF at <> '00000000-0000-0000-0000-000000000001' THEN PERFORM public.core_boxes_follow(at, let); END IF;
    SET CONSTRAINTS public.b2_node_filed IMMEDIATE; SET CONSTRAINTS public.b2_node_filed DEFERRED;     -- its records are met with their kinds here, and not after the answer
    -- what is ended does not wait for the places below that use it: they are counted
    SELECT jsonb_agg(jsonb_build_object('package', x.pkg, 'packages', x.n) ORDER BY x.pkg) INTO still
      FROM (SELECT e->>'package' AS pkg, public.core_release_used_below(e->>'package') AS n FROM json_array_elements(releases) e WHERE json_array_length(e->'records') = 0) x WHERE x.n > 0;
    IF still IS NOT NULL THEN answer := answer || jsonb_build_object('used_below', still); END IF;
    IF at <> '00000000-0000-0000-0000-000000000001' THEN                                         -- a group's automations may do less than everyone's
      SELECT jsonb_agg(jsonb_build_object('key', x.k, 'why', x.why)) INTO still
        FROM (SELECT a->'key' AS k, public.core_not_at_a_group(public.b2_json(a->>'body')) AS why FROM json_array_elements(releases) e, jsonb_array_elements((e->'records')::jsonb) a
               WHERE public.b2_json(a->>'body')->>'kind' = 'Automation') x WHERE x.why IS NOT NULL;
      IF still IS NOT NULL THEN answer := answer || jsonb_build_object('do_not_run', still); END IF;
    END IF;
    IF me <> asks AND NOT only_try THEN
      FOR r IN SELECT public.core_release_key(me, 'installed:' || lower(e->>'package')) AS id FROM json_array_elements(releases) e WHERE json_array_length(e->'records') > 0 LOOP
        PERFORM public.core_release_say(r.id, jsonb_build_object('kind', 'put_in_force', 'asked_by', asks), 'install');
      END LOOP;
    END IF;
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;     -- a place's first look leaves no keeper behind
  EXCEPTION WHEN SQLSTATE '22023' THEN IF NOT looked THEN RAISE; END IF;
  END;
  PERFORM set_config('core.caller', asks::text, true);
  RETURN answer;
END$$;

GRANT EXECUTE ON FUNCTION core_group_automations(uuid), core_groups_touched(numeric, numeric, bigint, bigint, uuid[]) TO core_app;
