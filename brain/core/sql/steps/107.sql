-- deploy/migrations/107.sql . step 106 -> 107 (core/sql/70-order-index.sql, 19 Dec 2026), **NODATA**: security.
-- core_order_type and core_order_fields read the Type at the operator's key
-- type:<name> whoever wrote it, so a person with change on a Type node could choose which fields of its kind the order index keeps
-- (ordering and load only: order_idx is owner only and every find still judges access). Now:
--   core_order_named(n, r)  new, internal (no grant): the name-at-key check core_order_type made before, whoever wrote it.
--   core_order_type(n, r)   that name only while node n's current revision was written by core_operator() itself (node.by, one
--                           fixed identity; not a member of its group, not an automation identity); so core_order_fields,
--                           core_order_field (find) and core_order_fill read no field of a Type another wrote, and its kind is read
--                           as before (no index).
--   order_idx_node          any write of a node at a type:<name> key drops that kind (core_order_drop), whatever it changed: a write
--                           by another turns them into its writer, and the operator's next write starts the kind anew.
-- No table, column, index or trigger is made or dropped; no grant is added (core_order_named gets none); nothing stored is written at
-- step time. Access to any record is as before: these functions decide which candidates find reads, and every find still
-- judges each candidate's access. The code of step 56 on calls none of them.
-- Undo: DROP FUNCTION core_order_named after CREATE OR REPLACE of core_order_type and order_idx_node as step 106 had them.
-- from_sql: ec7e7f2cbe52e77e
-- compat_min: 56
SET ROLE core_owner;

CREATE FUNCTION core_order_named(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

CREATE OR REPLACE FUNCTION core_order_type(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_order_named(n, r) WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = n AND x.by = public.core_operator())
$$;

CREATE OR REPLACE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[];
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    k0 := public.core_order_kind(public.b2_json(OLD.body));
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.order_idx WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_named(NEW.id, r);
  IF TG_OP = 'UPDATE' THEN o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o); END IF;
  IF tn IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn]); END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF TG_OP = 'UPDATE' THEN DELETE FROM public.order_idx WHERE node = NEW.id; END IF;
  IF k IS NOT NULL AND EXISTS (SELECT 1 FROM public.order_fill f WHERE f.kind = k) THEN
    fs := public.core_order_fields(k);
    IF cardinality(fs) > 0 THEN
      INSERT INTO public.order_idx (node, field, kind, seq, e, s, x) SELECT * FROM public.core_order_rows(NEW.id, NEW.seq, NEW.body, r, k, fs)
        ON CONFLICT DO NOTHING;
    END IF;
  END IF;
  RETURN NULL;
END$$;

REVOKE ALL ON FUNCTION core_order_named(uuid, jsonb) FROM PUBLIC;
