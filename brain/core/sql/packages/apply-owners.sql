-- Whose a record is, for an install: the Setup a package keeps, the id a key names, what the operator alone wrote, what a record was filed
-- in, and whether a record written before installs existed may be taken in by a package. packages/apply.sql asks these, step by step.
SET ROLE core_owner;

-- The core's own access kinds: who people are, how they sign in, groups, grants and connections. A package takes none of them in, and the
-- core cannot judge what writing one means for access.
CREATE FUNCTION core_access_kinds() RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{Person,PersonIdentity,Identity,Credential,Invites,SigninPairs,Group,Grant,Connection}'::text[] $$;

-- One Setup for a package: a release of a package in force here keeps the Setup in force, ended or not, rather than make one for its
-- version. Only when the rights on it are the ones the release gives, holder and kind alike, the operator's side apart: a right on the
-- Setup reaches all it has filed, records earlier versions dropped too, so a right held beyond the release, or one the release gives
-- anew, makes a new Setup for the version.
CREATE FUNCTION core_apply_kept_setup(mgr text, grants jsonb) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.setup FROM public.landed l
   WHERE l.scope = public.core_place_now() AND l.name = mgr
     AND NOT EXISTS (SELECT 1 FROM public.link g WHERE g.dst = l.setup AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now())
                       AND NOT public.core_place_hand(g.src)
                       AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(grants) = 'array' THEN grants ELSE '[]' END) r
                                        WHERE r->>'holder' = g.src::text AND r->>'kind' = g.kind::text))
     AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(grants) = 'array' THEN grants ELSE '[]' END) r
                      WHERE NOT (pg_input_is_valid(r->>'holder', 'uuid') AND (public.core_place_hand((r->>'holder')::uuid)
                                 OR EXISTS (SELECT 1 FROM public.link g WHERE g.dst = l.setup AND g.src = (r->>'holder')::uuid
                                              AND g.kind::text = r->>'kind'
                                              AND (g.until IS NULL OR g.until > now()))))) $$;

