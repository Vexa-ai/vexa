-- deploy/migrations/53.sql · step 52 -> 53 (core/sql/63-operator-group.sql): operator rights
-- belong to the operator's group, shared equally by its members. The functions of 63 are created or replaced in place (same
-- signatures and grants) and one trigger is added. No link is written and nothing is refused: while the operator's group has no live Person
-- at any depth (a brain of step 52 with an empty group), core_operator() alone counts as the operator, as before. Where
-- the group's one member is another group that holds the operator, the operator is a member at depth 2, so the step passes,
-- and the never-empty rule counts that group's people.
-- Code of step 49 on runs on it (no signature is changed); its own checks on core_operator() in brain-api stay true for that id
-- while it is a member. Undo: the previous image; the functions back to their 25/26/32/33/34/44/56/61 bodies; DROP TRIGGER
-- link_operator_last, link_operator_last_d; DROP FUNCTION link_operator_gone.
-- from_sql: 1eefc642babf2527
-- compat_min: 49
-- core/sql/63-operator-group.sql · schema step 53: operator rights belong to
-- the operator's group, shared equally by its members. Every right the core gave "the operator" (core_operator(), one id) is now given
-- for being a member of operator:group at any depth (closure kind 1), the way core_public_grantor already counted it:
--   landing on "all" (link_rights, kind 110)     vouching (core_vouch)        meter limits and loop caps (fact_reserved)
--   the loop cap read (core_cap_charge)          publishing (core_public_grantor)   core_identities and core_account_rights (44)
--   what the tool list counts as the operator's (core_declared: tv, sv and the superseding landing)
-- Members are equal: any member adds a member (with that person's consent or a signed pass, as for any group) and removes any
-- member; a member may leave. The core refuses to end the last member: its link (link_operator_last) or its node (fact_end_kept).
-- Under an automation's cause (core.cause set: a worker step, run as the automation's identity) no caller is an operator, whoever
-- it acts for (core_is_operator): what a person lends an automation never carries their place in the operator's group.
-- core_operator() stays where one id is needed: the seed key space that operator:group and every seed key are derived from
-- (core_operator_group, core_key_find, the Group keys of core_account_rights), the actor of the repairs and the lasting owner of a
-- bounded caller's node (25, 27, 33), and the keeps (that id and the worker are never ended or erased: 56, 59, 60).
SET ROLE core_owner;

-- the operator's group: the node at seed key operator:group in the first operator's key space (23-own-ids); NULL with no operator
CREATE FUNCTION core_operator_group() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN x.o IS NULL THEN NULL ELSE public.core_key_id_of(x.o, 'operator:group') END FROM (SELECT public.core_operator() AS o) x
$$;
-- the operator's group's members at any depth, walked over live member links whose source has not ended: an ended group on the
-- path breaks the membership of everyone under it (C16); closure keeps neither until nor ends, so it is not read here. skip: a node
-- walked as if it had ended (core_operator_remains: who is left without it)
CREATE FUNCTION core_operator_walk(skip uuid) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE m(node) AS (
    SELECT l.src FROM public.link l WHERE l.dst = public.core_operator_group() AND l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip
    UNION
    SELECT l.src FROM public.link l JOIN m ON l.dst = m.node WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip)
  SELECT node FROM m
