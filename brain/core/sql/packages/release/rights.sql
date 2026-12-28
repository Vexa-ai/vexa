-- The change rights a release gives on its package's records, written down as it gives them: one row for each place, package, record,
-- holder and kind, with the number of the link it wrote (link.seq). The next release of that package at that place takes what stands in the
-- rows and it no longer gives, by that number, and the package's end takes all of them. A right given by hand never stands here, nor one
-- ended and given again by hand, which has a number of its own, nor one given by hand while the release's link stood: the API then calls
-- core_release_right_hand. No login reads or writes the rows but through these functions; an erase takes their rows (erase/erase.sql).
SET ROLE core_owner;

CREATE TABLE release_right (
  scope   uuid NOT NULL,                  -- the place the release is in force at
  package text NOT NULL,
  node    uuid NOT NULL,                  -- no key to node: the erase takes a deleted record's rows out itself
  holder  uuid NOT NULL,
  kind    smallint NOT NULL,
  link    bigint NOT NULL,
  PRIMARY KEY (scope, package, node, holder, kind));
CREATE INDEX release_right_node ON release_right (node);
CREATE INDEX release_right_holder ON release_right (holder);
ALTER TABLE release_right ENABLE ROW LEVEL SECURITY;
ALTER TABLE release_right FORCE ROW LEVEL SECURITY;

-- [{"src", "dst", "kind"}]: the change rights a release of pkg gave at this place that still stand by the number written, and that recs no
-- longer give on that record, whether it stays, ends or comes back; recs empty: the package ends. A right stays where no other change right
-- than this package's stands on the record, since every record keeps somebody who may change it.
CREATE FUNCTION core_release_ungiven(pkg text, recs public.core_release_record[]) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('src', g.holder, 'dst', g.node, 'kind', g.kind) ORDER BY g.node, g.holder), '[]')
    FROM public.release_right g JOIN public.link l ON l.src = g.holder AND l.dst = g.node AND l.kind = g.kind AND l.seq = g.link
   WHERE g.scope = public.core_place_now() AND g.package = pkg
     AND EXISTS (SELECT 1 FROM public.link o WHERE o.dst = g.node AND o.kind = 3 AND o.until IS NULL     -- a record's last change right stays
                    AND NOT EXISTS (SELECT 1 FROM public.release_right m WHERE (m.scope, m.package, m.node, m.holder, m.kind, m.link) = (g.scope, g.package, o.dst, o.src, o.kind, o.seq)))
     AND NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.grants) x
                      WHERE r.id = g.node AND x->>'holder' = g.holder::text AND (x->>'kind')::smallint = g.kind) $$;

-- After a release is written: a row for each change right it gave, by the links its writer wrote in this transaction after s0 (a number
-- drawn as the write began, so a right given by hand before it, or by another transaction meanwhile, is not one); then the rows whose link
-- no longer stands by its number go.
CREATE FUNCTION core_release_rights_put(pkg text, recs public.core_release_record[], s0 bigint) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.release_right (scope, package, node, holder, kind, link)
  SELECT DISTINCT public.core_place_now(), pkg, l.dst, l.src, l.kind, l.seq
    FROM unnest(recs) r CROSS JOIN LATERAL jsonb_array_elements(r.grants) x
    JOIN public.link l ON l.dst = r.id AND l.src::text = x->>'holder' AND l.kind = (x->>'kind')::smallint
   WHERE l.kind = 3 AND l.seq > s0 AND l.by = public.core_caller() AND l.at = now()
  ON CONFLICT ON CONSTRAINT release_right_pkey DO UPDATE SET link = excluded.link;
  DELETE FROM public.release_right r WHERE r.scope = public.core_place_now() AND r.package = pkg
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.holder AND l.dst = r.node AND l.kind = r.kind AND l.seq = r.link);
$$;

-- A change right given by hand where the same link a release wrote stands already is the hand's from then on: the release's rows for it go,
-- so that no later release takes it back. Only one who may change the record does this, as giving the right asks. -> whether a row went
CREATE FUNCTION core_release_right_hand(h uuid, n uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_may_change(n) THEN RETURN false; END IF;
  DELETE FROM public.release_right r WHERE r.holder = h AND r.node = n AND r.kind = 3;
  RETURN FOUND;
END$$;
GRANT EXECUTE ON FUNCTION core_release_right_hand(uuid, uuid) TO core_app;
