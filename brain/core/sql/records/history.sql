-- The change record: every node create and edit, and every link added, removed or given another end time, leaves a fact with source
-- `core`: who and when, written by the database, never by the application. With it, the other facts only the core may write.
SET ROLE core_owner;

CREATE SEQUENCE link_rec_seq;      -- the pair number that joins the two halves of a link record

-- ---- The earlier texts
-- One row for each edit: the revision it made, who, when, in which transaction, and the body before it. A read of one earlier text is
-- one row, however long the history. Only the core's own functions read it. The edit's fact keeps the body before too while
-- edit_fact_keeps_prev is not set to false (core_setting): the change stream and its readers still take it from there.
CREATE TABLE node_rev (
  node uuid NOT NULL,
  rev  int  NOT NULL,                                   -- the revision the edit made
  by   uuid NOT NULL DEFAULT core_caller(),
  at   timestamptz NOT NULL DEFAULT now(),
  tx   xid8 NOT NULL DEFAULT pg_current_xact_id(),
  prev text NOT NULL,
  PRIMARY KEY (node, rev)
);
REVOKE ALL ON node_rev FROM PUBLIC;
CREATE FUNCTION core_edit_keeps_prev() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'edit_fact_keeps_prev'), 'true') = 'true' $$;

-- A row lives as long as the fact of its edit: when an erase takes the facts, the earlier texts go with them.
CREATE FUNCTION node_rev_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.node_rev r USING gone g
   WHERE g.source = 'core' AND g.body->>'op' = 'node.edit' AND r.node = g.node AND r.rev = (g.body->>'rev')::int;
  RETURN NULL;
END$$;
CREATE TRIGGER node_rev_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_rev_gone();

-- ---- The record itself
-- A node: one fact for its create, one for each edit. A create at a key also keeps the key, and its space for a group's key space.
-- core_node_key and core_node_space_key say the key in core.key for this transaction; any role can set a setting, so the key is kept only
-- when it derives exactly this id.
CREATE FUNCTION node_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kk jsonb := nullif(current_setting('core.key', true), '')::jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF kk IS NOT NULL AND NEW.id IS DISTINCT FROM (CASE WHEN kk ? 'space' THEN public.core_space_key_id((kk->>'space')::uuid, kk->>'key')
                                                       ELSE public.core_key_id_of(public.core_caller(), kk->>'key') END) THEN
      kk := NULL;
    END IF;
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.create', 'rev', NEW.rev)
      || CASE WHEN kk IS NULL THEN '{}'::jsonb ELSE jsonb_strip_nulls(jsonb_build_object('key', kk->>'key', 'space', kk->>'space')) END, 'core');
  ELSE
    INSERT INTO public.node_rev (node, rev, prev) VALUES (NEW.id, NEW.rev, OLD.body);
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev)
      || CASE WHEN public.core_edit_keeps_prev() THEN jsonb_build_object('prev', OLD.body) ELSE '{}'::jsonb END, 'core');
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_rec AFTER INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_rec();

-- A link: two half-facts, one on each end. Each carries the action, the kind, which side it is, and a pair number; never the
-- other end. Whoever may see both ends can join the halves. (When the actor is the hidden end, `by` names it: that is the record's job.)
-- Written once per statement, for all its links: a write of many links is one write of facts. A right written with an end already past is
-- on the record as lapsed at once, and the clock writes no second one.
CREATE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT x.node, jsonb_build_object('op', 'link.remove', 'lid', l.lid, 'kind', l.kind, 'side', x.side), 'core'
        FROM (SELECT g.src, g.dst, g.kind, nextval('public.link_rec_seq') AS lid FROM gone g OFFSET 0) l,
             LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
    RETURN NULL;
  ELSIF TG_OP = 'INSERT' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT x.node, jsonb_build_object('op', 'link.add', 'lid', l.lid, 'kind', l.kind, 'side', x.side)
             || CASE WHEN l.until IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('until', l.until) END
             || CASE WHEN l.kind IN (2, 3) AND l.until <= now() THEN '{"lapsed": true}'::jsonb ELSE '{}'::jsonb END, 'core'
        FROM (SELECT a.src, a.dst, a.kind, a.until, nextval('public.link_rec_seq') AS lid FROM added a OFFSET 0) l,
             LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
    RETURN NULL;
  END IF;
  INSERT INTO public.fact (node, body, source)
    SELECT x.node, jsonb_build_object('op', 'link.until', 'lid', l.lid, 'kind', l.kind, 'side', x.side)
           || CASE WHEN l.until IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('until', l.until) END
           || CASE WHEN l.kind IN (2, 3) AND l.until <= now() THEN '{"lapsed": true}'::jsonb ELSE '{}'::jsonb END, 'core'
      FROM (SELECT a.src, a.dst, a.kind, a.until, nextval('public.link_rec_seq') AS lid FROM added a JOIN gone g USING (src, dst, kind)
             WHERE a.until IS DISTINCT FROM g.until OFFSET 0) l,
           LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
  RETURN NULL;
END$$;
CREATE TRIGGER link_rec_i AFTER INSERT ON link REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_u AFTER UPDATE ON link REFERENCING OLD TABLE AS gone NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();

-- ---- Who may write which source
-- The source `core` is written only by core_rec: by the functions in records/writers.sql.
CREATE FUNCTION fact_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.source = 'core' OR left(NEW.source, 5) = 'core:') AND current_user <> 'core_rec' THEN
    RAISE EXCEPTION 'source "core" is written by the database only' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_source_guard BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_source_guard();

