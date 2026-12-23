-- deploy/migrations/47.sql · step 46 -> 47 (core/sql/55-end.sql): undo (C10). Adds core_unend (core_app) and
-- node_end_back with its statement trigger on node_end; new bodies for node_end_keep (node.unend deletes the entry), core_node_end_rebuilt
-- (an undone end is no end); the trigger fact_node_end_i
-- made again on node.end and node.unend. Nothing is written by this step (nodata): no node is ended back until new code calls
-- core_unend. Additive: code of step 40 on runs on it unchanged. Undo: drop what it adds, the step 46 bodies and trigger.
-- from_sql: 661e0cb3fe89d87d
-- compat_min: 40
SET ROLE core_owner;

-- core_unend(n, reason): a caller who may change n brings it back (C10). Not ended: nothing written, NULL. The fact goes through
-- core_end_rec; node_end_keep deletes its node_end entry, and node_end_back queues what n owns for the cascade's revive.
CREATE FUNCTION core_unend(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE e public.node_end;
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an undo names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not bring back node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  SELECT * INTO e FROM public.node_end WHERE node = n;
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.unend', jsonb_build_object('reason', reason, 'undoes', e.fact, 'because', NULL));
END$$;
REVOKE ALL ON FUNCTION core_unend(uuid, text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_unend(uuid, text) TO core_app;

CREATE OR REPLACE FUNCTION node_end_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.node_end WHERE node = OLD.node AND fact = OLD.id; RETURN NULL; END IF;   -- erase deletes facts
  IF NEW.body->>'op' = 'node.unend' THEN                                 -- C10: the end it undoes leaves node_end
    DELETE FROM public.node_end WHERE node = NEW.node AND fact = (NEW.body->>'undoes')::bigint;
    RETURN NULL;
  END IF;
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
DROP TRIGGER fact_node_end_i ON fact;
CREATE TRIGGER fact_node_end_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend')) EXECUTE FUNCTION node_end_keep();

CREATE OR REPLACE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- C10: an undone end is no end
   ORDER BY f.node, f.id
$$;

-- C10 (decision 35): entries that leave node_end (an undo, an erase) queue the nodes each one owned (kind 6) in core_carry; the
-- cascade (57-link-life.sql) brings back each one ended for reason owner, and so on down the owner links
CREATE FUNCTION node_end_back() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT DISTINCT l.src FROM gone g, public.link l WHERE l.dst = g.node AND l.kind = 6
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_back AFTER DELETE ON node_end REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_end_back();
