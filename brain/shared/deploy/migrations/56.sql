-- deploy/migrations/56.sql · step 55 -> 56 (core/sql/66-job-lease.sql, 10 Dec 2026: each write is tagged with the work it was claimed for).
-- Additive: column tool_session.lease; functions core_tool_session_lease(uuid) and core_tool_session_lease_set(uuid, uuid, int);
-- fact_cause (30-cause.sql) gains one case: outside an automation, a write in a session with a lease carries
-- {job, rev, session} as its cause (core.session, set by brain-api; read only for a session of core.caller); b2_decl_key and
-- b2_decl_bad accept inbox:<name> {title, kind, where, show?, lim?}. Same signatures elsewhere.
-- NODATA: nothing is written. Code of step 49 on runs on it; it ignores lease and opens: "<field>", so a Tool that says either is
-- refused at landing until compat_min reaches 56 (toolsession.LEASE_STEP), as step 49 did for offers: compat_min stays 55 here (the
-- database runner requires the code production runs before the list to still run on it: no readiness gap), and the next step
-- (57, lease guard) raises it to 56 once every replica runs step-56 code. Then a Tool with lease lands.
-- Undo: drop the column and the two functions, and the step 55 bodies of fact_cause (30), b2_decl_key, b2_decl_bad (64).
-- from_sql: a01f0871c0d2c844
-- compat_min: 55
SET ROLE core_owner;

ALTER TABLE tool_session ADD COLUMN lease jsonb;          -- {job, rev}: the record the session claimed, until a tool clears it

-- The lease of one of the caller's sessions, or NULL: not the caller's session, nothing leased, or the leased record is gone.
CREATE FUNCTION core_tool_session_lease(sid uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.lease FROM public.tool_session s
   WHERE s.id = sid AND s.caller = public.core_caller() AND s.lease IS NOT NULL
     AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = (s.lease->>'job')::uuid)
$$;
REVOKE ALL ON FUNCTION core_tool_session_lease(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_lease(uuid) TO core_app, core_rec;

-- The caller's session now has a lease on job at rev (job NULL clears it). Only a record the caller may change can be leased. True
-- when the session is the caller's; false when it is not, or does not exist.
CREATE FUNCTION core_tool_session_lease_set(sid uuid, job uuid, rev int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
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
     SET lease = CASE WHEN job IS NULL THEN NULL ELSE jsonb_build_object('job', job::text, 'rev', rev) END, used_at = now()
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;
REVOKE ALL ON FUNCTION core_tool_session_lease_set(uuid, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_lease_set(uuid, uuid, int) TO core_app;

-- 30-cause.sql's trigger, with one case added: outside an automation, a write in a session with a lease carries it as its cause.
CREATE OR REPLACE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb; s text := current_setting('core.session', true); l jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, not a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    IF s IS NOT NULL AND s ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN   -- step 56: the session's lease
      l := public.core_tool_session_lease(s::uuid);
      IF l IS NOT NULL AND l ? 'job' AND l ? 'rev' THEN       -- record.v1 cause, the lease form: {job, rev, session}
        NEW.body := NEW.body || jsonb_build_object('cause', jsonb_build_object('job', l->'job', 'rev', l->'rev', 'session', s));
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  BEGIN j := c::jsonb; EXCEPTION WHEN others THEN j := NULL; END;
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;

-- 64-declarations.sql's key check, with inbox:<name> added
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
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- 64-declarations.sql's value check, with inbox:<name>'s shape added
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
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim')), false)
      THEN k || ' is {title, kind, where, show?, lim?}'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
  END $$;