-- What a caller's own statement may not write: a reserved source or a look-alike of one; a meter limit, a release or a loop cap,
-- unless the caller is an operator; a consent on somebody else's node.
CREATE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- fails closed; only the core's own roles pass
  -- look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a meter limit or a release is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a loop cap is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  -- a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_a_reserved BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_reserved();

-- ---- Why a write happened
-- The worker runs an automation's step in a transaction that sets core.cause; every fact written in it carries that as body.cause.
-- A write in a tool session that holds a lease carries the lease (work/agent-sessions.sql). Nobody else may name a cause: outside a step,
-- the source automation:<id> and a body with its own `cause` are refused. depth counts the hops of a chain.
CREATE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb; s text := current_setting('core.session', true); l jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, not a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    IF s IS NOT NULL AND s ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN   -- the session's lease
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
CREATE TRIGGER fact_b_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_cause();

-- ---- Records the core writes for a caller
-- the core's own writers of those sources
CREATE FUNCTION core_sign_record(act_hash text, act text, n_ops int, relayed_by uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN   -- the record's body is built here from typed values only; no caller-chosen body reaches a core writer
  INSERT INTO public.fact (node, body, source) VALUES (public.core_caller(),
    jsonb_build_object('op', 'signed-act', 'hash', act_hash, 'act', act, 'ops', n_ops, 'result', 'done', 'relayed_by', relayed_by), 'sign')
  RETURNING id INTO r;
  RETURN r;
END$$;

CREATE FUNCTION core_confirm_record(node uuid, choice text, request_rev int, approves_node uuid, approves_rev int, approves_sha256 text,
  type_node uuid, type_rev int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint; via text := current_setting('core.via', true); me uuid := public.core_caller();
BEGIN
  IF via IS DISTINCT FROM 'confirm' THEN
    RAISE EXCEPTION 'a confirm comes only from the confirm door' USING ERRCODE = '42501';
  END IF;
  IF me IS NULL OR node IS NULL OR NOT public.core_may_change(node) THEN
    RAISE EXCEPTION 'may not confirm on this node' USING ERRCODE = '42501';
  END IF;
  IF choice IS NULL OR length(choice) NOT BETWEEN 1 AND 40 OR choice ~ '[[:cntrl:]]' OR request_rev IS NULL OR request_rev < 1
     OR (approves_sha256 IS NOT NULL AND approves_sha256 !~ '^[0-9a-f]{64}$')
     OR ((approves_node IS NULL) <> (approves_rev IS NULL) OR (approves_node IS NULL) <> (approves_sha256 IS NULL))
     OR (approves_rev IS NOT NULL AND approves_rev < 1) OR type_node IS NULL OR type_rev IS NULL OR type_rev < 1 THEN
    RAISE EXCEPTION 'a confirm names a choice, the revision read and, if any, what it approves' USING ERRCODE = '22023';
  END IF;
  -- the closing edit: this node is now at request_rev + 1, and that edit was made in this transaction by this caller
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_confirm_record.node AND n.rev = request_rev + 1)
     OR NOT EXISTS (SELECT 1 FROM public.node_rev v WHERE v.node = core_confirm_record.node AND v.rev = request_rev + 1
                     AND v.tx = pg_current_xact_id() AND v.by = me) THEN
    RAISE EXCEPTION 'a confirm goes with its own edit of the node, in the same act' USING ERRCODE = '42501';
  END IF;
  -- what it approves and the Type that said what an answer is: exactly as they stand now, in this act (review findings 1 and 6)
  IF approves_node IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = approves_node AND n.rev = approves_rev
       AND public.core_may_see(n.id) AND encode(sha256(convert_to(n.body, 'UTF8')), 'hex') = approves_sha256) THEN
    RAISE EXCEPTION 'what it approves is not at the revision and bytes that were confirmed' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = type_node AND n.rev = type_rev AND public.core_may_see(n.id)) THEN
    RAISE EXCEPTION 'the answer''s definition is not at the revision that was read' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'confirm' AND f.tx = pg_current_xact_id()) THEN
    RAISE EXCEPTION 'one confirm per act' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_confirm_record.node,
    jsonb_build_object('op', 'confirm', 'choice', choice, 'request_rev', request_rev, 'approves_node', approves_node,
                       'approves_rev', approves_rev, 'approves_sha256', approves_sha256, 'type_node', type_node, 'type_rev', type_rev,
                       'via', via), 'confirm')
  RETURNING id INTO r;
  RETURN r;
