-- What         a release of a package in force may keep its Setup and file only what is new to it, behind the core setting one_setup, which ships off
-- Rows         none written, changed or deleted. The table landed_name is made empty: each landing from now on adds the Kind and tool
--              names its Setup lists, and an erase takes them with the landing it removes; a row counts only while the package's row
--              in landed stands. The version in force is the row landed has already
-- Access       nobody sees more or less: off, every release runs as before. On, a package keeps its Setup only while the rights on it are the
--              ones its release gives, holder and kind alike, the operator's side apart; otherwise it makes a new one, as off. A Setup that
--              may be kept holds still from that check to the end of the release. A record that leaves a kept Setup is taken out of it,
--              each holder of a right on the Setup keeping that right on it, so a right given on the Setup later reaches only what is in
--              force; when it comes back the package takes it in again at its key. A landing reads only the live filings of records
--              that have not ended. No new function has a grant to the application; landed_name has the rights of landed: the
--              application reads the rows of "all" and of a scope it may see, and writes none
-- Way back     145.undo.sql, or the program of step 144 on this database; while this program runs, the setting back to false, in effect at
--              the next release
-- from_sql: e4554995c7c163b2
-- compat_min: 56
SET ROLE core_owner;

-- Every Kind and tool name that a Setup of a package landed in a scope ever listed: what a package gave up is known when it keeps one
-- Setup for all its versions. A row counts only while the package's row in landed stands (core_release_taken joins the two)
CREATE TABLE landed_name (
  scope   uuid NOT NULL,
  package text NOT NULL,
  sort    text NOT NULL CHECK (sort IN ('Kind', 'tool')),
  name    text NOT NULL,
  PRIMARY KEY (scope, package, sort, name)
);
CREATE INDEX landed_name_name ON landed_name (sort, name);
GRANT SELECT ON landed_name TO core_app;
ALTER TABLE landed_name ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_name FORCE ROW LEVEL SECURITY;
CREATE POLICY landed_name_see ON landed_name FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));


CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('one_setup', 'false'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was jsonb;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers "all"'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'one_setup' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'one_setup is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'runs_keep_days' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$') THEN
      RAISE EXCEPTION 'runs_keep_days is a whole number of days from 1 to 9999, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;

CREATE OR REPLACE FUNCTION core_one_setup() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- a value set wins over the default, both ways
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'one_setup'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'one_setup')) = 'true'::jsonb;
END$$;

CREATE OR REPLACE FUNCTION core_apply_kept_setup(mgr text, grants jsonb) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_apply_leaving(d jsonb, ended jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(l.src ORDER BY l.src), '[]') FROM public.link l
   WHERE public.core_one_setup() AND d#>>'{base,setup}' = d->>'setup' AND l.dst = (d->>'setup')::uuid AND l.kind = 5
     AND l.by = (SELECT public.core_keeper_now())
     AND l.src::text IN (SELECT e->>'id' FROM jsonb_array_elements(coalesce(d->'retire', '[]') || ended) e) $$;

CREATE OR REPLACE FUNCTION core_apply_let_go(st uuid, leaving jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.link (src, dst, kind, until) SELECT g.src, x::uuid, g.kind, g.until FROM jsonb_array_elements_text(leaving) x
    JOIN public.link g ON g.dst = st AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()) ON CONFLICT DO NOTHING;
  DELETE FROM public.link l WHERE l.dst = st AND l.kind = 5 AND l.src IN (SELECT x::uuid FROM jsonb_array_elements_text(leaving) x) $$;

