-- Who may see or change a record, and whether the permission behind a right is over.
--
-- Each function works out the caller's side once, judges each node once, and then applies the walls' own rules (access/walls.sql) itself, row by
-- row: the answer is what the application would read through the walls, at the cost of the page, not of the caller's grants.
-- A link is listed when it is the caller's own, a live grant of its side, leads into a node it may change, or its other end is seen.
SET ROLE core_owner;

-- ---- Grants
-- The grants on a node the caller may already see, from one pass with the caller's side given: the grants in (dst, holder, kind) order
-- after the cursor, at most lim, and the hidden ones counted by (kind, holder kind).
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

-- The page and the hidden count of core_grants_of for the caller, on a node it may see.
CREATE FUNCTION core_grant_list(x uuid, via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, holder_ended boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.* FROM (SELECT nullif(current_setting('core.caller', true), '')::uuid AS me) m,
         LATERAL public.core_grants_of(x, m.me, public.core_side(m.me), via, ended, a_dst, a_holder, a_kind, lim) o,
         LATERAL json_to_recordset(o.grants) t(dst uuid, holder uuid, kind smallint, until timestamptz, "by" uuid, at timestamptz,
                                               readable boolean, holder_ended boolean)
   WHERE public.core_may_see(x)
$$;

CREATE FUNCTION core_grant_hidden(x uuid, via boolean, ended boolean) RETURNS TABLE (kind smallint, holder_kind text, n bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.* FROM (SELECT nullif(current_setting('core.caller', true), '')::uuid AS me) m,
         LATERAL public.core_grants_of(x, m.me, public.core_side(m.me), via, ended, NULL, NULL, NULL, 0) o,
         LATERAL json_to_recordset(o.hidden) t(kind smallint, holder_kind text, count bigint)
   WHERE public.core_may_see(x)
$$;

-- ---- Did the Grant behind a see link end
-- The Grant a see link of grp on x was given through (link.via), when that Grant has ended (node_end); else NULL. A fact that says
-- revoked or expired ends the link itself, in its own transaction (access/sight.sql), so no history is read here.
-- The caller must see x; whether the Grant is over is judged whole, whoever asks.
CREATE FUNCTION core_sight_gone(x uuid, grp uuid) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE g uuid;
BEGIN
  IF x IS NULL OR grp IS NULL OR NOT public.core_may_see(x) THEN RETURN NULL; END IF;
  SELECT l.via INTO g FROM public.link l WHERE l.src = grp AND l.dst = x AND l.kind = 2;
  IF g IS NULL THEN RETURN NULL; END IF;
  RETURN CASE WHEN EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g) THEN g END;
END$$;


-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int),
  core_grant_hidden(uuid, boolean, boolean),
  core_sight_gone(uuid, uuid)
 TO core_app;