END$$;

-- ---- Receipts: one write applies once
-- A receipt is one row of receipt, by caller and request id: the hash of what was sent and the answer. It is work, not history: it is
-- written in the write's own transaction, read only by its own caller, and let go after answers_keep_days. Receipts kept before as core
-- facts on the caller's node are copied in by the fill, and read from the facts until then.
CREATE TABLE receipt (
  caller  uuid NOT NULL,
  request text NOT NULL,
  ops     text NOT NULL,
  answer  jsonb NOT NULL,
  at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT receipt_once PRIMARY KEY (caller, request)
);
CREATE INDEX receipt_at ON receipt (at);
ALTER TABLE receipt ENABLE ROW LEVEL SECURITY;          -- no policy: only the functions below read or write it
ALTER TABLE receipt FORCE ROW LEVEL SECURITY;

-- the old form: a core fact {kind: receipt, request, ops, answer} on the caller's node; the probe is fact_once's own expression
CREATE FUNCTION core_receipt_fact(caller uuid, rid text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body - 'kind' - 'request' FROM public.fact f
   WHERE f.node = caller AND f.by = caller AND f.source = 'core' AND f.body->>'kind' = 'receipt'
     AND (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END) = rid
$$;

-- the caller's own receipt for this request id, {ops, answer}, or NULL
CREATE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT jsonb_build_object('ops', r.ops, 'answer', r.answer) FROM public.receipt r
                    WHERE r.caller = public.core_caller() AND r.request = rid),
                  public.core_receipt_fact(public.core_caller(), rid))
$$;