CREATE OR REPLACE FUNCTION b2_filed(st uuid) RETURNS TABLE (id uuid, b jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src
   WHERE l.dst = st AND l.kind = 5 AND (l.until IS NULL OR l.until > now()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n.id) $$;

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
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

CREATE OR REPLACE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); place CONSTANT uuid := public.core_place_now();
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
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = ju.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z)),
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
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1)))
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
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_place_hand(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_place_hand(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_place_hand(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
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

CREATE OR REPLACE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT f.b FROM public.b2_filed(st) f LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM public.b2_filed(st) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again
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
    FROM public.b2_filed(st) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND public.core_place_of(lo.scope) IN (SELECT u.place FROM public.core_places_up(public.core_place_of(sc)) u) AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters: only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- the records of those kinds, found by their heads and read once, whatever the number of kinds: each body is parsed once (OFFSET 0 keeps
  -- the parse inside the read) and met with the kinds by name; the first kind by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = ANY (todo)) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND public.core_kind_reaches(sc, lk.kname, x.id)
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

CREATE OR REPLACE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; k text; ok boolean; bad text; i text; ks text[] := '{}'; vs jsonb[] := '{}'; carried uuid[]; hj jsonb; h uuid;
        gone text[];
BEGIN
  IF sc <> '00000000-0000-0000-0000-000000000001' THEN RETURN; END IF;   -- declarations count only on "all"
  SELECT public.b2_json(n.body)->'holds' INTO hj FROM public.node n WHERE n.id = st;
  IF hj IS NOT NULL AND (jsonb_typeof(hj) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(hj) x
        WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')) THEN
    RAISE EXCEPTION 'setup %: holds is a list of node ids', nm USING ERRCODE = '23514';
  END IF;
  carried := ARRAY(SELECT DISTINCT (x #>> '{}')::uuid FROM jsonb_array_elements(coalesce(hj, '[]')) x);
  FOREACH h IN ARRAY carried LOOP
    IF h = '00000000-0000-0000-0000-000000000001' OR h = public.core_operator()
       OR EXISTS (SELECT 1 FROM public.core_identity c WHERE c.id = h) THEN
      RAISE EXCEPTION 'setup % may not hold %: "all", the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF h = public.core_operator_group() OR public.core_operator_member(h) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                 AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                 AND (a.src = h OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = h AND c.anc = a.src AND c.kind = 1))) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF NOT public.core_may_change(h) THEN
      RAISE EXCEPTION 'setup % holds %, which the lander may not change', nm, h USING ERRCODE = '42501';
    END IF;
    SELECT x.name INTO k FROM public.landed_hold x WHERE x.id = h AND x.name <> nm;
    IF FOUND THEN RAISE EXCEPTION 'setup % holds %, which setup % holds: one setup an id', nm, h, k USING ERRCODE = '23514'; END IF;
  END LOOP;
  FOR d IN SELECT f.b FROM public.b2_filed(st) f LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'GlobalDeclaration' OR jsonb_typeof(d.b->'key') IS DISTINCT FROM 'string';
    k := d.b->>'key';
    ok := public.b2_decl_key(k);
    CONTINUE WHEN ok IS NULL;                                            -- not a key the core reads
    IF NOT ok THEN RAISE EXCEPTION 'setup % declares %: not a key the core reads', nm, k USING ERRCODE = '23514'; END IF;
    IF NOT d.b ? 'value' THEN RAISE EXCEPTION 'setup % declares % with no value', nm, k USING ERRCODE = '23514'; END IF;
    bad := public.b2_decl_bad(k, d.b->'value');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'setup %: %', nm, bad USING ERRCODE = '23514'; END IF;
    IF k LIKE 'web.host:%' AND EXISTS (SELECT 1 FROM public.core_settings() s
         CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(coalesce(s.value, s.fallback)) = 'array'
                                                           THEN coalesce(s.value, s.fallback) ELSE '[]' END) o
         WHERE s.key = 'own_hosts' AND (substr(k, 10) = o OR substr(k, 10) LIKE '%.' || o)) THEN
      RAISE EXCEPTION 'setup % declares %: the brain''s own serving host is never a package''s', nm, k USING ERRCODE = '23514';
    END IF;
    FOREACH i IN ARRAY public.b2_decl_ids(k, d.b->'value') LOOP
      ok := i ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
      IF ok THEN ok := i::uuid = ANY (carried); END IF;
      IF NOT ok THEN
        RAISE EXCEPTION 'setup %: % names %, which the setup does not hold', nm, k, i USING ERRCODE = '23514';
      END IF;
    END LOOP;
    -- write.rule (access/rules.sql): a package's row names a Kind this same setup declares (landed just before, b2_land_kinds)
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = sc AND lk.setup = st
                                               AND lk.kname = split_part(k, ':', 6) AND lk.fields IS NOT NULL) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule names only a kind the same setup declares', nm, k USING ERRCODE = '23514';
    END IF;
    -- the owner's yes, in the database
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.core_write_rule_yes y WHERE y.key = k) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule widens who may write, and lands only with the operator''s approval (core_write_rule_yes)', nm, k
        USING ERRCODE = '42501';
    END IF;
    IF k = ANY (ks) THEN RAISE EXCEPTION 'setup % declares % twice', nm, k USING ERRCODE = '23514'; END IF;
    ks := ks || k; vs := vs || (d.b->'value');
  END LOOP;
  SELECT x.key, x.name INTO d FROM public.landed_decl x WHERE x.key = ANY (ks) AND x.name <> nm ORDER BY x.key LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'declaration % is landed by setup %: one setup a key', d.key, d.name USING ERRCODE = '23514';
  END IF;
  -- (6) what the older version held and this one does not: released, with every declaration that named it
  gone := ARRAY(SELECT x.id::text FROM public.landed_hold x WHERE x.name = nm AND NOT x.id = ANY (carried));
  IF cardinality(gone) > 0 THEN
    DELETE FROM public.landed_decl x WHERE public.b2_decl_ids(x.key, x.value) && gone;
  END IF;
  DELETE FROM public.landed_hold WHERE name = nm;
  INSERT INTO public.landed_hold (id, setup, name) SELECT u, st, nm FROM unnest(carried) u;
  DELETE FROM public.landed_decl WHERE name = nm;                       -- the older version's keys, the dropped ones included
  INSERT INTO public.landed_decl (key, setup, name, value, by)
    SELECT ks[j], st, nm, vs[j], public.core_caller() FROM generate_subscripts(ks, 1) j;
END$$;

CREATE OR REPLACE FUNCTION core_link_names() RETURNS TABLE (code int, name text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (x.code) x.code, x.name FROM (
    SELECT (CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'code' ELSE e.key END) AS c,
           CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'name' ELSE e.value #>> '{}' END AS name, ld.at, n.id
      FROM public.landed ld
      JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND (l.until IS NULL OR l.until > now())
      JOIN public.node n ON n.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) j
      LEFT JOIN LATERAL jsonb_each(CASE WHEN j.b->>'kind' = 'LinkKinds' AND jsonb_typeof(j.b->'names') = 'object' THEN j.b->'names' END) e ON true
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND j.b->>'kind' IN ('LinkKind', 'LinkKinds')
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = n.id)) y
  CROSS JOIN LATERAL (SELECT CASE WHEN y.c ~ '^[0-9]{3,5}$' THEN y.c::int END AS code, y.name) x
  WHERE x.code BETWEEN 100 AND 32767 AND x.code <> 110 AND x.name ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'
  ORDER BY x.code, y.at, y.id $$;

CREATE OR REPLACE FUNCTION b2_land_at(sc uuid, st uuid, again boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb;
BEGIN
  IF NOT public.core_may_see(st) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = st FOR SHARE;   -- the body as it is once any end or edit still open is over
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  -- an ended setup does not land. Its row is held (above): nobody ends it or brings it back until this landing is over
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = st) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = sc AND name = nm FOR UPDATE;
  IF again AND prev.setup IS DISTINCT FROM st THEN
    RAISE EXCEPTION 'setup % is not the one in force here: land it with a link', nm USING ERRCODE = '23514';
  END IF;
  IF FOUND AND (v < prev.version OR v = prev.version AND NOT again) THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT f.id, f.b FROM public.b2_filed(st) f LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(sc, st, prev.setup, nm);   -- the kinds it carries
  PERFORM public.b2_land_decls(sc, st, nm);   -- on "all": the declarations it carries (packages/declarations.sql)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT f.b FROM public.b2_filed(st) f LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (sc, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || st || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND sc = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (sc, nm, st, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  INSERT INTO public.landed_name (scope, package, sort, name)
    SELECT sc, nm, s.sort, s.name FROM public.core_release_setup_names(sb) s WHERE sb->>'kind' = 'Setup'
    ON CONFLICT DO NOTHING;
END$$;

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind = 110 THEN PERFORM public.b2_land_at(NEW.src, NEW.dst, false); END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_release_one_setup(recs public.core_release_record[], heads jsonb) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE s public.core_release_record; kept uuid; i int;
BEGIN
  FOR s IN SELECT x.* FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup' LOOP
    kept := public.core_apply_kept_setup(heads->(s.rel - 1)->>'package', s.grants);
    CONTINUE WHEN kept IS NULL OR kept = s.id OR EXISTS (SELECT 1 FROM unnest(recs) x WHERE x.id = kept)
               OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = s.id);   -- this version's own Setup, written and waiting, lands
    FOR i IN 1 .. cardinality(recs) LOOP
      CONTINUE WHEN recs[i].rel <> s.rel;
      IF recs[i].id = s.id THEN recs[i].id := kept; END IF;
      recs[i].links := replace(recs[i].links::text, s.id::text, kept::text)::jsonb;
      recs[i].grants := replace(recs[i].grants::text, s.id::text, kept::text)::jsonb;
      recs[i].names := replace(recs[i].names::text, s.id::text, kept::text)::jsonb;
    END LOOP;
  END LOOP;
  RETURN recs;
END$$;

CREATE OR REPLACE FUNCTION core_release_ready(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.core_release_record; i int; old text; ob jsonb; moved jsonb; was jsonb; st uuid; landed boolean; made text[];
BEGIN
  SELECT x.id INTO st FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup';
  landed := EXISTS (SELECT 1 FROM public.landed l WHERE l.setup = st AND l.scope = public.core_place_now()   -- this very version in force
                      AND to_jsonb(l.version) = (SELECT x.body->'version' FROM unnest(recs) x WHERE x.id = st));
  FOR i IN 1 .. cardinality(recs) LOOP
    r := recs[i];
    IF r.once THEN
      SELECT n.body, public.b2_json(n.body) INTO old, ob FROM public.node n WHERE n.id = r.id AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id);
      IF NOT FOUND THEN CONTINUE; END IF;
      SELECT coalesce(jsonb_object_agg(f, r.body->f), '{}') INTO moved FROM unnest(r.owns) f WHERE r.body ? f AND ob->f IS DISTINCT FROM r.body->f;
      IF moved <> '{}' THEN
        IF ob->>'version' ~ '^v[0-9]{1,9}$' THEN moved := moved || jsonb_build_object('version', 'v' || (substr(ob->>'version', 2)::bigint + 1)); END IF;
        IF ob ? 'last_change' OR r.body ? 'last_change' THEN moved := moved || '{"last_change": "The package updated the default"}'; END IF;
        old := public.core_release_with(old, moved);
      END IF;
      r.said := old; r.body := public.b2_json(old);
    ELSIF r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2' THEN
      SELECT public.b2_json(n.body) INTO was FROM public.node n WHERE n.id = r.id;
      IF (CASE WHEN landed THEN FOUND AND was->>'mode' IS DISTINCT FROM 'refuse' ELSE public.core_release_waits(r.body) > 0 END) THEN
        r.said := public.core_release_without(r.said, 'mode'); r.body := r.body - 'mode';
      END IF;
    ELSIF r.body->>'kind' = 'PackageRelease' AND NOT r.body ? 'groups_made' THEN
      made := ARRAY(SELECT DISTINCT g FROM (
        SELECT unnest(public.core_release_groups_made(me, pkg)) AS g
        UNION SELECT m->>1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r.body->'members') = 'array' THEN r.body->'members' ELSE '[]' END) m
        UNION SELECT q.sent FROM unnest(recs) q WHERE q.body->>'kind' = 'Group' AND q.space IS NULL AND position('@' IN q.sent) = 0
                 AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = q.id)) z WHERE g IS NOT NULL ORDER BY g);
      IF cardinality(made) > 0 THEN
        r.said := public.core_release_with(r.said, jsonb_build_object('groups_made', made)); r.body := r.body || jsonb_build_object('groups_made', made);
      END IF;
    ELSE CONTINUE;
    END IF;
    recs[i] := r;
  END LOOP;
  RETURN recs;
