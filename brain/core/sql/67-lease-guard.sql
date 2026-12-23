-- core/sql/67-lease-guard.sql · schema step 57: what a session that had a lease may not write (10 Dec 2026, found in review: the
-- record a lease was held for does not alter the records that steer it; their owner does).
--
-- Step 56 gave a session a lease, {job, rev}, and stamps it on every fact the session writes. Here:
--   1 the mark: the first time a session is given a lease, tool_session.leased_at is set, and nothing clears it: not the lease's end,
--     not another lease. A session that had one stays marked for its whole life.
--   2 the declaration: a Setup landed on "all" may declare lease.guard:<Kind> (64-declarations.sql's keys gain one):
--       lease.guard:<Kind>   {} | {allow: {field: text, ...}}   (1 to 8 fields)
--     A marked session may not write a node of that kind, except one whose body carries every allow field at exactly that text
--     (e.g. {allow: {state: proposed}}: a marked session may propose, not keep; {}: not at all).
--   3 the refusal (SQLSTATE 42501, the API answers 403): in a marked session of core.caller (core.session, set by brain-api), and
--     outside an automation (core.cause unset: an automation's step keeps its own rights),
--       a node insert or edit of a guarded kind whose new body is not allowed; or an edit of a node whose old body is guarded and
--         not allowed (a kept one is not edited by a marked session, even back to a proposal);
--       a link added or removed whose src is a guarded node not allowed;
--       a node.end or node.unend of a guarded node not allowed.
--     No other write is refused: facts on any node, links from any other node, reads.
-- The core names no kind here: which kinds are guarded is what a Setup declares. With no lease.guard declared, nothing is refused.
SET ROLE core_owner;

ALTER TABLE tool_session ADD COLUMN leased_at timestamptz;   -- when this session first held a lease; not cleared

-- step 56's core_tool_session_lease_set, with one change: being given a lease marks the session (leased_at), for good
CREATE OR REPLACE FUNCTION core_tool_session_lease_set(sid uuid, job uuid, rev int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF job IS NOT NULL AND NOT public.core_may_change(job) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  IF job IS NOT NULL AND (rev IS NULL OR rev < 1) THEN
    RAISE EXCEPTION 'a lease names the rev the claim left' USING ERRCODE = '22023';
  END IF;
  UPDATE public.tool_session s
     SET lease = CASE WHEN job IS NULL THEN NULL ELSE jsonb_build_object('job', job::text, 'rev', rev) END, used_at = now(),
         leased_at = CASE WHEN job IS NULL THEN s.leased_at ELSE coalesce(s.leased_at, now()) END
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;

-- True when this transaction writes for a session of core.caller that had a lease at any time, outside an automation
CREATE FUNCTION core_session_leased() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE s text := current_setting('core.session', true); c text := current_setting('core.cause', true);
BEGIN
  IF c IS NOT NULL AND c <> '' THEN RETURN false; END IF;
  IF s IS NULL OR s !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.tool_session t WHERE t.id = s::uuid AND t.caller = public.core_caller() AND t.leased_at IS NOT NULL);
END$$;
REVOKE ALL ON FUNCTION core_session_leased() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_session_leased() TO core_app, core_rec;

-- NULL when a marked session may write this body; else the kind it may not write. Reads the landed declarations (not ended).
CREATE FUNCTION core_lease_guarded(body text) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; k text; g jsonb;
BEGIN
  IF body IS NULL THEN RETURN NULL; END IF;
  BEGIN b := body::jsonb; EXCEPTION WHEN others THEN RETURN NULL; END;
  IF jsonb_typeof(b) <> 'object' OR jsonb_typeof(b->'kind') <> 'string' THEN RETURN NULL; END IF;
  k := b->>'kind';
  SELECT d.value INTO g FROM public.landed_decl d
   WHERE d.key = 'lease.guard:' || k AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup);
  IF g IS NULL THEN RETURN NULL; END IF;
  IF g ? 'allow' AND b @> (g->'allow') THEN RETURN NULL; END IF;
  RETURN k;
END$$;
REVOKE ALL ON FUNCTION core_lease_guarded(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_lease_guarded(text) TO core_app, core_rec;

-- the same for a node by its id: read as core_owner, since the end record is written as core_rec, which may not read node
CREATE FUNCTION core_lease_guarded_id(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_lease_guarded(x.body) FROM public.node x WHERE x.id = n $$;
REVOKE ALL ON FUNCTION core_lease_guarded_id(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_lease_guarded_id(uuid) TO core_app, core_rec;

CREATE FUNCTION lease_guard_node() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF NOT public.core_session_leased() THEN RETURN NEW; END IF;
  k := coalesce(public.core_lease_guarded(NEW.body), CASE WHEN TG_OP = 'UPDATE' THEN public.core_lease_guarded(OLD.body) END);
  IF k IS NOT NULL THEN
    RAISE EXCEPTION 'a session that had a lease may not write a % (lease.guard)', k USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_node BEFORE INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION lease_guard_node();

CREATE FUNCTION lease_guard_link() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE src uuid; k text;
BEGIN
  IF TG_OP = 'DELETE' THEN src := OLD.src; ELSE src := NEW.src; END IF;
  IF public.core_session_leased() THEN
    k := public.core_lease_guarded_id(src);
    IF k IS NOT NULL THEN
      RAISE EXCEPTION 'a session that had a lease may not link or unlink a % (lease.guard)', k USING ERRCODE = '42501';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_link BEFORE INSERT OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION lease_guard_link();

CREATE FUNCTION lease_guard_end() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF NOT public.core_session_leased() THEN RETURN NEW; END IF;
  k := public.core_lease_guarded_id(NEW.node);
  IF k IS NOT NULL THEN
    RAISE EXCEPTION 'a session that had a lease may not end a % (lease.guard)', k USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_end BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend'))
  EXECUTE FUNCTION lease_guard_end();

-- step 56's key check, with lease.guard:<Kind> added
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
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- step 56's value check, with lease.guard:<Kind>'s shape added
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
  END $$;
