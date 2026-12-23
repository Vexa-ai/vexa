-- core/sql/39-node-links.sql · schema step 28: core_node_links(x, lk, ek, la_dir, la_kind, la_id, lim), one window of a node's links,
-- costing the window, not the node (26 Nov 2026: node reads on a live deployment took ~1 s; a client reads links_limit=1 of every listed node).
-- Why: the node read listed its links as core_app, so the walls (08-walls link_see: both sides seen) judged EVERY link of the node,
-- and core_may_see_any then judged every other side again, before LIMIT kept one. On a node with ~2,000 links Postgres hashed all
-- of the caller's grants twice for the walls (the operator: 37,234 rows each; stand, Postgres 17, 4 CPUs) and checked 1,388
-- linked nodes: 50-86 ms for one link, every time, growing with the node's links and with the caller's grants.
-- What it answers: exactly the rows the read listed before, in its order (out before in, then kind, then the other side's id),
-- after the cursor (la_dir, la_kind, la_id; NULL = from the top), at most lim of them:
--   each link x -> y (dir out) or y -> x (dir in) of a kind >= 100 (= lk when lk is given), whose other side y the caller may see
--   (core_may_see's own condition, via core_may_see_any: the check the read applied), and, when ek is given, whose other side's
--   body.kind is one of ek. Nothing when there is no caller or the caller may not see x (the walls' "both sides" for kind >= 100).
-- How: the links of each direction are read in that order straight from their index (link pkey (src, kind, dst); link_back
-- (dst, kind, src)), a chunk at a time (2 x lim, at least 64, then x4 up to 20,000), and each chunk's other sides get one
-- core_may_see_any; it stops once lim rows are found. A window costs its own rows (plus the hidden ones between them), never the
-- caller's grants. No body is returned. Catalog only; no stored row. JIT off (as 38).
SET ROLE core_owner;

CREATE FUNCTION core_node_links(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int)
RETURNS TABLE (id uuid, kind smallint, dir text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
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
REVOKE ALL ON FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) TO core_app;
