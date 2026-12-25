-- The links of one record, in one order.
--
-- Each function works out the caller's side once, judges each node once, and then applies the walls' own rules (access/walls.sql) itself, row by
-- row: the answer is what the application would read through the walls, at the cost of the page, not of the caller's grants.
-- A link is listed when it is the caller's own, a live grant of its side, leads into a node it may change, or its other end is seen.
SET ROLE core_owner;

-- ---- Links, in one order: out before in, then the kind, then the other end's id. The API reads them through core_link_list; this one is the owner's
CREATE FUNCTION core_node_links(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int)
RETURNS TABLE (id uuid, kind smallint, dir text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        d text; ak smallint; ai uuid; ids uuid[]; ks smallint[]; vis uuid[]; chunk int; n int := 0; got int;
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  IF NOT public.core_may_see(x) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;            -- the cursor is past every out link
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst) INTO ids, ks
          FROM (SELECT l.dst, l.kind FROM public.link l
                 WHERE l.src = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src) INTO ids, ks
          FROM (SELECT l.src, l.kind FROM public.link l
                 WHERE l.dst = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      vis := public.core_may_see_any(ids);
      RETURN QUERY SELECT u.i, u.k, d FROM unnest(ids, ks) WITH ORDINALITY AS u(i, k, o)
        WHERE u.i IN (SELECT v.v FROM unnest(vis) AS v(v))
          AND (ek IS NULL OR (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb') THEN e.body::jsonb->>'kind' END
                              FROM public.node e WHERE e.id = u.i) = ANY (ek))
        ORDER BY u.o LIMIT lim - n;
      GET DIAGNOSTICS got = ROW_COUNT;
      n := n + got;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;

-- A landing on "all" is listed to whoever may read the setup, though nobody may read "all".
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
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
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

-- core_link_list's window for a node the caller may already see, its rights and side given.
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
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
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


-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_link_list(uuid, int, text[], text, smallint, uuid, int, boolean)
 TO core_app;
