-- What         a collection goes into the next setup of its package without asking all that lies in it for its kinds again, and a filing of many
--              records takes its locks for the word index in one pass over them, whatever plan the connection kept
-- Rows         none is written, changed or deleted by the step; two functions are replaced
-- Access       nobody sees or changes anything they could not before
-- Way back     a new step with b2_in as it stood in 138.sql and search_in_add as it stood in 130.sql
-- from_sql: 57d77b01f3718d86
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record; closed text[] := '{}'; alone boolean := false;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT unnest(public.core_scopes(NEW.dst)));
  IF NOT public.core_kind_of_all(ext) THEN ext := array_remove(ext, '00000000-0000-0000-0000-000000000001'); END IF;     -- else everyone's kinds held for them before
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = NEW.dst AND h.kind = 'Setup') THEN
    alone := NOT EXISTS (SELECT 1 FROM (SELECT NEW.src AS id UNION SELECT NEW.dst UNION SELECT c.anc FROM public.closure c WHERE c.node = NEW.dst AND c.kind = 5) w
      WHERE NOT EXISTS (SELECT 1 FROM public.core_creator c JOIN public.core_creator s ON s.holder = c.holder WHERE c.node = w.id AND s.node = NEW.src)
         OR EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = w.id) OR EXISTS (SELECT 1 FROM public.closure g WHERE g.node = w.id AND g.kind = 1));
    IF NOT alone THEN closed := ARRAY(SELECT DISTINCT lk.kname FROM public.landed_kind lk WHERE lk.frozen); END IF;
  END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR (NOT alone AND n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5)) LOOP
    CONTINUE WHEN closed <> '{}' AND r.id <> NEW.src AND public.b2_json(r.body)->>'kind' = ANY (closed)
              AND NOT EXISTS (SELECT 1 FROM public.core_kind_rules(public.b2_json(r.body)->>'kind', r.id, NEW.dst) lk WHERE NOT lk.frozen);
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body), false, NEW.dst);   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || m.node::text) & 255) AS b
             FROM (SELECT a.node, array_agg(a.anc) AS ancs FROM added a WHERE a.kind = 5 GROUP BY a.node OFFSET 0) m, unnest(m.ancs) anc
            WHERE NOT public.core_made_here(m.node) ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT node, array_agg(DISTINCT anc) AS ancs FROM added WHERE kind = 5 GROUP BY node),
       n AS MATERIALIZED (SELECT d.node, d.ancs, b.seq, public.core_kept_terms(b.body, b.by) AS ts
                            FROM d, LATERAL (SELECT body, seq, by FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, n.node FROM n, unnest(n.ancs) AS x(anc), unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
