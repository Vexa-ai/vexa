-- core/sql/59-keep-landing.sql · schema step 48 (F1, F2 and the security review of C9/C7): four functions re-bodied (and b2_land_kinds in 21), each
-- named where it is replaced below. Nothing is stored and every signature and grant stays as it was.
SET ROLE core_owner;

-- F1: b2_land_kinds is changed where it stands, in core/sql/21.

-- F2 (low): core_key_find(key, last) took `last`, the space read after the caller's own and its groups', from the caller. It
-- is the operator's space and nothing else (server.py passes seedkeys.OPERATOR): any other `last` is refused (42501).
CREATE OR REPLACE FUNCTION core_key_find(key text, last uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); hit uuid; got uuid; g uuid;
BEGIN
  IF last IS NOT NULL AND last IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'core_key_find: last is the operator''s space or NULL' USING ERRCODE = '42501';
  END IF;
  hit := public.core_key_at(me, key, true);
  IF hit IS NOT NULL THEN RETURN hit; END IF;
  FOR g IN SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1 ORDER BY c.anc LOOP
    got := public.core_key_at(g, key, false);
    IF got IS NOT NULL AND hit IS NOT NULL AND got <> hit THEN
      RAISE EXCEPTION 'key_ambiguous: the key names different nodes in two of your groups' USING ERRCODE = 'VX005';
    END IF;
    hit := coalesce(hit, got);
  END LOOP;
  RETURN coalesce(hit, CASE WHEN last IS NOT NULL THEN public.core_key_at(last, key, true) END);
END$$;

-- (2) (security review, medium): a 110 landing counted as a keeping source, and anyone who may see a setup may land it on a scope of
-- their own (b2_land), which is never taken back; so a reader could make the setup impossible for its creator to end. Only kind 7
-- keeps now: adding one needs change on its target (link_life_add), the target's own consent. A landing does not need the setup
-- live: landed_kind keeps what it declared.
CREATE OR REPLACE FUNCTION core_restricted(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT l.src), '{}') FROM public.link l
   WHERE l.dst = n AND l.kind = 7 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;

-- (3) (security review, low): the refusal counted the keeping sources the caller may not see and named their link kinds. It now
-- names only the sources the caller may see, in words that are the same whether hidden ones exist or not.
CREATE OR REPLACE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: «all» and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    RAISE EXCEPTION 'node % is kept by a live source; the ones you may see: %; end those links first',
      NEW.node, coalesce(public.core_may_see_any(h), '{}') USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;

-- (4) (security review, low): a kind-6 link was also let through when its target held see or change on the source, which the caller
-- grants itself, so a caller could tie its node to a holder it may not see and learn of that holder's end through the cascade. The
-- target must be one the caller may see.
CREATE OR REPLACE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the target is not one the caller may see',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 7 AND NOT public.core_may_change(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -7-> %): kind 7 needs change on its target', public.core_caller(), NEW.src, NEW.dst
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