END$$;

CREATE OR REPLACE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE st public.core_release_record; own public.core_release_record[]; rel jsonb; rname text; d jsonb := '{}'; f jsonb; ended jsonb := '[]'; moved jsonb := '[]'; marks jsonb; passed jsonb; again jsonb := '[]'; bad jsonb; leaving jsonb := '[]';
        place CONSTANT uuid := public.core_place_now();
BEGIN
  SELECT r.* INTO st FROM unnest(recs) r WHERE r.body->>'kind' = 'Setup';
  SELECT r.body INTO rel FROM unnest(recs) r WHERE r.body->>'kind' = 'PackageRelease';
  rname := pkg || '@' || ver;
  own := public.core_release_own(recs);
  IF st.id IS NOT NULL THEN
    d := public.core_apply_diff(st.body->>'name', (SELECT jsonb_agg(jsonb_build_object('key', r.key, 'id', r.id, 'space', r.space, 'body', r.body, 'links', r.links, 'grants', r.grants) ORDER BY i)
                                          FROM unnest(own) WITH ORDINALITY r(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i)));
    IF jsonb_array_length(d->'conflicts') > 0 THEN
      SELECT jsonb_agg(jsonb_build_object('package', pkg, 'what', 'taken', 'name', coalesce(k.sent, c->>'key', c->>'id', st.sent), 'why',
               (c->>'why') || coalesce(': ' || CASE jsonb_typeof(c->'holder') WHEN 'array' THEN (SELECT string_agg(h, ', ') FROM jsonb_array_elements_text(c->'holder') h) ELSE c->>'holder' END, '')) ORDER BY x.o)
        INTO bad FROM jsonb_array_elements(d->'conflicts') WITH ORDINALITY x(c, o) LEFT JOIN unnest(own) k ON k.id::text = c->>'id';
      RETURN jsonb_build_object('ways', bad);
    END IF;
    IF rel IS NOT NULL THEN
      -- an automation is in one setup only: the worker runs what a setup in force holds
      SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 5) ORDER BY l.src), '[]') INTO moved FROM unnest(own) r JOIN public.link l ON l.src = r.id AND l.kind = 5
       WHERE r.body->>'kind' = 'Automation' AND (d->>'landing')::boolean AND l.dst::text = d#>>'{base,setup}';
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e->>'id', 'key', e->>'key',
             'says', CASE WHEN rel IS NOT NULL AND e->>'kind' IN ('Automation', 'Contribution') THEN 'retired by release:' || rname END)) ORDER BY o), '[]') INTO ended
      FROM jsonb_array_elements(d->'retire') WITH ORDINALITY x(e, o) JOIN public.node n ON n.id = (e->>'id')::uuid
     WHERE rel IS NULL OR public.core_release_may_end(n.id, public.b2_json(n.body));
  END IF;
  IF rel IS NOT NULL THEN
    ended := ended || coalesce((SELECT jsonb_agg(e) FROM jsonb_array_elements(public.core_release_retired(me, pkg, ver, recs)) e
                                 WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(ended) x WHERE x->>'id' = e->>'id')), '[]');
    -- everyone sees again what the release in force is kept against
    SELECT coalesce(jsonb_agg(jsonb_build_object('src', place, 'dst', n.id, 'kind', 2)), '[]') INTO again FROM public.node n
     WHERE n.id = public.core_release_key(me, rel->>'base') AND rel->>'base' LIKE 'release:%'
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = place AND l.dst = n.id AND l.kind = 2 AND l.until IS NULL);
  END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]') INTO f FROM public.core_release_fit(recs) x;
  marks := public.core_release_marks(recs, f, rname);
  SELECT coalesce(jsonb_agg(m || '{"stage": "passed by", "why": ["nobody may change it since an erase"]}'::jsonb) FILTER (WHERE public.core_erase_locked((m->>'id')::uuid)), '[]'),
         coalesce(jsonb_agg(m) FILTER (WHERE NOT public.core_erase_locked((m->>'id')::uuid)), '[]')
    INTO passed, marks FROM jsonb_array_elements(marks) m;
  leaving := public.core_apply_leaving(d, ended);
  RETURN jsonb_build_object('ways', '[]'::jsonb, 'plan', coalesce(d->'items', '[]'), 'base', d->'base', 'landing', coalesce(d->'landing', 'false'), 'setup', d->'setup', 'ended', ended, 'moved', moved,
    'beside', public.core_release_beside(public.core_release_rest(recs)), 'dropped', CASE WHEN rel IS NULL THEN '[]' ELSE public.core_release_dropped(me, pkg, ver, rel) END, 'again', again, 'fit', f, 'marks', marks, 'passed', passed,
    'held', (SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'what', 'misfits', 'name', m->>'id', 'why', format('%s does not fit (%s), and only who made it may take back the rights on it', m->>'id', m#>>'{why,0}')) ORDER BY m->>'id'), '[]')
               FROM jsonb_array_elements(marks) m WHERE NOT public.core_may_change((m->>'id')::uuid) OR (m->>'stage' = 'substrate' AND EXISTS (
                 SELECT 1 FROM public.link l JOIN public.core_creator c ON c.node = l.dst AND c.holder <> me WHERE l.dst = (m->>'id')::uuid AND l.kind = 3 AND l.src <> me AND c.holder IN (l.src, l.by)))),
    'taken', (SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 3) ORDER BY l.dst, l.src), '[]') FROM jsonb_array_elements(marks) m JOIN public.link l ON l.dst = (m->>'id')::uuid AND l.kind = 3
                WHERE m->>'stage' = 'substrate' AND l.src <> me))
    || CASE WHEN (d->>'land_again')::boolean THEN '{"land_again": true}'::jsonb ELSE '{}' END
    || CASE WHEN leaving <> '[]' THEN jsonb_build_object('leaving', leaving) ELSE '{}' END;