-- Written last, in the write's own transaction. A twin that committed first holds the key: 23505 on receipt_once rolls this whole write
-- back, and the API answers the twin's receipt.
CREATE FUNCTION core_receipt(rid text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF me IS NULL THEN RAISE EXCEPTION 'a receipt is kept for a caller' USING ERRCODE = '42501'; END IF;
  IF rid IS NULL OR rid !~ '^[A-Za-z0-9._:-]{8,128}$' OR ops IS NULL OR ops !~ '^[0-9a-f]{64}$' OR jsonb_typeof(answer) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'a receipt names a request id, the hash of what was sent and the answer' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.receipt (caller, request, ops, answer) VALUES (me, rid, ops, answer);
END$$;

-- What was kept for a caller's requests goes with the caller: when its node is deleted, and when an erase makes it a tombstone.
CREATE FUNCTION receipt_erased() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.receipt WHERE caller = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_receipt_erased AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (NEW.body = '{"kind":"Erased"}' AND OLD.body IS DISTINCT FROM NEW.body) EXECUTE FUNCTION receipt_erased();
CREATE TRIGGER node_receipt_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION receipt_erased();

-- Lets go at most lim receipts older than answers_keep_days; how many. Unset: none. A term is whole days, so a request that still runs, or
-- is sent again, finds its receipt.
CREATE FUNCTION core_receipts_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; n int;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'receipts are let go by the worker' USING ERRCODE = '42501';
  END IF;
  SELECT s.value INTO d FROM public.core_setting s WHERE s.key = 'answers_keep_days';
  IF d IS NULL OR jsonb_typeof(d) <> 'number' THEN RETURN 0; END IF;
  DELETE FROM public.receipt r WHERE (r.caller, r.request) IN (
    SELECT o.caller, o.request FROM public.receipt o WHERE o.at < now() - make_interval(days => (d #>> '{}')::int)
     ORDER BY o.at LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- The receipts kept as facts, copied in by batches beside the work
-- receipt_fill holds where the fill stands, as a key of fact_once, and whether it is done. Its first call makes the row; on a new brain,
-- with no answers kept as facts, that call finds none and the fill is done.
CREATE TABLE receipt_fill (
  one  boolean PRIMARY KEY DEFAULT true CHECK (one),
  node uuid,
  kind text,
  k    text,
  by   uuid,
  done boolean NOT NULL DEFAULT false
);
ALTER TABLE receipt_fill ENABLE ROW LEVEL SECURITY;
ALTER TABLE receipt_fill FORCE ROW LEVEL SECURITY;
GRANT INSERT ON receipt TO core_rec;

-- every receipt fact, as the row it gives
CREATE FUNCTION core_receipt_rebuilt() RETURNS TABLE (caller uuid, request text, ops text, answer jsonb, at timestamptz) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node, f.body->>'request', f.body->>'ops', f.body->'answer', f.at FROM public.fact f
   WHERE f.body->>'kind' = 'receipt' AND f.source = 'core' AND f.by = f.node
$$;
-- A receipt written in the table has no fact, and one let go by its term has no row: neither is a fault. A fact whose row is there and
-- says something else is.
CREATE FUNCTION core_receipt_diff() RETURNS TABLE (caller uuid, request text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT b.caller, b.request, CASE WHEN r.caller IS NULL THEN 'missing' ELSE 'differs' END
    FROM public.core_receipt_rebuilt() b LEFT JOIN public.receipt r ON r.caller = b.caller AND r.request = b.request
   WHERE r.caller IS NULL AND NOT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'answers_keep_days' AND jsonb_typeof(s.value) = 'number'
                                            AND b.at < now() - make_interval(days => (s.value #>> '{}')::int))
      OR r.caller IS NOT NULL AND (r.ops, r.answer, r.at) IS DISTINCT FROM (b.ops, b.answer, b.at)
$$;
-- A row the fill has not copied yet is no fault.
CREATE FUNCTION core_receipt_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_receipt_diff() d
   WHERE d.what <> 'missing' OR EXISTS (SELECT 1 FROM public.receipt_fill f WHERE f.done) $$;
CREATE FUNCTION core_receipt_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.receipt IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_receipt_rb ON COMMIT DROP AS SELECT d.caller, d.request FROM public.core_receipt_diff() d;
  DELETE FROM public.receipt r USING pg_temp.core_receipt_rb d WHERE r.caller = d.caller AND r.request = d.request;
  INSERT INTO public.receipt (caller, request, ops, answer, at)
    SELECT b.* FROM public.core_receipt_rebuilt() b JOIN pg_temp.core_receipt_rb d ON d.caller = b.caller AND d.request = b.request;
  SELECT count(*) INTO c FROM pg_temp.core_receipt_rb;
  DROP TABLE pg_temp.core_receipt_rb;
  RETURN c;
END$$;

-- 500 facts of fact_once at a time, in its order, for about ms milliseconds; how many rows it wrote. A receipt the table has is left as it
-- is: the newer form wins.
CREATE FUNCTION core_receipt_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; seen bigint; ln uuid; lk text; lr text; lb uuid;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'the fill is the worker''s' USING ERRCODE = '42501';
  END IF;
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  INSERT INTO public.receipt_fill (done) VALUES (false) ON CONFLICT (one) DO NOTHING;   -- the first call starts it
  SELECT f.node, f.kind, f.k, f.by INTO ln, lk, lr, lb FROM public.receipt_fill f WHERE NOT f.done FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN 0; END IF;                      -- done, or another call has it
  LOOP
    WITH b AS (
      SELECT f.node, f.body->>'kind' AS kind, CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END AS k, f.by,
             f.body, f.at FROM public.fact f
       WHERE ((f.body->>'kind' = 'hook' AND left(f.source, 7) = 'broker:') OR (f.body->>'kind' = 'receipt' AND f.source = 'core'))
         AND (ln IS NULL OR (f.node, (f.body->>'kind'), (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END), f.by)
                                 > (ln, lk, lr, lb))
       ORDER BY f.node, (f.body->>'kind'), (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END), f.by LIMIT 500),
    ins AS (
      INSERT INTO public.receipt (caller, request, ops, answer, at)
        SELECT b.node, b.k, b.body->>'ops', b.body->'answer', b.at FROM b WHERE b.kind = 'receipt' AND b.by = b.node
        ON CONFLICT DO NOTHING RETURNING 1),
    l AS (SELECT b.node, b.kind, b.k, b.by FROM b ORDER BY b.node DESC, b.kind DESC, b.k DESC, b.by DESC LIMIT 1)
    SELECT (SELECT count(*) FROM b), (SELECT count(*) FROM ins), l.node, l.kind, l.k, l.by
      INTO seen, i, ln, lk, lr, lb FROM (SELECT 1) z LEFT JOIN l ON true;
    c := c + i;
    IF seen < 500 THEN
      UPDATE public.receipt_fill SET node = NULL, kind = NULL, k = NULL, by = NULL, done = true;
      RETURN c;
    END IF;
    UPDATE public.receipt_fill SET node = ln, kind = lk, k = lr, by = lb;
    EXIT WHEN clock_timestamp() - t0 > make_interval(secs => greatest(ms, 0) / 1000);
  END LOOP;
  RETURN c;
END$$;

-- ---- An earlier body, read on purpose
-- An edit record keeps the one stretch of old text the new text replaced and the old body's hash. The body at a revision is made again
-- from the current one, newest record first; a wrong text is never answered: the hash decides. Positions count characters.
-- the longest common head and tail of two texts, by halving (left() and right() compare bytes): old is what lies between them in o
CREATE FUNCTION core_span(o text, n text, OUT at int, OUT cut int, OUT old text) LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE lo int := 0; hi int := least(length(o), length(n)); m int; t int := 0; th int;
BEGIN
  WHILE lo < hi LOOP m := (lo + hi + 1) / 2; IF left(o, m) = left(n, m) THEN lo := m; ELSE hi := m - 1; END IF; END LOOP;
  th := least(length(o), length(n)) - lo;                                -- the tail never overlaps the head
  WHILE t < th LOOP m := (t + th + 1) / 2; IF right(o, m) = right(n, m) THEN t := m; ELSE th := m - 1; END IF; END LOOP;
  at := lo; cut := length(n) - lo - t; old := substr(o, lo + 1, length(o) - lo - t);
END$$;

-- One edit record undone: the body before it, from the body after it. An old record keeps that body whole (prev); a newer one keeps the
-- replaced stretch. A record with neither answers NULL.
CREATE FUNCTION core_undo(t text, e jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN e ? 'prev' THEN e->>'prev'
              WHEN e ? 'span' THEN overlay(t PLACING e->'span'->>'old' FROM (e->'span'->>'at')::int + 1 FOR (e->'span'->>'cut')::int) END
$$;

-- The body at revision r and its sha256, for a caller who may change the node: the audience of the edit records themselves. No answer: no
-- such node, no such revision, or no change on it. b NULL: the records keep no text for r; h then names r when its hash is kept.
-- The current body and an earlier text in node_rev are one read; only an edit with no row there (one older than the table that its fill
-- has not reached, or one in the span form) is undone from the edit records, newest first.
CREATE FUNCTION core_body_at(x uuid, r int) RETURNS TABLE (b text, h text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE cur int; t text; e jsonb; k int; want int; ok boolean := true; hk text;
BEGIN
  SELECT n.body, n.rev INTO t, cur FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR r IS NULL OR r < 1 OR r > cur OR NOT public.core_may_change(x) THEN RETURN; END IF;
  IF r = cur THEN b := t; ELSE SELECT v.prev INTO b FROM public.node_rev v WHERE v.node = x AND v.rev = r + 1; END IF;
  IF b IS NOT NULL THEN h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN; END IF;
  want := cur;                                                           -- the revision the next record must leave
  FOR e IN SELECT f.body FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.edit'
             AND (f.body->>'rev')::int > r ORDER BY f.id DESC LOOP
    k := (e->>'rev')::int;
    IF k = r + 1 AND e ? 'prev' THEN
      b := e->>'prev'; h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN;
    END IF;
    IF ok THEN
      IF k <> want THEN ok := false;                                     -- a record gone: no undo past it
      ELSE
        t := public.core_undo(t, e); want := want - 1;
        IF t IS NULL OR (e ? 'hash' AND encode(sha256(convert_to(t, 'UTF8')), 'hex') IS DISTINCT FROM e->>'hash') THEN ok := false; END IF;
      END IF;
    END IF;
    IF k = r + 1 THEN hk := e->>'hash'; EXIT; END IF;
  END LOOP;
  IF ok AND want = r THEN b := t; h := encode(sha256(convert_to(t, 'UTF8')), 'hex'); ELSE b := NULL; h := hk; END IF;
  RETURN NEXT;
END$$;

-- ---- The links as the facts alone tell them: an audit tool for the owner
-- One pass over the half-records, grouped by pair number. (uuid has no max(), so the ends are picked with array_agg.)
CREATE VIEW link_events AS      -- one pass over the half-records, grouped by pair number
  SELECT (body->>'lid')::bigint AS lid, max(body->>'op') AS op, max((body->>'kind')::smallint) AS kind,
         (array_agg(node) FILTER (WHERE body->>'side' = 'src'))[1] AS src, (array_agg(node) FILTER (WHERE body->>'side' = 'dst'))[1] AS dst,
         max((body->>'until')::timestamptz) AS until, (array_agg("by"))[1] AS "by", max(at) AS at
  FROM fact WHERE source = 'core' AND body ? 'lid' GROUP BY 1;
CREATE VIEW link_replayed AS    -- per link: its latest event says whether it exists and its end time; its latest add says who added it and when
  SELECT src, dst, kind, until, "by", at FROM (
    SELECT src, dst, kind,
           (array_agg(until ORDER BY lid DESC))[1] AS until, (array_agg(op ORDER BY lid DESC))[1] AS last_op,
           (array_agg("by" ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS "by",
           (array_agg(at ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS at
    FROM link_events GROUP BY src, kind, dst) e
  WHERE last_op <> 'link.remove';
CREATE VIEW link_replay_diff AS
  (SELECT 'in link, not in replay' AS what, * FROM (SELECT src, dst, kind, until, by, at FROM link EXCEPT SELECT * FROM link_replayed) a)
  UNION ALL
  (SELECT 'in replay, not in link', * FROM (SELECT * FROM link_replayed EXCEPT SELECT src, dst, kind, until, by, at FROM link) b);

-- ---- node_rev against the edit records, as every made table is checked (reading/prepared.sql)
-- What it should hold: every edit record that keeps the body before it.
CREATE FUNCTION core_node_rev_rebuilt() RETURNS TABLE (node uuid, rev int, by uuid, at timestamptz, tx xid8, prev text) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node, (f.body->>'rev')::int, f.by, f.at, f.tx, f.body->>'prev' FROM public.fact f
   WHERE f.source = 'core' AND f.body->>'op' = 'node.edit' AND f.body ? 'prev'
$$;
-- missing: an edit that keeps its text has no row; no such edit: a row outlived its edit (an erase must leave none); differs: who, when,
-- the transaction or the text are not the edit's. A row of an edit whose record keeps no text is no fault.
CREATE FUNCTION core_node_rev_diff() RETURNS TABLE (node uuid, rev int, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(e.node, v.node), coalesce(e.rev, v.rev),
         CASE WHEN v.node IS NULL THEN 'missing' WHEN e.node IS NULL THEN 'no such edit' ELSE 'differs' END
    FROM (SELECT f.node, (f.body->>'rev')::int AS rev, f.by, f.at, f.tx, f.body->>'prev' AS prev FROM public.fact f
           WHERE f.source = 'core' AND f.body->>'op' = 'node.edit') e
    FULL JOIN public.node_rev v ON v.node = e.node AND v.rev = e.rev
   WHERE (v.node IS NULL AND e.prev IS NOT NULL) OR e.node IS NULL
      OR (v.node IS NOT NULL AND e.node IS NOT NULL
          AND ((v.by, v.at, v.tx) IS DISTINCT FROM (e.by, e.at, e.tx) OR (e.prev IS NOT NULL AND v.prev IS DISTINCT FROM e.prev)))
$$;
-- A row the fill has not made yet is no fault.
CREATE FUNCTION core_node_rev_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_rev_diff() d
   WHERE d.what <> 'missing' OR EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled') $$;
-- Puts each differing row right from its edit record; a row whose edit keeps no text is left as it is, unless its edit is gone.
CREATE FUNCTION core_node_rev_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node, public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_rev_rb ON COMMIT DROP AS
    SELECT DISTINCT ON (d.node, d.rev) d.node, d.rev, d.what, f.by, f.at, f.tx, f.body->>'prev' AS prev
      FROM public.core_node_rev_diff() d
      LEFT JOIN public.fact f ON f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'node.edit' AND (f.body->>'rev')::int = d.rev
                                 AND f.body ? 'prev'
     ORDER BY d.node, d.rev, f.id DESC;
  DELETE FROM public.node_rev v USING pg_temp.core_node_rev_rb d
   WHERE v.node = d.node AND v.rev = d.rev AND (d.what = 'no such edit' OR d.prev IS NOT NULL);
  INSERT INTO public.node_rev (node, rev, by, at, tx, prev) SELECT d.node, d.rev, d.by, d.at, d.tx, d.prev FROM pg_temp.core_node_rev_rb d
   WHERE d.prev IS NOT NULL;
  SELECT count(*) INTO c FROM pg_temp.core_node_rev_rb d WHERE d.what = 'no such edit' OR d.prev IS NOT NULL;
  DROP TABLE pg_temp.core_node_rev_rb;
  RETURN c;
END$$;

-- ---- The fill, for edits older than node_rev
-- A new database has every row from the start (node_rev_filled). In one moved here, the fill's first call makes node_rev_fill, where
-- it has read the edit records to in the order of their key, and core_search_drain, which runs all the time, goes on with it a batch at
-- a time. {"stop": true} in the setting holds it.
-- A record being erased is passed over: its row would outlive it. Returns the rows it wrote.
INSERT INTO public.core_setting (key, value) VALUES ('node_rev_filled', 'true');
CREATE FUNCTION core_node_rev_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; pos jsonb; ln uuid; li bigint; nn uuid; ni bigint;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled') THEN RETURN 0; END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('node_rev_fill', '{}') ON CONFLICT (key) DO NOTHING;   -- the first call begins it
  SELECT s.value INTO pos FROM public.core_setting s WHERE s.key = 'node_rev_fill' FOR UPDATE SKIP LOCKED;   -- one fill at a time
  IF NOT FOUND OR pos->>'stop' = 'true' THEN RETURN 0; END IF;
  ln := coalesce(pos->>'node', '00000000-0000-0000-0000-000000000000')::uuid; li := coalesce((pos->>'id')::bigint, 0);
  LOOP
    SELECT f.node, f.id INTO nn, ni FROM public.fact f WHERE (f.node, f.id) > (ln, li) ORDER BY f.node, f.id OFFSET 1999 LIMIT 1;
    WITH e AS (SELECT f.node, (f.body->>'rev')::int AS rev, f.by, f.at, f.tx, f.body->>'prev' AS prev FROM public.fact f
                WHERE (f.node, f.id) > (ln, li) AND (nn IS NULL OR (f.node, f.id) <= (nn, ni))
                  AND f.source = 'core' AND f.body->>'op' = 'node.edit' AND f.body ? 'prev'
                FOR SHARE OF f SKIP LOCKED)
    INSERT INTO public.node_rev (node, rev, by, at, tx, prev) SELECT e.node, e.rev, e.by, e.at, e.tx, e.prev FROM e
      ON CONFLICT (node, rev) DO NOTHING;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    IF nn IS NULL THEN
      DELETE FROM public.core_setting WHERE key = 'node_rev_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('node_rev_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    ln := nn; li := ni;
    UPDATE public.core_setting SET value = jsonb_build_object('node', ln, 'id', li) WHERE key = 'node_rev_fill';
    EXIT WHEN extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms;
  END LOOP;
  RETURN c;
END$$;

GRANT INSERT ON fact TO core_rec;
GRANT INSERT ON node_rev TO core_rec;
GRANT USAGE ON SEQUENCE link_rec_seq TO core_rec;
-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_sign_record(text, text, int, uuid), core_confirm_record(uuid, text, int, uuid, int, text, uuid, int), core_receipt_of(text),
  core_body_at(uuid, int), core_receipts_end(int), core_receipt_fill_more(numeric)
 TO core_app;
GRANT EXECUTE ON FUNCTION core_span(text, text), core_edit_keeps_prev() TO core_rec;
