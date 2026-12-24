-- core/sql/84-apply.sql · step 86 (16 Dec 2026): apply's diff, read in the database. The call apply (core/api/apply.py) diffs one
-- manager's desired record set against the records that manager owns and writes the difference in ONE transaction, through write()'s
-- own ops (op_begin first, then node, unend, edit, link, end, and the landing), so every check, trigger and receipt applies as to a batch.
-- What it reads, it reads here, in one call, before the first op:
--   a manager M is the name its Setup is landed under on "all" (landed.name, b2_land: the Setup body's `name`);
--   "owned by M" = the nodes filed (`in`, link kind 5) in M's landed Setup on "all" (landed, scope "all"; one entry a name, so the
--     newest landed version), OR the node at core_key_id_of(<its lander, landed.by>, key) for a key that landed Setup lists in
--     its body's `owns` (a list of keys). Only a landed Setup's list counts, not one written
--     and not landed; only keys under that operator count, not a space key; nothing is filed again and no grant moves. A node
--     two managers own (filed or listed by each) is a conflict naming both: apply refuses, and picks neither. A desired key
--     another manager owns is "moving between managers": a conflict too. No column, no key space of its own: desired ids stay as
--     batch derives them, a key's alias first, else core_key_id_of(caller, key) or core_space_key_id(space, key) (23-own-ids.sql,
--     37-space-keys.sql, 51-key-records.sql);
--   `owns` CONFERS NOTHING. It is read here, by core_apply_diff, and nowhere else in the core: no wall,
--     core_may_see, core_may_change, closure, grant, filing (`in`) or landing reads it. It only sorts the desired keys into owned or
--     conflict and names what retire may end; every op apply then writes is the caller's own, checked as in any batch (node_edit and
--     core_end check core_may_change for the caller), so a key on a list is in no way visible, changeable, granted, filed or carried by that;
--   a list counts only as the operator landed it: the Setup's body last written by the operator (node.by, core_apply_operator) and not
--     written after its landing (node.at <= landed.at), read as of the landing, like the held ids (64-declarations.sql). Landing on "all"
--     is the operator's already (the walls' operator check, link_rights, op_begin); writing a Setup's body is not (node_edit checks
--     change only), so a body written by anyone else with change, or wrote after the landing, counts for nothing here: M's own is a conflict,
--     another manager's is a fact (lists_unreadable) that the caller judges as unknown access;
--   a list is keys only: a JSON list of at most 20,000 strings of 1 to 512 characters, none of them an id (core_apply_owns). The
--     target Setup's list is refused otherwise (22023); a landed list that is not one counts for nothing, as above;
--   base = M's landed Setup: its id, version and rev (null before M's first landing);
--   per desired record: create (no node at its id), same, edit, unend (owned and ended), or a conflict: its node is filed in another
--     manager's landed Setup, or in none (a person's own record, or one the caller may not see: "hidden"). The desired Setup itself
--     (items[0]) is M's when it is M's landed Setup, or a Setup named M landed nowhere;
--   per desired record, the links and grants it names that are not there live;
--   retire: nodes M owns (through its Setup's filings or its list) not desired, not ended, owned by no other manager;
--   facts, not decisions: misfits of a Kind whose landing alters it (b2_land_kinds' own check: b2_shape and the declared fields),
--     fields a Kind drops that records still fill, kinds a landing freezes, declarations and held ids a landing alters (landed_decl,
--     landed_hold), retired records others edited, linked or wrote facts on, every grant, membership and filing the apply adds (with
--     what a filing inherits), links that reach outside the set, and any holder other than the operator of change on M's Setup. Where
--     the core cannot tell whether sight or change moves to anyone, it says so in access.unknown.
-- Only a caller core_is_operator answers (as op_begin: 42501 to anyone else). The caller's own transaction locks apply's advisory
-- lock on the manager (core/api/apply.py) before this runs.
--   adopted (step 106, 19 Dec 2026): a desired record that sits in no landed Setup is the manager's in this
--     same apply, not a conflict, when core_apply_adoptable says so (its body names the manager as its package, or with no package
--     field the old installer filed it in a Setup named the manager and nowhere else; its kind is the
--     desired kind, and the operator wrote every revision of it); the normal diff then applies over it, and facts.adopted lists it
--     (key, space, id, kind, rev, linked_by_others, facts_by_others, filed_under, and by: package, by: setup with that Setup's id, or by: automation with that Automation's id), so a dry run shows each one and the caller logs it for review after.
--     Step 108 (a fix of 106): filed_under counts every record under it through collections
--     (closure), as {operator, others}; grants lists the live see and change grants on it, whoever wrote them (holder, kind, by;
--     grants_capped when 1000 or more); a count the limit of 1000 cut reads ">=1000"; a record filed in a Setup or Collection landed
--     on any scope, or with an "in" to a landable Collection of another name, is not taken.
-- NO DATA: nine functions added (five at step 86; core_apply_adoptable, core_apply_op_written, core_apply_in_events at step 106;
-- core_apply_capped at step 108); no table, column, index, trigger, policy or stored
-- value is written or altered.
SET ROLE core_owner;

-- the id a key names for the caller, as a create at that key finds it: the alias first (core_node_key, core_node_space_key), else
-- the key's own id. sp NULL: the caller's own key space
CREATE FUNCTION core_apply_id(me uuid, sp uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    (SELECT f.node FROM public.fact f
      WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = k
        AND coalesce(f.body->>'space', f.by::text) = coalesce(sp, me)::text AND (f.body ? 'space') = (sp IS NOT NULL)),
    CASE WHEN sp IS NULL THEN public.core_key_id_of(me, k) ELSE public.core_space_key_id(sp, k) END)
$$;

-- h acts as the operator: the operator, its group, or a member of it (core_operator_member: not ended)
CREATE FUNCTION core_apply_operator(h uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h IS NOT NULL AND (h = public.core_operator() OR h = public.core_operator_group() OR public.core_operator_member(h))
$$;

-- a Setup body's `owns`, as keys: '{}' when it has none; NULL when it is not a list of at most 20,000 strings of 1 to 512 characters,
-- or one of them reads as an id (a uuid, with or without its dashes): a list names keys, not ids
CREATE FUNCTION core_apply_owns(b jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN jsonb_typeof(b) IS DISTINCT FROM 'object' OR NOT (b ? 'owns') THEN '{}'::text[]
    WHEN jsonb_typeof(b->'owns') <> 'array' OR jsonb_array_length(b->'owns') > 20000 THEN NULL
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(b->'owns') e
                  WHERE jsonb_typeof(e) <> 'string' OR length(e #>> '{}') NOT BETWEEN 1 AND 512
                     OR (e #>> '{}') ~* '^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$') THEN NULL
    ELSE ARRAY(SELECT DISTINCT e FROM jsonb_array_elements_text(b->'owns') e ORDER BY 1) END
$$;

-- the live see (2) and change (3) grants that reach x (src: the one granted): on x and on every collection it is in (closure kind 5), as core_access reads them
CREATE FUNCTION core_apply_reach(x uuid) RETURNS TABLE (src uuid, kind smallint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT a.src, a.kind FROM public.link a
   WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
     AND a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
$$;

-- step 106: the operator itself wrote n and each of its revisions: the node's own writer, one node.create record and exactly
-- rev - 1 node.edit records (07-record.sql), each by core_operator() (the install root, the lanes' own identity: not any member of
-- its group) and none under an automation's cause (30-cause.sql). A revision by anyone else, or a gap in its record: no
CREATE FUNCTION core_apply_op_written(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.node m
           CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE f.body->>'op' = 'node.create') AS made,
                                      count(*) FILTER (WHERE f.body->>'op' = 'node.edit') AS edits,
                                      coalesce(bool_and(f.by = public.core_operator() AND NOT (f.body ? 'cause')), false) AS byop
                                 FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit')) h
     WHERE m.id = n AND m.by = public.core_operator() AND h.made = 1 AND h.edits = m.rev - 1 AND h.byop)
$$;

-- step 106: every event of an "in" (kind 5) link from x, live or removed, as the change record tells it (07-record.sql link_rec):
-- x's own half, its writer and whether an automation's cause wrote it, and the other end from the half of the same pair number in
-- the same transaction. dst NULL: the record does not name it
CREATE FUNCTION core_apply_in_events(x uuid) RETURNS TABLE (op text, dst uuid, writer uuid, caused boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.body->>'op', (SELECT g.node FROM public.fact g WHERE g.tx = h.tx AND g.source = 'core' AND g.body->>'lid' = h.body->>'lid'
                                                          AND g.body->>'side' = 'dst' LIMIT 1), h.by, h.body ? 'cause'
    FROM public.fact h WHERE h.node = x AND h.source = 'core' AND h.body ? 'lid' AND h.body->>'side' = 'src' AND h.body->>'kind' = '5'
$$;

-- step 108: a count read with LIMIT 1000, as a fact says it: the number, or ">=1000" when the limit cut it (at least 1000)
CREATE FUNCTION core_apply_capped(c bigint) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c >= 1000 THEN to_jsonb('>=1000'::text) ELSE to_jsonb(c) END
$$;

-- step 106: whether apply may take x into manager mgr as k, a record written before apply existed, and on what: NULL for no, else
-- {by: package}, {by: setup, setup: <id>} or {by: automation, automation: <id>}. Every one of these, else no:
--   its body's kind is k, the desired record's kind;
--   the caller may see it;
--   the operator wrote it and each of its revisions (core_apply_op_written);
--   it is no record of the core's own access kinds (core_apply_diff names them among the access facts), and no Setup;
--   it is landed nowhere itself (77: a Collection may land), and (step 108) is filed, directly or through collections, in nothing
--     landed on any scope;
--   its package: when its body has a package field, that field names mgr ({by: package}), and nothing else counts. When it has
--     none, the old installer's filing: a live "in" from x to a node whose body is a Setup named mgr,
--     added by the operator itself (core_operator(), under no automation's cause) and with no removal of it in x's record, that
--     Setup written by the operator alone
--     (core_apply_op_written); and no "in" from x, live or removed, to a Setup of another name, or (step 108) to a landable
--     Collection (a name and a numeric version, 77) of another name, nor one the record cannot name
--     ({by: setup, setup: that Setup's id}). The key and its prefix count for nothing.
--   an Identity (step 117): only an automation identity, by its own place and use: it sits at the operator's key
--     automation-identity:<its automation field>, and an Automation filed by the operator in the manager's landed Setup (on "all",
--     named mgr) runs as it ({by: automation, automation: that Automation's id}); its package field, if any, names mgr. Written
--     before apply, such an identity was never filed in its Setup, so the filing rule above cannot find it.
-- Being in no landed Setup and at one of the manager's desired keys is core_apply_diff's to check, before it calls this.
CREATE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- step 108: filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- step 117: an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of(public.core_operator(), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = public.core_operator()
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- step 108: a landable Collection (77) of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'setup', 'setup', s) END;
END$$;

-- the diff: items is [setup, desired...], each {key, space, body (a JSON object), links: [{kind, dst | dst_key, dst_space}],
-- grants: [{kind, holder | holder_key, holder_space}]} with kinds as numbers (core/api/apply.py resolves link names before)
CREATE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
        cur uuid; base jsonb; st uuid; landing boolean; ids uuid[]; filed uuid[] := '{}';
        r record; k record; nrev int; nbody jsonb; nended boolean; here boolean; mgrs text[]; other text; state text; unend boolean;
        ml jsonb; mg jsonb; got jsonb := '[]'; conflicts jsonb := '[]'; retire jsonb;
        adds jsonb := '[]';                           -- every link the apply adds: {src, dst, kind, key}
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]'; carried text[] := '{}';
        kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb;
        decls jsonb := '{}'; hids jsonb := '{}'; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
        sb jsonb; nh uuid[];
        lby uuid; lists jsonb; mine uuid[]; fm text[]; lm text[]; gone_ids uuid[] := '{}'; nown uuid[] := '{}'; unowned jsonb;
        towns text[]; unread jsonb; mwhy text;
        adopted jsonb := '[]';                        -- step 106: records taken into the manager in this apply (core_apply_adoptable)
        adopt jsonb;                                  -- step 106: core_apply_adoptable's answer for one record
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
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
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = everyone AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = everyone AND s.at <= ld.at AND public.core_apply_operator(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = everyone AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_apply_operator(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. each desired record: its state, and the links and grants it names that are not there live
  FOR r IN SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o LOOP
    SELECT n.rev, public.b2_json(n.body), EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      INTO nrev, nbody, nended FROM public.node n WHERE n.id = r.id;
    here := FOUND;
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    state := NULL; unend := false; adopt := NULL;
    IF NOT here THEN
      state := 'create';
    ELSIF r.i = 0 THEN                                               -- the setup: M's landed one, or a Setup named M landed nowhere
      SELECT ld.name INTO other FROM public.landed ld WHERE ld.setup = r.id AND ld.scope = everyone LIMIT 1;
      IF r.id = cur OR (other IS NULL AND nbody->>'kind' = 'Setup' AND nbody->>'name' = mgr AND public.core_may_see(r.id)) THEN
        state := 'owned';
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'id', r.id, 'holder', other,
                       'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(r.id) THEN 'not this manager''s setup'
                                   ELSE 'hidden' END));
      END IF;
    ELSIF mgrs = ARRAY[mgr] THEN
      state := 'owned';
    ELSIF cardinality(mgrs) > 0 THEN                                 -- owned by another manager too, or only: refused, not picked
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                     'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END));
    ELSE                                                             -- in no landed Setup: a person's own, or hidden from the caller,
      adopt := CASE WHEN r.i > 0 THEN public.core_apply_adoptable(r.id, mgr, r.e->'body'->>'kind') END;   -- or (step 106) the
      IF adopt IS NOT NULL THEN                                      -- operator's alone and the manager's: taken into it here
        state := 'owned';
        adopted := adopted || (jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'kind', nbody->>'kind', 'rev', nrev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = r.id OR l.src = r.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = r.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     -- step 108: every record under it (closure), the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- step 108: the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || adopt);
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                       'why', CASE WHEN public.core_may_see(r.id) THEN 'in no setup' ELSE 'hidden' END));
      END IF;
    END IF;
    CONTINUE WHEN state IS NULL;
    IF state = 'owned' THEN
      unend := nended;
      state := CASE WHEN nbody IS NOT DISTINCT FROM r.e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END;   -- step 106: an
                                                     -- adopted record is an edit, even of the same body: its rev is checked as it is written
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'dst', y.dst) ORDER BY y.kind, y.dst), '[]') INTO ml
      FROM (SELECT DISTINCT (le->>'kind')::smallint AS kind,
                   coalesce(nullif(le->>'dst', '')::uuid, public.core_apply_id(me, nullif(le->>'dst_space', '')::uuid, le->>'dst_key')) AS dst
              FROM jsonb_array_elements(coalesce(r.e->'links', '[]')) le) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = y.dst AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'holder', y.holder) ORDER BY y.kind, y.holder), '[]') INTO mg
      FROM (SELECT DISTINCT (ge->>'kind')::smallint AS kind,
                   coalesce(nullif(ge->>'holder', '')::uuid, public.core_apply_id(me, nullif(ge->>'holder_space', '')::uuid, ge->>'holder_key')) AS holder
              FROM jsonb_array_elements(coalesce(r.e->'grants', '[]')) ge) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = y.holder AND l.dst = r.id AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    adds := adds || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.id, 'dst', x->'dst', 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(ml) x), '[]')
                       || coalesce((SELECT jsonb_agg(jsonb_build_object('src', x->'holder', 'dst', r.id, 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(mg) x), '[]');
    IF r.i > 0 AND (EXISTS (SELECT 1 FROM jsonb_array_elements(ml) x WHERE (x->>'kind')::int = 5 AND (x->>'dst')::uuid = st)
                    OR (here AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = st AND l.kind = 5))) THEN
      filed := filed || r.id;                                        -- carried by the target setup once the apply is written
    END IF;
    got := got || jsonb_build_object('i', r.i, 'id', r.id, 'state', state, 'unend', unend, 'rev', nrev,
                                       'kind', r.e->'body'->>'kind', 'links', ml, 'grants', mg);
  END LOOP;
  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  FOR r IN SELECT x.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5
                             UNION SELECT u FROM unnest(mine) u) x
            WHERE x.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id)
              AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x.id) ORDER BY x.id LOOP
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    IF mgrs = ARRAY[mgr] THEN
      gone_ids := gone_ids || r.id;
    ELSE
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('id', r.id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm),
                     'listed_by', to_jsonb(lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = r.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)));
    END IF;
  END LOOP;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    FOR k IN SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v) ORDER BY 1 LOOP
      nown := nown || k.id;
      mgrs := array_remove(ARRAY(SELECT DISTINCT u FROM unnest(
                ARRAY(SELECT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                       WHERE l.src = k.id AND l.kind = 5)
                || ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(k.id::text), '[]')))) u ORDER BY 1), mgr);
      IF cardinality(mgrs) > 0 THEN
        conflicts := conflicts || jsonb_build_object('key', k.key, 'id', k.id, 'holder', to_jsonb(mgrs), 'why', 'moving between managers');
      END IF;
    END LOOP;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
  END IF;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what step 2 found M alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_apply_operator(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_apply_operator(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_apply_operator(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing THEN
    -- The nodes with no head (written before step 103) are read once a call, before the first kind whose records are needed, and their ids
    -- kept by kind (step 115). A kind then reads its own records only. Both loops share the same snapshot.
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
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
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
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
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
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'node', p->'dst', 'kind', CASE WHEN (p->>'kind')::int = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p->'src') ORDER BY p->>'key', p->>'kind', p->>'src')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'group', p->'dst') ORDER BY p->>'key', p->>'dst')
                           FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 1), '[]'),
    -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'into', p->'dst', 'inherits', coalesce((
                             SELECT jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END)
                                              ORDER BY g.src, g.kind)
                               FROM (SELECT a.src, a.kind FROM public.core_apply_reach((p->>'dst')::uuid) a
                                     UNION SELECT (q->>'src')::uuid, (q->>'kind')::smallint FROM jsonb_array_elements(adds) q
                                      WHERE (q->>'kind')::int IN (2, 3) AND q->>'dst' = p->>'dst'
                                     EXCEPT SELECT b.src, b.kind FROM public.core_apply_reach((p->>'src')::uuid) b) g), '[]'))
                           ORDER BY p->>'key', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 5), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'kind', p->'kind', 'dst', p->'dst') ORDER BY p->>'key', p->>'kind', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int NOT IN (2, 3) AND (p->>'dst')::uuid <> ALL (ids)), '[]'))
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
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_apply_operator(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_apply_operator((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;

REVOKE ALL ON FUNCTION core_apply_id(uuid, uuid, text), core_apply_operator(uuid), core_apply_owns(jsonb), core_apply_reach(uuid), core_apply_diff(text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION core_apply_adoptable(uuid, text, text), core_apply_op_written(uuid), core_apply_in_events(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION core_apply_capped(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_apply_diff(text, jsonb) TO core_app;
