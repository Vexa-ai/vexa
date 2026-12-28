-- What an erase leaves behind: who takes the maker's place on a record that stays, and the records nobody may change for good
-- any more, which the health report counts.
SET ROLE core_owner;

-- The maker's place on a record gives rights nobody else has: to end what the maker gave, and to put a setup in force on it. When the maker was
-- erased the place goes to the living person who had a lasting right to change the record of their own before the erase, the longest held.
-- When nobody had, the place stays with the maker's tombstone, and whoever may still change the record ends what the maker gave.
CREATE FUNCTION core_creator_heir(n uuid, gone uuid[]) RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- plpgsql: node_now is made later in the load (records/life.sql)
  RETURN (SELECT l.src FROM public.link l JOIN public.node_now h ON h.node = l.src             -- the kind as the head holds it
   WHERE l.dst = n AND l.kind = 3 AND l.until IS NULL AND h.kind = 'Person' AND l.src <> ALL (gone)
     AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)
     AND NOT public.core_erased(l.src)
   ORDER BY l.seq LIMIT 1);
END$$;
CREATE FUNCTION core_creator_pass(gone uuid[]) RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH moved AS (UPDATE public.core_creator c SET holder = h.heir
                   FROM (SELECT c2.node, public.core_creator_heir(c2.node, gone) AS heir FROM public.core_creator c2
                          WHERE c2.holder = ANY (gone) AND c2.node <> c2.holder) h
                  WHERE c.node = h.node AND h.heir IS NOT NULL RETURNING 1)
  SELECT count(*) FROM moved $$;

-- Records whose maker was erased and still has the place while somebody could take it on: a number for the report.
CREATE FUNCTION core_creator_count() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_creator c WHERE c.node <> c.holder
     AND (NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
          OR public.core_erased(c.holder))
     AND public.core_creator_heir(c.node, ARRAY[c.holder]) IS NOT NULL $$;

-- Whether somebody may still change record n for good, on it or on a collection it is in: "all", a living identity that was not erased, or a
-- group with such a member.
CREATE FUNCTION core_changed_by_someone(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link c WHERE c.kind = 3 AND c.until IS NULL
                    AND c.dst = ANY (ARRAY(SELECT n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = n AND a.kind = 5))
                    AND NOT public.core_keeps_place(c.src, c.dst)
                    AND (c.src = '00000000-0000-0000-0000-000000000001'
                         OR EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = c.src AND m.kind = 1 AND NOT public.core_keeps_place(m.node)
                                       AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = m.node)
                                       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = m.node)
                                       AND NOT public.core_erased(m.node))
                         OR (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = c.src)
                             AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = c.src)
                             AND NOT public.core_erased(c.src)))) $$;

-- Whether record n is one an erase left that nobody may change for good: its maker's place is a tombstone's, or no lasting right to change
-- it is left but a tombstone's, and nobody may change it.
CREATE FUNCTION core_erase_locked(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder <> n
                    AND public.core_erased(c.holder))
          OR (EXISTS (SELECT 1 FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase')
              AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = n AND c.kind = 3 AND c.until IS NULL AND NOT public.core_keeps_place(c.src, c.dst)
                                 AND NOT public.core_erased(c.src))))
     AND NOT public.core_erased(n)
     AND NOT public.core_changed_by_someone(n) $$;

-- Records an erase left that nobody may change for good: still read by whom they were, changed by nobody: those whose maker is a tombstone,
-- those a tombstone still holds a right to change on, and, once anyone was erased, those with no lasting right to change left on them.
-- locked counts them; timed, those of them nobody reads but by rights that end, so that no one reads them once the last runs out.
CREATE FUNCTION core_stranded() RETURNS TABLE (locked bigint, timed bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH gone AS (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase'),
       s AS (SELECT x.n FROM (SELECT l.dst AS n FROM public.link l JOIN gone g ON g.node = l.src WHERE l.kind = 3 AND l.dst <> l.src
                               UNION SELECT c.node FROM public.core_creator c JOIN gone g ON g.node = c.holder WHERE c.node <> c.holder
                               UNION SELECT o.id FROM public.node o WHERE EXISTS (SELECT 1 FROM gone)
                                        AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = o.id AND c.kind = 3 AND c.until IS NULL AND NOT public.core_keeps_place(c.src, c.dst)
                                                           AND c.src NOT IN (SELECT node FROM gone))) x
              WHERE x.n NOT IN (SELECT node FROM gone) AND NOT public.core_changed_by_someone(x.n))
  SELECT count(*), count(*) FILTER (WHERE
           EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until > now() AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5)))
           AND NOT EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until IS NULL AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5))))
    FROM s $$;
