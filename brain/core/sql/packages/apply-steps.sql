-- The steps of core_apply_diff (packages/apply.sql), in the order it takes them. Each answers one question of the diff; none writes.
SET ROLE core_owner;

-- ---- 1. Who asks, and what: the caller acts for the operator or keeps the place; the setup is a Setup named after the manager. Its `owns`.
CREATE FUNCTION core_apply_asked(me uuid, place uuid, mgr text, items jsonb) RETURNS text[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb := items->0->'body'; towns text[];
BEGIN
  IF me IS NULL OR (place = '00000000-0000-0000-0000-000000000001' AND NOT public.core_is_operator(me)) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF place <> '00000000-0000-0000-0000-000000000001' AND me IS DISTINCT FROM public.core_keeper(place) THEN   -- below «all»: only as the place's keeper
    RAISE EXCEPTION 'apply at a place runs as its keeper only' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  RETURN towns;
END$$;

-- ---- 2. The id each desired key names, in the order they came; two keys naming one node are refused.
CREATE FUNCTION core_apply_ids(me uuid, items jsonb) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids uuid[];
BEGIN
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  RETURN ids;
END$$;

-- ---- 3. The Setup in force, kept, lands again when its body changes or it is brought back after its end. A version that is a number
-- goes forward only.
CREATE FUNCTION core_apply_lands_again(cur uuid, sb jsonb, base jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT (EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = cur)
          OR ((SELECT public.b2_json(n.body) FROM public.node n WHERE n.id = cur) IS DISTINCT FROM sb
              AND NOT (jsonb_typeof(sb->'version') = 'number' AND (sb->>'version')::numeric < (base->>'version')::numeric)))
$$;

-- ---- 4. Every landed Setup's `owns` at the place, as the operator landed it: each key at its lander's own id, with the managers listing it.
CREATE FUNCTION core_apply_lists(place uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = place AND s.at <= ld.at AND public.core_place_hand(s.by) GROUP BY 1) z
$$;

-- Landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator.
CREATE FUNCTION core_apply_unread(place uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = place AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_place_hand(s.by))) u
$$;

