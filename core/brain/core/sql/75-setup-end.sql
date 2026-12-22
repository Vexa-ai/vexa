-- core/sql/75-setup-end.sql · schema step 76, NODATA (security): ending a setup landed on "all", and bringing it back, is the
-- operator's act, as landing it is. Ending such a setup takes its declarations away from everyone (what brain-api serves, what a new
-- account starts with, 64-declarations.sql) and undoing the end copies them again from what is filed in the setup at that moment, so
-- both change what the operator landed. core_end and core_unend ask for change on the node, which is not the operator's right: a
-- member of the operator's group holds change without having stepped up (step 72).
-- Two functions are re-bodied, with the same signatures and grants; no table, column, index, trigger or row changes:
--   b2_decl_end        the trigger on node_end every end and every undo passes through, whoever wrote it: for the setup "all"'s
--                      landing names, only core_is_operator(caller) goes on; anyone else is refused (42501) and the whole act with it
--   core_end_cascade   the worker's cascade down owner links has no person behind it, so it leaves such a setup alone, ended or not.
--                      Its entry stays queued, as a held node's does (58-restrict.sql), and is read again once a newer version landed
-- Unchanged: an older version of a setup (the landing names the newer one), a setup landed on a group (it declares nothing, 64), and
-- every other node.
SET ROLE core_owner;

-- n is the setup a landing on "all" names now
CREATE FUNCTION b2_landed_all(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.name FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = n
$$;
REVOKE ALL ON FUNCTION b2_landed_all(uuid) FROM PUBLIC;

-- an end removes the landed setup's declarations and an undo copies them again (64), for the operator only.
CREATE OR REPLACE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  nm := public.b2_landed_all(n);
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on «all»: only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
    RETURN NULL;
  END IF;
  IF nm IS NOT NULL THEN
    PERFORM pg_advisory_xact_lock(7110);
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;

-- as of 58-restrict.sql, with one more condition on which queued nodes are taken
CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken (C9)
                 AND public.b2_landed_all(c.node) IS NULL                  -- nor the setup "all"'s landing names: the operator's act (step 76)
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;
