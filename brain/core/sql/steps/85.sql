-- deploy/migrations/85.sql · step 84 -> 85 (core/sql/21, b2_land_kinds): a landing reads only the records of the refuse-mode kinds it
-- adds, turns to refuse, or whose fields it alters. A kind landed again with the same fields and mode was enforced on every write
-- since its last landing (b2_check, b2_in), so its records are not read again (a view, or what else of the declaration a record
-- is not met with, may differ); and a record whose body does not carry one of the names to
-- check, in quotes, is not parsed. Before, every landing that carried any refuse-mode kind parsed every record on the brain, which
-- passes the 30 s transaction bound on a large brain (a landing of 16 Dec: written, not landed). The same landings are accepted
-- and refused, with the same words, counts and ids. One function body, same signature, owner and grants; nothing is written
-- (nodata). Code of step 56 on runs on it unchanged.
-- Undo: the step-84 body (deploy/migrations/61.sql's).
-- from_sql: e689c630707b274a
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION public.b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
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
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again (step 85)
  SELECT jsonb_object_agg(lk.kname, jsonb_build_object('spec', lk.spec, 'mode', lk.mode, 'frozen', lk.frozen)) INTO prev
    FROM public.landed_kind lk WHERE lk.scope = sc;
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
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters (step 85): only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- one read of the records, whatever the number of refuse-mode kinds (step 61): each body is parsed once (OFFSET 0 keeps the parse
  -- inside the read) and met with the kinds by name; the first kind by name with a miss is the one refused. A body that does not
  -- carry one of those names in quotes cannot be of that kind, and is not parsed (step 85)
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n
           WHERE NOT (todo <@ ARRAY(SELECT t FROM unnest(todo) t WHERE t ~ '^[A-Za-z0-9_]+$'))   -- a name JSON may escape: read all
              OR strpos(n.body, chr(92) || 'u') > 0                                        -- a name it may spell escaped: read it
              OR EXISTS (SELECT 1 FROM unnest(todo) t WHERE strpos(n.body, '"' || t || '"') > 0) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND (sc = '00000000-0000-0000-0000-000000000001'
          OR x.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
     AND (cardinality(public.b2_shape(x.b, lk.spec, x.b)) > 0
          OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f
                      WHERE f NOT IN ('kind', 'shape') AND NOT (lk.spec->'fields') ? f))
   GROUP BY lk.kname ORDER BY lk.kname LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, d.vis,
      coalesce(d.ids, '{}')
      USING ERRCODE = '23514';
  END IF;
END$$;
