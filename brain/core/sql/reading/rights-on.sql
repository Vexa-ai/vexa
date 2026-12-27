-- Who may see or change a record, and whether the permission behind a right is over.
--
-- Each function works out the caller's side once, judges each node once, and then applies the walls' own rules (access/walls.sql) itself, row by
-- row: the answer is what the application would read through the walls, at the cost of the page, not of the caller's grants.
-- A link is listed when it is the caller's own, a live grant of its side, leads into a node it may change, or its other end is seen.
SET ROLE core_owner;

-- ---- Grants
CREATE FUNCTION core_grant_set(x uuid, via boolean, ended boolean)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, shown boolean,
               holder_kind text, holder_ended boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; g uuid[]; vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL OR NOT public.core_may_see(x) THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the targets: x, and with via each collection x is in at any depth that the caller may see (an unseen one adds nothing, not even
  -- a count: x's filing in it is not the caller's to learn, as filed_in shows only the filings the walls show)
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    SELECT l.dst, l.src, l.kind, l.until, l.by, l.at, l.src = ANY (sid),
           (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
           OR l.src = me                                                                                     -- (b)
           OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
           OR l.dst = ANY (cid),                                                                             -- (d)
           CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END,
           l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL                                   -- the holder has ended: marked where the holder is readable
      FROM public.link_grant l
     WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now());
END$$;

CREATE FUNCTION core_grant_list(x uuid, via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, holder_ended boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.dst, s.holder, s.kind, s.until, s.by, s.at, s.readable, s.holder_ended FROM public.core_grant_set(x, via, ended) s
   WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
   ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)
$$;

CREATE FUNCTION core_grant_hidden(x uuid, via boolean, ended boolean) RETURNS TABLE (kind smallint, holder_kind text, n bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.kind, s.holder_kind, count(*) FROM public.core_grant_set(x, via, ended) s WHERE NOT s.shown GROUP BY 1, 2 ORDER BY 1, 2
$$;

-- What core_grant_list lists and core_grant_hidden counts for a node the caller may already see, from one pass with the caller's side
-- given: the grants in (dst, holder, kind) order after the cursor, at most lim, and the hidden ones counted by (kind, holder kind).
CREATE FUNCTION core_grants_of(x uuid, me uuid, g uuid[], via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (grants json, hidden json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL THEN RETURN QUERY SELECT '[]'::json, '[]'::json; RETURN; END IF;
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    WITH s AS MATERIALIZED (
      SELECT l.dst, l.src AS holder, l.kind, l.until, l.by, l.at, l.src = ANY (sid) AS readable,
             (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
             OR l.src = me                                                                                     -- (b)
             OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
             OR l.dst = ANY (cid) AS shown,                                                                    -- (d)
             CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                  WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END AS holder_kind,
             l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL AS holder_ended
        FROM public.link_grant l
       WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now()))
    SELECT (SELECT coalesce(json_agg(json_build_object('dst', t.dst, 'holder', t.holder, 'kind', t.kind, 'until', t.until, 'by', t.by,
                     'at', t.at, 'readable', t.readable, 'holder_ended', t.holder_ended) ORDER BY t.dst, t.holder, t.kind), '[]')
              FROM (SELECT * FROM s WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
                     ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)) t),
           (SELECT coalesce(json_agg(json_build_object('kind', h.kind, 'holder_kind', h.holder_kind, 'count', h.n) ORDER BY h.kind, h.holder_kind), '[]')
              FROM (SELECT s.kind, s.holder_kind, count(*) AS n FROM s WHERE NOT s.shown GROUP BY 1, 2) h);
END$$;

-- ---- Did the grant behind a see link end
-- The Grant's id when the newest mark of (x, grp) written by source src is not dropped and its Grant has ended, or is revoked or expired;
-- else NULL. Judged as the caller: a fact it may not read is not read here.
CREATE FUNCTION core_sight_gone(x uuid, grp uuid, src text) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE c boolean; cg boolean; res text[]; b jsonb; g uuid; gone boolean;
BEGIN
  IF x IS NULL OR grp IS NULL OR src IS NULL THEN RETURN NULL; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  IF src = 'grant-sight' AND public.core_rights_read_rows() THEN    -- the newest of the writers' newest marks, if the caller may read it
    IF NOT (c OR NOT public.core_fact_change_only(src, '{}'::jsonb, res)) THEN RETURN NULL; END IF;
    SELECT m.grant_id, m.dropped INTO g, gone FROM public.sight_mark m
     WHERE m.node = x AND m.grp = core_sight_gone.grp AND m.src = core_sight_gone.src ORDER BY m.at DESC, m.fact DESC LIMIT 1;
    IF NOT FOUND AND EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = src AND f.source = src
                               AND f.body->>'group' = grp::text) THEN
      RAISE LOG 'rights in force: a hole in sight_mark on %', x;   -- counted in the server's log; this record is read from its facts, below
    ELSIF g IS NULL OR gone THEN RETURN NULL;
    END IF;
  END IF;
  IF g IS NULL THEN
    SELECT f.body INTO b FROM public.fact f
     WHERE f.node = x AND f.body->>'kind' = src AND f.source = src AND f.body->>'group' = grp::text
       AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
     ORDER BY f.at DESC, f.id DESC LIMIT 1;
    IF b IS NULL OR b ? 'dropped' OR jsonb_typeof(b->'grant') IS DISTINCT FROM 'string'
       OR b->>'grant' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
    g := (b->>'grant')::uuid;
  END IF;
  SELECT a.chg INTO cg FROM public.core_access(ARRAY[g]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g)
     OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = g AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')
                AND (cg OR NOT public.core_fact_change_only(r.source, r.body, res))) THEN
    RETURN g;
  END IF;
  RETURN NULL;
END$$;


-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int),
  core_grant_hidden(uuid, boolean, boolean),
  core_sight_gone(uuid, uuid, text)
 TO core_app;
