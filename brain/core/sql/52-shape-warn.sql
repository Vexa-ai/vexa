-- core/sql/52-shape-warn.sql · schema step 40 · the warn record of a Kind/2 in warn mode (C14; b2_check and b2_link call b2_warn)
-- One record {op: 'shape.warn', setup, kind, what} on the node that missed, source 'core', written only when `what` differs
-- from the newest shape.warn for that setup on that node: a node edited a hundred times with one miss writes one record.
SET ROLE core_owner;

-- the record itself. core_rec writes it (fact_source_guard), so this only inserts, and only core_owner may call it
CREATE FUNCTION core_shape_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    VALUES (nid, jsonb_build_object('op', 'shape.warn', 'setup', setup, 'kind', k, 'what', to_jsonb(what)), 'core')
$$;

-- the newest warn is read here, as core_owner: core_rec may insert into fact, not read it (07-record.sql:47)
CREATE FUNCTION b2_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;
-- warns per setup and node, newest first: the read above, and whoever counts what a refuse would refuse
CREATE INDEX fact_shape_warn ON fact ((body->>'setup'), node, id) WHERE body->>'op' = 'shape.warn';
REVOKE EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]), b2_warn(uuid, uuid, text, text[]) FROM PUBLIC;
RESET ROLE;

-- core_shape_warn inserts `core` records, so core_rec owns it: the hand-over of 07-record.sql (L70-85), in its own block here
BEGIN;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_shape_warn(uuid, uuid, text, text[]) OWNER TO core_rec;
-- b2_warn runs as core_owner and calls it: its EXECUTE for core_owner is granted after the owner change, as core_rec (an owner change
-- moves the old owner's grants to the new owner)
SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;
