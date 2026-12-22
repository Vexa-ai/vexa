-- deploy/migrations/13.sql · step 12 -> 13: the core installs and upgrades without a superuser (spikes/o3-managed-pg, re-cut from its
-- "step 11"), and the PostgreSQL 17 plan fix. core/sql changed in 01-roles (the installing role is granted core_owner and core_app,
-- SET TRUE, INHERIT FALSE: every file SETs ROLE explicitly), 07-record (the two record functions are given to core_rec under grants
-- that last one transaction), 17-stream / 19-fact-tx (pg_read_all_stats no longer granted and taken back) and 11-cgrant
-- (cgrant_keep's "does this node hold content" as a range on dst: a cached plan seq-scanned link_other per content-less node on
-- PostgreSQL 17; core/tests/14_plan_skew.py). For an existing database: the migrating role's membership and the new cgrant_keep.
-- Limit: a migrate by a role that is not a superuser must run to the latest step in one go; a database left between steps 2 and 5
-- that way can miss stream events (step 2 then skips the stats grant). Production installs fresh at the final step.
-- from_sql: 9657262dc2272f4c
-- compat_min: 12
GRANT core_owner, core_app TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;

SET ROLE core_owner;
CREATE OR REPLACE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;
RESET ROLE;
