-- An agent's session on the tool endpoint: the node it has open, and the lease it holds.
-- A session belongs to the caller that started it. Nobody reads the table: the functions below are the only way in, and another caller's
-- session answers as if it did not exist.
--
-- A tool may take a lease on the record it claimed: {job, rev}. Until a tool ends it, every fact written in that session carries
-- {job, rev, session} as its cause (records/fact-guards.sql), so a record's history says which claimed work wrote each change.
--
-- A session that ever held a lease stays marked. A setup may declare lease.guard:<Kind> with the fields and values such a session may still
-- write on that kind ({}: none). In a marked session, outside an automation, a guarded node is not edited, linked from, ended or brought
-- back (42501), except as allowed. So the record a lease was held for does not alter the records that steer it.
SET ROLE core_owner;

CREATE TABLE tool_session (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- random, so an id cannot be guessed
  caller    uuid NOT NULL,                                -- who started it; nobody else may use it
  open_node uuid,                                         -- the node the agent has open, or NULL
  made_at   timestamptz NOT NULL DEFAULT now(),
  used_at   timestamptz NOT NULL DEFAULT now(),           -- set when it starts and each time it opens a node
  lease     jsonb,                                        -- {job, rev}: the record the session claimed, until a tool clears it
  leased_at timestamptz                                   -- when it first held a lease; never cleared
);
CREATE INDEX tool_session_caller ON tool_session (caller, used_at);
CREATE INDEX tool_session_used ON tool_session (used_at);
ALTER TABLE tool_session ENABLE ROW LEVEL SECURITY;       -- no policy: only the owner's functions read it
ALTER TABLE tool_session FORCE ROW LEVEL SECURITY;

-- ---- The session
-- A new session for the caller; its id. Before it is made, the caller's sessions idle past sessions_keep_days go, and the caller keeps at
-- most 1,000 sessions (the oldest go first), so an agent that starts again and again does not grow the table without end.
CREATE FUNCTION core_tool_session_new() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); made uuid;
BEGIN
  IF me IS NULL THEN RAISE EXCEPTION 'a session needs a caller' USING ERRCODE = '42501'; END IF;
  DELETE FROM public.tool_session s WHERE s.caller = me AND s.used_at < now() - make_interval(days => coalesce(public.core_keep_days('sessions_keep_days'), 36500));
  DELETE FROM public.tool_session s WHERE s.id IN (
    SELECT o.id FROM public.tool_session o WHERE o.caller = me ORDER BY o.used_at DESC, o.id OFFSET 999);
  INSERT INTO public.tool_session (caller) VALUES (me) RETURNING id INTO made;
  RETURN made;
END$$;

-- Lets go at most lim sessions nobody used for sessions_keep_days, whoever's they are; how many (null term: none). A caller that never
-- comes back takes none of its own.
CREATE FUNCTION core_tool_sessions_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  PERFORM public.core_work_keeper('sessions');
  DELETE FROM public.tool_session s WHERE s.id IN (
    SELECT o.id FROM public.tool_session o WHERE o.used_at < now() - make_interval(days => public.core_keep_days('sessions_keep_days'))
     ORDER BY o.used_at LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;
GRANT EXECUTE ON FUNCTION core_tool_sessions_end(int) TO core_app;

-- The node open in one of the caller's sessions. No answer at all: the session is not the caller's, or does not exist.
-- One answer with NULL: the session is the caller's and nothing is open.
CREATE FUNCTION core_tool_session_of(sid uuid) RETURNS TABLE (open_node uuid) LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.open_node FROM public.tool_session s WHERE s.id = sid AND s.caller = public.core_caller()
$$;

-- The caller opens a node in one of its sessions (NULL closes it). Only a node the caller may see can be open. True when the
-- session is the caller's and now has that node open; false when the session is not the caller's or does not exist.
CREATE FUNCTION core_tool_session_open(sid uuid, node uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF node IS NOT NULL AND NOT public.core_may_see(node) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  UPDATE public.tool_session s SET open_node = node, used_at = now()
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;

-- ---- Its lease
-- The lease of one of the caller's sessions, or NULL: not the caller's session, nothing leased, or the leased record is gone.
CREATE FUNCTION core_tool_session_lease(sid uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.lease FROM public.tool_session s
   WHERE s.id = sid AND s.caller = public.core_caller() AND s.lease IS NOT NULL
     AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = (s.lease->>'job')::uuid)
$$;

-- Only a record the caller may change can be leased; job NULL clears the lease. True when the session is the caller's.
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
     SET lease = CASE WHEN job IS NULL THEN NULL ELSE jsonb_build_object('job', job::text, 'rev', rev) END, used_at = now(),
         leased_at = CASE WHEN job IS NULL THEN s.leased_at ELSE coalesce(s.leased_at, now()) END
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;

-- ---- What a marked session may not write
-- True when this transaction writes for a session of core.caller that had a lease at any time, outside an automation
CREATE FUNCTION core_session_leased() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE s text := current_setting('core.session', true); c text := current_setting('core.cause', true);
BEGIN
  IF c IS NOT NULL AND c <> '' THEN RETURN false; END IF;
  IF s IS NULL OR s !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.tool_session t WHERE t.id = s::uuid AND t.caller = public.core_caller() AND t.leased_at IS NOT NULL);
END$$;

-- NULL when a marked session may write this body; else the kind it may not write. Reads the landed declarations (not ended).
CREATE FUNCTION core_lease_guarded(body text) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := public.b2_json(body); k text;
BEGIN
  IF b IS NULL OR jsonb_typeof(b->'kind') <> 'string' THEN RETURN NULL; END IF;   -- no object with a kind: no kind is guarded
  k := b->>'kind';
  IF EXISTS (SELECT 1 FROM public.landed_decl d                                  -- any live declaration that does not allow it refuses
              WHERE d.key = 'lease.guard:' || k AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
                AND NOT (d.value ? 'allow' AND b @> (d.value->'allow'))) THEN
    RETURN k;
  END IF;
  RETURN NULL;
END$$;

-- the same for a node by its id: read as core_owner, since the end record is written as core_rec, which may not read node
CREATE FUNCTION core_lease_guarded_id(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_lease_guarded(x.body) FROM public.node x WHERE x.id = n $$;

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

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_tool_session_new(), core_tool_session_of(uuid), core_tool_session_open(uuid, uuid),
  core_tool_session_lease_set(uuid, uuid, int)
 TO core_app;
GRANT EXECUTE ON FUNCTION
  core_tool_session_lease(uuid), core_session_leased(), core_lease_guarded(text), core_lease_guarded_id(uuid)
 TO core_app, core_rec;
