-- deploy/migrations/60.sql · step 59 -> 60 (core/sql/27-filing.sql, core/sql/37-space-keys.sql): making a node at a group's key
-- (core_node_space_key) no longer re-checks every link its maker ever wrote. It drops the maker's own change on the node it just made,
-- and that delete ran link_sweep, one subtransaction per node the maker wrote a link on: 3 s for a maker of 5,000 links. The function
-- now names the node in core.key_made around that delete, and link_sweep skips it when the one losing change made the node, nothing is
-- in it and nobody else wrote a grant on it or a filing of it. Those checks hold whoever set core.key_made; every other delete sweeps
-- as before. What goes with the skip: the sweep a make ran by the way also ended links gone stale by the clock, which no write
-- decides (core_filing_check counts them, core_filing_repair ends them).
-- Function bodies only (same signatures, grants and owners); nothing is written (nodata). Code of step 56 on runs on it unchanged.
-- Undo: the step-59 bodies of both.
-- from_sql: 1dfe72c15a6c165a
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION public.link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid;
BEGIN
  IF current_setting('core.sweep', true) = '1' THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
  IF TG_OP = 'UPDATE' AND NOT (NEW.until IS NOT NULL AND NEW.until <= now()) THEN RETURN NULL; END IF;
  -- core_node_space_key drops the maker's own change on the node it just made (core.key_made names the node): no sweep, as nothing is
  -- lost but the route to that node, whose links the maker wrote as its creator (the sweep leaves those). core.key_made is only a
  -- hint; what is checked here makes the skip right whoever set it: the one losing change made the node, nothing is in it, and
  -- nobody else wrote a grant on it or a filing of it. Then this delete ends no route that a link anyone wrote stands on
  IF TG_OP = 'DELETE' AND OLD.kind = 3 AND current_setting('core.key_made', true) = OLD.dst::text
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind IN (2, 3) AND l.by <> OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = OLD.dst AND l.kind = 5 AND l.by <> OLD.src) THEN RETURN NULL; END IF;
  PERFORM public.core_sweep(OLD.src);
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION public.core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid;
BEGIN
  IF NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group writes a node in its key space' USING ERRCODE = '42501';
  END IF;
  SELECT f.node INTO a FROM public.fact f                    -- an alias in this key space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = space::text
     AND f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (27-filing.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;