END$$;

CREATE OR REPLACE FUNCTION core_release_do(me uuid, pkg text, ver text, recs public.core_release_record[], p jsonb, source jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE rname text := pkg || '@' || ver; e jsonb; r record; inst uuid;
BEGIN
  -- a field the package still owns in a record that people edit: said on the record, for its readers
  FOR r IN SELECT x.id, x.body FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) i ON i->>'id' = x.id::text WHERE x.once AND i->>'state' = 'edit' LOOP
    PERFORM public.core_release_say(r.id, jsonb_strip_nulls(jsonb_build_object('kind', 'changed', 'what', 'The package updated the default', 'why', rname, 'where', pkg,
      'version', CASE WHEN r.body->>'version' ~ '^v[0-9]+$' THEN r.body->'version' END)), 'install: ' || rname);
  END LOOP;
  PERFORM public.core_release_write(public.core_release_own(recs), p->'plan');
  PERFORM public.core_release_unlink(p->'moved');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'ended') x LOOP
    IF e ? 'says' THEN
      PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'retired', 'release', 'release:' || rname, 'says', e->>'says'), 'install:' || rname);
    END IF;
    PERFORM public.core_end((e->>'id')::uuid, 'retired');
  END LOOP;
  IF p ? 'leaving' THEN PERFORM public.core_apply_let_go((p->>'setup')::uuid, p->'leaving'); END IF;
  IF (p->>'landing')::boolean THEN
    INSERT INTO public.link (src, dst, kind) VALUES (public.core_place_now(), (p->>'setup')::uuid, 110);
  ELSIF (p->>'land_again')::boolean THEN
    PERFORM public.b2_land_at(public.core_place_now(), (p->>'setup')::uuid, true);
  END IF;
  PERFORM public.core_release_write(public.core_release_rest(recs), p->'beside');
  PERFORM public.core_release_unlink(p->'dropped');
  PERFORM public.core_release_link(p->'again');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'marks') x LOOP
    PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'substrate', 'stage', e->'stage', 'why', e->'why'), e->>'source');
  END LOOP;
  PERFORM public.core_release_unlink(p->'taken');
  -- which files it was made from, kept beside the release when anything of it was written
  SELECT x.id INTO inst FROM unnest(recs) x WHERE x.body->>'kind' = 'Installed';
  IF inst IS NOT NULL AND source IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_array_elements((p->'plan') || (p->'beside')) i
       WHERE i->>'state' <> 'same' OR (i->>'unend')::boolean OR i->'links' <> '[]' OR i->'grants' <> '[]') THEN
    PERFORM public.core_release_say(inst, jsonb_strip_nulls(source || jsonb_build_object('kind', 'package_installed', 'package', pkg, 'version', ver,
      'digest', (SELECT x.body->'digest' FROM unnest(recs) x WHERE x.id = inst))), 'git:' || coalesce(left(source->>'commit', 12), 'nogit'));
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_apply_here(releases json, looked_at text, only_try boolean, only_these text[]) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE here text := CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN '' ELSE '@' || public.core_place_now() END;
        me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one call at a time at each place, a look too, before any other lock; and at the top none beside a write of core_apply_diff's of the same package.
  -- A second one is told so at once: to wait here would hold its connection for as long as the first one runs. A call at another place, above, below
  -- or beside, is not held up and is not told: whoever looks at a release at a group of their own could else keep everybody's from going in
  IF NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here)) OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(heads) e WHERE NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here || ':' || (e->>'package')))) THEN
    PERFORM public.core_apply_busy();
  END IF;
  -- a Setup that may be kept holds still from its check to the end: a right someone writes on it, or anything else linked to it, waits for this
  IF public.core_one_setup() THEN
    PERFORM 1 FROM public.node n WHERE n.id IN (SELECT l.setup FROM public.landed l, jsonb_array_elements(heads) e
                                                 WHERE l.scope = public.core_place_now() AND l.name = e->>'package') FOR UPDATE;
  END IF;
  every := public.core_release_one_setup(public.core_release_read(me, releases), heads);
  SELECT x.sent INTO mgr FROM unnest(every) x WHERE (x.body->>'kind' = 'Setup' AND x.body->>'name' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR (x.body->>'kind' IN ('Installed', 'PackageRelease') AND x.body->>'package' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR EXISTS (SELECT 1 FROM public.node n, public.b2_json(n.body) b WHERE n.id = x.id AND b->>'kind' IN ('Setup', 'Installed', 'PackageRelease')   -- what stands there now
                  AND CASE b->>'kind' WHEN 'Setup' THEN b->>'name' ELSE b->>'package' END <> heads->(x.rel - 1)->>'package') LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record % is another package''s: each names the package of its release', left(mgr, 80) USING ERRCODE = '22023'; END IF;
  SELECT array_agg(x.id ORDER BY i), array_agg(x.rel ORDER BY i) INTO made, made_in FROM unnest(every) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i);
  made := coalesce(made, '{}');
  parts := ARRAY(SELECT ROW(h.o, coalesce(y.recs, '{}'))::public.core_release_part FROM generate_series(1, jsonb_array_length(heads)) h(o)
                   LEFT JOIN (SELECT x.rel, array_agg(x ORDER BY x.o) AS recs FROM unnest(every) x GROUP BY x.rel) y ON y.rel = h.o ORDER BY h.o);
  every := NULL;
  SELECT jsonb_object_agg(e->>'package', jsonb_build_object('version', e->'version', 'ends', e->'ends', 'uses', e->'uses', 'names', public.core_release_declares(coalesce(y.release, '{}'), y.installed), 'declares', y.declares))
    INTO about FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) CROSS JOIN LATERAL (
      SELECT (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'PackageRelease'))[1] AS release, (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'Installed'))[1] AS installed,
             (SELECT coalesce(jsonb_agg(DISTINCT k), '[]') FROM unnest(parts[j.o].recs) x CROSS JOIN LATERAL (
                SELECT x.body->>'key' WHERE x.body->>'kind' = 'GlobalDeclaration'
                UNION SELECT jsonb_object_keys(x.body->'declares') WHERE x.body->>'kind' = 'Installed' AND jsonb_typeof(x.body->'declares') = 'object') d(k) WHERE k IS NOT NULL) AS declares
        FROM unnest(parts[j.o].recs) x) y;
  BEGIN
    FOR r IN SELECT o, e->>'package' AS pkg, e->>'version' AS ver, e->'uses' AS uses, nullif(e->'source', 'null') AS source FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
      recs := parts[r.o].recs;
      SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.what, c.name, c.why), '[]') INTO w FROM (
        SELECT * FROM public.core_release_needs(me, r.pkg, r.uses, recs, about, made)
        UNION SELECT * FROM public.core_release_older(me, r.pkg, r.ver, recs) WHERE cardinality(recs) > 0
        UNION SELECT 'older', r.ver, format('%s is in force in version %s', r.pkg, coalesce(i->>'version', 'none')) FROM public.core_release_body(me, 'installed:' || lower(r.pkg)) i
               WHERE cardinality(recs) = 0 AND i->>'version' <> r.ver
        UNION SELECT * FROM public.core_release_taken(me, r.pkg, recs, about) WHERE cardinality(recs) > 0
        UNION SELECT * FROM public.core_release_declared(r.pkg, recs, about)
        UNION SELECT * FROM public.core_release_never_runs(me, recs, made)
        UNION SELECT * FROM public.core_release_open(me, recs)
        UNION SELECT * FROM public.core_release_apart(recs)
        UNION SELECT * FROM public.core_release_adopts(me, r.pkg, recs)) c;
      IF cardinality(recs) = 0 THEN p := public.core_release_leaves_with(me, r.pkg, r.ver);
      ELSE
        waits := public.core_release_waiting(recs, made, made_in);
        late := late || (SELECT coalesce(jsonb_agg(x || jsonb_build_object('package', r.pkg, 'state', 'same')), '[]') FROM jsonb_array_elements(waits) x);
        recs := public.core_release_ready(me, r.pkg, r.ver, public.core_release_until_then(recs, waits));
        p := public.core_release_plan(me, r.pkg, r.ver, recs);
        w := w || coalesce((SELECT jsonb_agg(x) FROM jsonb_array_elements(p->'ways') x WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(w) y WHERE y->>'what' = 'taken' AND y->>'name' = x->>'name')), '[]');
      END IF;
      ways := ways || w || coalesce(p->'held', '[]');
      CONTINUE WHEN jsonb_array_length(p->'ways') > 0;
      changes := changes || public.core_release_changes(r.pkg, recs, p);
      access := access || public.core_release_access(me, recs, p);
      fit := fit || coalesce((SELECT jsonb_agg(jsonb_build_object('kind', f->'kind', 'records', f->'records', 'misfits', jsonb_array_length(f->'misfits'), 'why', f#>'{misfits,0,why,0}') ORDER BY f->>'kind')
                                FROM jsonb_array_elements(p->'fit') f), '[]');
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks' || coalesce(p->'passed', '[]')) WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      -- And what is filed already in a setup that comes into force, whoever may see it: which records, and which revision of each
      deeper := deeper || jsonb_build_object('filed', (SELECT jsonb_agg(DISTINCT jsonb_build_array(n.id, n.rev)) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean),
                                             'plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR (p->>'land_again')::boolean OR p ? 'leaving' OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
        PERFORM public.core_kind_locks('{1,5,110}', '{}'); locked := true;
      END IF;
      PERFORM public.core_release_do(me, r.pkg, r.ver, recs, p, r.source);
    END LOOP;
    IF jsonb_array_length(ways) = 0 AND late <> '[]' THEN                             -- both ends are there now
      access := access || public.core_release_access(me, '{}', jsonb_build_object('plan', late, 'beside', '[]'::jsonb, 'again', '[]'::jsonb, 'moved', '[]'::jsonb, 'dropped', '[]'::jsonb, 'taken', '[]'::jsonb));
      changes := changes || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', x->'package', 'key', x->'key', 'change', 'changed') ORDER BY o), '[]') FROM jsonb_array_elements(late) WITH ORDINALITY z(x, o)
                              WHERE NOT changes @> jsonb_build_array(jsonb_build_object('package', x->'package', 'key', x->'key')));
      deeper := deeper || jsonb_build_object('late', late);
      PERFORM public.core_release_link(public.core_release_adds(late));
    END IF;
    IF jsonb_array_length(ways) = 0 THEN                                              -- asked of what is there now
      FOR r IN SELECT o, e->>'package' AS pkg FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
        ways := ways || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.name, c.why), '[]')
                           FROM public.core_release_never_runs(me, parts[r.o].recs, '{}') c);
      END LOOP;
    END IF;
    answer := jsonb_build_object('changes', changes, 'access', access, 'fit', fit, 'marked', marked, 'in_the_way', ways);
    answer := answer || jsonb_build_object('digest', encode(sha256(convert_to((answer || jsonb_build_object('fit', public.core_release_uncounted(fit), 'deeper', deeper))::text, 'UTF8')), 'hex'));
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;
  EXCEPTION WHEN SQLSTATE '22023' THEN                       -- everything the look wrote is taken back
    IF looked THEN RETURN answer || '{"dry_run": true}'; END IF;
    RAISE;
  END;
  IF looked_at <> answer->>'digest' THEN
    RAISE EXCEPTION 'what would happen is not what was looked at: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since', DETAIL = answer::text;
  ELSIF jsonb_array_length(ways) > 0 THEN
    RAISE EXCEPTION 'it cannot go in: %', (SELECT string_agg(format('%s: %s', x->>'package', x->>'why'), '; ') FROM jsonb_array_elements(ways) x)
      USING ERRCODE = '23514', CONSTRAINT = 'apply_in_the_way', DETAIL = answer::text;
  ELSIF only_these IS NOT NULL THEN
    kinds := ARRAY(SELECT DISTINCT k FROM (SELECT x->>'change' FROM jsonb_array_elements(changes) x UNION SELECT x->>'moves' FROM jsonb_array_elements(access) x
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")'
                                              OR ((changes <> '[]' OR access <> '[]') AND EXISTS (SELECT 1 FROM jsonb_array_elements(fit) f WHERE (f->>'misfits')::bigint * 10 > (f->>'records')::bigint))) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

CREATE OR REPLACE FUNCTION core_release_taken(me uuid, pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH mine AS MATERIALIZED (SELECT w.key AS sort, x.v AS name FROM jsonb_each(about->pkg->'names') w, jsonb_array_elements_text(w.value) x(v)),
  theirs AS MATERIALIZED (
    SELECT o.package, w.key AS sort, x.v AS name
      FROM (SELECT x.package, public.core_release_declares(x.release, x.installed) AS names FROM public.core_release_others(me, about) x
            UNION ALL SELECT a.key, a.value->'names' FROM jsonb_each(about) a WHERE a.key <> pkg AND NOT (a.value->>'ends')::boolean) o,
           jsonb_each(o.names) w, jsonb_array_elements_text(CASE WHEN jsonb_typeof(w.value) = 'array' THEN w.value ELSE '[]' END) x(v)),
  own AS MATERIALIZED (SELECT s.* FROM public.landed l JOIN public.node n ON n.id = l.setup, public.core_release_setup_names(public.b2_json(n.body)) s
                        WHERE l.scope = public.core_place_now() AND l.name = pkg),
  fresh AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.sort = 'tool' THEN 'tool' ELSE 'Kind' END AS sort, m.name FROM mine m WHERE m.sort IN ('Kind', 'Type', 'tool')
                         EXCEPT SELECT * FROM own),
  setups AS MATERIALIZED (SELECT b->>'name' AS of, x.place = public.core_place_now() AS here, s.*
                            FROM (SELECT public.b2_json(n.body) AS b, m.place FROM public.record_head h JOIN public.node n ON n.id = h.node, LATERAL (SELECT public.core_place_made(n.id) AS place OFFSET 0) m
                                    WHERE h.kind = 'Setup' AND EXISTS (SELECT 1 FROM fresh) AND public.core_may_see(n.id)
                                      AND m.place IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u) OFFSET 0) x, public.core_release_setup_names(x.b) s
                           WHERE x.b->>'name' IS DISTINCT FROM pkg
                          UNION   -- what a package's Setup listed once and no longer does, kept at each landing
                          SELECT r.package, r.scope = public.core_place_now(), r.sort, r.name
                            FROM public.landed_name r JOIN public.landed l ON l.scope = r.scope AND l.name = r.package
                           WHERE EXISTS (SELECT 1 FROM fresh) AND r.package IS DISTINCT FROM pkg AND public.core_may_see(l.setup)
                             AND r.scope IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u)),
  live AS MATERIALIZED (SELECT l.name AS of, ARRAY(SELECT s.sort || ' ' || s.name FROM public.core_release_setup_names(public.b2_json(n.body)) s) AS lists FROM public.landed l JOIN public.node n ON n.id = l.setup
                         WHERE l.scope = public.core_place_now() AND EXISTS (SELECT 1 FROM fresh) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = l.setup)),
  held AS MATERIALIZED (SELECT s.of, s.sort, s.name, coalesce(s.here AND s.sort || ' ' || s.name <> ALL (l.lists), false) AS given_up FROM fresh f JOIN setups s USING (sort, name) LEFT JOIN live l ON l.of = s.of)
  SELECT 'taken', m.name, format('the %s %s is already %s''s', m.sort, m.name, min(t.package)) FROM mine m JOIN theirs t USING (sort, name) GROUP BY m.sort, m.name
  UNION ALL SELECT 'taken', h.name, format('a setup of %s has the %s %s', min(h.of), h.sort, h.name) FROM held h
   WHERE NOT h.given_up AND NOT EXISTS (SELECT 1 FROM theirs t WHERE t.name = h.name AND (t.sort = h.sort OR (h.sort = 'Kind' AND t.sort = 'Type'))) GROUP BY h.sort, h.name
  UNION ALL SELECT 'taken', h.name, format('%s gave up the Kind %s, and records of it lie only in a collection that a release ended: bring that collection back first', min(h.of), h.name) FROM held h
   WHERE h.sort = 'Kind' GROUP BY h.name HAVING bool_and(h.given_up) AND EXISTS (
     SELECT 1 FROM public.record_head r WHERE r.kind = h.name AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = r.node)
        AND EXISTS (SELECT 1 FROM public.link l JOIN public.node_end z ON z.node = l.dst WHERE l.src = r.node AND l.kind = 5 AND z.reason = 'retired')
        AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.node AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = l.dst))
        AND public.core_kind_reaches(public.core_place_now(), h.name, r.node))
  UNION ALL SELECT 'taken', h.id::text, format('%s holds %s: one setup an id', h.name, h.id) FROM unnest(recs) r
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(r.body->'holds') = 'array' THEN r.body->'holds' ELSE '[]' END) x(v)
    JOIN public.landed_hold h ON h.id::text = x.v AND h.name <> r.body->>'name' WHERE r.body->>'kind' = 'Setup' AND NOT about ? h.name
  -- a record that is written beside the setup, and is filed in another package's
  UNION ALL SELECT 'taken', r.sent, format('the record %s is %s''s', r.sent, l.name) FROM unnest(recs) r JOIN public.link f ON f.src = r.id AND f.kind = 5
    JOIN public.landed l ON l.setup = f.dst AND l.scope = public.core_place_now() AND l.name <> pkg
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup')
$$;

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  t := public.core_erase_set(me);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM (SELECT x.by, x.body, x.at FROM public.fact x WHERE x.node = ANY (t) OR x.node = me
                    UNION ALL SELECT r.by, r.said, coalesce(r.ended, r.at) FROM public.run r WHERE r.automation = ANY (t) AND r.said IS NOT NULL
                    UNION ALL SELECT k.by, k.body, k.at FROM public.run_kept k WHERE (k.node = ANY (t) OR k.node = me) AND k.body->>'kind' <> 'run') f
   WHERE f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.fact DISABLE TRIGGER fact_meter_i;     -- a sum written below is already in the counter
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  ALTER TABLE public.link DISABLE TRIGGER rules_land;       -- a landing is never taken back, but by the erase of one of its ends

  -- the nodes that go and are named as the writer of a row that stays: the text goes now, under a change right of the caller's that the
  -- delete of the links takes away again; the row itself is a tombstone
  named := ARRAY(SELECT x FROM unnest(t) x
                  WHERE EXISTS (SELECT 1 FROM public.node o WHERE o.by = x AND o.id <> ALL (t))
                     OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = x AND l.src <> ALL (t || me) AND l.dst <> ALL (t || me))
                     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = x AND f.node <> ALL (t || me)
                                AND (f.source = 'core' OR left(f.source, 5) = 'core:')));
  FOREACH n IN ARRAY named LOOP
    INSERT INTO public.link (src, dst, kind) VALUES (me, n, 3) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
    UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = n;
  END LOOP;

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  -- What they wrote on records that stay. A limit is a rule of that record and stays (work/limits.sql). What they used stays counted, as one
  -- sum without the acts, so an erase frees no limit. Each such record says that facts were taken out, so that who keeps a copy reads it again.
  -- None of the three names the person: they stand in the name of "all".
  WITH gone AS (DELETE FROM public.fact f WHERE (f.by = me OR f.by = ANY (t)) AND f.source <> 'core' AND left(f.source, 5) <> 'core:'
                   AND NOT (f.body->>'meter' IS NOT NULL AND f.body ? 'limit') RETURNING f.node, f.body),
       used AS (INSERT INTO public.fact (node, body, source)
                SELECT g.node, jsonb_build_object('meter', g.body->>'meter', 'use', sum((g.body->>'use')::bigint)), 'meter' FROM gone g
                 WHERE g.body->>'meter' IS NOT NULL AND g.body->>'use' IS NOT NULL GROUP BY g.node, g.body->>'meter' HAVING sum((g.body->>'use')::bigint) <> 0),
       told AS (SELECT public.core_erased_rec(g.node, count(*)) AS facts FROM gone g GROUP BY g.node)
  SELECT coalesce(sum(t.facts), 0) INTO nf2 FROM told t;
  UPDATE public.fact SET by = '00000000-0000-0000-0000-000000000001'
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.run_kept WHERE node = ANY (t);     -- an automation's runs, and what is kept of them (work/runs.sql)
  DELETE FROM public.run WHERE automation = ANY (t);
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and at a place that stays, what a release put there and that goes now with its maker
  DELETE FROM public.landed_name n WHERE n.scope = ANY (t) OR n.scope = me
     OR EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = n.scope AND d.name = n.package AND d.setup = ANY (t) AND d.scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.fact ENABLE TRIGGER fact_meter_i;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;