-- ---- 5. Whose each desired record is, and what becomes of it. A record no manager holds is a person's own, or hidden from the caller,
-- unless it is the operator's alone and this manager's (core_apply_adoptable): then it is taken in here. Each record's state, whether it is
-- brought back, its revision; the conflicts; and what is taken in, with the facts of each.
CREATE FUNCTION core_apply_judge(mgr text, place uuid, items jsonb, ids uuid[], cur uuid, lists jsonb,
                                 OUT states text[], OUT back boolean[], OUT revs int[], OUT conflicts jsonb, OUT adopted jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  fl AS MATERIALIZED (SELECT it.id, array_agg(DISTINCT ld.name ORDER BY ld.name) AS names FROM it JOIN public.link l ON l.src = it.id AND l.kind = 5
                             JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place GROUP BY 1),
  rd AS MATERIALIZED (SELECT it.i, it.e, it.id, n.id IS NOT NULL AS here, n.rev, public.b2_json(n.body) AS b,
                             EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AS ended, coalesce(fl.names, '{}') AS fm,
                             ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(it.id::text), '[]')) ORDER BY 1) AS lm,
                             CASE WHEN it.i = 0 THEN (SELECT ld.name FROM public.landed ld WHERE ld.setup = it.id AND ld.scope = place LIMIT 1) END AS other
                        FROM it LEFT JOIN public.node n ON n.id = it.id LEFT JOIN fl ON fl.id = it.id),
  ow AS MATERIALIZED (SELECT rd.*, ARRAY(SELECT DISTINCT u FROM unnest(rd.fm || rd.lm) u ORDER BY 1) AS mgrs FROM rd),
  ad AS MATERIALIZED (SELECT ow.*, CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0
                                          THEN public.core_apply_adoptable(id, mgr, e->'body'->>'kind') END AS adopt,
       -- filed in nothing landed, and in the names of a group that this manager alone lists: it goes with the group. It is the group's own
       -- record at that key, not one an alias leads to, the operator wrote every revision, the caller sees it, its kind is the desired one
       -- and none of access, and its body names no other package
       CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0 AND lists->(e->>'space') = jsonb_build_array(mgr) THEN
              id = public.core_space_key_id((e->>'space')::uuid, e->>'key') AND b->>'kind' = e->'body'->>'kind' AND b->>'kind' <> 'Setup' AND b->>'kind' <> ALL (public.core_access_kinds())
              AND (NOT b ? 'package' OR b->>'package' = mgr) AND public.core_may_see(id) AND public.core_apply_op_written(id)
              AND NOT EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = id OR ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = id AND l.kind = 5
                                                                                      UNION SELECT c.anc FROM public.closure c WHERE c.node = id AND c.kind = 5))
            ELSE false END AS in_group FROM ow),
  ju AS MATERIALIZED (SELECT ad.*, CASE
      WHEN NOT here THEN 'create'
      WHEN i = 0 THEN                                              -- the setup: M's landed one, or a Setup named M landed nowhere
        CASE WHEN id = cur OR (other IS NULL AND b->>'kind' = 'Setup' AND b->>'name' = mgr AND public.core_may_see(id)) THEN 'owned' END
      WHEN mgrs = ARRAY[mgr] OR adopt IS NOT NULL OR in_group THEN 'owned' END AS was FROM ad)
  SELECT array_agg(CASE WHEN was = 'owned' THEN CASE WHEN b IS NOT DISTINCT FROM e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END   -- an
                        ELSE was END ORDER BY i),                  -- adopted record is an edit, even of the same body: its rev is checked as it is written
         array_agg(was = 'owned' AND ended ORDER BY i), array_agg(rev ORDER BY i),
         coalesce(jsonb_agg(jsonb_strip_nulls(CASE
           WHEN i = 0 THEN jsonb_build_object('key', e->>'key', 'id', id, 'holder', other,
                  'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(id) THEN 'not this manager''s setup' ELSE 'hidden' END)
           WHEN cardinality(mgrs) > 0 THEN                         -- owned by another manager too, or only: refused, not picked
             jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                  'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END)
           ELSE jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id,
                  -- a collection whose key is in the folder of other packages' Setups in force: they are named, also when one is this
                  -- package under an older name, since that Setup is to be ended first (core_apply_adoptable)
                  'folder_held_by', CASE WHEN e->'body'->>'kind' = 'Collection' AND public.core_may_see(id) THEN
                     (SELECT jsonb_agg(jsonb_build_object('name', o.name, 'setup', o.setup) ORDER BY o.name) FROM public.landed o
                       WHERE o.scope = place AND o.name <> mgr AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(ju.id, 'collection')
                         AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup)) END,
                  'why', CASE WHEN public.core_may_see(id) THEN 'in no setup' ELSE 'hidden' END) END) ORDER BY i) FILTER (WHERE was IS NULL), '[]'),
         coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'kind', b->>'kind', 'rev', rev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = ju.id OR l.src = ju.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped(public.core_pkg_said_by_others(ju.id, false)),
                     -- every record under it (closure): the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || coalesce(adopt, jsonb_build_object('by', 'group', 'group', e->>'space')) ORDER BY i) FILTER (WHERE adopt IS NOT NULL OR in_group), '[]')
    INTO states, back, revs, conflicts, adopted FROM ju;
END$$;

-- ---- 6. What the manager retires: what it owns (filed in its landed setup, or on its list) and the set no longer names. One another
-- manager owns too is a conflict: apply closes no other manager's record.
CREATE FUNCTION core_apply_retiring(mgr text, place uuid, ids uuid[], cur uuid, mine uuid[], lists jsonb, OUT gone_ids uuid[], OUT conflicts jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  WITH x AS MATERIALIZED (
    SELECT o.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5 UNION SELECT u FROM unnest(mine) u) o
     WHERE o.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = o.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)),
  h AS MATERIALIZED (SELECT x.id, ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                                         WHERE l.src = x.id AND l.kind = 5 ORDER BY 1) AS fm,
                            ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(x.id::text), '[]')) ORDER BY 1) AS lm FROM x),
  m AS MATERIALIZED (SELECT h.*, ARRAY(SELECT DISTINCT u FROM unnest(h.fm || h.lm) u ORDER BY 1) AS mgrs FROM h)
  SELECT coalesce(array_agg(m.id ORDER BY m.id) FILTER (WHERE m.mgrs = ARRAY[mgr]), '{}'),
         coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', m.id, 'holder', to_jsonb(m.mgrs), 'filed_in', to_jsonb(m.fm),
                     'listed_by', to_jsonb(m.lm), 'why', 'more than one manager',
                     'key', public.core_pkg_made_key(m.id)->>'key'))
                     ORDER BY m.id) FILTER (WHERE m.mgrs IS DISTINCT FROM ARRAY[mgr]), '[]')
    INTO gone_ids, conflicts FROM m;
END$$;

