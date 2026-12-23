-- deploy/migrations/38.sql · step 37 -> 38 (core/sql/50-locks.sql): one function, core_kind_locks(kinds, grants), for core_app. No table,
-- column, index or policy is touched and nothing is stored, so code of step 19..37 runs on it unchanged. Undo: DROP FUNCTION.
-- from_sql: eacd0456fd1cef77
-- compat_min: 19
SET ROLE core_owner;

CREATE FUNCTION core_kind_locks(kinds smallint[], grants uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid;
BEGIN
  IF 1 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7001); END IF;
  IF 5 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7005);
  ELSE
    FOREACH g IN ARRAY coalesce(grants, '{}') LOOP           -- cgrant_keep's check, read the same way (a range: the index answers it)
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN g AND g AND m.kind = 5) THEN
        PERFORM pg_advisory_xact_lock_shared(7005); EXIT;
      END IF;
    END LOOP;
  END IF;
  IF 110 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;
GRANT EXECUTE ON FUNCTION core_kind_locks(smallint[], uuid[]) TO core_app;
