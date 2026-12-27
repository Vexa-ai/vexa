-- What applying a package would change, read in one call before the first write. The API (core/api/apply.py) then writes the difference
-- in one transaction through the ordinary operations, so every rule applies as to any other write.
--
-- A manager is the name its setup is landed under at the place the caller acts for (packages/places.sql). It owns the nodes filed in that setup, and the nodes at the keys the setup
-- lists in its body's `owns`. A record made in the names of a group it alone lists goes with that group (in_group). The list confers nothing: it only sorts the desired keys into owned and conflict, and names what may be
-- retired. It counts only as an operator landed it: a setup written by anyone else, or after its landing, lists nothing.
--
-- For each desired record: create, same, edit, bring back, or a conflict: another manager's, or a person's own. For the manager: the
-- records to retire. Beside them, facts for whoever decides: what stops fitting a kind, what a landing freezes or drops, what others
-- edited or linked, and every grant, membership and filing added, with what a filing inherits. What the core cannot tell is said to be
-- unknown. Only an operator, or the keeper of a place, is answered. The caller holds the manager's lock first.
SET ROLE core_owner;

-- One Setup for a package (the core setting one_setup; its default says whether it is on): a release of a package in force here keeps the Setup in force, ended
-- or not, rather than make one for its version. Only when the rights on it are the ones the release gives, holder and kind alike, the
-- operator's side apart: a right on the Setup reaches all it has filed, records earlier versions dropped too, so a right held beyond the
-- release, or one the release gives anew, makes a new Setup, as with the setting off.
CREATE FUNCTION core_one_setup() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- a value set wins over the default, both ways
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'one_setup'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'one_setup')) = 'true'::jsonb;
END$$;
CREATE FUNCTION core_apply_kept_setup(mgr text, grants jsonb) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.setup FROM public.landed l
   WHERE public.core_one_setup() AND l.scope = public.core_place_now() AND l.name = mgr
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
   WHERE public.core_one_setup() AND d#>>'{base,setup}' = d->>'setup' AND l.dst = (d->>'setup')::uuid AND l.kind = 5
     AND l.by = (SELECT public.core_keeper_now())
     AND l.src::text IN (SELECT e->>'id' FROM jsonb_array_elements(coalesce(d->'retire', '[]') || ended) e) $$;
CREATE FUNCTION core_apply_let_go(st uuid, leaving jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.link (src, dst, kind, until) SELECT g.src, x::uuid, g.kind, g.until FROM jsonb_array_elements_text(leaving) x
    JOIN public.link g ON g.dst = st AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()) ON CONFLICT DO NOTHING;
  DELETE FROM public.link l WHERE l.dst = st AND l.kind = 5 AND l.src IN (SELECT x::uuid FROM jsonb_array_elements_text(leaving) x) $$;

-- ---- Names and hands, read from their rows (node_key, node_hand, node_now)
-- The rows answer once both of their fills have ended; until then the readers below read the history, as before. A fill that has
-- ended never starts again, so «on» is asked of the two settings themselves each time, and no value set in the session is taken for it.
-- «Off» is kept for the rest of the transaction: an install begun while a fill runs reads the history to its end. A session that sets
-- «off» itself only makes its readers read the history.
CREATE FUNCTION core_pkg_rows() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_setting('core.pkg_rows', true) = 'off' THEN RETURN false; END IF;
  IF public.core_names_filled() AND public.core_now_filled() THEN RETURN true; END IF;
  PERFORM set_config('core.pkg_rows', 'off', true);
  RETURN false;
END$$;

-- The key a record was made at, as its create record says it: {key, space}, space only for a group's key space; NULL for none.
CREATE FUNCTION core_pkg_made_key(n uuid) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_strip_nulls(jsonb_build_object('key', k.key, 'space', CASE WHEN NOT k.own THEN k.space END))
    FROM public.node_key k WHERE k.node = n AND k.how = 1 $$;

-- The operator now made n and wrote every one of its revisions, none of its edits under a cause (its create: core_apply_op_written).
CREATE FUNCTION core_pkg_op_wrote(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node m JOIN public.node_now w ON w.node = m.id
                   JOIN public.node_hand h ON h.node = m.id AND h.by = m.by AND h.made AND h.caused = 0
                  WHERE m.id = n AND m.by = (SELECT public.core_keeper_now()) AND h.edits = m.rev - 1 AND w.edits = m.rev - 1
                    AND NOT EXISTS (SELECT 1 FROM public.node_hand o WHERE o.node = n AND o.by <> m.by AND (o.made OR o.edits > 0))) $$;

