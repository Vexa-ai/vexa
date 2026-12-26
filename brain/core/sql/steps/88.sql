-- deploy/migrations/88.sql · step 87 -> 88 (core/sql/55-end.sql, find by a needed fact, 17 Dec 2026), **NODATA**: speed only. core_find (same
-- signature, grants kept) takes, when its where's top-level "all" holds an "exists" on record.facts.<kind>, only the index entries whose
-- node has a fact of that kind (one probe of fact_kind_newest each), instead of judging every record of the kind. A record with no fact
-- of that kind never matched (core_rec_facts reads none, so the path is missing); the filters after it (core_access, inside, held,
-- ended, the where) are unchanged, so the same records match in the same order. One helper, core_where_needs_fact, owner only.
-- No table, index, constraint or row touched. Older code calls core_find as before.
-- Also (bug): core_apply_diff (core/sql/84-apply.sql) names the owns rows ow(v), not k(v): k is the function's own record variable, so
-- PL/pgSQL read k.v as that unassigned variable and every apply failed ("record "k" is not assigned yet") once a landed Setup listed
-- owns. Same signature, grants kept; nothing else in it changes.
-- Undo: core_find as core/sql/55-end.sql had it at step 87, drop core_where_needs_fact, and core_apply_diff as core/sql/84-apply.sql had it at step 87.
-- from_sql: de404ca606e71b85
-- compat_min: 56
SET ROLE core_owner;

-- step 88: the fact kind a where needs on every record it matches: an "exists" on record.facts.<kind>[.<field>] among the conditions
-- of its top-level "all". Such a record holds a fact of that kind (core_rec_facts reads the newest one the caller may read; with none,
-- the path is missing), so a record without any fact of it is no match and need not be judged. NULL when there is none.
CREATE OR REPLACE FUNCTION core_where_needs_fact(w jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT min(split_part(e ->> 'path', '.', 3))
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w) = 'object' AND jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' ELSE '[]'::jsonb END) e
   WHERE jsonb_typeof(e) = 'object' AND NOT (e ? 'all' OR e ? 'any') AND e ->> 'op' = 'exists' AND e ->> 'path' LIKE 'record.facts.%'
     AND split_part(e ->> 'path', '.', 3) <> ''
$$;
REVOKE ALL ON FUNCTION core_where_needs_fact(jsonb) FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        fx text := public.core_where_needs_fact(cond);   -- step 88: a fact kind the where needs on every match, or NULL
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (step 60: before,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res), k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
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
    state := NULL; unend := false;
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
    ELSE                                                             -- in no landed Setup: a person's own, or hidden from the caller
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'why', CASE WHEN public.core_may_see(r.id) THEN 'in no setup' ELSE 'hidden' END));
    END IF;
    CONTINUE WHEN state IS NULL;
    IF state = 'owned' THEN
      unend := nended;
      state := CASE WHEN nbody IS NOT DISTINCT FROM r.e->'body' THEN 'same' ELSE 'edit' END;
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
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE strpos(n.body, k.name) > 0 OFFSET 0) x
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
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE strpos(n.body, k.name) > 0 OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE strpos(n.body, k.name) > 0 OFFSET 0) x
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
    'facts', jsonb_build_object('unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;