$$;
-- a Person (an identity whose node is a Person: never an automation's or the worker's identity) is still a live member of the
-- operator's group, at any depth, without x: x itself, or everyone who is a member only through x when x is a group
CREATE FUNCTION core_operator_remains(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_operator_walk(x) w(node) JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                  WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
$$;
-- x is a member of the operator's group, at any depth, and neither it nor a group on its path has ended (C16). A brain with no node
-- at that key (a stand made from a fixture, before its seeds), or whose group has no live Person at any depth (a brain of
-- step 52 or before, its group still empty), has no member to count: there the operator's id alone is one. Once a person is a
-- member, only members count.
CREATE FUNCTION core_operator_member(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x IS NOT NULL
     AND (x IN (SELECT public.core_operator_walk(NULL))
          OR (x = public.core_operator() AND NOT public.core_operator_remains(NULL)))
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x)
$$;
-- the act is not an automation's: no core.cause on the transaction (30-cause: the worker sets it on every step it runs as run_as)
CREATE FUNCTION core_is_operator_scope(me uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT me IS NOT NULL AND coalesce(current_setting('core.cause', true), '') = ''
$$;
-- the caller me holds operator rights: a member of the operator's group, acting for itself (never under an automation's cause)
CREATE FUNCTION core_is_operator(me uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_is_operator_scope(me) AND public.core_operator_member(me)
$$;
-- d is the operator's group and the caller a member of it: the walls let such a caller read, add and end its member links
CREATE FUNCTION core_operator_manages(d uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d = public.core_operator_group() AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;
-- s is "all" and the caller a member: the walls let it land a setup on "all" and take a landing off (link_rights decides each)
CREATE FUNCTION core_operator_lands(s uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s = '00000000-0000-0000-0000-000000000001'::uuid AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;
REVOKE EXECUTE ON FUNCTION core_operator_group(), core_operator_walk(uuid), core_operator_member(uuid), core_is_operator_scope(uuid), core_is_operator(uuid), core_operator_remains(uuid),
  core_operator_manages(uuid), core_operator_lands(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_operator_member(uuid), core_is_operator(uuid), core_operator_manages(uuid), core_operator_lands(uuid) TO core_app;   -- the fact guard and walls (as core_app), brain-api's checks

-- the walls (08-walls.sql) on the operator's group's member links: a member reads them, ends any of them, and adds one whose source it
-- may change (a person through core_member_add, as for any group); and on landings from "all"; link_rights below still decides each act
-- each is the step-52 wall (as pg_policies deparses it after 08-walls and 27-filing) OR the clause for the operator's group
DROP POLICY link_see ON link;
CREATE POLICY link_see ON link FOR SELECT USING ((((((kind = ANY (ARRAY[2, 3])) AND (src = ANY (( SELECT core_groups() AS core_groups)::uuid[])) AND ((until IS NULL) OR (until > now()))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND (src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)) OR (((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 5) AND (EXISTS ( SELECT 1
   FROM core_creator c
  WHERE ((c.node = link.src) AND (c.holder = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)))))) AND (NOT ( SELECT core_caller_ended() AS core_caller_ended)))) OR (link.kind = 1 AND public.core_operator_manages(link.dst)));
DROP POLICY link_del ON link;
CREATE POLICY link_del ON link FOR DELETE USING (((((kind = ANY (ARRAY[1, 5])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 7])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))))) OR (link.kind = 1 AND public.core_operator_manages(link.dst)) OR (link.kind = 110 AND public.core_operator_lands(link.src)));
DROP POLICY link_add ON link;
CREATE POLICY link_add ON link FOR INSERT WITH CHECK (((((kind = ANY (ARRAY[1, 5])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 6) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 6, 7])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))))) OR (link.kind = 1 AND public.core_operator_manages(link.dst) AND public.core_may_change(link.src)) OR (link.kind = 110 AND public.core_operator_lands(link.src)));

-- never empty: a member link of the operator's group (or of a group inside it) is not ended when the group would be left with no
-- live identity. Fires after link_closure_iud (name order), so closure already says what is left. A link whose source had no
-- identity in it (a group with no people) removes nobody and passes.
CREATE FUNCTION link_operator_last() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group();
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  IF TG_OP = 'UPDATE' AND NEW.src = OLD.src AND NEW.dst = OLD.dst AND NEW.kind = OLD.kind
     AND (NEW.until IS NULL OR (OLD.until IS NOT NULL AND NEW.until >= OLD.until)) THEN RETURN NULL; END IF;
  -- a member link removed, moved or ended by time (03-tables lets kind 1 carry no until and refuses a move today; this holds if
  -- that changes) under the operator's group, at any depth: judged on the links as they are after the act (core_operator_walk)
  IF OLD.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = OLD.dst AND c.kind = 1 AND c.anc = g) THEN
    IF (OLD.src IN (SELECT n.id FROM public.node n JOIN public.core_identity i ON i.id = n.id
                     WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
        OR EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node JOIN public.node n ON n.id = c.node
                    WHERE c.anc = OLD.src AND c.kind = 1 AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person'))
       AND NOT public.core_operator_remains(NULL) THEN                -- the act took a person out, and no person is left
      RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
    END IF;
    -- the first operator's id stays a member while the seed paths act as it (brain-api: the open person's budget, the account
    -- rights pass, the Limits record); it leaves when those move to a member check
    IF public.core_operator() IS NOT NULL AND (OLD.src = public.core_operator()
         OR EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = OLD.src AND c.kind = 1 AND c.node = public.core_operator()))
       AND NOT public.core_operator_member(public.core_operator()) THEN
      RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last AFTER UPDATE ON link FOR EACH ROW WHEN (OLD.kind = 1) EXECUTE FUNCTION link_operator_last();
