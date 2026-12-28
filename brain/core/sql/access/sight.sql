-- Sight given through a permission. A person who permits a connection to act for them (a record of kind Grant) sees what the permission is
-- on: a see link from the person's own group, until the permission's own end, that names the permission (link.via). When the permission ends
-- sooner (its record is ended, or a fact says it is revoked or expired) the links that name it end in the same transaction, so no read ever
-- finds the sight without the permission; its record erased takes them too (the key of via). A link that names no permission is not touched.
SET ROLE core_owner;

-- The see links that name these permissions end, in the write that ends them: by the key of via, never by a sweep. -> how many ended
CREATE FUNCTION core_sight_end(permissions uuid[]) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n integer := 0; opened boolean;
BEGIN
  IF cardinality(permissions) > 0 THEN
    opened := public.core_sweep_begin();
    DELETE FROM public.link l WHERE l.via = ANY (permissions) AND l.kind = 2;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM public.core_sweep_end(opened);
  END IF;
  RETURN n;
END$$;
-- Its record ended (node_end): one statement for all the ends it writes.
CREATE FUNCTION permission_ended() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_sight_end(ARRAY(SELECT DISTINCT b.node FROM born b));
  RETURN NULL;
END$$;
CREATE TRIGGER permission_ended AFTER INSERT ON node_end REFERENCING NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION permission_ended();
-- A fact on it says revoked or expired: only such a fact runs it.
CREATE FUNCTION permission_revoked() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_sight_end(ARRAY[NEW.node]);
  RETURN NULL;
END$$;
CREATE TRIGGER permission_revoked AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.body->>'kind' = 'grant' AND NEW.body->>'state' IN ('revoked', 'expired')) EXECUTE FUNCTION permission_revoked();

-- Condition 1, as the carry checks it (sql/carry): permissions that are over while a see link that names them still stands. 0 always.
CREATE FUNCTION core_sight_left() RETURNS TABLE (permission uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT l.via FROM public.link_grant l
   WHERE l.via IS NOT NULL AND l.kind = 2 AND (l.until IS NULL OR l.until > now())                 -- one whose time is up gives no sight
     AND (EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.via)
          OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = l.via AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')))
$$;
