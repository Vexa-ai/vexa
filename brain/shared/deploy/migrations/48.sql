-- deploy/migrations/48.sql · step 47 -> 48 (core/sql/59-keep-landing.sql): and the security review of C9/C7.
-- Function bodies only (same signatures, grants kept): b2_land_kinds, core_key_find(text, uuid), core_restricted,
-- node_end_restrict, link_life_add, each as far as this step carries them. Nothing is written by this step (nodata). Code of step 40
-- on runs on it: server.py already passes the operator as core_key_find's last. Undo: the step 47 bodies.
-- from_sql: 35e7220c7e3977e9
-- compat_min: 40
SET ROLE core_owner;

-- F1 (medium): b2_land_kinds' refusal counts and names only the misses the lander may see (core/sql/21 has the
-- same three edits where they stand).
CREATE OR REPLACE FUNCTION public.b2_land_kinds(sc uuid, st uuid, was uuid, nm text)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE d record; bad text; cnt bigint; vis bigint; ids uuid[];
BEGIN
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n
           WHERE n.id = l.src AND l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM (SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n WHERE n.id = l.src AND l.dst = st AND l.kind = 5) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- kinds: the older setup's stay read-only unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  FOR d IN SELECT lk.kname, lk.spec FROM public.landed_kind lk
           WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL LOOP
    SELECT count(*), count(*) FILTER (WHERE public.core_may_see(n.id)),
           (array_agg(n.id ORDER BY n.id) FILTER (WHERE public.core_may_see(n.id)))[1:5] INTO cnt, vis, ids FROM public.node n
      WHERE public.b2_json(n.body)->>'kind' = d.kname
        AND (sc = '00000000-0000-0000-0000-000000000001'
             OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
        AND (cardinality(public.b2_shape(public.b2_json(n.body), d.spec, public.b2_json(n.body))) > 0
             OR EXISTS (SELECT 1 FROM jsonb_object_keys(public.b2_json(n.body)) f
                        WHERE f NOT IN ('kind', 'shape') AND NOT (d.spec->'fields') ? f));
    IF cnt > 0 THEN
      RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, vis,
        coalesce(ids, '{}')
        USING ERRCODE = '23514';
    END IF;
  END LOOP;
END$function$;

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