-- the same two checks for a DELETE, once per statement over the links it removed (a bulk delete of member links costs one check,
-- not one per link: 01_closure removes 20,000 at once). It fires after the per-link ones, so closure says what is left.
CREATE FUNCTION link_operator_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group(); o uuid;
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  -- under: the removed member links that were under the operator's group (judged on closure as it is after the statement)
  IF NOT EXISTS (SELECT 1 FROM gone r WHERE r.kind = 1
                    AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))) THEN
    RETURN NULL;
  END IF;
  IF EXISTS (SELECT 1 FROM gone r
              WHERE r.kind = 1 AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))
                AND (r.src IN (SELECT n.id FROM public.node n JOIN public.core_identity i ON i.id = n.id
                                WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
                     OR EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node JOIN public.node n ON n.id = c.node
                                 WHERE c.anc = r.src AND c.kind = 1 AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')))
     AND NOT public.core_operator_remains(NULL) THEN                  -- the statement took a person out, and no person is left
    RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
  END IF;
  o := public.core_operator();
  IF o IS NOT NULL AND EXISTS (SELECT 1 FROM gone r
                                WHERE r.kind = 1 AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))
                                  AND (r.src = o OR EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = r.src AND c.kind = 1 AND c.node = o)))
     AND NOT public.core_operator_member(o) THEN
    RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_operator_gone();

-- publishing (32-public.sql): the members, at any depth; no longer the one id, nor a holder of change on the group node
CREATE OR REPLACE FUNCTION core_public_grantor(me uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN public.core_is_operator(me);
END$$;

-- link_rights as of 33-bounded.sql, with the operator's group: its members land on "all" and add and remove its members
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid;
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
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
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
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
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
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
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
END$$;

-- the fact guard as of 34-confirm.sql: a meter limit and a loop cap are written by a member
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a meter limit or a release is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a loop cap is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- the loop cap as of 25-authority.sql: the newest loop-cap fact a member wrote
CREATE OR REPLACE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;

-- vouching as of 26-provenance.sql
CREATE OR REPLACE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- S1: the vouch names the revision the operator saw; a node already at another revision is refused
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only a member of the operator''s group vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;

-- core_identities and core_account_rights as of 44: called by a member
CREATE OR REPLACE FUNCTION core_identities() RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator lists the identities' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT i.id FROM public.core_identity i ORDER BY i.id;
END$$;

-- op: the seed key space the Groups are named in (one id), not who may call
CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      PERFORM set_config('core.caller', op::text, true);
      holder := public.core_key_id(r->>'group');                  -- the Group's seed node: the operator's node at that key
      PERFORM set_config('core.caller', person::text, true);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

-- never ended as of 56-ended-holders.sql: the install's id and the worker, and the last member of the operator's group
CREATE OR REPLACE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF public.core_operator() IS NOT NULL AND NEW.node <> public.core_operator() AND public.core_operator() IN (SELECT public.core_operator_walk(NULL))
     AND public.core_operator() NOT IN (SELECT public.core_operator_walk(NEW.node)) THEN   -- a group on the first operator's only path
    RAISE EXCEPTION 'node % holds the first operator''s id in the operator''s group and is not ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF NEW.node IN (SELECT public.core_operator_walk(NULL))         -- never the last member, nor a group on the last person's path
     AND public.core_operator_remains(NULL) AND NOT public.core_operator_remains(NEW.node) THEN
    RAISE EXCEPTION 'node % is the last member of the operator''s group and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- the tool list as of 61-tool-removal.sql: what a member wrote counts as the operator's
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one (C16)
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL));   -- no person in the group (or no group): the operator alone (core_operator_member)
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = ANY (ops) AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM public.node s JOIN public.landed d ON d.scope = ANY (g)
                 WHERE s.id = c.sid AND d.setup <> c.sid
                   AND d.name = public.b2_json(s.body)->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(public.b2_json(s.body)->'version') = 'number'
                                         THEN (public.b2_json(s.body)->>'version')::numeric ELSE 0 END
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops)))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- no data: step 53 writes and refuses nothing (a nodata step: functions, a trigger, policies). A brain whose group has no
-- person keeps its operator through core_operator_member's fallback; a new brain gets its first member from bootstrap.sql.