-- What leaves a kept Setup (core_apply_diff's answer d and the records a release ends) that the release itself filed there. A right on
-- the Setup must not reach it any more, as it does not with a Setup of each version: core_apply_let_go takes it out, and leaves every
-- holder of a right on the Setup that right on it. core_apply_adoptable finds it again when it comes back.
CREATE FUNCTION core_apply_leaving(d jsonb, ended jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(l.src ORDER BY l.src), '[]') FROM public.link l
   WHERE d#>>'{base,setup}' = d->>'setup' AND l.dst = (d->>'setup')::uuid AND l.kind = 5
     AND l.by = (SELECT public.core_keeper_now())
     AND l.src::text IN (SELECT e->>'id' FROM jsonb_array_elements(coalesce(d->'retire', '[]') || ended) e) $$;
CREATE FUNCTION core_apply_let_go(st uuid, leaving jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.link (src, dst, kind, until) SELECT g.src, x::uuid, g.kind, g.until FROM jsonb_array_elements_text(leaving) x
    JOIN public.link g ON g.dst = st AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()) ON CONFLICT DO NOTHING;
  DELETE FROM public.link l WHERE l.dst = st AND l.kind = 5 AND l.src IN (SELECT x::uuid FROM jsonb_array_elements_text(leaving) x) $$;

-- the id a key names for the caller, as a create at that key finds it: the alias first (core_node_key, core_node_space_key), else
-- the key's own id. sp NULL: the caller's own key space
CREATE FUNCTION core_apply_id(me uuid, sp uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    (SELECT x.node FROM public.node_key x WHERE x.space = coalesce(sp, me) AND x.key = k AND x.how = 3 AND x.own = (sp IS NULL)),
    CASE WHEN sp IS NULL THEN public.core_key_id_of(me, k) ELSE public.core_space_key_id(sp, k) END)
$$;

-- h acts as the operator: the operator, its group, or a member of it (core_operator_member: not ended)
CREATE FUNCTION core_apply_operator(h uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h IS NOT NULL AND (h = public.core_operator() OR h = public.core_operator_group() OR public.core_operator_member(h))
$$;

-- A Setup body's `owns`, as keys: '{}' when it has none; NULL when it is not a list of at most 20,000 strings of 1 to 512 characters, or when
-- one of them reads as an id: the list names keys, not ids.
CREATE FUNCTION core_apply_owns(b jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN jsonb_typeof(b) IS DISTINCT FROM 'object' OR NOT (b ? 'owns') THEN '{}'::text[]
    WHEN jsonb_typeof(b->'owns') <> 'array' OR jsonb_array_length(b->'owns') > 20000 THEN NULL
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(b->'owns') e
                  WHERE jsonb_typeof(e) <> 'string' OR length(e #>> '{}') NOT BETWEEN 1 AND 512
                     OR (e #>> '{}') ~* '^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$') THEN NULL
    ELSE ARRAY(SELECT DISTINCT e FROM jsonb_array_elements_text(b->'owns') e ORDER BY 1) END
$$;

-- The live see and change grants that reach x: on x and on every collection it is in.
CREATE FUNCTION core_apply_reach(x uuid) RETURNS TABLE (src uuid, kind smallint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT a.src, a.kind FROM public.link a
   WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
     AND a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
$$;

-- The operator now (core_keeper_now) made n and wrote every one of its revisions, none of them under an automation's cause: the hands
-- on its facts say so (core_pkg_op_wrote, packages/declarations.sql). A revision by anyone else: no.
CREATE FUNCTION core_apply_op_written(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_pkg_op_wrote(n)
$$;

-- Every event of an `in` link from x, live or removed, as the change record tells it: x's own half, its writer and whether an automation
-- wrote it, and the other end, from the half with the same pair number in the same transaction. dst NULL: the record does not name it.
CREATE FUNCTION core_apply_in_events(x uuid) RETURNS TABLE (op text, dst uuid, writer uuid, caused boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.body->>'op', (SELECT g.node FROM public.fact g WHERE g.tx = h.tx AND g.source = 'core' AND g.body->>'lid' = h.body->>'lid'
                                                          AND g.body->>'side' = 'dst' LIMIT 1), h.by, h.body ? 'cause'
    FROM public.fact h WHERE h.node = x AND h.source = 'core' AND h.body ? 'lid'
     AND h.body->>'side' = 'src' AND h.body->>'kind' = '5'
$$;

-- A count read with LIMIT 1000, as a fact says it: the number, or ">=1000" when the limit cut it.
CREATE FUNCTION core_apply_capped(c bigint) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c >= 1000 THEN to_jsonb('>=1000'::text) ELSE to_jsonb(c) END
$$;

-- The folder a package's record is under, by its own key <word>:<folder>/<name> at the operator, as its record of being made tells it; NULL
-- when the key has another shape, or x is not at the id that key gives (it was made in another's names, or an alias leads to it).
CREATE FUNCTION core_apply_folder(x uuid, word text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(m.key) <= 200 AND m.key ~ '^[a-z]+:[^/:]+/[^/]+$' AND split_part(m.key, ':', 1) = word
              THEN CASE WHEN public.core_key_id_of((SELECT public.core_keeper_now()), m.key) = x THEN split_part(split_part(m.key, ':', 2), '/', 1) END END
    FROM (SELECT public.core_pkg_made_key(x)->>'key' AS key) m
$$;

-- Whether apply may take x, a record written before apply existed, into manager mgr as kind k, and why: {by: package}, or
-- {by: setup, setup: <id>}, or {by: automation, automation: <id>}, or {by: key, setup: <id>}, or NULL for no. Every one of these must hold:
--   · its body's kind is k
--   · the caller may see it
--   · the operator wrote it and every one of its revisions (core_apply_op_written)
--   · it is no record of the core's own access kinds, and no Setup
--   · it is landed nowhere itself, and filed, at any depth, in nothing landed on any scope
--   · its package is mgr. When its body has a package field, that field says so and nothing else counts ({by: package}). When it has none,
--     its filing says so: a live `in` from x to a Setup named mgr that the operator alone wrote, added by the operator under no automation's
--     cause and never removed in x's record; and no `in` from x, live or removed, to a Setup or a landable Collection of another name, nor
--     to one the record cannot name ({by: setup})
--   · an Identity only as an automation identity, by its place and its use: it sits at the operator's key
--     automation-identity:<its automation field>, its package field (if any) names mgr, and an Automation that the operator filed in
--     mgr's landed Setup on "all" runs as it ({by: automation}). One written before apply was never filed in its Setup, so the filing
--     rule above cannot find it
--   · a Collection filed in no Setup, by its own key ({by: key}): it sits at the operator's key collection:<folder>/<name>, and mgr's landed
--     Setup on "all", live and the operator's alone, sits at the operator's key setup:<folder>/<version> and has no `owns`: one that lists its
--     records says itself what is its own. When another package has a live Setup in force in that folder too, the key names neither, and
--     neither takes it. Never a Group: who is in one gets what it is given, and its records go with it
--   · a Kind or a Type that another package gave up ({by: given up}): a release ended it, it is filed in nothing but Setups that are the
--     operator's alone, and every package that these or its package field name is in force here, in a live Setup. A package that ended gave up
--     nothing. core_release_taken says when the name itself may pass
-- Otherwise the key counts for nothing. Taking a record in gives nobody a right to it. core_apply_diff has already checked that x is in no
-- landed Setup and at one of the manager's desired keys.
CREATE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid; f uuid[]; evs jsonb;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k = 'Setup' OR (k <> 'Identity' AND k = ANY (public.core_access_kinds())) THEN   -- an Identity only as an automation's, below
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of((SELECT public.core_keeper_now()), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  -- its filing events, read once (core_apply_in_events)
  evs := (SELECT coalesce(jsonb_agg(to_jsonb(e)), '[]') FROM public.core_apply_in_events(x) e);
  -- where it is filed, and where a Setup its package keeps held it until the release that ended it took it out (core_apply_let_go)
  f := ARRAY(SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5
             UNION SELECT e.dst FROM jsonb_to_recordset(evs) AS e(op text, dst uuid, writer uuid, caused boolean)
              WHERE e.op = 'link.remove' AND e.dst IS NOT NULL AND e.writer = (SELECT public.core_keeper_now()) AND NOT e.caused);
  IF k IN ('Kind', 'Type') AND EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x AND z.reason = 'retired')
     AND (b ? 'package' OR cardinality(f) > 0)
     AND NOT EXISTS (SELECT 1 FROM unnest(f) u JOIN public.node d ON d.id = u
           AND (public.b2_json(d.body)->>'kind' IS DISTINCT FROM 'Setup' OR NOT public.core_apply_op_written(d.id)))
     AND NOT EXISTS (SELECT 1 FROM (SELECT b->>'package' AS name WHERE b ? 'package'
                                    UNION SELECT public.b2_json(d.body)->>'name' FROM unnest(f) u JOIN public.node d ON d.id = u) p
                      WHERE NOT EXISTS (SELECT 1 FROM public.landed ld WHERE ld.scope = public.core_place_now() AND ld.name = p.name
                                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup))) THEN
    RETURN '{"by": "given up"}';
  END IF;
  SELECT ld.setup INTO s FROM public.landed ld                  -- left the Setup this package keeps here, taken out by its own release
   WHERE ld.scope = public.core_place_now() AND ld.name = mgr
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = 5)
     AND EXISTS (SELECT 1 FROM jsonb_to_recordset(evs) AS e(op text, dst uuid, writer uuid, caused boolean) WHERE e.dst = ld.setup AND e.op = 'link.remove')
     AND NOT EXISTS (SELECT 1 FROM jsonb_to_recordset(evs) AS e(op text, dst uuid, writer uuid, caused boolean) WHERE e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused);
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(evs) AS e(op text, dst uuid, writer uuid, caused boolean) LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM jsonb_to_recordset(evs) AS e(op text, dst uuid, writer uuid, caused boolean) WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
   ORDER BY l.dst LIMIT 1;
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF k = 'Collection' THEN
    SELECT ld.setup INTO s FROM public.landed ld JOIN public.node m ON m.id = ld.setup
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr AND NOT public.b2_json(m.body) ? 'owns'
       AND public.core_apply_op_written(ld.setup) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)
       AND public.core_apply_folder(ld.setup, 'setup') = public.core_apply_folder(x, 'collection')
       AND NOT EXISTS (SELECT 1 FROM public.landed o WHERE o.scope = ld.scope AND o.name <> mgr
                          AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(x, 'collection')
                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup));
  END IF;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'key', 'setup', s) END;
END$$;

-- Whether the holder has this right on a record already, as a member of the group in whose key space the record lies: the grant is then not
-- given a second time, and who installs needs no right on the record to give it. A membership that the release in force made does not count: it
-- ends with the release that no longer names it, and the holder's right with it.
CREATE FUNCTION core_apply_through_group(mgr text, grp uuid, holder uuid, n uuid, k smallint) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  RETURN grp IS NOT NULL
     AND EXISTS (SELECT 1 FROM public.link g WHERE g.src = grp AND g.dst = n AND g.kind = k AND (g.until IS NULL OR g.until > now()))
     AND EXISTS (SELECT 1 FROM public.link m WHERE m.src = holder AND m.dst = grp AND m.kind = 1 AND (m.until IS NULL OR m.until > now()))
     AND NOT EXISTS (
       SELECT 1 FROM jsonb_path_query(public.core_release_body(me, 'release:' || (public.core_release_body(me, 'installed:' || lower(mgr))->>'release')), 'lax $.members[*]') p
        WHERE public.core_release_at(me, p->>0, NULL) = holder AND public.core_release_at(me, p->>1, NULL) = grp);
END$$;
