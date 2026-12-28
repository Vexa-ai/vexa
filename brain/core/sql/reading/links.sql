-- Links read two ways: as the facts alone tell them (the owner's audit of decision 6), and one record's links in one order, as the walls
-- would show them to the caller (access/walls.sql), at the cost of the page.
SET ROLE core_owner;

-- ---- The links as the facts tell them: one pass over the half-records grouped by pair number (uuid has no max(): array_agg picks the ends)

CREATE VIEW link_events AS      -- one pass over the half-records, grouped by pair number
  SELECT (body->>'lid')::bigint AS lid, max(body->>'op') AS op, max((body->>'kind')::smallint) AS kind,
         (array_agg(node) FILTER (WHERE body->>'side' = 'src'))[1] AS src, (array_agg(node) FILTER (WHERE body->>'side' = 'dst'))[1] AS dst,
         max((body->>'until')::timestamptz) AS until, (array_agg("by"))[1] AS "by", max(at) AS at
  FROM fact WHERE source = 'core' AND body ? 'lid' GROUP BY 1;
CREATE VIEW link_replayed AS    -- per link: its latest event says whether it exists and its end time; its latest add says who added it and when
  SELECT src, dst, kind, until, "by", at FROM (
    SELECT src, dst, kind,
           (array_agg(until ORDER BY lid DESC))[1] AS until, (array_agg(op ORDER BY lid DESC))[1] AS last_op,
           (array_agg("by" ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS "by",
           (array_agg(at ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS at
    FROM link_events GROUP BY src, kind, dst) e
  WHERE last_op <> 'link.remove';
CREATE VIEW link_replay_diff AS
  (SELECT 'in link, not in replay' AS what, * FROM (SELECT src, dst, kind, until, by, at FROM link EXCEPT SELECT * FROM link_replayed) a)
  UNION ALL
  (SELECT 'in replay, not in link', * FROM (SELECT * FROM link_replayed EXCEPT SELECT src, dst, kind, until, by, at FROM link) b);

-- A link is listed when it is the caller's own, a live grant of its side, leads into a node it may change, or its other end is seen.
-- ---- Links, in one order: out before in, then the kind, then the other end's id
-- A landing on "all" is listed to whoever may read the setup, though nobody may read "all".
CREATE FUNCTION core_link_list(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; chx boolean;
BEGIN
  IF me IS NULL OR x IS NULL THEN RETURN; END IF;
  SELECT a.chg INTO chx FROM public.core_access(ARRAY[x]) a;      -- a node the caller may not see lists nothing
  IF NOT FOUND THEN RETURN; END IF;
  RETURN QUERY SELECT * FROM public.core_link_win(x, chx, me, public.core_side(me),
                                                  lk, ek, la_dir, la_kind, la_id, lim, ended);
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
                      OR (v.k = 110 AND d = 'in' AND v.i = public.core_all()))   -- (e) landed on "all"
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
