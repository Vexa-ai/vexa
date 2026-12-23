-- deploy/migrations/110.sql . step 109 -> 110 (core/sql/60-tool-session.sql, 20 Dec 2026), **NODATA**: a person's erase is complete
-- for what is kept for them alone (F3). Before it, the erase set was what only
-- the caller may change, in no collection; so the caller's Grant (the credential service may change it too), what an automation keeps
-- for the caller (its group may change it, the caller may see it) and what was filed in the caller's own collections stayed.
-- Now the set is what is the caller's alone: no one but the caller and machines may change it, and no one but the caller, machines
-- and the operator itself may see it or be a member of it ("all" and the operator's group count as someone else; a machine, core_erase_machines, is the credential service's identity or an operator-made
-- Identity with no member at all, or an operator-made group whose whole member closure is such identities). Of that: what the
-- caller may change for good, in no collection; what the caller may see and some machine may change, in no collection; and what is
-- filed only in collections of the set. So since this step a node another may see or is a member of is kept, where step 109 erased
-- a node only the caller could change even when others could see it. A node of a kind declared erase.keep:<Kind> (a
-- GlobalDeclaration a Setup carries, on a kind the same setup declares; the key and value checks of core/sql/79, replaced here)
-- leaves the set: it stays, with no link to the caller.
-- One function added (core_erase_machines(uuid[]), owner only, no grant) and three replaced in place (core_erase_self, b2_decl_key,
-- b2_decl_bad: same signatures, settings, owners and grants; the last two only accept the new erase.keep: key, value true). No table, column, index, trigger or policy is made or dropped; nothing stored is written by this step.
-- Access: what a person's own erase deletes is other than before (more of what is the caller's alone; no longer a node another may see); what
-- anyone may see or change of a node that stays is as before, but that the erased caller's own links on it are gone, as before.
-- Undo: CREATE OR REPLACE core_erase_self as step 109 had it (deploy/migrations/109.sql), b2_decl_key and b2_decl_bad as step 80 made
-- them (deploy/migrations/80.sql), and DROP FUNCTION core_erase_machines(uuid[]).
-- from_sql: b5fa1b0e9e0ae97d
-- compat_min: 56
SET ROLE core_owner;

-- Step 110 (20 Dec 2026): a person's erase also removes what is kept for them alone. A "machine" is a node that is no person and
-- stands for none: the credential service's identity or an identity the operator made of kind Identity (an automation's,
-- worker.identity_of), either with no member at all; or a group the operator made that has members, every node of whose member
-- closure is such an identity. core_erase_machines(h) -> the machines among h. plpgsql: its body is read when called, so it may
-- call functions that later files create.
CREATE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); c uuid := public.core_rule_connections(); r uuid[];
BEGIN
  WITH k AS (SELECT n.id, n.by, CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END AS kind
               FROM public.node n WHERE n.id = ANY (h)),
       lone AS (                                  -- an identity that stands for nobody: no member closure at all
         SELECT n.id FROM public.node n
          WHERE (n.id = c OR (n.by = op AND (CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END) = 'Identity'))
            AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = n.id AND m.kind = 1 AND m.node <> n.id))
  SELECT coalesce(array_agg(DISTINCT x), '{}') INTO r FROM (
    SELECT k.id AS x FROM k WHERE EXISTS (SELECT 1 FROM lone WHERE lone.id = k.id)
    UNION ALL
    SELECT k.id FROM k WHERE k.by = op AND k.kind = 'Group'
       AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id)
       AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id
                          AND NOT EXISTS (SELECT 1 FROM lone WHERE lone.id = m.node))) u WHERE x IS NOT NULL;
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_erase_machines(uuid[]) FROM PUBLIC;

-- Erase (core_erase_self) also forgets tool sessions: the erased caller's own, and every session that has one of the erased nodes
-- open. The body below is the one in 58-restrict.sql with that one DELETE added, next to the other side tables keyed by node.
-- Step 110: the erase set is complete for what is the caller's alone (a fixed point; each round only adds). A node is the caller's
-- alone when no one but the caller and machines may change it, and no one but the caller, machines and the operator itself may see
-- it or is a member of it (the operator's own see is the system's, as on every Grant; "all" and the operator's group, whose members
-- are people, count as someone else). Of those, the set is:
--   A. every one the caller may change for good, in no collection (before step 110: every node only the caller may change, in no
--      collection, whoever else could see it), so the caller's Grant goes too and the credential service drops its key;
--   B. every one the caller may see (a live see of their own, no change) that some machine may change, in no collection: what an
--      automation keeps for the caller alone;
--   C. then, until nothing is added, every one filed only in collections of the set.
--   A node another may change, see or is a member of is kept, as is a collection others share and what is filed in it.
--   Then a node of a kind declared erase.keep:<Kind> (a GlobalDeclaration) leaves the set: it stays, with no link to the caller.
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
  op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = me AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> me;

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> me AND s.src <> op AND s.src <> ALL (mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3)));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> me AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> me AND s.src <> op AND s.src <> ALL (mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as step 80 reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  t := ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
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
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- step 49: its sessions, and any with an erased node open
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

-- core/sql/79-write-rule-declared.sql
CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^lease[.]guard:[A-Z][A-Za-z0-9]{0,63}$' THEN true
    WHEN k ~ '^write[.]rule:(automation|task|connector|open|plain):(add|end):(see|change|in):(any|self|connections):[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- step 110: a kind whose records a person's erase keeps, unlinked
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease|write|erase)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim', 'per'))
         AND (NOT v ? 'per' OR (jsonb_typeof(v->'per') = 'string' AND v->>'per' ~ '^record([.][A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$'
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- step 63: per, a record field path (69-find-facts.sql)
      THEN k || ' is {title, kind, where, show?, lim?, per?}: per is a record field path, record.<field>[.<field>]'
    WHEN k LIKE 'lease.guard:%' AND NOT coalesce(jsonb_typeof(v) = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'allow')
         AND (NOT v ? 'allow' OR (jsonb_typeof(v->'allow') = 'object' AND (SELECT count(*) FROM jsonb_object_keys(v->'allow')) BETWEEN 1 AND 8
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'allow') e WHERE e.key !~ '^[a-z][a-z0-9_]{0,63}$' OR jsonb_typeof(e.value) <> 'string'
                                                                      OR length(e.value #>> '{}') > 200))), false)
      THEN k || ' is {} or {allow: {field: text, ...}}: 1 to 8 fields'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
    WHEN k LIKE 'write.rule:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'erase.keep:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
  END $$;
