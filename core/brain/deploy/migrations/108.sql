-- deploy/migrations/108.sql . step 107 -> 108 (core/sql/84-apply.sql, 19 Dec 2026), **NODATA**: security
-- (five fixes to step 106's adoption facts). core_apply_diff's facts.adopted, and what
-- core_apply_adoptable takes:
--   (a) filed_under counted only direct "in" links: a sub-collection full of people's records read as 1. Now it counts every
--       record under the adopted one through collections (closure, kind 5), as {operator, others}: the operator's alone
--       (core_apply_op_written) and the rest.
--   (b) the grants on the adopted record itself carried over unlisted when the operator wrote them. Now facts.adopted lists every
--       live see and change grant on it (grants: holder, kind, by; grants_capped when 1000 or more).
--   (c) a record filed in a Setup landed on a scope other than "all" was taken. Now a record filed, directly or through
--       collections, in anything landed on any scope is not taken (its 409 "in no setup" stands).
--   (d) the "in" to another package's Setup check read Setups only. Now a landable Collection (a name and a numeric version,
--       77-setup-land.sql) of another name counts as one.
--   (e) a count cut by its limit of 1000 read as a bare 1000. Now it reads ">=1000" (core_apply_capped).
-- One function added (core_apply_capped; owner only: no grant), two replaced in place (core_apply_adoptable, core_apply_diff:
-- same signatures, settings, owner and grants); no table, column, index, trigger or policy is made or dropped; nothing stored is
-- written. Who may see or change any record is as before: these functions decide only what apply reports and takes, and every op
-- apply writes is still checked as in any batch. apply's answer changes shape only inside facts.adopted (hashed with the rest).
-- Undo: CREATE OR REPLACE core_apply_adoptable and core_apply_diff as step 107 had them (deploy/migrations/106.sql), then DROP
-- FUNCTION core_apply_capped(bigint).
-- from_sql: 4d994bb37448b5ad
-- compat_min: 56
SET ROLE core_owner;

-- step 108: a count read with LIMIT 1000, as a fact says it: the number, or ">=1000" when the limit cut it (at least 1000)
CREATE FUNCTION core_apply_capped(c bigint) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c >= 1000 THEN to_jsonb('>=1000'::text) ELSE to_jsonb(c) END
$$;
REVOKE ALL ON FUNCTION core_apply_capped(bigint) FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- step 108: filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- step 108: a landable Collection (77) of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'setup', 'setup', s) END;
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
        headless boolean;                             -- step 105: a node with no head yet (set once per call, below)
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
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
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
    -- step 105: a kind's records are read in two arms: the nodes whose head (node_head, step 103) names the kind, through
    -- node_head_kind_at; and, while any node has no head (written before step 103 and not yet filled), those nodes with the old
    -- filter, as before. One check per call; a NULL here (not checked) reads both arms.
    headless := EXISTS (SELECT 1 FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id));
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
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE headless IS NOT FALSE AND strpos(n.body, k.name) > 0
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
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE headless IS NOT FALSE AND strpos(n.body, k.name) > 0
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
               UNION ALL SELECT public.b2_json(n.body) FROM public.node n WHERE headless IS NOT FALSE AND strpos(n.body, k.name) > 0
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
