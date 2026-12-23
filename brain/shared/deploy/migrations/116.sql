-- NODATA: the nodes with no node_head row are found by kind through an index, not by reading every such body.
-- from_sql: 24bebd6615f7a7b9
-- compat_min: 56
-- What: a node written before step 103 and not since has no head. A landing of new or changed kinds looked for those of its kinds
-- by reading every such body, once in core_apply_diff and once in b2_land_kinds (step 115); on a full brain one read alone passes
-- the 30 s bound. node_b2_kind indexes every node whose body is a JSON object by the kind it names, in built-ins only (an index runs
-- as the writing role, and b2_json is the owner's alone): its key is a superset of b2_json's, and every lookup checks b2_json again.
-- A body with a u0000 or surrogate escape (backslash-u), which json->> may not read, is keyed '' and every lookup reads '' too.
-- Answers: the same records are found, with three edge cases: a kind spelled as a bare number or boolean (b2_land_kinds may now
-- refuse where it did not), a kind spelled with backslash-u escapes (the misfit, held and frozen counts may grow), and a bare
-- number kind not written canonically (1e2 for a kind named 100), which is missed. It writes no row.
-- Cost: CREATE INDEX holds a SHARE lock on node while every body is checked and parsed (more than one parse of each): node writes
-- wait that long and may answer 503; reads do not. migrate takes the lock with lock_timeout 5s. Replaces a node_head fill
-- that was never released.
-- Way back: DROP INDEX node_b2_kind and the step 115 bodies of the two functions.
SET ROLE core_owner;

CREATE INDEX node_b2_kind ON node ((CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END)) WHERE (CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END) IS NOT NULL;

CREATE OR REPLACE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n
           WHERE n.id = l.src AND l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM (SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n WHERE n.id = l.src AND l.dst = st AND l.kind = 5) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again (step 85)
  SELECT jsonb_object_agg(lk.kname, jsonb_build_object('spec', lk.spec, 'mode', lk.mode, 'frozen', lk.frozen)) INTO prev
    FROM public.landed_kind lk WHERE lk.scope = sc;
  -- kinds: the older setup's stay read-only unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters (step 85): only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- step 105: the records of those kinds in two arms: nodes whose head (node_head, step 103) names one of them, through
  -- node_head_kind_at; and the nodes with no head (written before step 103) whose kind is one of them, through node_b2_kind
  -- (step 116: an index lookup, not a read of every such body). One read of the records, whatever the number of refuse-mode kinds
  -- (step 61): each body is parsed once (OFFSET 0 keeps the parse inside the read) and met with the kinds by name; the first kind
  -- by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = ANY (todo))
          UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n
           WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) = ANY (todo || ''::text)   -- step 116: node_b2_kind, then b2_json
             AND public.b2_json(n.body)->>'kind' = ANY (todo)
             AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND (sc = '00000000-0000-0000-0000-000000000001'
          OR x.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
     AND (cardinality(public.b2_shape(x.b, lk.spec, x.b)) > 0
          OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f
                      WHERE f NOT IN ('kind', 'shape') AND NOT (lk.spec->'fields') ? f))
   GROUP BY lk.kname ORDER BY lk.kname LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, d.vis,
      coalesce(d.ids, '{}')
      USING ERRCODE = '23514';
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
        cur uuid; base jsonb; st uuid; landing boolean; ids uuid[]; filed uuid[] := '{}';
        r record; k record; nrev int; nbody jsonb; nended boolean; here boolean; mgrs text[]; other text; state text; unend boolean;
        ml jsonb; mg jsonb; got jsonb := '[]'; conflicts jsonb := '[]'; retire jsonb;
        adds jsonb := '[]';                           -- every link the apply adds: {src, dst, kind, key}
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]'; carried text[] := '{}';
        kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb;
        decls jsonb := '{}'; hids jsonb := '{}'; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
        sb jsonb; nh uuid[];
        lby uuid; lists jsonb; mine uuid[]; fm text[]; lm text[]; gone_ids uuid[] := '{}'; nown uuid[] := '{}'; unowned jsonb;
        towns text[]; unread jsonb; mwhy text;
        adopted jsonb := '[]';                        -- step 106: records taken into the manager in this apply (core_apply_adoptable)
        adopt jsonb;                                  -- step 106: core_apply_adoptable's answer for one record
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  sb := items->0->'body';
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = everyone AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- every landed Setup's `owns` on «all», as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = everyone AND s.at <= ld.at AND public.core_apply_operator(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = everyone AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_apply_operator(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. each desired record: its state, and the links and grants it names that are not there live
  FOR r IN SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o LOOP
    SELECT n.rev, public.b2_json(n.body), EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      INTO nrev, nbody, nended FROM public.node n WHERE n.id = r.id;
    here := FOUND;
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    state := NULL; unend := false; adopt := NULL;
    IF NOT here THEN
      state := 'create';
    ELSIF r.i = 0 THEN                                               -- the setup: M's landed one, or a Setup named M landed nowhere
      SELECT ld.name INTO other FROM public.landed ld WHERE ld.setup = r.id AND ld.scope = everyone LIMIT 1;
      IF r.id = cur OR (other IS NULL AND nbody->>'kind' = 'Setup' AND nbody->>'name' = mgr AND public.core_may_see(r.id)) THEN
        state := 'owned';
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'id', r.id, 'holder', other,
                       'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(r.id) THEN 'not this manager''s setup'
                                   ELSE 'hidden' END));
      END IF;
    ELSIF mgrs = ARRAY[mgr] THEN
      state := 'owned';
    ELSIF cardinality(mgrs) > 0 THEN                                 -- owned by another manager too, or only: refused, not picked
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                     'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END));
    ELSE                                                             -- in no landed Setup: a person's own, or hidden from the caller,
      adopt := CASE WHEN r.i > 0 THEN public.core_apply_adoptable(r.id, mgr, r.e->'body'->>'kind') END;   -- or (step 106) the
      IF adopt IS NOT NULL THEN                                      -- operator's alone and the manager's: taken into it here
        state := 'owned';
        adopted := adopted || (jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'kind', nbody->>'kind', 'rev', nrev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = r.id OR l.src = r.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = r.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     -- step 108: every record under it (closure), the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- step 108: the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || adopt);
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                       'why', CASE WHEN public.core_may_see(r.id) THEN 'in no setup' ELSE 'hidden' END));
      END IF;
    END IF;
    CONTINUE WHEN state IS NULL;
    IF state = 'owned' THEN
      unend := nended;
      state := CASE WHEN nbody IS NOT DISTINCT FROM r.e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END;   -- step 106: an
                                                     -- adopted record is an edit, even of the same body: its rev is checked as it is written
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'dst', y.dst) ORDER BY y.kind, y.dst), '[]') INTO ml
      FROM (SELECT DISTINCT (le->>'kind')::smallint AS kind,
                   coalesce(nullif(le->>'dst', '')::uuid, public.core_apply_id(me, nullif(le->>'dst_space', '')::uuid, le->>'dst_key')) AS dst
              FROM jsonb_array_elements(coalesce(r.e->'links', '[]')) le) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = y.dst AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'holder', y.holder) ORDER BY y.kind, y.holder), '[]') INTO mg
      FROM (SELECT DISTINCT (ge->>'kind')::smallint AS kind,
                   coalesce(nullif(ge->>'holder', '')::uuid, public.core_apply_id(me, nullif(ge->>'holder_space', '')::uuid, ge->>'holder_key')) AS holder
              FROM jsonb_array_elements(coalesce(r.e->'grants', '[]')) ge) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = y.holder AND l.dst = r.id AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    adds := adds || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.id, 'dst', x->'dst', 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(ml) x), '[]')
                       || coalesce((SELECT jsonb_agg(jsonb_build_object('src', x->'holder', 'dst', r.id, 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(mg) x), '[]');
    IF r.i > 0 AND (EXISTS (SELECT 1 FROM jsonb_array_elements(ml) x WHERE (x->>'kind')::int = 5 AND (x->>'dst')::uuid = st)
                    OR (here AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = st AND l.kind = 5))) THEN
      filed := filed || r.id;                                        -- carried by the target setup once the apply is written
    END IF;
    got := got || jsonb_build_object('i', r.i, 'id', r.id, 'state', state, 'unend', unend, 'rev', nrev,
                                       'kind', r.e->'body'->>'kind', 'links', ml, 'grants', mg);
  END LOOP;
  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  FOR r IN SELECT x.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5
                             UNION SELECT u FROM unnest(mine) u) x
            WHERE x.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id)
              AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x.id) ORDER BY x.id LOOP
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    IF mgrs = ARRAY[mgr] THEN
      gone_ids := gone_ids || r.id;
    ELSE
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('id', r.id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm),
                     'listed_by', to_jsonb(lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = r.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)));
    END IF;
  END LOOP;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    FOR k IN SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v) ORDER BY 1 LOOP
      nown := nown || k.id;
      mgrs := array_remove(ARRAY(SELECT DISTINCT u FROM unnest(
                ARRAY(SELECT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                       WHERE l.src = k.id AND l.kind = 5)
                || ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(k.id::text), '[]')))) u ORDER BY 1), mgr);
      IF cardinality(mgrs) > 0 THEN
        conflicts := conflicts || jsonb_build_object('key', k.key, 'id', k.id, 'holder', to_jsonb(mgrs), 'why', 'moving between managers');
      END IF;
    END LOOP;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
  END IF;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what step 2 found M alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_apply_operator(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_apply_operator(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_apply_operator(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing THEN
    -- The nodes with no head (written before step 103) are read once a call, before the first kind whose records are needed, and their ids
    -- kept by kind (step 115). A kind then reads its own records only. Both loops share the same snapshot.
    FOR k IN SELECT e->'body' AS b, e->'body'->>'name' AS name, e->'body'->>'shape' AS shape
               FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
              WHERE t.o > 1 AND e->'body'->>'kind' = 'Kind' AND e->'body'->>'name' IS NOT NULL AND ids[t.o::int] = ANY (filed)
              ORDER BY 2 LOOP
      carried := carried || k.name;
      IF k.shape = 'Kind/2' THEN
        kspec := k.b - 'kind' - 'name' - 'shape' - 'mode';
        flds := ARRAY(SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(k.b->'fields') = 'object' THEN k.b->'fields' ELSE '{}' END));
      ELSE
        kspec := NULL;
        flds := ARRAY(SELECT jsonb_array_elements_text(CASE WHEN jsonb_typeof(k.b->'fields') = 'array' THEN k.b->'fields' ELSE '[]' END));
      END IF;
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
       WHERE x.b->>'kind' = k.name
         AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.b2_shape(x.b, kspec, x.b)) > 0 ELSE false END
              OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
      IF cnt > 0 THEN
        misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                     'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      END IF;
      gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
      IF cardinality(gone) > 0 THEN
        SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
          SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
       WHERE x.b->>'kind' = k.name;
      frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
    END LOOP;
    -- declarations the landing alters: the GlobalDeclarations the target setup carries (keys the core reads) against landed_decl
    WITH nw AS (SELECT DISTINCT ON (e->'body'->>'key') e->'body'->>'key' AS key, e->'body'->'value' AS value
                  FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                 WHERE t.o > 1 AND e->'body'->>'kind' = 'GlobalDeclaration' AND jsonb_typeof(e->'body'->'key') = 'string'
                   AND ids[t.o::int] = ANY (filed) AND public.b2_decl_key(e->'body'->>'key') IS NOT NULL ORDER BY e->'body'->>'key'),
         od AS (SELECT d.key, d.value FROM public.landed_decl d WHERE d.name = mgr)
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw WHERE nw.key NOT IN (SELECT od.key FROM od)), '[]'),
             'changed', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw JOIN od ON od.key = nw.key WHERE od.value IS DISTINCT FROM nw.value), '[]'),
             'removed', coalesce((SELECT jsonb_agg(od.key ORDER BY od.key) FROM od WHERE od.key NOT IN (SELECT nw.key FROM nw)), '[]'))
      INTO decls;
    -- held ids the landing alters: the target setup's list against landed_hold
    nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                     WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
             'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  -- 4. access: every grant, membership and filing the apply adds, links reaching outside the set, and what the core cannot judge
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'node', p->'dst', 'kind', CASE WHEN (p->>'kind')::int = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p->'src') ORDER BY p->>'key', p->>'kind', p->>'src')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'group', p->'dst') ORDER BY p->>'key', p->>'dst')
                           FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 1), '[]'),
    -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'into', p->'dst', 'inherits', coalesce((
                             SELECT jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END)
                                              ORDER BY g.src, g.kind)
                               FROM (SELECT a.src, a.kind FROM public.core_apply_reach((p->>'dst')::uuid) a
                                     UNION SELECT (q->>'src')::uuid, (q->>'kind')::smallint FROM jsonb_array_elements(adds) q
                                      WHERE (q->>'kind')::int IN (2, 3) AND q->>'dst' = p->>'dst'
                                     EXCEPT SELECT b.src, b.kind FROM public.core_apply_reach((p->>'src')::uuid) b) g), '[]'))
                           ORDER BY p->>'key', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 5), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'kind', p->'kind', 'dst', p->'dst') ORDER BY p->>'key', p->>'kind', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int NOT IN (2, 3) AND (p->>'dst')::uuid <> ALL (ids)), '[]'))
    INTO acc;
  -- what the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), link kinds whose
  -- meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities, credentials,
  -- invites, sign-in pairs, groups, grants, connections) written or retired
  IF decls <> '{}' AND (jsonb_array_length(decls->'added') + jsonb_array_length(decls->'changed') + jsonb_array_length(decls->'removed')) > 0 THEN
    unk := unk || to_jsonb('declarations altered'::text);
  END IF;
  IF hids <> '{}' AND (jsonb_array_length(hids->'added') + jsonb_array_length(hids->'removed')) > 0 THEN
    unk := unk || to_jsonb('held ids altered'::text);
  END IF;
  IF jsonb_array_length(unread) > 0 THEN                       -- what another manager owns by its list is not known: one may move here
    unk := unk || to_jsonb('lists unreadable'::text);
  END IF;
  unk := unk || coalesce((SELECT jsonb_agg(DISTINCT 'link kind ' || (p->>'kind')) FROM jsonb_array_elements(adds) p
                                   WHERE (p->>'kind')::int IN (4, 6, 7)), '[]')
                     || coalesce((SELECT jsonb_agg(DISTINCT 'a ' || x.kind || ' record written or retired') FROM (
                                    SELECT w->>'kind' AS kind FROM jsonb_array_elements(got) w WHERE w->>'state' IN ('create', 'edit') OR (w->>'unend')::boolean
                                    UNION SELECT w->>'kind' FROM jsonb_array_elements(retire) w) x
                                   WHERE x.kind IN ('Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant',
                                                    'Connection')), '[]');
  -- holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
  -- or granted change on it by this apply: such a holder could file records into it, and so claim them for M
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') INTO setters FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_apply_operator(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_apply_operator((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;