-- ---- 7. The target setup's own list, once landed: the ids it will own, and a key another manager holds is a conflict now, not a second
-- holder later.
CREATE FUNCTION core_apply_new_list(me uuid, mgr text, place uuid, towns text[], lists jsonb, OUT nown uuid[], OUT conflicts jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  WITH o AS MATERIALIZED (SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v)),
  f AS MATERIALIZED (SELECT DISTINCT o.id, ld.name FROM o JOIN public.link l ON l.src = o.id AND l.kind = 5
                            JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                     UNION SELECT o.id, jsonb_array_elements_text(coalesce(lists->(o.id::text), '[]')) FROM o),
  h AS MATERIALIZED (SELECT f.id, jsonb_agg(f.name ORDER BY f.name) AS names FROM f WHERE f.name <> mgr GROUP BY 1)
  SELECT coalesce(array_agg(o.id ORDER BY o.key), '{}'),
         coalesce(jsonb_agg(jsonb_build_object('key', o.key, 'id', o.id, 'holder', h.names, 'why', 'moving between managers')
                                         ORDER BY o.key) FILTER (WHERE h.id IS NOT NULL), '[]')
    INTO nown, conflicts FROM o LEFT JOIN h ON h.id = o.id;
END$$;

-- ---- 8. What is written: each desired record with its state and the links and grants it names that are not there live, each name looked
-- up once; every link the apply adds ({src, dst, kind, key}); and the records the target setup carries once it is written.
CREATE FUNCTION core_apply_wanted(me uuid, mgr text, items jsonb, ids uuid[], st uuid, states text[], back boolean[], revs int[],
                                  OUT got jsonb, OUT adds jsonb, OUT filed uuid[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  asked AS MATERIALIZED (
    SELECT it.i, false AS held, (x->>'kind')::smallint AS kind, nullif(x->>'dst', '')::uuid AS at, nullif(x->>'dst_space', '')::uuid AS sp, x->>'dst_key' AS k
      FROM it, jsonb_array_elements(coalesce(it.e->'links', '[]')) x
    UNION ALL SELECT it.i, true, (x->>'kind')::smallint, nullif(x->>'holder', '')::uuid, nullif(x->>'holder_space', '')::uuid, x->>'holder_key'
      FROM it, jsonb_array_elements(coalesce(it.e->'grants', '[]')) x),
  named AS MATERIALIZED (SELECT d.sp, d.k, public.core_apply_id(me, d.sp, d.k) AS id FROM (SELECT DISTINCT a.sp, a.k FROM asked a WHERE a.at IS NULL) d),
  wanted AS MATERIALIZED (SELECT DISTINCT a.i, a.held, a.kind, ids[a.i + 1] AS me, coalesce(a.at, n.id) AS other
                            FROM asked a LEFT JOIN named n ON a.at IS NULL AND n.k = a.k AND n.sp IS NOT DISTINCT FROM a.sp),
  miss AS MATERIALIZED (SELECT w.* FROM wanted w WHERE NOT EXISTS (
      SELECT 1 FROM public.link l WHERE l.src = CASE WHEN w.held THEN w.other ELSE w.me END AND l.dst = CASE WHEN w.held THEN w.me ELSE w.other END
         AND l.kind = w.kind AND (l.until IS NULL OR l.until > now()))
    AND NOT (w.held AND public.core_apply_through_group(mgr, nullif(items->w.i->>'space', '')::uuid, w.other, w.me, w.kind))),
  per AS MATERIALIZED (SELECT m.i, jsonb_agg(jsonb_build_object('kind', m.kind, 'dst', m.other) ORDER BY m.kind, m.other) FILTER (WHERE NOT m.held) AS ml,
                              jsonb_agg(jsonb_build_object('kind', m.kind, 'holder', m.other) ORDER BY m.kind, m.other) FILTER (WHERE m.held) AS mg,
                              coalesce(bool_or(NOT m.held AND m.kind = 5 AND m.other = st), false) AS files FROM miss m GROUP BY 1)
  SELECT jsonb_agg(jsonb_build_object('i', it.i, 'id', it.id, 'state', states[it.i + 1], 'unend', back[it.i + 1], 'rev', revs[it.i + 1],
                                      'kind', it.e->'body'->>'kind', 'links', coalesce(per.ml, '[]'), 'grants', coalesce(per.mg, '[]')) ORDER BY it.i),
         coalesce((SELECT jsonb_agg(jsonb_build_object('src', CASE WHEN m.held THEN m.other ELSE m.me END, 'dst', CASE WHEN m.held THEN m.me ELSE m.other END,
                                                       'kind', m.kind, 'key', items->m.i->>'key') ORDER BY m.i, m.held, m.kind, m.other) FROM miss m), '[]'),
         -- carried by the target setup once the apply is written
         coalesce(array_agg(it.id ORDER BY it.i) FILTER (WHERE it.i > 0 AND (per.files
             OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = it.id AND l.dst = st AND l.kind = 5))), '{}')
    INTO got, adds, filed FROM it LEFT JOIN per ON per.i = it.i;
END$$;
