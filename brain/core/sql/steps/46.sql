-- deploy/migrations/46.sql · step 45 -> 46 (core/sql/58-restrict.sql; C9): kind 7, keeps. Adds core_restricted and node_end_restrict (a
-- trigger on node_end: an end of a node kept by a live kind-7 or 110 source is refused, and "all" and the operator are never ended);
-- core_end_cascade leaves kept nodes in core_carry; core_erase_self refuses the operator. link_life_add gains kind 7's target check,
-- link_rights lets a kind-7 end through on change on the target, and the link_add and link_del walls give kind 7 its own lines.
-- Structure only: nothing is stored. Code of step 40 on runs on it (its writes of kind 7 were refused before; nothing older calls the
-- new functions). Undo: none (forward-only).
-- from_sql: 73fe82ff2980056c
-- compat_min: 40
SET ROLE core_owner;
-- ---- core/sql/58-restrict.sql

-- the live sources keeping n: the source of a kind-7 or 110 link onto n that has no end (decision 25)
CREATE FUNCTION core_restricted(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT l.src), '{}') FROM public.link l
   WHERE l.dst = n AND l.kind IN (7, 110) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;
REVOKE ALL ON FUNCTION core_restricted(uuid) FROM PUBLIC;

-- 4b: an end refused as a whole, naming the sources the caller may see and counting the rest. db_fail answers 23514 as 409.
CREATE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[]; v uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: «all» and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''          -- an automation's identity on a node it created: the source
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN   -- of its own copy (C3)
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    v := public.core_may_see_any(h);                                -- 35-db-cpu.sql:30
    RAISE EXCEPTION 'node % is kept by % live source(s) through %: % (and % you may not see); end those links first',
      NEW.node, cardinality(h), (SELECT string_agg(DISTINCT CASE l.kind WHEN 7 THEN 'keeps' ELSE '110' END, ', ') FROM public.link l
                                  WHERE l.dst = NEW.node AND l.src = ANY (h) AND l.kind IN (7, 110)),
      v, cardinality(h) - coalesce(cardinality(v), 0) USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER node_end_restrict BEFORE INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION node_end_restrict();

-- 4c: the cascade skips held nodes. A held node's queue entry is never taken, so it stays in core_carry with its "lost" (decision 23);
-- a kind-7 link's removal queues the node again (end_due_link), and the next batch checks it.
CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken (C9)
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

-- 4d: erase refuses this brain's operator: "all" keeps a live operator (F8). A kind-7 link never refuses a self-erase (decision 37).
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

-- ---- link_life_add, as core/sql/06 has it last
CREATE OR REPLACE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT (public.core_may_see(NEW.dst) OR EXISTS (SELECT 1 FROM public.link g
       WHERE g.src = NEW.dst AND g.dst = NEW.src AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()))) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the owner is neither seen by the caller nor a holder of see or change on the dependent',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 7 AND NOT public.core_may_change(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -7-> %): kind 7 needs change on its target', public.core_caller(), NEW.src, NEW.dst
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- ---- link_rights: the body core/sql/33-bounded.sql has, one line changed where it stands (the same line there): kind 7's target
-- changer may end it too.
CREATE OR REPLACE FUNCTION public.link_rights()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$function$;

-- ---- core/sql/08-walls.sql: link_add and link_del rebuilt with C9's w_add and w_end
ALTER POLICY link_add ON link WITH CHECK ((((kind = ANY (ARRAY[1, 5])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 6) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 6, 7])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))));
ALTER POLICY link_del ON link USING ((((kind = ANY (ARRAY[1, 5])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) OR ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))) OR ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 7])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))));
