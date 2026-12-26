-- What PostgreSQL knows of the size of each table decides how it reads it. It looks again by itself, about a minute after a large write; until
-- then a brain that was empty a moment ago is read as an empty one, and a search takes seconds.
SET ROLE core_owner;

-- Looks again at every table that more than doubled since the last look. Called at the end of what can write much at once: a release put in
-- force, and the queue of the search index. A table that somebody else is looking at is left to them.
CREATE FUNCTION core_statistics() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.oid::regclass::text FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relowner = 'core_owner'::regrole
              AND pg_relation_size(c.oid) > 2 * 8192::bigint * greatest(c.relpages, 25) ORDER BY 1 LOOP
    EXECUTE format('ANALYZE (SKIP_LOCKED) %s', t);
  END LOOP;
END$$;
