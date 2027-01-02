-- Going along the links of a Node, page by page.
--
-- A link of the Brain itself is listed when the caller is told of it: core_link_seen in access/walls.sql says so of each. One that a Package named is listed when they see its
-- other end, or when it says that a Package is installed for «all», which nobody may read, and everybody has.
--
-- To a Node that many see, others tie theirs too. So only what may be listed is gone through and counted, and never all that is tied to it (own-links.sql): a page is
-- never short, nor slow, for what others did.
SET ROLE core_owner;

-- * The neighbours of a Node by one kind of link, or by all that Packages named.
CREATE FUNCTION core_links_of(node uuid, kind smallint, way text, after jsonb, most int)
RETURNS TABLE (id uuid, kind smallint, way text, until timestamptz, by uuid, at timestamptz, ended boolean, readable boolean, looked int, place jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.id, p.kind, p.way, p.until, p.by, p.at, p.ended, p.readable, p.looked, p.place FROM public.core_access(ARRAY[core_links_of.node]) x,
         public.core_links_page(ARRAY[x.id], ARRAY[x.may_change], core_links_of.kind, core_links_of.way, NULL, false, core_links_of.after, core_links_of.most) p $$;

-- The links of Nodes that the caller is known to see, a page of each, in one order: out before in, then by kind, then by the other end; and for each a last line with where
-- its next page begins. of_kinds: only where the other Node is of these Kinds. with_ended: the Rights that have run out, too. looked: how many links were gone through, of
-- those that the caller sees. All Nodes go together, a stretch of each at a time.
-- One plan for all (force_generic_plan): to make one takes longer than to read a page. The kinds stand as a span, from and to, so that the index reads no link of another kind.
CREATE FUNCTION core_links_page(nodes uuid[], may_change boolean[], only_kind smallint, only_way text, of_kinds text[], with_ended boolean, after jsonb, most int)
RETURNS TABLE (node uuid, id uuid, kind smallint, way text, until timestamptz, by uuid, at timestamptz, ended boolean, readable boolean, looked int, place jsonb)
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off
SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE look_most int := public.core_number('links_look_most')::int;
        kind_from smallint := coalesce(only_kind, 100); kind_to smallint := coalesce(only_kind, 32767);     -- 100 and more: those that Packages named
        stretch int := greatest(2 * most, 64);                     -- so that a page is mostly filled by the first
        keys uuid[] := public.core_search_keys(NULL, NULL); themselves uuid[] := keys || public.core_for_myself() || public.core_all_group(); own record; line record; j int;
        many int := cardinality(nodes); open int[] := ARRAY(SELECT generate_subscripts(nodes, 1)); going int[];
        in_full boolean[] := ARRAY(SELECT coalesce(m AND only_kind < 100, false) FROM unnest(may_change) WITH ORDINALITY u(m, nth) ORDER BY nth);      -- all that leads to a Node one may change is gone through
        through_own uuid[] := CASE WHEN only_way IS DISTINCT FROM 'out' THEN ARRAY(SELECT public.core_from_own(ARRAY(SELECT nodes[k] FROM unnest(open) k WHERE NOT in_full[k]), keys)) ELSE '{}' END;
        -- how far each has come
        inward boolean[] := array_fill(coalesce(after->>'way' = 'in', false), ARRAY[many]); past_kind int[] := array_fill(coalesce((after->>'kind')::int, -1), ARRAY[many]);
        past_id uuid[] := array_fill(coalesce((after->>'id')::uuid, '00000000-0000-0000-0000-000000000000'), ARRAY[many]);
        seen_so_far int[] := array_fill(0, ARRAY[many]); given int[] := seen_so_far; in_stretch int[];
BEGIN
  SELECT NULL::uuid[] AS into_nodes, NULL::smallint[] AS kinds, NULL::uuid[] AS ids INTO own;
  IF through_own <> '{}' THEN SELECT o.* INTO own FROM public.core_own_into(through_own, only_kind, keys, themselves, with_ended) o; END IF;
  WHILE cardinality(open) > 0 LOOP
    in_stretch := array_fill(0, ARRAY[many]);
    FOR line IN
      WITH here AS MATERIALIZED (
        SELECT k AS nth, nodes[k] AS x, in_full[k] AS in_full, nodes[k] = ANY (through_own) AS from_own, inward[k] AS inward, past_kind[k] AS past_kind, past_id[k] AS past_id,
               CASE WHEN inward[k] THEN past_kind[k] ELSE -1 END AS in_kind, CASE WHEN inward[k] THEN past_id[k] ELSE '00000000-0000-0000-0000-000000000000' END AS in_id
          FROM unnest(open) k),
      both_ways AS (
        SELECT h.nth, l.* FROM here h CROSS JOIN LATERAL (
          SELECT false AS inward, l.kind, l.src, l.dst AS other, l.until, l.by, l.at FROM public.link l
           WHERE l.src = h.x AND NOT h.inward AND only_way IS DISTINCT FROM 'in' AND (l.kind, l.dst) > (h.past_kind, h.past_id)
             AND l.kind BETWEEN kind_from AND kind_to AND (with_ended OR l.until IS NULL OR l.until > now())
             AND (l.dst = ANY (themselves) OR EXISTS (SELECT 1 FROM public.node o WHERE o.id = l.dst AND o.holders && keys))
           ORDER BY l.kind, l.dst LIMIT stretch) l
        UNION ALL
        SELECT h.nth, l.* FROM here h CROSS JOIN LATERAL (
          SELECT true, l.kind, l.src, l.src, l.until, l.by, l.at FROM public.link l
           WHERE l.dst = h.x AND NOT h.from_own AND only_way IS DISTINCT FROM 'out' AND (l.kind, l.src) > (h.in_kind, h.in_id)
             AND l.kind BETWEEN kind_from AND kind_to AND (with_ended OR l.until IS NULL OR l.until > now())
             AND (h.in_full OR l.src = ANY (themselves) OR EXISTS (SELECT 1 FROM public.node o WHERE o.id = l.src AND o.holders && keys))
           ORDER BY l.kind, l.src LIMIT stretch) l
        UNION ALL
        SELECT o.nth, l.* FROM (SELECT h.nth, h.x, t.kind, t.id, row_number() OVER (PARTITION BY h.nth ORDER BY t.kind, t.id) AS place
                                  FROM unnest(own.into_nodes, own.kinds, own.ids) t(node, kind, id) JOIN here h ON h.x = t.node AND h.from_own AND (t.kind, t.id) > (h.in_kind, h.in_id)) o
               CROSS JOIN LATERAL (SELECT true, k.kind, k.src, k.src, k.until, k.by, k.at FROM public.link k WHERE k.src = o.id AND k.kind = o.kind AND k.dst = o.x OFFSET 0) l
         WHERE o.place <= stretch),
      next AS MATERIALIZED (
        SELECT * FROM (SELECT b.*, row_number() OVER (PARTITION BY b.nth ORDER BY b.inward, b.kind, b.other) AS place FROM both_ways b) b WHERE b.place <= stretch)
      SELECT n.*, a.id IS NOT NULL AS readable, a.id IS NOT NULL AND e.ended IS NOT NULL AS other_ended,
             (n.kind < 100 OR a.id IS NOT NULL OR (public.core_means(n.kind) = 'package' AND n.inward AND n.src = public.core_all_group()))
             AND (of_kinds IS NULL OR coalesce(e.kind = ANY (of_kinds), false)) AS listed          -- kind < 100: core_link_seen is asked below, of the lines of this page alone
        FROM next n JOIN here h ON h.nth = n.nth LEFT JOIN public.core_access(ARRAY(SELECT DISTINCT next.other FROM next)) a ON a.id = n.other
             LEFT JOIN public.node e ON e.id = a.id
       ORDER BY n.nth, n.place
    LOOP
      j := line.nth;
      CONTINUE WHEN given[j] >= most;
      in_stretch[j] := in_stretch[j] + 1; seen_so_far[j] := seen_so_far[j] + 1;
      inward[j] := line.inward; past_kind[j] := line.kind; past_id[j] := line.other;
      IF line.listed AND (line.kind >= 100 OR public.core_link_seen(line.src, CASE WHEN line.inward THEN nodes[j] ELSE line.other END, line.kind)) THEN
        node := nodes[j]; id := line.other; kind := line.kind; way := CASE WHEN line.inward THEN 'in' ELSE 'out' END; until := line.until; "by" := line."by"; at := line.at;
        ended := line.other_ended; readable := line.readable; looked := NULL; place := NULL;
        RETURN NEXT;
        given[j] := given[j] + 1;
      END IF;
    END LOOP;
    going := '{}';
    FOREACH j IN ARRAY open LOOP
      IF given[j] < most AND in_stretch[j] = stretch AND seen_so_far[j] < look_most THEN going := going || j; CONTINUE; END IF;
      node := nodes[j]; id := NULL; kind := NULL; way := NULL; until := NULL; "by" := NULL; at := NULL; ended := NULL; readable := NULL; looked := seen_so_far[j];
      place := CASE WHEN given[j] >= most OR in_stretch[j] = stretch THEN                  -- else that was the last of them
                 jsonb_build_object('way', CASE WHEN inward[j] THEN 'in' ELSE 'out' END, 'kind', past_kind[j], 'id', past_id[j]) END;
      RETURN NEXT;
    END LOOP;
    open := going;
    stretch := least(stretch * 4, 5000);                     -- few statements for a long walk, and no more at once than each of them holds easily
  END LOOP;
END$$;