-- A hand outside the place edited n.
CREATE FUNCTION core_pkg_edited_by_others(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node_hand h WHERE h.node = n AND h.edits > 0 AND NOT public.core_place_hand(h.by)) $$;

-- Statements on n by hands other than the operator now (place false) or outside the place (place true), up to 1,000.
CREATE FUNCTION core_pkg_said_by_others(n uuid, place boolean) RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT least(1000, coalesce(sum(h.said), 0)) FROM public.node_hand h
   WHERE h.node = n AND h.said > 0 AND CASE WHEN place THEN NOT public.core_place_hand(h.by) ELSE h.by <> (SELECT public.core_keeper_now()) END $$;

-- the id a key names for the caller, as a create at that key finds it: the alias first (core_node_key, core_node_space_key), else
-- the key's own id. sp NULL: the caller's own key space
CREATE FUNCTION core_apply_id(me uuid, sp uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    CASE WHEN public.core_pkg_rows() THEN
      (SELECT x.node FROM public.node_key x WHERE x.space = coalesce(sp, me) AND x.key = k AND x.how = 3 AND x.own = (sp IS NULL))
    ELSE
      (SELECT f.node FROM public.fact f
        WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = k
          AND coalesce(f.body->>'space', f.by::text) = coalesce(sp, me)::text AND (f.body ? 'space') = (sp IS NOT NULL)) END,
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

-- The first operator itself wrote n and every one of its revisions: one node.create record and exactly rev - 1 node.edit records, each by
-- core_operator() (not any member of its group) and none under an automation's cause. A revision by anyone else, or a gap in the record: no.
CREATE FUNCTION core_apply_op_written(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_pkg_rows() THEN public.core_pkg_op_wrote(n)           -- and its create was under no cause: read by itself, the oldest
                AND NOT coalesce((SELECT f.body ? 'cause' FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'kind' IS NULL
                                    AND f.body->>'op' = 'node.create' ORDER BY f.at, f.id LIMIT 1), true) ELSE EXISTS (
    SELECT 1 FROM public.node m
           CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE f.body->>'op' = 'node.create') AS made,
                                      count(*) FILTER (WHERE f.body->>'op' = 'node.edit') AS edits,
                                      coalesce(bool_and(f.by = (SELECT public.core_keeper_now()) AND NOT (f.body ? 'cause')), false) AS byop
                                 FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' IN ('node.create', 'node.edit')) h
     WHERE m.id = n AND m.by = (SELECT public.core_keeper_now()) AND h.made = 1 AND h.edits = m.rev - 1 AND h.byop) END
$$;

-- Every event of an `in` link from x, live or removed, as the change record tells it: x's own half, its writer and whether an automation
-- wrote it, and the other end, from the half with the same pair number in the same transaction. dst NULL: the record does not name it.
CREATE FUNCTION core_apply_in_events(x uuid) RETURNS TABLE (op text, dst uuid, writer uuid, caused boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.body->>'op', (SELECT g.node FROM public.fact g WHERE g.tx = h.tx AND g.source = 'core' AND g.body->>'lid' = h.body->>'lid'
                                                          AND g.body->>'side' = 'dst' LIMIT 1), h.by, h.body ? 'cause'
    FROM public.fact h WHERE h.node = x AND h.source = 'core' AND h.body ? 'lid' AND h.body->>'side' = 'src' AND h.body->>'kind' = '5'
$$;

-- What is said below of who made and edited a record is asked with `body->>'kind' IS NULL`: the record of a create, an edit and a key names no kind, and an
-- index has the kind (fact_kind_newest). Without it every fact of the record is read, and an automation has one for each of its runs.

-- A count read with LIMIT 1000, as a fact says it: the number, or ">=1000" when the limit cut it.
CREATE FUNCTION core_apply_capped(c bigint) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c >= 1000 THEN to_jsonb('>=1000'::text) ELSE to_jsonb(c) END
$$;

-- The folder a package's record is under, by its own key <word>:<folder>/<name> at the operator, as its record of being made tells it; NULL
-- when the key has another shape, or x is not at the id that key gives (it was made in another's names, or an alias leads to it).
CREATE FUNCTION core_apply_folder(x uuid, word text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(m.key) <= 200 AND m.key ~ '^[a-z]+:[^/:]+/[^/]+$' AND split_part(m.key, ':', 1) = word
              THEN CASE WHEN public.core_key_id_of((SELECT public.core_keeper_now()), m.key) = x THEN split_part(split_part(m.key, ':', 2), '/', 1) END END
    FROM (SELECT CASE WHEN public.core_pkg_rows() THEN public.core_pkg_made_key(x)->>'key'
                 ELSE (SELECT f.body->>'key' FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) END AS key) m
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
DECLARE b jsonb; s uuid; f uuid[];
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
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
  -- where it is filed, and where a Setup its package keeps held it until the release that ended it took it out (core_apply_let_go)
  f := ARRAY(SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5
             UNION SELECT e.dst FROM public.core_apply_in_events(x) e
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
     AND EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = ld.setup AND e.op = 'link.remove')
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused);
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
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
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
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

-- the diff: items is [setup, desired...], each {key, space, body (a JSON object), links: [{kind, dst | dst_key, dst_space}],
-- grants: [{kind, holder | holder_key, holder_space}]} with kinds as numbers (core/api/apply.py resolves link names before). The release is
-- compared as a whole: each question is asked once for all its records, so its cost follows the size of the release and what changed.
CREATE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); place CONSTANT uuid := public.core_place_now(); by_rows CONSTANT boolean := public.core_pkg_rows();
        cur uuid; base jsonb; lby uuid; st uuid; landing boolean; again boolean; sb jsonb; towns text[]; unread jsonb; mwhy text;
        ids uuid[]; states text[]; back boolean[]; revs int[];          -- of each desired record, in the order they came
        lists jsonb; mine uuid[]; nown uuid[] := '{}'; filed uuid[]; gone_ids uuid[]; unowned jsonb;
        got jsonb; conflicts jsonb := '[]'; adopted jsonb; retire jsonb;
        adds jsonb;                                                     -- every link the apply adds: {src, dst, kind, key}
        k record; kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb; carried text[] := '{}';
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]';
        decls jsonb := '{}'; hids jsonb := '{}'; nh uuid[]; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
BEGIN
  IF me IS NULL OR (place = '00000000-0000-0000-0000-000000000001' AND NOT public.core_is_operator(public.core_caller())) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  sb := items->0->'body';
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = place AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  -- a release that keeps the Setup in force sends its id (core_release_one_setup); the apply door never keeps one
  IF cur IS NOT NULL AND items->0->>'id' = cur::text AND cur <> ALL (ids) AND public.core_apply_kept_setup(mgr, items->0->'grants') = cur THEN
    ids[1] := cur;
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- the Setup in force kept with a body that changes, or brought back after its end: it lands again under the link it has. A version
  -- that is a number goes forward only
  again := NOT landing AND public.core_one_setup()
           AND (EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = cur)
                OR ((SELECT public.b2_json(n.body) FROM public.node n WHERE n.id = cur) IS DISTINCT FROM sb
                    AND NOT (jsonb_typeof(sb->'version') = 'number' AND (sb->>'version')::numeric < (base->>'version')::numeric)));
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = place AND s.at <= ld.at AND public.core_place_hand(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = place AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_place_hand(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. whose each desired record is, and what becomes of it. A record no manager holds is a person's own, or hidden from the caller, unless
  --    it is the operator's alone and this manager's (core_apply_adoptable): then it is taken in here
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  fl AS MATERIALIZED (SELECT it.id, array_agg(DISTINCT ld.name ORDER BY ld.name) AS names FROM it JOIN public.link l ON l.src = it.id AND l.kind = 5
                             JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place GROUP BY 1),
  rd AS MATERIALIZED (SELECT it.i, it.e, it.id, n.id IS NOT NULL AS here, n.rev, public.b2_json(n.body) AS b,
                             EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AS ended, coalesce(fl.names, '{}') AS fm,
                             ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(it.id::text), '[]')) ORDER BY 1) AS lm,
                             CASE WHEN it.i = 0 THEN (SELECT ld.name FROM public.landed ld WHERE ld.setup = it.id AND ld.scope = place LIMIT 1) END AS other
                        FROM it LEFT JOIN public.node n ON n.id = it.id LEFT JOIN fl ON fl.id = it.id),
  ow AS MATERIALIZED (SELECT rd.*, ARRAY(SELECT DISTINCT u FROM unnest(rd.fm || rd.lm) u ORDER BY 1) AS mgrs FROM rd),
  ad AS MATERIALIZED (SELECT ow.*, CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0
                                          THEN public.core_apply_adoptable(id, mgr, e->'body'->>'kind') END AS adopt,
       -- filed in nothing landed, and in the names of a group that this manager alone lists: it goes with the group. It is the group's own
       -- record at that key, not one an alias leads to, the operator wrote every revision, the caller sees it, its kind is the desired one
       -- and none of access, and its body names no other package
       CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0 AND lists->(e->>'space') = jsonb_build_array(mgr) THEN
              id = public.core_space_key_id((e->>'space')::uuid, e->>'key') AND b->>'kind' = e->'body'->>'kind' AND b->>'kind' <> ALL ('{Setup,Person,PersonIdentity,Credential,Invites,SigninPairs,Group,Grant,Connection,Identity}'::text[])
              AND (NOT b ? 'package' OR b->>'package' = mgr) AND public.core_may_see(id) AND public.core_apply_op_written(id)
              AND NOT EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = id OR ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = id AND l.kind = 5
                                                                                      UNION SELECT c.anc FROM public.closure c WHERE c.node = id AND c.kind = 5))
            ELSE false END AS in_group FROM ow),
  ju AS MATERIALIZED (SELECT ad.*, CASE
      WHEN NOT here THEN 'create'
      WHEN i = 0 THEN                                              -- the setup: M's landed one, or a Setup named M landed nowhere
        CASE WHEN id = cur OR (other IS NULL AND b->>'kind' = 'Setup' AND b->>'name' = mgr AND public.core_may_see(id)) THEN 'owned' END
      WHEN mgrs = ARRAY[mgr] OR adopt IS NOT NULL OR in_group THEN 'owned' END AS was FROM ad)
  SELECT array_agg(CASE WHEN was = 'owned' THEN CASE WHEN b IS NOT DISTINCT FROM e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END   -- an
                        ELSE was END ORDER BY i),                  -- adopted record is an edit, even of the same body: its rev is checked as it is written
         array_agg(was = 'owned' AND ended ORDER BY i), array_agg(rev ORDER BY i),
         conflicts || coalesce(jsonb_agg(jsonb_strip_nulls(CASE
           WHEN i = 0 THEN jsonb_build_object('key', e->>'key', 'id', id, 'holder', other,
                  'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(id) THEN 'not this manager''s setup' ELSE 'hidden' END)
           WHEN cardinality(mgrs) > 0 THEN                         -- owned by another manager too, or only: refused, not picked
             jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                  'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END)
           ELSE jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id,
                  -- a collection whose key is in the folder of other packages' Setups in force: they are named, also when one is this
                  -- package under an older name, since that Setup is to be ended first (core_apply_adoptable)
                  'folder_held_by', CASE WHEN e->'body'->>'kind' = 'Collection' AND public.core_may_see(id) THEN
                     (SELECT jsonb_agg(jsonb_build_object('name', o.name, 'setup', o.setup) ORDER BY o.name) FROM public.landed o
                       WHERE o.scope = place AND o.name <> mgr AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(ju.id, 'collection')
                         AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup)) END,
                  'why', CASE WHEN public.core_may_see(id) THEN 'in no setup' ELSE 'hidden' END) END) ORDER BY i) FILTER (WHERE was IS NULL), '[]'),
         coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'kind', b->>'kind', 'rev', rev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = ju.id OR l.src = ju.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped(CASE WHEN by_rows THEN public.core_pkg_said_by_others(ju.id, false) ELSE
                        (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = ju.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z) END),
                     -- every record under it (closure): the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || coalesce(adopt, jsonb_build_object('by', 'group', 'group', e->>'space')) ORDER BY i) FILTER (WHERE adopt IS NOT NULL OR in_group), '[]')
    INTO states, back, revs, conflicts, adopted FROM ju;

  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  WITH x AS MATERIALIZED (
    SELECT o.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5 UNION SELECT u FROM unnest(mine) u) o
     WHERE o.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = o.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)),
  h AS MATERIALIZED (SELECT x.id, ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                                         WHERE l.src = x.id AND l.kind = 5 ORDER BY 1) AS fm,
                            ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(x.id::text), '[]')) ORDER BY 1) AS lm FROM x),
  m AS MATERIALIZED (SELECT h.*, ARRAY(SELECT DISTINCT u FROM unnest(h.fm || h.lm) u ORDER BY 1) AS mgrs FROM h)
  SELECT coalesce(array_agg(m.id ORDER BY m.id) FILTER (WHERE m.mgrs = ARRAY[mgr]), '{}'),
         conflicts || coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', m.id, 'holder', to_jsonb(m.mgrs), 'filed_in', to_jsonb(m.fm),
                     'listed_by', to_jsonb(m.lm), 'why', 'more than one manager',
                     'key', CASE WHEN by_rows THEN public.core_pkg_made_key(m.id)->>'key' ELSE
                       (SELECT f.body->>'key' FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) END))
                     ORDER BY m.id) FILTER (WHERE m.mgrs IS DISTINCT FROM ARRAY[mgr]), '[]')
    INTO gone_ids, conflicts FROM m;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing OR again THEN
    WITH o AS MATERIALIZED (SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v)),
    f AS MATERIALIZED (SELECT DISTINCT o.id, ld.name FROM o JOIN public.link l ON l.src = o.id AND l.kind = 5
                              JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                       UNION SELECT o.id, jsonb_array_elements_text(coalesce(lists->(o.id::text), '[]')) FROM o),
    h AS MATERIALIZED (SELECT f.id, jsonb_agg(f.name ORDER BY f.name) AS names FROM f WHERE f.name <> mgr GROUP BY 1)
    SELECT coalesce(array_agg(o.id ORDER BY o.key), '{}'),
           conflicts || coalesce(jsonb_agg(jsonb_build_object('key', o.key, 'id', o.id, 'holder', h.names, 'why', 'moving between managers')
                                           ORDER BY o.key) FILTER (WHERE h.id IS NOT NULL), '[]')
      INTO nown, conflicts FROM o LEFT JOIN h ON h.id = o.id;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts)
           || CASE WHEN again THEN '{"land_again": true}'::jsonb ELSE '{}' END;   -- only a kept Setup's answer has it
  END IF;
  -- the links and grants the set names that are not there live, each name looked up once
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  asked AS MATERIALIZED (
    SELECT it.i, false AS held, (x->>'kind')::smallint AS kind, nullif(x->>'dst', '')::uuid AS at, nullif(x->>'dst_space', '')::uuid AS sp, x->>'dst_key' AS k
      FROM it, jsonb_array_elements(coalesce(it.e->'links', '[]')) x
    UNION ALL SELECT it.i, true, (x->>'kind')::smallint, nullif(x->>'holder', '')::uuid, nullif(x->>'holder_space', '')::uuid, x->>'holder_key'
      FROM it, jsonb_array_elements(coalesce(it.e->'grants', '[]')) x),
  named AS MATERIALIZED (SELECT d.sp, d.k, public.core_apply_id(me, d.sp, d.k) AS id FROM (SELECT DISTINCT a.sp, a.k FROM asked a WHERE a.at IS NULL) d),
  wanted AS MATERIALIZED (SELECT DISTINCT a.i, a.held, a.kind, ids[a.i + 1] AS me, coalesce(a.at, n.id) AS other
                            FROM asked a LEFT JOIN named n ON a.at IS NULL AND n.k = a.k AND n.sp IS NOT DISTINCT FROM a.sp),
  miss AS MATERIALIZED (SELECT w.* FROM wanted w WHERE NOT EXISTS (
      SELECT 1 FROM public.link l WHERE l.src = CASE WHEN w.held THEN w.other ELSE w.me END AND l.dst = CASE WHEN w.held THEN w.me ELSE w.other END
         AND l.kind = w.kind AND (l.until IS NULL OR l.until > now()))
    AND NOT (w.held AND public.core_apply_through_group(mgr, nullif(items->w.i->>'space', '')::uuid, w.other, w.me, w.kind))),
  per AS MATERIALIZED (SELECT m.i, jsonb_agg(jsonb_build_object('kind', m.kind, 'dst', m.other) ORDER BY m.kind, m.other) FILTER (WHERE NOT m.held) AS ml,
                              jsonb_agg(jsonb_build_object('kind', m.kind, 'holder', m.other) ORDER BY m.kind, m.other) FILTER (WHERE m.held) AS mg,
                              coalesce(bool_or(NOT m.held AND m.kind = 5 AND m.other = st), false) AS files FROM miss m GROUP BY 1)
  SELECT jsonb_agg(jsonb_build_object('i', it.i, 'id', it.id, 'state', states[it.i + 1], 'unend', back[it.i + 1], 'rev', revs[it.i + 1],
                                      'kind', it.e->'body'->>'kind', 'links', coalesce(per.ml, '[]'), 'grants', coalesce(per.mg, '[]')) ORDER BY it.i),
         coalesce((SELECT jsonb_agg(jsonb_build_object('src', CASE WHEN m.held THEN m.other ELSE m.me END, 'dst', CASE WHEN m.held THEN m.me ELSE m.other END,
                                                       'kind', m.kind, 'key', items->m.i->>'key') ORDER BY m.i, m.held, m.kind, m.other) FROM miss m), '[]'),
         -- carried by the target setup once the apply is written
         coalesce(array_agg(it.id ORDER BY it.i) FILTER (WHERE it.i > 0 AND (per.files
             OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = it.id AND l.dst = st AND l.kind = 5))), '{}')
    INTO got, adds, filed FROM it LEFT JOIN per ON per.i = it.i;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict, unless they go with a group it lists (in_group)
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what this manager alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', CASE WHEN by_rows THEN public.core_pkg_edited_by_others(x.id) ELSE
                                 EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_place_hand(f.by)) END,
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_place_hand(l.by) LIMIT 1000) z),
           'facts_by_others', CASE WHEN by_rows THEN public.core_pkg_said_by_others(x.id, true) ELSE
                              (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_place_hand(f.by) LIMIT 1000) z) END)) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 CASE WHEN by_rows THEN public.core_pkg_made_key(n.id) ELSE
                   (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) END AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing OR again THEN
    -- a kind reads its own records only, by their heads
    FOR k IN SELECT e->'body' AS b, e->'body'->>'name' AS name, e->'body'->>'shape' AS shape
               FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
              WHERE t.o > 1 AND e->'body'->>'kind' = 'Kind' AND e->'body'->>'name' IS NOT NULL AND ids[t.o::int] = ANY (filed)
              ORDER BY 2 LOOP
      carried := carried || k.name;
      IF k.shape = 'Kind/2' THEN
        kspec := k.b - 'kind' - 'name' - 'shape' - 'mode';
        flds := ARRAY(SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(k.b->'fields') = 'object' THEN k.b->'fields' ELSE '{}' END));
      ELSE
        kspec := NULL;
        flds := ARRAY(SELECT jsonb_array_elements_text(CASE WHEN jsonb_typeof(k.b->'fields') = 'array' THEN k.b->'fields' ELSE '[]' END));
      END IF;
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
       WHERE x.b->>'kind' = k.name
         AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.b2_shape(x.b, kspec, x.b)) > 0 ELSE false END
              OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
      IF cnt > 0 THEN
        misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                     'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      END IF;
      gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
      IF cardinality(gone) > 0 THEN
        SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
          SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = place AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
       WHERE x.b->>'kind' = k.name;
      frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
    END LOOP;
    -- declarations the landing alters: the GlobalDeclarations the target setup carries (keys the core reads) against landed_decl
    WITH nw AS (SELECT DISTINCT ON (e->'body'->>'key') e->'body'->>'key' AS key, e->'body'->'value' AS value
                  FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                 WHERE t.o > 1 AND e->'body'->>'kind' = 'GlobalDeclaration' AND jsonb_typeof(e->'body'->'key') = 'string'
                   AND ids[t.o::int] = ANY (filed) AND public.b2_decl_key(e->'body'->>'key') IS NOT NULL ORDER BY e->'body'->>'key'),
         od AS (SELECT d.key, d.value FROM public.landed_decl d WHERE d.name = mgr)
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw WHERE nw.key NOT IN (SELECT od.key FROM od)), '[]'),
             'changed', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw JOIN od ON od.key = nw.key WHERE od.value IS DISTINCT FROM nw.value), '[]'),
             'removed', coalesce((SELECT jsonb_agg(od.key ORDER BY od.key) FROM od WHERE od.key NOT IN (SELECT nw.key FROM nw)), '[]'))
      INTO decls;
    -- held ids the landing alters: the target setup's list against landed_hold
    nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                     WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
             'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  -- 4. access: every grant, membership and filing the apply adds, links reaching outside the set, and what the core cannot judge
  WITH p AS MATERIALIZED (SELECT x->>'key' AS key, (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind
                            FROM jsonb_array_elements(adds) x),
  f AS MATERIALIZED (SELECT p.key, p.src, p.dst FROM p WHERE p.kind = 5),
  onto AS MATERIALIZED (SELECT d.dst, a.src, a.kind FROM (SELECT DISTINCT f.dst FROM f) d CROSS JOIN LATERAL public.core_apply_reach(d.dst) a
                        UNION SELECT p.dst, p.src, p.kind FROM p WHERE p.kind IN (2, 3)),
  -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
  more AS MATERIALIZED (SELECT f.src AS node, f.dst, o.src, o.kind FROM f JOIN onto o ON o.dst = f.dst
                        EXCEPT SELECT f.src, f.dst, b.src, b.kind FROM f CROSS JOIN LATERAL public.core_apply_reach(f.src) b),
  inh AS MATERIALIZED (SELECT m.node, m.dst, jsonb_agg(jsonb_build_object('holder', m.src, 'kind', CASE WHEN m.kind = 2 THEN 'see' ELSE 'change' END)
                                                       ORDER BY m.src, m.kind) AS holders FROM more m GROUP BY 1, 2)
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'node', p.dst, 'kind', CASE WHEN p.kind = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p.src) ORDER BY p.key, p.kind::text, p.src::text) FROM p WHERE p.kind IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'group', p.dst) ORDER BY p.key, p.dst::text) FROM p WHERE p.kind = 1), '[]'),
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', f.key, 'into', f.dst, 'inherits', coalesce(inh.holders, '[]')) ORDER BY f.key, f.dst::text)
                           FROM f LEFT JOIN inh ON inh.node = f.src AND inh.dst = f.dst), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'kind', p.kind, 'dst', p.dst) ORDER BY p.key, p.kind::text, p.dst::text)
                           FROM p WHERE p.kind NOT IN (2, 3) AND p.dst <> ALL (ids)), '[]'))
    INTO acc;
  -- what the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), link kinds whose
  -- meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities, credentials,
  -- invites, sign-in pairs, groups, grants, connections) written or retired
  IF decls <> '{}' AND (jsonb_array_length(decls->'added') + jsonb_array_length(decls->'changed') + jsonb_array_length(decls->'removed')) > 0 THEN
    unk := unk || to_jsonb('declarations altered'::text);
  END IF;
  IF hids <> '{}' AND (jsonb_array_length(hids->'added') + jsonb_array_length(hids->'removed')) > 0 THEN
    unk := unk || to_jsonb('held ids altered'::text);
  END IF;
  IF jsonb_array_length(unread) > 0 THEN                       -- what another manager owns by its list is not known: one may move here
    unk := unk || to_jsonb('lists unreadable'::text);
  END IF;
  unk := unk || coalesce((SELECT jsonb_agg(DISTINCT 'link kind ' || (p->>'kind')) FROM jsonb_array_elements(adds) p
                                   WHERE (p->>'kind')::int IN (4, 6, 7)), '[]')
                     || coalesce((SELECT jsonb_agg(DISTINCT 'a ' || x.kind || ' record written or retired') FROM (
                                    SELECT w->>'kind' AS kind FROM jsonb_array_elements(got) w WHERE w->>'state' IN ('create', 'edit') OR (w->>'unend')::boolean
                                    UNION SELECT w->>'kind' FROM jsonb_array_elements(retire) w) x
                                   WHERE x.kind IN ('Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant',
                                                    'Connection')), '[]');
  -- holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
  -- or granted change on it by this apply: such a holder could file records into it, and so claim them for M
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') INTO setters FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_place_hand(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_place_hand((p->>'src')::uuid)) s;
  RETURN CASE WHEN again THEN '{"land_again": true}'::jsonb ELSE '{}' END || jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_apply_diff(text, jsonb) TO core_app;
