-- core/sql/65-nodes-read.sql · schema step 55 (Speed P3, 10 Dec 2026): GET /v1/nodes?ids= reads its N nodes in one call that works
-- out the caller's side once and judges the N nodes together, instead of N node reads that each judge their node again and again.
-- Measured 10 Dec on a live deployment: inside one transaction a node still cost 4-5 statements, ~20-40 ms of database time, most of it access
-- checks: the read of one node judged that node for its head and facts (step 31), again in core_link_list, and twice more in core_grant_set (once
-- for core_grant_list, once for core_grant_hidden), each time looking up the caller's side afresh, and core_ended_at judged every
-- listed link's other side through node_end's wall. Here: core_access once for all N ids (both answers, one probe each), the caller's
-- side once, each node's grant set once, a link's end time read only where its other side is readable (node_end's wall shows an end
-- exactly where its node is seen, and readable is that node seen). The same answers in the same order and the same JSON as NODE_ONE's
-- columns; meter and filed_in stay plain reads as core_app in the calling statement. Catalog only: no table, column, index or policy;
-- nothing stored.
SET ROLE core_owner;

-- core_link_win(x, chx, me, g, ...): core_link_list's window (46-links.sql) for a node x the caller already may see, its change on x
-- (chx) and the caller's side (me, g) given. The body is core_link_list's after its own access answer and side. Internal.
CREATE FUNCTION core_link_win(x uuid, chx boolean, me uuid, g uuid[], lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END)))   -- (d)
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;
REVOKE ALL ON FUNCTION core_link_win(uuid, boolean, uuid, uuid[], int, text[], text, smallint, uuid, int, boolean) FROM PUBLIC;

-- core_grants_of(x, me, g, ...): what core_grant_list lists and core_grant_hidden counts for a node x the caller already may see, from
-- ONE pass of core_grant_set's body (46-links.sql) with the caller's side given: both answers as the JSON the node read builds of
-- them (NODE_REST: grants in (dst, holder, kind) order after the cursor, at most lim; hidden counts by (kind, holder_kind)). Internal.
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
REVOKE ALL ON FUNCTION core_grants_of(uuid, uuid, uuid[], boolean, boolean, uuid, uuid, smallint, int) FROM PUBLIC;

-- core_nodes_read(ids, ...): for each of ids the caller may see (core_access, all at once), what the node read's first statement
-- answers of it (NODE_ONE): the head and the newest facts (as step 31 reads them), the links window as its JSON (core_link_list as
-- NODE_LINKS_WINDOW builds it, `ended` on a link whose other side is readable and has an end), grants and hidden grants
-- (core_grant_list, core_grant_hidden) and the node's own end time (core_ended_at: the caller sees x, so node_end's wall shows its
-- end). One answer per seen id, in no set order; an id not seen or NULL: none; a repeated id: one. The node read's other
-- parameters, the same for every id. Granted to core_app.
CREATE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- C16, as core_access
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- step 89 (17 Dec 2026): step 69's kind probe, per node. With kinds, when the node has fewer than 256 facts of them
           -- (counted in fact_kind_newest (node, kind, at, id), at most 256 entries read), those facts are read from that index and
           -- sorted by id: the same answer. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so a
           -- kind the node has few or none of read every fact of the node. With 256 or more, or no kinds, the walk as before.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds)
                                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, k.body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;
REVOKE ALL ON FUNCTION core_nodes_read(uuid[], bigint, text[], int, int, text[], text, smallint, uuid, int, boolean, boolean, boolean, uuid, uuid, smallint, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_nodes_read(uuid[], bigint, text[], int, int, text[], text, smallint, uuid, int, boolean, boolean, boolean, uuid, uuid, smallint, int) TO core_app;

-- core_nodes_far(nodes, far, cap, kinds, scan): step 31's read of a node's far nodes (each listed link's other side, with its last
-- fact) for many nodes in one call: each (node, far node) pair of the two arrays answered as step 31 answers it for that node: a far
-- node the caller may see, its body NULL once that node's running total of far bodies (in id order) passes cap, its last_fact only
-- with a body. Each distinct far node judged once (core_access) and its last fact read once, whichever nodes list it. Ordered by
-- node, then far node id. Granted to core_app.
CREATE FUNCTION core_nodes_far(nodes uuid[], far uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (node uuid, id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nodes IS NULL OR far IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (SELECT DISTINCT u.nd, u.e FROM unnest(nodes, far) AS u(nd, e) WHERE u.nd IS NOT NULL AND u.e IS NOT NULL),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT p.e FROM p)) a),
    e AS MATERIALIZED (
      SELECT p.nd, n.id, CASE WHEN sum(octet_length(n.body)) OVER (PARTITION BY p.nd ORDER BY n.id) <= cap THEN n.body END AS body,
             n.rev, n.by, n.at, v.chg
        FROM p JOIN v ON v.id = p.e JOIN public.node n ON n.id = v.id),
    l AS MATERIALIZED (
      SELECT k.id, lf.f FROM (SELECT DISTINCT e.id, e.chg FROM e WHERE e.body IS NOT NULL) k CROSS JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = k.id AND (k.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf)
    SELECT e.nd, e.id, e.body, e.rev, e.by, e.at, CASE WHEN e.body IS NOT NULL THEN l.f END,
           CASE WHEN e.body IS NOT NULL THEN octet_length(l.f::text) END
      FROM e LEFT JOIN l ON l.id = e.id
     ORDER BY e.nd, e.id;
END$$;
REVOKE ALL ON FUNCTION core_nodes_far(uuid[], uuid[], bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_nodes_far(uuid[], uuid[], bigint, text[], int) TO core_app;
