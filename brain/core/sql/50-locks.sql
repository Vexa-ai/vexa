-- core/sql/50-locks.sql · C3b: one order for the brain-wide locks. A `member` write locks 7001 and an `in` write 7005 (04-closure.sql),
-- a grant on a node with `in` contents locks 7005 shared (cgrant_keep), a landing 7110 (b2_land), each in the trigger of its write: after
-- locks on nodes and search buckets, in the order of the writes. Two writes with no node in common then waited on each other in a
-- circle (§ 2 C, § 2 D, § 6 D and § 8 C2 of the shake). A transaction that writes links calls core_kind_locks first: it locks them in
-- one order, ascending key, before any other lock. Each trigger keeps its own: a lock the transaction already has is taken again at once.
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
