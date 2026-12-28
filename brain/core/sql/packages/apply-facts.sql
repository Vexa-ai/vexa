-- The facts core_apply_diff (packages/apply.sql) gives beside the diff, for whoever decides: what the retired records carry, what a landing
-- alters, the access the apply adds, and what the core cannot judge. Each answers one question; none writes.
SET ROLE core_owner;

-- ---- What each record the manager alone retires carries that others wrote: edits, links and facts.
CREATE FUNCTION core_apply_retire_facts(gone_ids uuid[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', public.core_pkg_edited_by_others(x.id),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_place_hand(l.by) LIMIT 1000) z),
           'facts_by_others', public.core_pkg_said_by_others(x.id, true))) ORDER BY x.id), '[]')
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 public.core_pkg_made_key(n.id) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x
$$;

-- ---- What the landing does to the kinds the target setup carries: records that stop fitting, fields dropped that records hold, and the
-- older setup's kinds it does not carry again, frozen at the landing: their records stay readable, not writable.
CREATE FUNCTION core_apply_kinds_landing(place uuid, cur uuid, items jsonb, ids uuid[], filed uuid[],
                                         OUT misfits jsonb, OUT removed jsonb, OUT frozen jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE k record; kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb; carried text[] := '{}';
BEGIN
  misfits := '[]'; removed := '[]'; frozen := '[]';
  -- a kind reads its own records only, by their heads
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
    SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name;
    CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name AND NOT lk.frozen
                                      AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                      AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
    -- core_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
    SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
      INTO cnt, vis, few
      FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
     WHERE x.b->>'kind' = k.name
       AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.core_kind_shape(x.b, kspec, x.b)) > 0 ELSE false END
            OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
    IF cnt > 0 THEN
      misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                   'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
    END IF;
    gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
    IF cardinality(gone) > 0 THEN
      SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
        SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
          FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
         WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
      IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
    END IF;
  END LOOP;
  -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
  FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
            WHERE cur IS NOT NULL AND lk.scope = place AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
            ORDER BY 1 LOOP
    SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
     WHERE x.b->>'kind' = k.name;
    frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
  END LOOP;
END$$;

-- ---- The GlobalDeclarations the target setup carries (keys the core reads) against landed_decl: added, changed, removed.
CREATE FUNCTION core_apply_declarations(mgr text, items jsonb, ids uuid[], filed uuid[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE decls jsonb;
BEGIN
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
  RETURN decls;
END$$;

-- ---- The ids the target setup holds against landed_hold: added, removed.
CREATE FUNCTION core_apply_holds(mgr text, sb jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE nh uuid[]; hids jsonb;
BEGIN
  nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                   WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
  SELECT jsonb_build_object(
           'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
           'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
  RETURN hids;
END$$;

-- ---- Access: every grant, membership and filing the apply adds, with what a filing inherits, and links reaching outside the set.
CREATE FUNCTION core_apply_access_added(adds jsonb, ids uuid[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE acc jsonb;
BEGIN
  WITH p AS MATERIALIZED (SELECT x->>'key' AS key, (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind
                            FROM jsonb_array_elements(adds) x),
  f AS MATERIALIZED (SELECT p.key, p.src, p.dst FROM p WHERE p.kind = 5),
  onto AS MATERIALIZED (SELECT d.dst, a.src, a.kind FROM (SELECT DISTINCT f.dst FROM f) d CROSS JOIN LATERAL public.core_apply_reach(d.dst) a
                        UNION SELECT p.dst, p.src, p.kind FROM p WHERE p.kind IN (2, 3)),
  -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
  more AS MATERIALIZED (SELECT f.src AS node, f.dst, o.src, o.kind FROM f JOIN onto o ON o.dst = f.dst
                        EXCEPT SELECT f.src, f.dst, b.src, b.kind FROM f CROSS JOIN LATERAL public.core_apply_reach(f.src) b),
  inh AS MATERIALIZED (SELECT m.node, m.dst, jsonb_agg(jsonb_build_object('holder', m.src, 'kind', CASE WHEN m.kind = 2 THEN 'see' ELSE 'change' END)
                                                       ORDER BY m.src, m.kind) AS holders FROM more m GROUP BY 1, 2)
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'node', p.dst, 'kind', CASE WHEN p.kind = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p.src) ORDER BY p.key, p.kind::text, p.src::text) FROM p WHERE p.kind IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'group', p.dst) ORDER BY p.key, p.dst::text) FROM p WHERE p.kind = 1), '[]'),
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', f.key, 'into', f.dst, 'inherits', coalesce(inh.holders, '[]')) ORDER BY f.key, f.dst::text)
                           FROM f LEFT JOIN inh ON inh.node = f.src AND inh.dst = f.dst), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'kind', p.kind, 'dst', p.dst) ORDER BY p.key, p.kind::text, p.dst::text)
                           FROM p WHERE p.kind NOT IN (2, 3) AND p.dst <> ALL (ids)), '[]'))
    INTO acc;
  RETURN acc;
END$$;

-- ---- What the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), lists it cannot read,
-- link kinds whose meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities,
-- credentials, invites, sign-in pairs, groups, grants, connections) written or retired.
CREATE FUNCTION core_apply_unknown(decls jsonb, hids jsonb, unread jsonb, adds jsonb, got jsonb, retire jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE unk jsonb := '[]';
BEGIN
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
                                   WHERE x.kind = ANY (public.core_access_kinds())), '[]');
  RETURN unk;
END$$;

-- ---- Holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
-- or granted change on it by this apply: such a holder could file records into it, and so claim them for M.
CREATE FUNCTION core_apply_setters(cur uuid, st uuid, adds jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_place_hand(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_place_hand((p->>'src')::uuid)) s
$$;
