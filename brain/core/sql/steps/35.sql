-- deploy/migrations/35.sql · step 34 -> 35 (core/sql/46-links.sql): core_link_list, core_grant_set, core_grant_list and
-- core_grant_hidden added. 39's core_node_links untouched, so code of step 19..34 runs on it unchanged. No table, column, index or
-- policy. Undo: DROP FUNCTION the four.
-- from_sql: 6057a50f9d92468a
-- compat_min: 19
SET ROLE core_owner;

CREATE FUNCTION core_link_list(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; chx boolean; d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  SELECT a.chg INTO chx FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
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
CREATE FUNCTION core_grant_set(x uuid, via boolean, ended boolean)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, shown boolean,
               holder_kind text)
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
                WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END
      FROM public.link_grant l
     WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now());
END$$;
CREATE FUNCTION core_grant_list(x uuid, via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.dst, s.holder, s.kind, s.until, s.by, s.at, s.readable FROM public.core_grant_set(x, via, ended) s
   WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
   ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)
$$;
CREATE FUNCTION core_grant_hidden(x uuid, via boolean, ended boolean) RETURNS TABLE (kind smallint, holder_kind text, n bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.kind, s.holder_kind, count(*) FROM public.core_grant_set(x, via, ended) s WHERE NOT s.shown GROUP BY 1, 2 ORDER BY 1, 2
$$;
REVOKE ALL ON FUNCTION core_link_list(uuid, int, text[], text, smallint, uuid, int, boolean), core_grant_set(uuid, boolean, boolean),
    core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int), core_grant_hidden(uuid, boolean, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_link_list(uuid, int, text[], text, smallint, uuid, int, boolean),
    core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int), core_grant_hidden(uuid, boolean, boolean) TO core_app;
