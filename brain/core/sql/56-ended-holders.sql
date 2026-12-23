-- core/sql/56-ended-holders.sql · schema step 44: an ended caller has no rights (C16; SR1 R11). The caller's own grants, the grants
-- of every group it is a member of, and those of "all" stop at its end and come back with its undo (C10). No link is deleted: the
-- end fact alone decides (SR2 M13). An ended group keeps granting to its members (index decision 11): only the caller's own end is
-- read here. Ending a node still denies nothing to anyone else.
SET ROLE core_owner;
-- true when this transaction's caller is an ended node; read as the owner, so node_end's wall does not apply. It answers about the
-- caller only. The walls below read it as the caller, so core_app may call it.
-- plpgsql, not sql: an sql body with SET is not cached between calls (07_speed).
CREATE FUNCTION core_caller_ended() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = nullif(current_setting('core.caller', true), '')::uuid);
END$$;
REVOKE ALL ON FUNCTION core_caller_ended() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_caller_ended() TO core_app;
-- the caller's own change on x, its end aside: core_may_change's answer read from links alone, as core_filing_stale reads it. The
-- sweep reads it as X, so the grants an ended X gave stay (O1); core_writer_kept reads it for the public read path (O2). It answers
-- about the caller only. COALESCE(a.src, a.src) is 05-access.sql's pin, kept as in the body it copies (27-filing.sql:65).
CREATE FUNCTION core_may_change_kept(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT nullif(current_setting('core.caller', true), '')::uuid
                             UNION ALL SELECT c.anc FROM public.closure c
                                        WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1
                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;
REVOKE ALL ON FUNCTION core_may_change_kept(uuid) FROM PUBLIC;
-- the caller has change on group g or is a member of it, its end aside: the public read's writer check (server.py by_owner and
-- owner_bytes), so a writer's end does not unpublish what it wrote, whichever arm granted (O2). Read as the owner: no wall decides
-- it. Every other writer check in the API reads through the walls, where an ended caller has nothing.
CREATE FUNCTION core_writer_kept(g uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_kept(g)
      OR EXISTS (SELECT 1 FROM public.closure c
                  WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1 AND c.anc = g)
$$;
REVOKE ALL ON FUNCTION core_writer_kept(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_writer_kept(uuid) TO core_app;
-- an ended caller reads nothing, its own memberships, links and created nodes included (C16, read 1). The other arms of these
-- walls already read link_grant under grant_mine, empty once the caller has ended; the own arms (closure_see node = caller,
-- link_see src = caller, link_see's creator arm, creator_mine) get the guard here, read once per query as a subquery, as the
-- walls read core_groups. Here and not in 08-walls.sql or 27-filing.sql: a policy names its functions when it is made.
DO $do$
DECLARE r record; q text;
BEGIN
  FOR r IN SELECT * FROM (VALUES ('closure', 'closure_see'), ('link', 'link_see'), ('core_creator', 'creator_mine')) v(t, p) LOOP
    SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = r.t AND policyname = r.p;
    EXECUTE format('DROP POLICY %I ON %I', r.p, r.t);
    EXECUTE format('CREATE POLICY %I ON %I FOR SELECT USING ((%s) AND NOT (SELECT public.core_caller_ended()))', r.p, r.t, q);
  END LOOP;
END$do$;
-- the operator and the worker are never ended: an ended one could not act, so nothing could undo it (C16). Every end is this one
-- fact shape (core_end_rec writes it for core_end, the cascade and erase), so one check covers every writer.
CREATE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_end_kept BEFORE INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND NEW.body->>'op' = 'node.end') EXECUTE FUNCTION fact_end_kept();
-- verify: an ended node that a core read still answers for (SR1's check, access census E1). Zero on a sound store.
CREATE FUNCTION core_ended_holder_check() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  FOR r IN SELECT DISTINCT ON (e.node) e.node AS h, a.dst AS t FROM public.node_end e, public.link a
            WHERE a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
              AND (a.src = e.node OR a.src IN (SELECT c.anc FROM public.closure c WHERE c.node = e.node AND c.kind = 1))
            ORDER BY e.node, a.dst LOOP
    PERFORM set_config('core.caller', r.h::text, true);
    IF public.core_may_see(r.t) OR cardinality(public.core_groups()) > 0 THEN n := n + 1; END IF;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN n;
END$$;
REVOKE ALL ON FUNCTION core_ended_holder_check() FROM PUBLIC;
-- the list beside it (O1): live grants an ended identity gave. They stay in force on nodes their owners control, as an ended
-- group's do (decision 11); the owner can revoke them, or C7's cascade can end the nodes. Not a fault, so not a core_*check:
-- verify_report lists their count on its own line, and deploy/bin/verify prints it without failing.
CREATE FUNCTION core_ended_grants() RETURNS TABLE (gave uuid, holder uuid, target uuid, kind int) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.by, a.src, a.dst, a.kind FROM public.link a
   WHERE a.kind BETWEEN 2 AND 3 AND a.src <> a.dst AND (a.until IS NULL OR a.until > now())
     AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = a.by)
$$;
REVOKE ALL ON FUNCTION core_ended_grants() FROM PUBLIC;
-- 28-verify.sql's verify_report, its body plus the last two lines
CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on, step 13): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault (C16, O1): live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
END$$;
