-- What         the database of release 1.0, in one step: its files lie by topic, and what they say anew is here. Every record is
--              found by its head, or by its body while it has none; new records are filed beside each other; one decision answers every
--              question of access, with a reason; a release is compared as a whole; work may be claimed in order and a lease renewed
-- Rows         none is written, changed or deleted. Until it commits, link and queue_open can not be read and fact can not be written,
--              for as long as an index on fact takes: with 3,000,000 facts under 2 s. Records written before
--              heads existed go on without one, and every read finds them by their body (reading/heads.sql, record_head). The fill that gives them
--              one is no part of this step: whoever runs the database starts it later (core_head_fill_start) and may take it back
--              (core_head_fill_undo); it only inserts, and names each row it wrote in head_fill_made
-- Access       nobody gets sight of, or a right on, anything they did not have. The database now refuses by itself what the application refuses
--              today: to sessions of the classes open and connector rights and memberships for others, filing where others read, and the names
--              of other groups. An erase takes what it took.
--              A person may ask for the ids of the webhooks they made themselves
-- Way back     a new step with the functions of step 118; its triggers link_public, link_no_group_in, link_rights_life and link_rec with their
--              timing twins stand here switched off (WHEN (false)) and are made again as they were, in place of link_rec_i, link_rec_d and link_rec_u.
--              The heads and the setting node_head_filled stay: step 118 reads both. order_idx and order_fill are
--              emptied: nothing kept them meanwhile, and they are made again from the records. Every record, link and fact written meanwhile is read by them as it stands
-- sort_entry and sort_kind take the place of order_idx and order_fill, which no function reads afterwards (steps/leftovers).
-- from_sql: 6626424984ccdb86
-- compat_min: 56
-- locks_alone: link queue_open
-- locks_shared: fact
SET ROLE core_owner;

DROP FUNCTION core_order_rows(uuid, bigint, text, jsonb, text, text[]);


CREATE TYPE core_acting AS (caller uuid, class text, acts_for uuid, grant_id uuid, until timestamptz, run jsonb, session text, broker uuid);
CREATE TYPE core_answer AS (allowed boolean, reason text, told boolean);
CREATE TYPE core_release_record AS (
  rel    int,        -- which release of the request, from 1
  o      int,        -- its place in the release, from 1
  sent   text,       -- the key as it was sent
  key    text,       -- the key with its names replaced
  space  uuid,       -- the group in whose names the key stands; NULL: the caller's
  id     uuid,
  said   text,       -- the body, letter by letter as it is written
  body   jsonb,
  links  jsonb,      -- [{"kind": number, "dst": id}]
  grants jsonb,      -- [{"kind": 2 or 3, "holder": id}]
  names  jsonb,      -- {name: id, or null when this brain has no such thing} of every name it uses
  once   boolean,    -- written by the first install only: people edit it afterwards
  owns   text[],     -- with once: the fields a later release still moves
  closed jsonb       -- {holder id: [member ids]}: nobody else may read it
);
CREATE TYPE core_release_part AS (rel int, recs core_release_record[]);


ALTER TABLE queue_open ADD COLUMN ord text, ADD COLUMN renewed uuid, ADD COLUMN renewed_until timestamptz;
CREATE INDEX queue_open_order ON queue_open (queue, ord, sched, seq) WHERE ord IS NOT NULL;

CREATE TABLE sort_entry (
  node  uuid NOT NULL,                     -- no key into node (as node_end): node_order_idx drops a record's entries when it goes
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  v     text COLLATE "C",
  is_text boolean NOT NULL,
  x     numeric,
  PRIMARY KEY (node, field)
);
-- left(v, 200): an index entry has a size limit, a value has none; whoever reads by it compares the whole value too
CREATE INDEX sort_entry_o ON sort_entry (kind, field, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq);
CREATE INDEX sort_entry_t ON sort_entry (kind, field, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_entry_x ON sort_entry (kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
ALTER TABLE sort_entry ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_entry FORCE ROW LEVEL SECURITY;   -- owner only, like search_idx
CREATE TABLE sort_kind (
  kind   text PRIMARY KEY,
  upto   uuid,
  done   boolean NOT NULL DEFAULT false,
  fields text[] NOT NULL            -- what its Type lists, kept here so that a write of the kind need not read the Type
);
ALTER TABLE sort_kind ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_kind FORCE ROW LEVEL SECURITY;

CREATE FUNCTION core_heads_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_head_filled') $$;
CREATE TABLE head_fill_made (
  node  uuid PRIMARY KEY,
  head  boolean NOT NULL,          -- the fill wrote this record's head
  sorts text                       -- the kind of this Type, when the fill opened it for sorting
);
REVOKE ALL ON head_fill_made FROM PUBLIC;
ALTER TABLE head_fill_made ENABLE ROW LEVEL SECURITY;
CREATE VIEW record_head AS
  SELECT h.node, h.kind, h.bytes, h.at, h.seq FROM public.node_head h
  UNION ALL
  SELECT n.id, CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END,
         octet_length(n.body), n.at, n.seq FROM public.node n
   WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)
     AND (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IS DISTINCT FROM ''
  UNION ALL
  SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq FROM public.node n
   WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)
     AND (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) = '';
REVOKE ALL ON record_head FROM PUBLIC;


CREATE OR REPLACE FUNCTION core_act(said jsonb) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_acting; k text;
BEGIN
  SELECT x INTO k FROM jsonb_object_keys(said) x
   WHERE x <> ALL (ARRAY['caller', 'class', 'acts_for', 'grant_id', 'until', 'run', 'session', 'broker']) LIMIT 1;
  IF k IS NOT NULL THEN RAISE EXCEPTION 'not part of how a caller comes in: %', k USING ERRCODE = '22023'; END IF;
  a := jsonb_populate_record(NULL::public.core_acting, said);
  IF a.caller IS NULL THEN RAISE EXCEPTION 'no caller set' USING ERRCODE = '42501'; END IF;
  IF a.class IS NULL OR a.class <> ALL (ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']) THEN
    RAISE EXCEPTION 'not a class of session: %', a.class USING ERRCODE = '42501';
  END IF;
  IF (a.class = 'automation') <> (a.run IS NOT NULL) OR (a.class = 'task') <> (a.until IS NOT NULL) THEN
    RAISE EXCEPTION 'an automation names its run and a task its end, and no other class does' USING ERRCODE = '42501';
  END IF;
  PERFORM set_config('core.acting', said::text, true), set_config('core.caller', a.caller::text, true), set_config('core.class', a.class || ':' || a.caller, true),
          set_config('core.elevated', CASE WHEN a.class = 'elevated' THEN a.caller::text ELSE '' END, true), set_config('core.bounded', coalesce(a.until::text, ''), true),
          set_config('core.cause', coalesce(a.run::text, ''), true), set_config('core.session', coalesce(a.session, ''), true),
          set_config('core.broker', coalesce(a.broker::text, ''), true);
END$$;

CREATE OR REPLACE FUNCTION core_context() RETURNS core_acting LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_acting; me uuid := public.core_caller();
BEGIN
  a := jsonb_populate_record(NULL::public.core_acting, nullif(current_setting('core.acting', true), '')::jsonb);
  IF a.caller IS NULL THEN RAISE EXCEPTION 'nobody said how the caller came in' USING ERRCODE = '42501'; END IF;
  IF a.caller <> me THEN a.caller := me; a.class := NULL; END IF;
  RETURN a;
END$$;

CREATE OR REPLACE FUNCTION core_made_here(n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM (SELECT f.tx FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' = 'node.create' OFFSET 0) m
                  WHERE m.tx = pg_current_xact_id());
END$$;

CREATE OR REPLACE FUNCTION core_filing_lock(record uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_setting('core.filing', true) IS DISTINCT FROM 'shared' THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF adds AND public.core_made_here(record) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  ELSE RAISE EXCEPTION 'this write moves a record that was there before: start again with the filing lock alone' USING ERRCODE = '40001'; END IF;
END$$;

CREATE OR REPLACE FUNCTION link_closure() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid; d uuid; k smallint; sgn int; maxd int; up int; dn int;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF (NEW.src, NEW.dst, NEW.kind) IS DISTINCT FROM (OLD.src, OLD.dst, OLD.kind) THEN
      RAISE EXCEPTION 'a link''s ends and kind cannot change' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'INSERT' THEN s := NEW.src; d := NEW.dst; k := NEW.kind; sgn := 1; ELSE s := OLD.src; d := OLD.dst; k := OLD.kind; sgn := -1; END IF;
  IF k NOT IN (1, 5) THEN RETURN NULL; END IF;
  IF k = 1 THEN PERFORM pg_advisory_xact_lock(7001); ELSE PERFORM public.core_filing_lock(s, sgn = 1); END IF;
  IF sgn = 1 THEN
    IF d = '00000000-0000-0000-0000-000000000001' THEN RAISE EXCEPTION '"all" is implicit: nothing is stored in it' USING ERRCODE = '23514'; END IF;
    IF s = d OR EXISTS (SELECT 1 FROM public.closure WHERE node = d AND kind = k AND anc = s) THEN
      RAISE EXCEPTION '% cycle', CASE k WHEN 1 THEN 'member' ELSE 'in' END USING ERRCODE = '23514';
    END IF;
    IF k = 5 THEN                            -- collection depth: `in` only
      SELECT val INTO maxd FROM public.core_setting WHERE key = 'in_depth';
      IF maxd IS NOT NULL THEN
        WITH RECURSIVE u(n, h) AS (SELECT d, 0 UNION ALL SELECT l.dst, u.h + 1 FROM u JOIN public.link l ON l.src = u.n AND l.kind = 5 WHERE u.h <= maxd)
          SELECT max(h) INTO up FROM u;
        WITH RECURSIVE w(n, h) AS (SELECT s, 0 UNION ALL SELECT l.src, w.h + 1 FROM w JOIN public.link l ON l.dst = w.n AND l.kind = 5 WHERE w.h <= maxd)
          SELECT max(h) INTO dn FROM w;
        IF dn + 1 + up > maxd THEN
          RAISE EXCEPTION 'collections nest at most % deep (this link would make %)', maxd, dn + 1 + up USING ERRCODE = '23514';
        END IF;
      END IF;
    END IF;
    -- nothing is under s yet: a person joining, a record being filed. It gains d and what d is in
    IF NOT EXISTS (SELECT 1 FROM public.closure WHERE anc = s AND kind = k) THEN
      INSERT INTO public.closure AS c (node, kind, anc, paths)
        SELECT s, k, d, 1 UNION ALL SELECT s, k, y.anc, y.paths FROM public.closure y WHERE y.node = d AND y.kind = k
      ON CONFLICT (node, kind, anc) DO UPDATE SET paths = c.paths + EXCLUDED.paths;
      RETURN NULL;
    END IF;
    -- every (descendant of s, ancestor of d) pair gains the product of the path counts
    INSERT INTO public.closure AS c (node, kind, anc, paths)
      SELECT x.node, k, y.anc, sum(x.paths * y.paths)
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 3
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = c.paths + EXCLUDED.paths;
  ELSE
    -- the same pairs lose the same product; a row that reaches zero is deleted
    WITH delta AS (
      SELECT x.node, y.anc, sum(x.paths * y.paths) AS n
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 2),
    gone AS (DELETE FROM public.closure c USING delta WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths = delta.n)
    UPDATE public.closure c SET paths = c.paths - delta.n FROM delta
      WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths > delta.n;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_closure_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
  DROP TABLE IF EXISTS pg_temp.core_closure_rb;
  CREATE TEMP TABLE core_closure_rb ON COMMIT DROP AS SELECT r.kind, r.node, r.anc, r.paths FROM public.core_closure_rebuilt() r;
  DELETE FROM public.closure c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_closure_rb r WHERE r.kind = c.kind AND r.node = c.node AND r.anc = c.anc);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.closure AS c (node, kind, anc, paths) SELECT r.node, r.kind, r.anc, r.paths FROM pg_temp.core_closure_rb r
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = EXCLUDED.paths WHERE c.paths <> EXCLUDED.paths;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.closure;                        -- a repaired table needs fresh statistics, or membership writes crawl
  RETURN a + b;
END$$;

CREATE OR REPLACE FUNCTION core_groups() RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- an ended caller's side is empty
  RETURN ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
               UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
END$$;

CREATE OR REPLACE FUNCTION core_may_see_any(ids uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_generic_plan AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN ARRAY(SELECT DISTINCT u.x FROM unnest(ids) u(x) WHERE u.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
      AND a.kind BETWEEN 2 AND 3
      AND COALESCE(a.src, a.src) = ANY (g)
      AND (a.until IS NULL OR a.until > now())));
END$$;

CREATE OR REPLACE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, chg boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    SELECT t.x, t.k = 3 FROM (
      SELECT u.x, (SELECT max(a.kind) FROM public.link a
                    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
                      AND a.kind BETWEEN 2 AND 3
                      AND COALESCE(a.src, a.src) = ANY (g)
                      AND (a.until IS NULL OR a.until > now())) AS k
        FROM (SELECT DISTINCT v.x FROM unnest(ids) AS v(x) WHERE v.x IS NOT NULL) u OFFSET 0) t   -- OFFSET 0: one probe per id, not one per use of k
     WHERE t.k IS NOT NULL;
END$$;

CREATE OR REPLACE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 OR public.core_caller_ended() THEN RETURN; END IF;
  RETURN QUERY
    WITH g AS MATERIALIZED (SELECT u.id FROM unnest(ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1)) u(id)),
    m AS MATERIALIZED (SELECT greatest(1, ceil(2.0 * k / greatest(1, (SELECT count(*) FROM g))))::int AS m),
    top AS MATERIALIZED (SELECT g.id, x.dst FROM g,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = g.id AND a.dst < bf AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT (SELECT m.m FROM m)) x),
    b AS MATERIALIZED (SELECT coalesce((SELECT d.dst FROM (SELECT DISTINCT top.dst FROM top) d ORDER BY d.dst DESC OFFSET k - 1 LIMIT 1),
                                       '00000000-0000-0000-0000-000000000000') AS b),
    hot AS (SELECT DISTINCT top.id FROM top WHERE top.dst >= (SELECT b.b FROM b)),
    direct AS (SELECT DISTINCT x.dst FROM hot h,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = h.id AND a.dst < bf AND COALESCE(a.dst, a.dst) >= (SELECT b.b FROM b)   -- pin: the floor is no index key (link_back scanned every recent grant)
                        AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT k) x
             ORDER BY x.dst DESC LIMIT k),
    box AS (SELECT DISTINCT cg.dst FROM public.cgrant cg JOIN g ON cg.src = g.id
             WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0)),
    inbox AS (SELECT x.node AS dst FROM box,
             LATERAL (SELECT c.node FROM public.closure c WHERE c.anc = box.dst AND c.kind = 5 AND c.node < bf ORDER BY c.node DESC LIMIT k) x)
    SELECT u.dst FROM (SELECT direct.dst FROM direct UNION SELECT inbox.dst FROM inbox) u
    ORDER BY u.dst DESC LIMIT k;
END$$;

CREATE OR REPLACE FUNCTION core_end(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an end names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not end node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  IF n = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = n) THEN
    RAISE EXCEPTION 'a person''s own node and "all" are not ended: erase is their door' USING ERRCODE = '42501';
  END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  -- a held node is refused, naming the node that keeps it (records/owners.sql)
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', NULL));
END$$;

CREATE OR REPLACE FUNCTION node_end_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.node_end WHERE node = OLD.node AND fact = OLD.id; RETURN NULL; END IF;   -- erase deletes facts
  IF NEW.body->>'op' = 'node.unend' THEN                                 -- the end it undoes leaves node_end
    DELETE FROM public.node_end WHERE node = NEW.node AND fact = (NEW.body->>'undoes')::bigint;
    RETURN NULL;
  END IF;
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to
        m_until timestamptz; m_tx xid8;                  -- the last mark on k; none yet: every past end is read
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
    FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  w_until := m_until;
  -- an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END))
              AND NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid')))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  lapsed := n; next_due := (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()); RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_lapse_seen(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(b->>'op' = 'link.until' AND (b->>'lapsed')::boolean AND CASE b->>'side'
    WHEN 'src' THEN n = ANY (public.core_groups())
                    AND n <> '00000000-0000-0000-0000-000000000001'::uuid                         -- never a half on "all"'s node
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = (b->>'kind')::smallint
                               AND l.until = (b->>'until')::timestamptz AND l.src = ANY (public.core_groups())
                               AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid   -- "all"'s lapsed grant, its node-side half stays change-only
                               AND EXISTS (SELECT 1 FROM public.fact y WHERE y.node = l.src AND y.source = 'core'   -- the grant's own lapse:
                                             AND y.body @> jsonb_build_object('side', 'src', 'lid', b->'lid')))      -- its src half, same lid
    ELSE false END, false)
$$;

CREATE OR REPLACE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- an undone end is no end
   ORDER BY f.node, f.id
$$;

CREATE OR REPLACE FUNCTION end_due_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; gone boolean;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF r.kind = 7 THEN                                          -- a kind-7 link went: the node it named is checked again
    INSERT INTO public.core_carry (node) VALUES (r.dst) ON CONFLICT (node) DO NOTHING;
    RETURN NULL;
  END IF;
  gone := EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = r.dst);
  IF TG_OP = 'DELETE' AND gone THEN PERFORM public.core_lost_rec(r.src, r.dst); END IF;   -- the fact the cascade reads as "lost"
  IF TG_OP = 'DELETE' OR gone                                 -- an owner link left, or one was added onto an owner that has ended,
     OR EXISTS (SELECT 1 FROM public.node_end e, public.fact f                     -- or one was added from a node ended for
                 WHERE f.id = e.fact AND e.node = r.src AND f.body->>'reason' = 'owner') THEN        -- reason owner: bringing its owner back brings it back
    INSERT INTO public.core_carry (node) VALUES (r.src) ON CONFLICT (node) DO NOTHING;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken
                 AND public.b2_landed_all(c.node) IS NULL                  -- nor the setup "all"'s landing names: the operator's act
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend: one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry, whose AFTER DELETE queues its own dependents
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;

CREATE OR REPLACE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: "all" and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    RAISE EXCEPTION 'node % is kept by a live source; the ones you may see: %; end those links first',
      NEW.node, coalesce(public.core_may_see_any(h), '{}') USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_operator() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o uuid;
BEGIN
  SELECT id INTO o FROM public.core_operator_id LIMIT 1;
  IF o IS NULL THEN SELECT l.src INTO o FROM public.link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1; END IF;
  RETURN o;
END$$;

CREATE OR REPLACE FUNCTION core_operator_group() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o uuid := public.core_operator();
BEGIN
  RETURN CASE WHEN o IS NOT NULL THEN public.core_key_id_of(o, 'operator:group') END;
END$$;

CREATE OR REPLACE FUNCTION core_operator_walk(skip uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group();
BEGIN
  RETURN QUERY WITH RECURSIVE m(node) AS (
    SELECT l.src FROM public.link l WHERE l.dst = g AND l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip
    UNION
    SELECT l.src FROM public.link l JOIN m ON l.dst = m.node WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip)
  SELECT m.node FROM m;
END$$;

CREATE OR REPLACE FUNCTION core_operator_member(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF x IS NULL OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x) THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.core_operator_walk(NULL) w(node) WHERE w.node = x)
         OR (x = public.core_operator() AND NOT public.core_operator_remains(NULL));
END$$;

CREATE OR REPLACE FUNCTION core_consent(person uuid, grp uuid) RETURNS bigint LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = person FOR NO KEY UPDATE;
  SELECT f.id INTO c FROM public.fact f
   WHERE f.node = person AND f.source = 'consent' AND f.by = person
     AND f.body->>'consent' = 'member' AND f.body->>'group' = grp::text
     AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                   AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = person AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
   ORDER BY f.id LIMIT 1;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_laws(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE told boolean := false; me uuid := public.core_caller(); adding boolean := op <> 'end'; ok boolean; why text; opg boolean := false; g uuid; passed boolean := false;
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF op = 'make' THEN
    ok := l.dst IS NULL OR public.core_in_group(me, l.dst);
    RETURN (ok, CASE WHEN NOT ok THEN 'only a member of the group writes a node in its key space' END, false)::public.core_answer;
  END IF;
  IF l.kind IN (1, 5) THEN
    why := CASE WHEN adding THEN 'it needs the right to change both ends' ELSE 'it needs the right to change either end, or to be the one that leaves' END;
    IF l.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF l.kind = 1 AND g IS NOT NULL AND (l.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members', and so is every group inside it, at any depth: a member adds and removes any member, a member
      -- leaves. Its first member only is added by the group's creator, while it has none
      opg := public.core_is_operator(me)
             OR (adding AND l.dst = g AND public.core_may_change(l.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(l.src) AND opg ELSE l.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator unseen
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = l.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
      IF NOT ok THEN why := 'only an operator changes who is in the operators'' group, and each person agrees to it'; END IF;
    ELSE
      opg := public.core_may_change(l.dst);
      ok := CASE WHEN adding THEN public.core_may_change(l.src) AND opg
                 ELSE l.src = me OR public.core_may_change(l.src) OR opg END;
    END IF;
    -- a holder of change on the group adds a person who consented to exactly this group
    IF op = 'add' AND l.kind = 1 AND opg AND (NOT ok OR (l.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src))) THEN
      passed := public.core_consent(l.src, l.dst) IS NOT NULL;
      ok := ok OR passed;
    END IF;
  ELSIF l.kind IN (2, 3) THEN
    why := CASE WHEN adding THEN 'it needs the right to change the record' ELSE 'a right is ended by its holder or by one who may change the record; what the maker gave, by the maker or the holder' END;
    IF op = 'add' AND l.kind = 3 AND l.src = me AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3)
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.dst) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(l.dst);
    ELSE
      ok := l.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = l."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = me)
                               ELSE public.core_may_change(l.dst) END;
    END IF;
  ELSIF l.kind = 110 AND l.src = everyone THEN
    ok := public.core_is_operator(me); why := 'only an operator puts a setup in force for everyone';
  ELSE
    ok := CASE WHEN l.kind = 7 AND NOT adding THEN public.core_may_change(l.src) OR public.core_may_change(l.dst)
               ELSE public.core_may_change(l.src) AND (NOT adding OR CASE l.kind WHEN 6 THEN public.core_may_see(l.dst) WHEN 7 THEN public.core_may_change(l.dst) ELSE true END) END;
    why := CASE WHEN l.kind = 7 AND adding THEN 'it needs the right to change both ends' ELSE 'it needs the right to change the record the link starts from' END;
  END IF;
  -- checked after the rights above, for every caller
  IF ok AND l.kind = 3 AND NOT adding AND l.src <> me THEN
    IF l.src = l.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = l.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND l.kind = 3 AND op = 'add' AND l.src = l.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
     AND EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3) THEN
    ok := false; why := 'only a person holds a right on itself';                 -- a holder nobody can act as
  END IF;
  IF ok AND l.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) AND l.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = l.src) THEN
      ok := false; why := 'a person joins a group by their own hand, by their consent or with a signed pass';
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.dst) AND l.dst <> me THEN
      ok := false; why := 'nobody joins a person but by that person''s own hand';
    ELSIF EXISTS (SELECT 1 FROM public.link x WHERE x.src = l.dst AND x.kind = 5) THEN
      ok := false; told := true; why := 'a group is never filed in a collection';
    END IF;
  END IF;
  -- landing a setup takes the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND l.kind = 110 AND adding THEN
    IF NOT (CASE WHEN l.src = everyone THEN public.core_is_operator(me)
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.src AND k.holder = me) END) THEN
      ok := false; why := 'a setup is put in force by the one who made the group or collection';
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      ok := false; told := true; why := 'a setup is landed only when its body carries a number from 1 to 1,000,000';
    END IF;
  END IF;
  IF ok AND l.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
                                       OR EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.src AND x.kind = 1)) THEN
    ok := false; why := 'a person or a group is never filed in a collection';
  END IF;
  IF l.kind = 5 AND adding AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.src AND public.b2_json(n.body)->>'kind' = 'Group') THEN
    ok := false; told := true; why := 'a group is never filed in a collection';  -- one with no member yet
  END IF;
  -- a new record's first change link may be of "all" when "all" writes it
  IF adding AND l.src = everyone AND l.kind IN (2, 3) AND NOT public.core_public_grantor(me)
     AND NOT (op = 'add' AND l.kind = 3 AND me = everyone AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3)) THEN
    ok := false; told := true; why := 'only the operator group makes a record readable by everyone';
  END IF;
  IF adding AND l.kind = 5 AND l.dst <> everyone
     AND EXISTS (SELECT 1 FROM public.link a
                  WHERE a.dst = ANY (ARRAY[l.dst] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = l.dst AND c.kind = 5))
                    AND a.kind IN (2, 3) AND a.src = everyone AND (a.until IS NULL OR a.until > now())) AND NOT public.core_public_grantor(me) THEN
    ok := false; told := true; why := 'everyone may see that collection: filing a record there makes it readable by everyone, and only the operator group does that';
  END IF;
  -- a bounded caller gives up its own grant or leaves; it adds none, and removes nobody else's. What it may add is its own person
  -- node's first change link, which the core writes
  IF ok AND l.kind IN (1, 2, 3, 5) AND public.core_bounded_until() IS NOT NULL THEN
    ok := CASE WHEN NOT adding THEN l.src = me
               ELSE op = 'add' AND l.kind = 3 AND pg_trigger_depth() > 1 AND l.src = me AND l.dst = me AND l.until IS NULL
                    AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = me AND x.kind IN (2, 3)) END;
    told := false; why := 'a session with a time bound gives no right, joins and files nothing, and ends only its own';
  END IF;
  RETURN (ok, CASE WHEN ok IS NOT TRUE THEN why END, told)::public.core_answer;   -- a link with an end missing is not known here: the table refuses it
END$$;

CREATE OR REPLACE FUNCTION core_rules(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); k smallint := CASE WHEN op = 'make' THEN 0 ELSE l.kind END; ok boolean;
        closed boolean := c IN ('open', 'connector') AND op <> 'end' AND k IN (0, 1, 2, 3, 5)
                          AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id());   -- a join that both signed
BEGIN
  IF c IS NULL OR (op = 'make' AND l.dst IS NULL) THEN RETURN (true, NULL, false)::public.core_answer; END IF;
  IF closed THEN
    ok := CASE WHEN op = 'make' THEN public.core_rule_holder('self', l.dst)
               WHEN k = 5 THEN public.core_unheld_by_others(l.dst) OR (c = 'connector' AND public.core_unheld_by_connections(l.dst))
               ELSE public.core_rule_holder('self', l.src) END;
  END IF;
  IF closed AND NOT coalesce(ok, false) AND (op = 'make' OR NOT public.core_write_rule_lift(k, l.src, l.dst)) THEN
    RETURN (false, 'an open person shares, joins and files only within its own (itself and its own group)', false)::public.core_answer;
  END IF;
  IF op <> 'make' AND public.core_write_enforced(c) AND NOT coalesce(public.core_write_rule_gate(k, l.src, l.dst, op <> 'end'), true) THEN
    RETURN (false, format('a session of class %s may not do this', c), false)::public.core_answer;
  END IF;
  RETURN (true, NULL, false)::public.core_answer;
END$$;

CREATE OR REPLACE FUNCTION core_decide(op text, l public.link, session boolean, counted boolean) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_answer;
BEGIN
  PERFORM public.core_bounded_until();                        -- a task whose time is over, or was never a task's, links nothing of any kind
  a := public.core_laws(op, l);
  IF session AND public.core_class() IS NOT NULL THEN
    IF counted THEN PERFORM public.core_write_count(op, l, coalesce(a.allowed, true)); END IF;
    IF coalesce(a.allowed, true) THEN a := public.core_rules(op, l); END IF;
  END IF;
  RETURN a;
END$$;

CREATE OR REPLACE FUNCTION core_may(op text, src uuid, dst uuid, kind integer, until timestamptz DEFAULT NULL) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
DECLARE l public.link; a public.core_answer;
BEGIN
  IF op IS NULL OR op NOT IN ('add', 'renew', 'end', 'make') THEN RAISE EXCEPTION 'asked of the decision: add, renew, end or make' USING ERRCODE = '22023'; END IF;
  IF op IN ('add', 'make') THEN
    l.src := src; l.dst := dst; l.kind := kind; l.until := until; l."by" := public.core_caller();
  ELSE
    SELECT x.* INTO l FROM public.link x WHERE x.src = core_may.src AND x.dst = core_may.dst AND x.kind = core_may.kind;
  END IF;
  IF op = 'make' OR (l.src IS NOT NULL AND l.dst IS NOT NULL AND l.kind IS NOT NULL) THEN a := public.core_decide(op, l, true, false); END IF;
  IF a.allowed THEN RETURN a; END IF;
  IF op <> 'make' AND (l.dst IS NULL OR NOT (public.core_may_see(src) AND public.core_may_see(dst))) THEN a.reason := NULL; a.told := false; END IF;
  RETURN (false, coalesce(a.reason, 'not there, or not yours to do'), a.told)::public.core_answer;
END$$;

CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b timestamptz := public.core_bounded_until(); bt text := current_setting('core.bounded', true); op uuid;
BEGIN
  IF public.core_caller_ended() THEN RAISE EXCEPTION 'caller % has ended: no new node', me USING ERRCODE = '42501'; END IF;
  IF b IS NULL OR NEW.id = me THEN
    INSERT INTO public.link (src, dst, kind) VALUES (me, NEW.id, 3);
    INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, me);
    RETURN NULL;
  END IF;
  op := public.core_operator();
  IF op IS NULL OR op = me THEN RAISE EXCEPTION 'a bounded caller needs an operator other than itself' USING ERRCODE = '42501'; END IF;
  -- the two links are the operator's acts, stamped by = operator (as core_join acts as each side): the sweep never counts
  -- them as the maker's, and the laws protect them as the creator's. The caller and the mark are put back before anything else runs.
  PERFORM set_config('core.caller', op::text, true); PERFORM set_config('core.bounded', '', true);
  INSERT INTO public.link (src, dst, kind) VALUES (op, NEW.id, 3);               -- the node's first change link: the operator's, lasting
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, op);
  INSERT INTO public.link (src, dst, kind, until) VALUES (me, NEW.id, 3, b);     -- the maker's change, ending at the bounded time
  PERFORM set_config('core.caller', me::text, true); PERFORM set_config('core.bounded', bt, true);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); op text := 'add'; a public.core_answer; c bigint;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; op := 'end';
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; op := CASE WHEN NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until) THEN 'end' ELSE 'renew' END;
  END IF;
  -- Under the core's own mark (a sweep, or an account's record filed by its declaration in access/joining.sql) the caller's rights are not
  -- asked: what ends, ends. What is added still keeps the laws that hold whoever asks: nothing is made public, and no group is filed.
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN
    IF op = 'end' THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
    a := public.core_laws(op, r);
    IF NOT a.told THEN RETURN NEW; END IF;
  ELSE
    a := public.core_decide(op, r, pg_trigger_depth() = 1, true);
  END IF;
  IF NOT a.allowed THEN
    IF a.told THEN RAISE EXCEPTION '%', a.reason USING ERRCODE = '42501'; END IF;
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN op = 'end' THEN 'end' ELSE 'add' END, r.src, r.kind, r.dst
      USING ERRCODE = '42501', DETAIL = CASE WHEN public.core_may_see(r.src) AND public.core_may_see(r.dst) THEN a.reason ELSE 'not there, or not yours to do' END;
  END IF;
  -- a consent lets one membership in: it is used up by the link it allowed
  IF TG_OP = 'INSERT' AND r.kind = 1 AND (NOT public.core_may_change(r.src) OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src))) THEN
    c := public.core_consent(r.src, r.dst);
    IF c IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

CREATE OR REPLACE FUNCTION core_write_locks(links jsonb, alone boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record; seen uuid[]; files boolean; moves boolean; onto boolean := false;
BEGIN
  SELECT coalesce(bool_or(x.kind = 5), false), coalesce(bool_or((x.kind = 5 AND (x.src IS NOT NULL OR x.ends)) OR (x.kind IN (1, 3) AND x.ends)), false),
         public.core_may_see_any(array_agg(DISTINCT x.dst) FILTER (WHERE x.kind IN (2, 3, 5) AND x.dst IS NOT NULL))
    INTO files, moves, seen FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint, ends boolean);
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(kind smallint) WHERE x.kind = 1) THEN PERFORM pg_advisory_xact_lock(7001); END IF;
  IF moves OR (files AND alone) THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF files THEN PERFORM set_config('core.filing', 'shared', true); PERFORM pg_advisory_xact_lock_shared(7005);
  ELSE
    onto := EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(dst uuid, kind smallint)   -- cgrant_keep's check, read the same way (a range: the index answers it)
                     WHERE x.kind IN (2, 3) AND EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN x.dst AND x.dst AND m.kind = 5));
    IF onto THEN PERFORM pg_advisory_xact_lock_shared(7005); END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(kind smallint) WHERE x.kind = 110) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
  -- each row as strongly as the triggers will lock it, so that none is made stronger later
  FOR l IN SELECT x.dst, bool_or(x.kind = 5 OR x.ends) AS strong, bool_and(x.kind = 5 AND x.ends IS NOT TRUE) AS filed
             FROM jsonb_to_recordset(links) x(dst uuid, kind smallint, ends boolean)
            WHERE x.kind IN (2, 3, 5) AND x.dst = ANY (seen) GROUP BY 1 ORDER BY 1 LOOP
    IF l.filed AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN CONTINUE;
    ELSIF l.strong THEN PERFORM 1 FROM public.node WHERE id = l.dst FOR NO KEY UPDATE;
    ELSE PERFORM 1 FROM public.node WHERE id = l.dst FOR SHARE; END IF;
    -- it got its first content while this write waited for its row: 7005 is needed after all, and may not be taken after a row
    IF NOT (files OR moves OR onto) AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN
      RAISE EXCEPTION 'a record this write grants on became a collection meanwhile: start again' USING ERRCODE = '40001';
    END IF;
  END LOOP;
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(x.src::text || ':' || x.dst::text) & 255) AS b FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint)
            WHERE x.kind IN (2, 3) AND x.src IS NOT NULL AND x.dst = ANY (seen) ORDER BY 1) y;
END$$;

CREATE OR REPLACE FUNCTION core_kind_locks(kinds smallint[], grants uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid;
BEGIN
  IF 1 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7001); END IF;
  IF 5 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7005);
  ELSE
    FOREACH g IN ARRAY coalesce(grants, '{}') LOOP
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN g AND g AND m.kind = 5) THEN
        PERFORM pg_advisory_xact_lock_shared(7005); EXIT;
      END IF;
    END LOOP;
  END IF;
  IF 110 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;

CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_sign_record(act_hash text, act text, n_ops int, relayed_by uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN   -- the record's body is built here from typed values only; no caller-chosen body reaches a core writer
  INSERT INTO public.fact (node, body, source) VALUES (public.core_caller(),
    jsonb_build_object('op', 'signed-act', 'hash', act_hash, 'act', act, 'ops', n_ops, 'result', 'done', 'relayed_by', relayed_by), 'sign')
  RETURNING id INTO r;
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  SELECT f.node INTO a FROM public.fact f                    -- an alias in the caller's own space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = me::text
     AND NOT f.body ? 'space' AND f.body->>'key' = key;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid; may public.core_answer := public.core_may('make', NULL, space, 0);
BEGIN
  IF NOT may.allowed THEN RAISE EXCEPTION '%', may.reason USING ERRCODE = '42501'; END IF;
  SELECT f.node INTO a FROM public.fact f                    -- an alias in this key space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = space::text
     AND f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (access/lost-rights.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = person THEN INSERT INTO public.core_pass VALUES (pg_current_xact_id(), person); END IF;
  INSERT INTO public.core_pass VALUES (pg_current_xact_id(), grp);   -- both have signed: an open person's session may add these links (core_rules)
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
    PERFORM set_config('core.caller', x::text, true);
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;
  END IF;
  DELETE FROM public.core_pass WHERE xid = pg_current_xact_id();
  PERFORM set_config('core.caller', me::text, true);
END$$;

CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      IF r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        holder := (r->>'group')::uuid;                            -- the Group's id, as a landed declaration names it
      ELSE
        PERFORM set_config('core.caller', op::text, true);
        holder := public.core_key_id(r->>'group');                -- in an older brain: the operator's node at that key
        PERFORM set_config('core.caller', person::text, true);
      END IF;
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

CREATE OR REPLACE FUNCTION core_account_in(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); was text := current_setting('core.caller', true); why text; n uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR public.core_bounded_until() IS NOT NULL
     OR NOT (me = person OR public.core_is_operator(me)) THEN
    RAISE EXCEPTION 'only the Person, or the operator for a Person, files its account node' USING ERRCODE = '42501';
  END IF;
  why := public.core_account_in_why(person, k, target);
  IF why IS NOT NULL THEN RETURN why; END IF;
  n := public.core_space_key_id(public.core_key_id_of(person, 'account-group:' || person::text), k);
  IF EXISTS (SELECT 1 FROM public.link l WHERE l.src = n AND l.dst = target AND l.kind = 5 AND (l.until IS NULL OR l.until > now())) THEN
    RETURN 'there';
  END IF;
  BEGIN
    INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
    PERFORM set_config('core.caller', person::text, true);         -- the Person's link (link.by), as at sign-in
    PERFORM set_config('core.sweep', '1', true);                   -- link_rights: the check above stands for "change on the collection"
    INSERT INTO public.link (src, dst, kind) VALUES (n, target, 5);
    PERFORM set_config('core.sweep', '', true);
    PERFORM set_config('core.caller', coalesce(was, ''), true);
    DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  EXCEPTION WHEN OTHERS THEN                                       -- the depth trigger, a check of its kind, ...: nothing written, the mark undone with it
    RETURN 'refused: ' || left(SQLERRM, 200);
  END;
  RETURN 'filed';
END$$;

CREATE OR REPLACE FUNCTION core_sweep_node(x uuid, n uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me text := current_setting('core.caller', true); k int;
        actor text := coalesce(nullif(current_setting('core.caller', true), ''), public.core_operator()::text, x::text);   -- no caller: the owner's repair, recorded as the operator
BEGIN
  PERFORM set_config('core.caller', actor, true);
  DELETE FROM public.link l WHERE l.by = x AND ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n));
  GET DIAGNOSTICS k = ROW_COUNT;
  PERFORM set_config('core.caller', x::text, true);
  IF public.core_may_change_kept(n) THEN RAISE EXCEPTION 'keep' USING ERRCODE = 'VX099'; END IF;   -- X still reaches n, its end aside: undo
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN k;
EXCEPTION WHEN OTHERS THEN PERFORM set_config('core.caller', coalesce(me, ''), true); RETURN 0;    -- kept: still reached, or the last change right of n
END$$;

CREATE OR REPLACE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; ended int := 0;
BEGIN
  IF x IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.sweep', '1', true);
  FOR n IN SELECT DISTINCT CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END FROM public.link l
            WHERE l.by = x AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = x) LOOP
    ended := ended + public.core_sweep_node(x, n);
  END LOOP;
  PERFORM set_config('core.sweep', '', true);
  RETURN ended;
END$$;

CREATE OR REPLACE FUNCTION link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid;
BEGIN
  IF current_setting('core.sweep', true) = '1' THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
  IF TG_OP = 'UPDATE' AND NOT (NEW.until IS NOT NULL AND NEW.until <= now()) THEN RETURN NULL; END IF;
  -- core_node_space_key drops the maker's own change on the node it just made (core.key_made names the node): no sweep, as nothing is
  -- lost but the route to that node, whose links the maker wrote as its creator (the sweep leaves those). core.key_made is only a
  -- hint; what is checked here makes the skip right whoever set it: the one losing change made the node, nothing is in it, and
  -- nobody else wrote a grant on it or a filing of it. Then this delete ends no route that a link anyone wrote stands on
  IF TG_OP = 'DELETE' AND OLD.kind = 3 AND current_setting('core.key_made', true) = OLD.dst::text
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind IN (2, 3) AND l.by <> OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = OLD.dst AND l.kind = 5 AND l.by <> OLD.src) THEN RETURN NULL; END IF;
  PERFORM public.core_sweep(OLD.src);
  -- of its members only those with something to sweep, by core_sweep's own question: a group may have very many who wrote nothing
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src
              AND EXISTS (SELECT 1 FROM public.link l
                           WHERE l.by = c.node AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
                             AND NOT EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND k.holder = c.node))
  LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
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
  -- (landed_kind, read as a landing reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
END$$;

CREATE OR REPLACE FUNCTION core_erase_hooks() RETURNS TABLE (node uuid, hook text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE me uuid := public.core_caller(); t uuid[] := public.core_erase_set(me);
BEGIN
  RETURN QUERY SELECT DISTINCT f.node, f.body->>'hook_id' FROM public.fact f
    WHERE f.body->>'kind' = 'group-hook' AND f.source = 'connections' AND (f.by = me OR f.by = ANY (t) OR f.node = ANY (t));
END$$;

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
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
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION b2_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE want text; s jsonb;
BEGIN
  IF k IS NULL OR jsonb_typeof(b->(k->>'field')) IS DISTINCT FROM 'string' THEN RETURN '{}'; END IF;
  want := coalesce(k->>'prefix', '') || (b->>(k->>'field'));
  IF length(want) NOT BETWEEN 1 AND 200 THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;   -- no key is longer
  IF old IS NULL THEN
    s := nullif(current_setting('core.key', true), '')::jsonb;
    IF s->>'key' IS DISTINCT FROM want THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;
    IF nid IS DISTINCT FROM (CASE WHEN s ? 'space' THEN public.core_space_key_id((s->>'space')::uuid, want)
                                  ELSE public.core_key_id_of(public.core_caller(), want) END) THEN
      RETURN ARRAY['key:' || (k->>'field')];
    END IF;
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT EXISTS (
      SELECT 1 FROM public.fact f WHERE f.node = nid AND f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = want) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

CREATE OR REPLACE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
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

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb; lim bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind <> 110 THEN RETURN NEW; END IF;
  IF NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst FOR SHARE;   -- the body as it is once any end or edit still open is over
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
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = NEW.dst) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = NEW.src AND name = nm FOR UPDATE;
  IF FOUND AND v <= prev.version THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT n.id, public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src
           WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries
  PERFORM public.b2_land_decls(NEW.src, NEW.dst, nm);   -- on "all": the declarations it carries (packages/declarations.sql)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (NEW.src, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || NEW.dst || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND NEW.src = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (NEW.src, nm, NEW.dst, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  RETURN NEW;
END$$;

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
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- a kind whose records a person's erase keeps, unlinked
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
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- per, a record field path (reading/conditions.sql)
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
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5 LOOP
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

CREATE OR REPLACE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  IF public.b2_landed_all(n) IS NULL THEN RETURN NULL; END IF;          -- not landed on "all": it declares and holds nothing there
  PERFORM pg_advisory_xact_lock(7110);
  nm := public.b2_landed_all(n);                                        -- read again: a newer version may have landed meanwhile
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on "all": only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
  ELSIF nm IS NOT NULL THEN
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;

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

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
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
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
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
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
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

CREATE OR REPLACE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
        cur uuid; base jsonb; lby uuid; st uuid; landing boolean; sb jsonb; towns text[]; unread jsonb; mwhy text;
        ids uuid[]; states text[]; back boolean[]; revs int[];          -- of each desired record, in the order they came
        lists jsonb; mine uuid[]; nown uuid[] := '{}'; filed uuid[]; gone_ids uuid[]; unowned jsonb;
        got jsonb; conflicts jsonb := '[]'; adopted jsonb; retire jsonb;
        adds jsonb;                                                     -- every link the apply adds: {src, dst, kind, key}
        k record; kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb; carried text[] := '{}';
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]';
        decls jsonb := '{}'; hids jsonb := '{}'; nh uuid[]; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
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

  -- 1. whose each desired record is, and what becomes of it. A record no manager holds is a person's own, or hidden from the caller, unless
  --    it is the operator's alone and this manager's (core_apply_adoptable): then it is taken in here
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  fl AS MATERIALIZED (SELECT it.id, array_agg(DISTINCT ld.name ORDER BY ld.name) AS names FROM it JOIN public.link l ON l.src = it.id AND l.kind = 5
                             JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone GROUP BY 1),
  rd AS MATERIALIZED (SELECT it.i, it.e, it.id, n.id IS NOT NULL AS here, n.rev, public.b2_json(n.body) AS b,
                             EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AS ended, coalesce(fl.names, '{}') AS fm,
                             ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(it.id::text), '[]')) ORDER BY 1) AS lm,
                             CASE WHEN it.i = 0 THEN (SELECT ld.name FROM public.landed ld WHERE ld.setup = it.id AND ld.scope = everyone LIMIT 1) END AS other
                        FROM it LEFT JOIN public.node n ON n.id = it.id LEFT JOIN fl ON fl.id = it.id),
  ow AS MATERIALIZED (SELECT rd.*, ARRAY(SELECT DISTINCT u FROM unnest(rd.fm || rd.lm) u ORDER BY 1) AS mgrs FROM rd),
  ad AS MATERIALIZED (SELECT ow.*, CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0
                                          THEN public.core_apply_adoptable(id, mgr, e->'body'->>'kind') END AS adopt FROM ow),
  ju AS MATERIALIZED (SELECT ad.*, CASE
      WHEN NOT here THEN 'create'
      WHEN i = 0 THEN                                              -- the setup: M's landed one, or a Setup named M landed nowhere
        CASE WHEN id = cur OR (other IS NULL AND b->>'kind' = 'Setup' AND b->>'name' = mgr AND public.core_may_see(id)) THEN 'owned' END
      WHEN mgrs = ARRAY[mgr] OR adopt IS NOT NULL THEN 'owned' END AS was FROM ad)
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
                  'why', CASE WHEN public.core_may_see(id) THEN 'in no setup' ELSE 'hidden' END) END) ORDER BY i) FILTER (WHERE was IS NULL), '[]'),
         coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'kind', b->>'kind', 'rev', rev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = ju.id OR l.src = ju.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = ju.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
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
                     || adopt ORDER BY i) FILTER (WHERE adopt IS NOT NULL), '[]')
    INTO states, back, revs, conflicts, adopted FROM ju;

  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  WITH x AS MATERIALIZED (
    SELECT o.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5 UNION SELECT u FROM unnest(mine) u) o
     WHERE o.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = o.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)),
  h AS MATERIALIZED (SELECT x.id, ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                                         WHERE l.src = x.id AND l.kind = 5 ORDER BY 1) AS fm,
                            ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(x.id::text), '[]')) ORDER BY 1) AS lm FROM x),
  m AS MATERIALIZED (SELECT h.*, ARRAY(SELECT DISTINCT u FROM unnest(h.fm || h.lm) u ORDER BY 1) AS mgrs FROM h)
  SELECT coalesce(array_agg(m.id ORDER BY m.id) FILTER (WHERE m.mgrs = ARRAY[mgr]), '{}'),
         conflicts || coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', m.id, 'holder', to_jsonb(m.mgrs), 'filed_in', to_jsonb(m.fm),
                     'listed_by', to_jsonb(m.lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)))
                     ORDER BY m.id) FILTER (WHERE m.mgrs IS DISTINCT FROM ARRAY[mgr]), '[]')
    INTO gone_ids, conflicts FROM m;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    WITH o AS MATERIALIZED (SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v)),
    f AS MATERIALIZED (SELECT DISTINCT o.id, ld.name FROM o JOIN public.link l ON l.src = o.id AND l.kind = 5
                              JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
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
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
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
         AND l.kind = w.kind AND (l.until IS NULL OR l.until > now()))),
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
  -- them in no setup, a conflict
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what this manager alone owns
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
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name AND NOT lk.frozen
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
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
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
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_apply_operator(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_apply_operator((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;

CREATE OR REPLACE FUNCTION core_access_moves(adds jsonb, ends jsonb) RETURNS TABLE (who uuid, record uuid, was text, now text, beneath bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH RECURSIVE
  a AS MATERIALIZED (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(coalesce(adds, '[]')) x),
  e AS MATERIALIZED (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(coalesce(ends, '[]')) x),
  asked AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.kind = 5 THEN m.src ELSE m.dst END AS id FROM (SELECT * FROM a UNION SELECT * FROM e) m WHERE m.kind IN (2, 3, 5)),
  -- where each record is filed afterwards, at any depth: over the links that stay and those that come
  up AS (SELECT asked.id, asked.id AS at FROM asked
         UNION SELECT up.id, n.dst FROM up CROSS JOIN LATERAL (
             SELECT l.dst FROM public.link l WHERE l.src = up.at AND l.kind = 5 AND (l.until IS NULL OR l.until > now())
                AND NOT EXISTS (SELECT 1 FROM e WHERE e.src = l.src AND e.dst = l.dst AND e.kind = 5)
             UNION SELECT a.dst FROM a WHERE a.src = up.at AND a.kind = 5) n),
  later AS (SELECT up.id, r.src AS who, max(r.kind) AS may FROM up CROSS JOIN LATERAL (
             SELECT l.src, l.kind FROM public.link l WHERE l.dst = up.at AND l.kind BETWEEN 2 AND 3 AND (l.until IS NULL OR l.until > now())
                AND NOT EXISTS (SELECT 1 FROM e WHERE e.src = l.src AND e.dst = l.dst AND e.kind = l.kind)
             UNION SELECT a.src, a.kind FROM a WHERE a.dst = up.at AND a.kind IN (2, 3)) r GROUP BY 1, 2),
  before AS (SELECT asked.id, r.src AS who, max(r.kind) AS may FROM asked CROSS JOIN LATERAL public.core_apply_reach(asked.id) r GROUP BY 1, 2),
  moved AS (SELECT coalesce(l.who, b.who) AS who, coalesce(l.id, b.id) AS id, b.may AS was, l.may AS now
              FROM later l FULL JOIN before b ON b.id = l.id AND b.who = l.who WHERE l.may IS DISTINCT FROM b.may)
  SELECT m.who, m.id, CASE m.was WHEN 2 THEN 'see' WHEN 3 THEN 'change' ELSE 'nothing' END, CASE m.now WHEN 2 THEN 'see' WHEN 3 THEN 'change' ELSE 'nothing' END,
         (SELECT count(*) FROM public.closure c WHERE c.anc = m.id AND c.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = c.node))
    FROM moved m
  UNION ALL SELECT a.src, a.dst, 'nothing', 'member', 0 FROM a WHERE a.kind = 1
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = a.src AND l.dst = a.dst AND l.kind = 1)
  UNION ALL SELECT e.src, e.dst, 'member', 'nothing', 0 FROM e WHERE e.kind = 1 AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = e.src AND l.dst = e.dst AND l.kind = 1)
$$;

CREATE OR REPLACE FUNCTION core_apply_access(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE d jsonb := public.core_apply_diff(mgr, items); adds jsonb; plain uuid[]; everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  SELECT coalesce(jsonb_agg(x.l), '[]') INTO adds FROM (
    SELECT jsonb_build_object('src', i->>'id', 'dst', l->>'dst', 'kind', l->'kind') AS l FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'links') l
    UNION ALL SELECT jsonb_build_object('src', g->>'holder', 'dst', i->>'id', 'kind', g->'kind') FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'grants') g) x;
  plain := ARRAY(SELECT (i->>'id')::uuid FROM jsonb_array_elements(d->'items') i
                  WHERE i->>'state' = 'create' AND i->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool')
                    AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(i->'links') l WHERE l->>'kind' = '5'
                                      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d->'items') o WHERE o->>'id' = l->>'dst')));
  RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'key', k.key, 'was', m.was, 'now', m.now, 'beneath', m.beneath)
                                    ORDER BY k.o, m.record, m.who, m.now), '[]')
            FROM public.core_access_moves(adds, '[]') m
            LEFT JOIN LATERAL (SELECT items->((i.o - 1)::int)->>'key' AS key, i.o FROM jsonb_array_elements(d->'items') WITH ORDINALITY i(e, o) WHERE i.e->>'id' = m.record::text LIMIT 1) k ON true
           WHERE NOT (m.record = ANY (plain) AND ((m.who = everyone AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))));
END$$;

CREATE OR REPLACE FUNCTION core_class() RETURNS text LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := coalesce(current_setting('core.class', true), ''); me text := coalesce(current_setting('core.caller', true), '');
BEGIN
  IF me = '' OR split_part(v, ':', 2) <> me THEN RETURN NULL; END IF;
  RETURN CASE WHEN split_part(v, ':', 1) IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain') THEN split_part(v, ':', 1) END;
END$$;

CREATE OR REPLACE FUNCTION core_rule_holder(holder text, src uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b uuid;
BEGIN
  CASE holder
    WHEN 'any' THEN RETURN true;
    WHEN 'self' THEN RETURN coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
    WHEN 'connections' THEN b := public.core_rule_connections(); RETURN coalesce(b IS NOT NULL AND src = b, false);
  END CASE;
END$$;

CREATE OR REPLACE FUNCTION core_unheld_by_others(d uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF d IS NULL THEN RETURN false; END IF;
  xs := ARRAY[d] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = d AND c.kind = 5);
  RETURN NOT EXISTS (SELECT 1 FROM unnest(xs) x WHERE NOT public.core_may_change(x))
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = ANY (xs) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                       AND l.src <> me AND l.src <> public.core_key_id_of(me, 'account-group:' || me::text));
END$$;

CREATE OR REPLACE FUNCTION core_unheld_by_connections(d uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b uuid := public.core_rule_connections();
BEGIN
  RETURN d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
           SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
              AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
END$$;

CREATE OR REPLACE FUNCTION core_write_rule_eval(k integer, src uuid, d uuid, adding boolean, rl text, lck boolean) RETURNS boolean LANGUAGE plpgsql
VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean;
BEGIN
  IF rl IS NULL OR rl NOT IN ('all', 'gate', 'lift') THEN RAISE EXCEPTION 'a write rule''s role is all, gate or lift' USING ERRCODE = '22023'; END IF;
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM (
               SELECT r.holder, r.dst, r.node_kind FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = o
               UNION ALL                                      -- a package's rows: its landed write.rule declarations, while it holds the kind
               SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
                WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                  AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                  AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                  AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) x
             WHERE rl = 'all' OR (rl = 'gate' AND x.holder IN ('any', 'self') AND x.dst = 'any')
                OR (rl = 'lift' AND NOT (x.holder IN ('any', 'self') AND x.dst = 'any')
                    AND NOT (k IN (1, 2, 3) AND x.holder = 'any')) LOOP   -- a lift of a grant or membership names its holder
      h := public.core_rule_holder(w.holder, src);
      says := coalesce(says, false);
      CONTINUE WHEN NOT h;                                    -- the target is judged (and locked) only once the holder matched
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me);
          IF t AND lck THEN
            PERFORM 1 FROM public.node n WHERE n.id = d FOR UPDATE;   -- lifted_see's lock, on the caller's own record only: a filing into it now (KEY SHARE) waits
          END IF;
          t := t
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          t := public.core_unheld_by_connections(d);
      END CASE;
      says := says OR coalesce(t, false);
    END LOOP;
    RETURN says;                                              -- no rule of the role: NULL
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% role=% error=%', c, k, o, rl, SQLSTATE;
    RETURN CASE WHEN rl = 'all' THEN NULL ELSE false END;     -- the shadow has no opinion; a gate or a lift that fails says no
  END;
END$$;

CREATE OR REPLACE FUNCTION core_write_enforced(c text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb;
BEGIN
  IF c IS NULL THEN RETURN false; END IF;
  SELECT s.value INTO v FROM public.core_setting s WHERE s.key = 'write_rules_enforce';
  IF v IS NULL THEN SELECT s.fallback INTO v FROM public.core_setting_defaults() s WHERE s.key = 'write_rules_enforce'; END IF;
  RETURN coalesce(v ? c, false);
END$$;

CREATE OR REPLACE FUNCTION core_write_count(op text, l public.link, allowed boolean) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); o text := CASE WHEN op = 'end' THEN 'end' ELSE 'add' END; says boolean := public.core_write_rule_gate(l.kind, l.src, l.dst, op <> 'end');
BEGIN
  IF says IS NULL AND NOT public.core_write_enforced(c) THEN RETURN; END IF;
  INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(c, 'none'), l.kind, o,
    CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END, CASE WHEN allowed THEN 'allow' ELSE 'refuse' END)
    ON CONFLICT ON CONSTRAINT core_write_decision_pkey DO UPDATE SET n = w.n + 1, last_at = now();
  IF says <> allowed THEN
    RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', c, l.kind, o, CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN allowed THEN 'allow' ELSE 'refuse' END;
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_write_enforce_off(classes text[], reason text) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE known text[] := ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']; me uuid := public.core_caller();
        cur jsonb; nxt jsonb; x text;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN       -- a member of the operator's group (its agents act for one)
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, takes a class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF public.core_bounded_until() IS NOT NULL THEN                -- a bounded caller (a task) never brakes
    RAISE EXCEPTION 'a bounded session takes no class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF classes IS NULL OR cardinality(classes) NOT BETWEEN 1 AND 7 THEN RAISE EXCEPTION 'name the classes to take off, or all' USING ERRCODE = '22023'; END IF;
  FOREACH x IN ARRAY classes LOOP
    IF x IS NULL OR NOT (x = 'all' OR x = ANY (known)) THEN RAISE EXCEPTION 'not a session class: %', x USING ERRCODE = '22023'; END IF;
  END LOOP;
  IF reason IS NULL OR length(reason) NOT BETWEEN 3 AND 400 THEN RAISE EXCEPTION 'reason: 3 to 400 characters' USING ERRCODE = '22023'; END IF;
  IF public.core_operator_group() IS NOT NULL THEN
    RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
  END IF;
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'write_rules_enforce' FOR UPDATE;   -- held to the end of the transaction
  IF cur IS NULL OR jsonb_typeof(cur) <> 'array' THEN cur := '[]'::jsonb; END IF;
  nxt := CASE WHEN 'all' = ANY (classes) THEN '[]'::jsonb
              ELSE coalesce((SELECT jsonb_agg(a.e ORDER BY a.o) FROM jsonb_array_elements(cur) WITH ORDINALITY a(e, o)
                             WHERE NOT ((a.e #>> '{}') = ANY (classes))), '[]'::jsonb) END;
  IF nxt IS DISTINCT FROM cur THEN
    UPDATE public.core_setting SET value = nxt WHERE key = 'write_rules_enforce';      -- only ever a subset of cur
  END IF;
  RETURN jsonb_build_object('before', cur, 'after', nxt);
END$$;

CREATE OR REPLACE FUNCTION core_heads_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_head_filled') $$;

CREATE OR REPLACE FUNCTION core_node_head_rebuilt() RETURNS TABLE (node uuid, kind text, bytes integer, at timestamptz, seq bigint) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq FROM public.node n
$$;

CREATE OR REPLACE FUNCTION core_node_head_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, h.node), CASE WHEN h.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_head_rebuilt() r FULL JOIN public.node_head h ON h.node = r.node
   WHERE (h.node, h.kind, h.bytes, h.at, h.seq) IS DISTINCT FROM (r.node, r.kind, r.bytes, r.at, r.seq)
$$;

CREATE OR REPLACE FUNCTION core_node_head_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_head_diff() d WHERE d.what <> 'missing' OR public.core_heads_filled() $$;

CREATE OR REPLACE FUNCTION core_node_head_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_head_rb ON COMMIT DROP AS SELECT d.node FROM public.core_node_head_diff() d;
  DELETE FROM public.node_head h USING pg_temp.core_node_head_rb d WHERE h.node = d.node;
  INSERT INTO public.node_head (node, kind, bytes, at, seq)
    SELECT r.* FROM public.core_node_head_rebuilt() r WHERE r.node IN (SELECT d.node FROM pg_temp.core_node_head_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_node_head_rb;
  DROP TABLE pg_temp.core_node_head_rb;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_head_fill_start() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.core_setting (key, value) VALUES ('node_head_fill', 'true') ON CONFLICT (key) DO NOTHING $$;

CREATE OR REPLACE FUNCTION core_head_fill_stop() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.core_setting WHERE key = 'node_head_fill' $$;

CREATE OR REPLACE FUNCTION core_head_fill_state() RETURNS TABLE (running boolean, filled boolean, made bigint, "left" bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_head_fill'), public.core_heads_filled(), (SELECT count(*) FROM public.head_fill_made m WHERE m.head),
         (SELECT count(*) FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)) $$;

CREATE OR REPLACE FUNCTION core_head_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; last uuid;
BEGIN
  IF public.core_heads_filled() THEN RETURN 0; END IF;
  PERFORM 1 FROM public.core_setting s WHERE s.key = 'node_head_fill' FOR SHARE;     -- who switches it off waits for this call, and then it is off
  IF NOT FOUND THEN RETURN 0; END IF;
  -- on from the last one written; at the end once more from the first, for those that were passed over
  SELECT m.node INTO last FROM public.head_fill_made m WHERE m.head ORDER BY m.node DESC LIMIT 1;
  LOOP
    WITH made AS (
      INSERT INTO public.node_head (node, kind, bytes, at, seq)
        SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq
          FROM (SELECT x.id, x.body, x.at, x.seq FROM public.node x WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = x.id)
                   AND (last IS NULL OR x.id > last) ORDER BY x.id LIMIT 500 FOR SHARE OF x SKIP LOCKED) n
        ON CONFLICT (node) DO NOTHING RETURNING node_head.node),
    named AS (INSERT INTO public.head_fill_made (node, head) SELECT m.node, true FROM made m ON CONFLICT (node) DO UPDATE SET head = true RETURNING node)
    SELECT count(*), coalesce((SELECT n.node FROM named n ORDER BY n.node DESC LIMIT 1), last) INTO i, last FROM named;
    c := c + i;
    EXIT WHEN i = 0 AND last IS NULL;
    IF i = 0 THEN last := NULL; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)) THEN
    WITH t AS (SELECT n.id, public.core_order_type(n.id, b.r) AS kind, public.core_order_list(b.r) AS fields
                 FROM (SELECT x.id, x.body FROM public.node_head h JOIN public.node x ON x.id = h.node WHERE h.kind = 'Type'
                        ORDER BY x.id FOR SHARE OF x) n, LATERAL (SELECT public.b2_json(n.body) AS r) b),
         opened AS (INSERT INTO public.sort_kind (kind, fields) SELECT t.kind, t.fields FROM t WHERE t.kind IS NOT NULL AND cardinality(t.fields) > 0
                      ON CONFLICT (kind) DO NOTHING RETURNING sort_kind.kind)
    INSERT INTO public.head_fill_made (node, head, sorts) SELECT DISTINCT ON (t.id) t.id, false, t.kind FROM t JOIN opened o ON o.kind = t.kind
      ON CONFLICT (node) DO UPDATE SET sorts = EXCLUDED.sorts;
    INSERT INTO public.core_setting (key, value) VALUES ('node_head_filled', 'true') ON CONFLICT (key) DO NOTHING;
  END IF;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_head_fill_undo() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  PERFORM public.core_head_fill_stop();
  IF NOT EXISTS (SELECT 1 FROM public.head_fill_made) THEN RETURN 0; END IF;
  DELETE FROM public.core_setting WHERE key = 'node_head_filled';
  PERFORM public.core_order_drop(ARRAY(SELECT m.sorts FROM public.head_fill_made m WHERE m.sorts IS NOT NULL ORDER BY m.sorts));
  DELETE FROM public.node_head h USING public.head_fill_made m WHERE h.node = m.node AND m.head;
  GET DIAGNOSTICS c = ROW_COUNT;
  DELETE FROM public.head_fill_made;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN
    PERFORM public.core_filing_lock(r.src, TG_OP = 'INSERT');
    -- closure, not link: the other rows of this very statement are in link already, and have not passed here yet
    IF TG_OP = 'INSERT' AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = r.dst AND c.kind = 5) THEN RETURN NULL; END IF;
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  -- The checks below are new statements, so they read what the other committed. A grant's removal takes the same strength as the lock on the
  -- node that keeps one who can change it (access/guard.sql), so the two never deadlock.
  IF r.kind = 5 OR TG_OP = 'DELETE' THEN PERFORM 1 FROM public.node WHERE id = r.dst FOR NO KEY UPDATE;
  ELSE PERFORM 1 FROM public.node WHERE id = r.dst FOR SHARE; END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
        made xid8 := (SELECT f.tx FROM public.fact f WHERE f.node = d AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1);   -- fact_made
BEGIN
  -- a node with nothing recorded by another transaction is being made by this one (its maker's grant comes before its `node.create`)
  IF TG_OP = 'DELETE' OR made <> pg_current_xact_id()
     OR (made IS NULL AND EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d AND f.tx <> pg_current_xact_id())) THEN
    PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 of them: the lock table stays small
  END IF;
  IF TG_OP = 'INSERT' THEN
    -- '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- core_search_drain adds the entries
    ELSE
      SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    PERFORM 1 FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE node = d AND key = s;   -- by (key, node), not one term at a time
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5
             AND node IN (SELECT m.node FROM (SELECT DISTINCT a.node FROM added a WHERE a.kind = 5 OFFSET 0) m WHERE NOT public.core_made_here(m.node)) ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_index_terms(b.body) AS ts
                            FROM d, LATERAL (SELECT body, seq FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT DISTINCT x.anc, x.node FROM dropped x
      WHERE x.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.node = d.node AND s.key = d.anc;   -- by (key, node), not one term at a time
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_index_terms(r.body); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > greatest(coalesce(ms, 0), 0) * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= greatest(coalesce(ms, 0), 0) * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

CREATE OR REPLACE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
#variable_conflict use_column
DECLARE r record; last uuid; ts text[];
BEGIN
  FOR r IN SELECT i.key AS k, i.term AS t, i.seq AS q, i.node AS d, n.seq AS nq, n.body AS b
             FROM public.search_idx i LEFT JOIN public.node n ON n.id = i.node LOOP
    IF r.d IS DISTINCT FROM last THEN last := r.d; ts := CASE WHEN r.nq IS NULL THEN NULL ELSE public.core_index_terms(r.b) END; END IF;
    IF r.nq IS NULL OR r.q IS DISTINCT FROM r.nq OR NOT (r.t = ANY (ts))
       OR NOT (EXISTS (SELECT 1 FROM public.link a WHERE a.src = r.k AND a.dst = r.d AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.d AND c.kind = 5 AND c.anc = r.k)) THEN
      key := r.k; term := r.t; seq := r.q; node := r.d; what := 'extra'; RETURN NEXT;
    END IF;
  END LOOP;
  RETURN QUERY
  SELECT k.key, t.term, n.seq, k.node, 'missing'::text FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
      UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
      UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0)
     AND NOT EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k.key AND p.node = k.node);   -- queued, not missing
END$$;

CREATE OR REPLACE FUNCTION core_order_kind(r jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(r -> 'kind') = 'string' AND length(r ->> 'kind') BETWEEN 1 AND 94 THEN r ->> 'kind' END
$$;

CREATE OR REPLACE FUNCTION core_order_rows(n uuid, q bigint, b text, r jsonb, k text, fs text[])
RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
BEGIN
  RETURN QUERY SELECT n, f, k, q,
         CASE jsonb_typeof(r -> f)
           WHEN 'string' THEN CASE WHEN (r ->> f) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                                    AND substr(r ->> f, 18, 2) <> '60' AND pg_input_is_valid(r ->> f, 'timestamptz')
                               THEN extract(epoch FROM (r ->> f)::timestamptz) END      -- core_when_rec's own reading: keep the two the same
           WHEN 'number' THEN public.core_epoch(b::json #> ARRAY[f]) END,
         r ->> f, coalesce(jsonb_typeof(r -> f) = 'string', false),
         CASE WHEN jsonb_typeof(r -> f) = 'number' THEN (r -> f)::numeric END
    FROM unnest(fs) f;
END$$;

CREATE OR REPLACE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  DELETE FROM public.sort_entry WHERE kind = ANY (ks); GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.sort_kind WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

CREATE OR REPLACE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[]; ts text[] := '{}'; ts0 text[] := '{}';
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.sort_entry WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_named(NEW.id, r);
  IF tn IS NOT NULL AND NEW."by" = public.core_operator() THEN ts := public.core_order_list(r); END IF;
  IF TG_OP = 'UPDATE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL AND OLD."by" = public.core_operator() THEN ts0 := public.core_order_list(o); END IF;
  END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); ts0 := '{}'; END IF;
  IF tn IS NOT NULL AND ts IS DISTINCT FROM ts0 THEN
    PERFORM public.core_order_drop(ARRAY[tn]);
    IF cardinality(ts) > 0 THEN INSERT INTO public.sort_kind (kind, fields) VALUES (tn, ts); END IF;
  END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF TG_OP = 'UPDATE' THEN DELETE FROM public.sort_entry WHERE node = NEW.id; END IF;
  SELECT f.fields INTO fs FROM public.sort_kind f WHERE f.kind = k;
  IF FOUND THEN
    INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x) SELECT * FROM public.core_order_rows(NEW.id, NEW.seq, NEW.body, r, k, fs)
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT public.core_heads_filled() THEN RETURN 0; END IF;           -- the kind's records are found by their heads: those come first
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.sort_kind f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT h.node FROM public.node_head h WHERE h.kind = k AND (pos IS NULL OR h.node > pos) ORDER BY h.node LIMIT lim);
  INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x)
    SELECT o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.sort_kind (kind, upto, done, fields) VALUES (k, coalesce(ns[cardinality(ns)], pos), coalesce(cardinality(ns), 0) < lim, fs)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

CREATE OR REPLACE FUNCTION core_order_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); k text; r bigint; c bigint := 0;
BEGIN
  FOR k IN SELECT f.kind FROM public.sort_kind f WHERE NOT f.done ORDER BY f.kind LOOP
    LOOP
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
      r := public.core_order_fill(k, 500); c := c + coalesce(r, 0);
      EXIT WHEN r IS NULL OR r = 0;                       -- done, or a write of the kind is open: the next call goes on
    END LOOP;
  END LOOP;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_order_idx_rebuilt() RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.* FROM (SELECT f.kind AS k, public.core_order_fields(f.kind) AS fs FROM public.sort_kind f WHERE f.done) w
    JOIN public.node_head h ON h.kind = w.k JOIN public.node n ON n.id = h.node,
         LATERAL (SELECT public.b2_json(n.body) AS r) p, LATERAL public.core_order_rows(n.id, n.seq, n.body, p.r, w.k, w.fs) o
   WHERE public.core_order_kind(p.r) = w.k
$$;

CREATE OR REPLACE FUNCTION core_order_idx_diff() RETURNS TABLE (node uuid, field text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, o.node), coalesce(r.field, o.field), CASE WHEN o.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'too many' ELSE 'differs' END
    FROM public.core_order_idx_rebuilt() r
    FULL JOIN (SELECT i.* FROM public.sort_entry i WHERE NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = i.kind AND NOT f.done)) o
      ON o.node = r.node AND o.field = r.field
   WHERE (o.node, o.kind, o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (r.node, r.kind, r.seq, r.e, r.v, r.is_text, r.x)
$$;

CREATE OR REPLACE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_order_idx_diff() $$;

CREATE OR REPLACE FUNCTION core_order_idx_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(f.kind) AS h FROM public.sort_kind f ORDER BY 1) x;
  CREATE TEMP TABLE core_order_idx_rb ON COMMIT DROP AS SELECT d.node, d.field FROM public.core_order_idx_diff() d;
  DELETE FROM public.sort_entry o USING pg_temp.core_order_idx_rb d WHERE o.node = d.node AND o.field = d.field;
  INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x)
    SELECT r.* FROM public.core_order_idx_rebuilt() r WHERE (r.node, r.field) IN (SELECT d.node, d.field FROM pg_temp.core_order_idx_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_order_idx_rb;
  DROP TABLE pg_temp.core_order_idx_rb;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = k AND d.done) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

CREATE OR REPLACE FUNCTION core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lp text; lx text; op text;
        tm text := ' AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) ';   -- as sort_entry_o has it
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.sort_entry o WHERE o.kind = %L AND o.field = %L'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(public.core_order_items(w)) a LOOP
    IF public.core_order_eq(i) = f THEN   -- a set: its strings by v, its numbers by x
      SELECT string_agg(DISTINCT format('%L', y #>> '{}'), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%L', left(y #>> '{}', 200)), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%s', y::numeric), ', ') FILTER (WHERE jsonb_typeof(y) = 'number') INTO ls, lp, lx
        FROM jsonb_array_elements(CASE WHEN i ? 'any' THEN i -> 'any' ELSE jsonb_build_array(i) END) e(x),
             jsonb_array_elements(CASE WHEN e.x ->> 'op' = 'in' THEN e.x -> 'value' ELSE jsonb_build_array(e.x -> 'value') END) y;
      t := t || ' AND (' || concat_ws(' OR ', CASE WHEN ls IS NOT NULL THEN 'o.is_text AND left(o.v, 200) IN (' || lp || ') AND o.v IN (' || ls || ')' END,
                                             CASE WHEN lx IS NOT NULL THEN 'o.x IN (' || lx || ')' END) || ')';
      CONTINUE;
    END IF;
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ? 'all' OR i ? 'any' OR i ->> 'path' <> 'record.' || f;
    o := i ->> 'op'; v := i -> 'value'; op := CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END;
    t := t || CASE o
      WHEN 'past' THEN format(tm || '<= %s', now_s)
      WHEN 'future' THEN format(tm || '> %s', now_s)
      WHEN 'past_within' THEN format(tm || '<= %s' || tm || '>= %s', now_s, now_s - v::numeric)
      WHEN 'future_within' THEN format(tm || '> %s' || tm || '<= %s', now_s, now_s + v::numeric)
      ELSE CASE WHEN jsonb_typeof(v) = 'string'
                THEN format(' AND o.is_text AND left(o.v, 200) %s= %L AND o.v %s %L', left(op, 1), left(v #>> '{}', 200), op, v #>> '{}')
                ELSE format(' AND o.x %s %s', op, v::numeric) END END;
  END LOOP;
  t := t || CASE WHEN below IS NULL THEN '' WHEN up THEN format(' AND o.seq > %s', below) ELSE format(' AND o.seq < %s', below) END
       || CASE WHEN up THEN ' ORDER BY o.seq' ELSE ' ORDER BY o.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  RETURN QUERY EXECUTE t;
END$$;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        fx text := public.core_where_needs_fact(cond);   -- a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its index range is the candidates (reading/index-fields.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (else,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res), k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  IF tm THEN PERFORM public.core_timing_add('core_find.filter', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_find_judge(ids uuid[], cond jsonb, inside uuid, held uuid, hk smallint, ended boolean, fk text[], res text[], lim int)
RETURNS int[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  RETURN ARRAY(
    SELECT c.i FROM unnest(ids) WITH ORDINALITY c(x, i), public.core_access(ids) a, public.node nd
     WHERE a.id = c.x AND nd.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (ended OR public.core_ended_at(c.x) IS NULL)
       AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
     ORDER BY c.i LIMIT lim);
END$$;

CREATE OR REPLACE FUNCTION core_find_walk(kind text, f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, n int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE q text; dir text := CASE WHEN up THEN '' ELSE ' DESC' END; past text := CASE WHEN up THEN '>' ELSE '<' END;
BEGIN
  IF f IS NULL THEN       -- the place is in seconds, as the caller got it; the millisecond beside it lets the index find it
    q := 'SELECT h.node, h.seq, true, extract(epoch FROM h.at), NULL::text FROM public.node_head h WHERE h.kind = $1'
      || CASE WHEN ah IS NULL THEN '' ELSE format(' AND h.at %s= to_timestamp($4::float8) %s interval ''1 millisecond'' AND (extract(epoch FROM h.at), h.seq) %s ($4, $6)',
                                                  past, CASE WHEN up THEN '-' ELSE '+' END, past) END
      || replace(' ORDER BY h.at@, h.seq@ LIMIT $7', '@', dir);
  ELSE                    -- the first comparison is the one the index can find; the second is the order itself, on the whole text
    q := 'SELECT o.node, o.seq, o.v IS NOT NULL, o.e, o.v FROM public.sort_entry o WHERE o.kind = $1 AND o.field = $2'
      || CASE WHEN ah IS NULL THEN '' ELSE format(
           ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(left(o.v, 200), '''')) %s= ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce(left($5, 200), ''''))'
           ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(o.v, ''''), o.seq) %s ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce($5, ''''), $6)', past, past) END
      || replace(' ORDER BY (o.v IS NOT NULL)@, (o.e IS NOT NULL)@, coalesce(o.e, 0)@, coalesce(left(o.v, 200), '''')@, coalesce(o.v, '''')@, o.seq@ LIMIT $7', '@', dir);
  END IF;
  RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n;
END$$;

CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        walks boolean; turn int; judged bigint := 0; passed bigint := 0;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  walks := words IS NULL AND kind IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
           AND CASE WHEN f IS NULL THEN public.core_heads_filled() AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
                    ELSE (ah IS NULL OR aseq IS NOT NULL) AND f = ANY (public.core_order_fields(kind))
                         AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = core_find_sorted.kind AND d.done) END;
  -- 1 a short walk (20 x lim records), 2 the sort, 3 the long walk, when there is too much to sort. Each goes on where the one before ended.
  -- The short walk is left out for a caller who reaches no more than 500 records of the kind, and for a condition with a range of its own.
  turn := CASE WHEN walks AND ofld IS NULL AND (SELECT count(*) FROM (SELECT 1 FROM unnest(ks) kk(id) JOIN public.search_idx s ON s.key = kk.id
                                                                       WHERE s.term = t1 LIMIT 501) few) > 500 THEN 1 ELSE 2 END;
  LOOP
    WHILE turn <> 2 AND (turn = 3 OR passed < 20 * lim) LOOP
      IF judged >= most OR passed >= 20::bigint * most THEN
        RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
      END IF;
      blk := least(greatest(2 * lim, 32) * (1 + passed / 1000), 5000);
      SELECT array_agg(w.x ORDER BY w.i), array_agg(w.s ORDER BY w.i), array_agg(w.h ORDER BY w.i), array_agg(w.e ORDER BY w.i), array_agg(w.v ORDER BY w.i)
        INTO sx, ss, sh, se, sv FROM public.core_find_walk(kind, f, ah, ae, av, aseq, up, blk) WITH ORDINALITY w(x, s, h, e, v, i);
      cnt := coalesce(cardinality(sx), 0); passed := passed + cnt;
      EXIT WHEN cnt = 0;
      ah := sh[cnt]; ae := se[cnt]; av := sv[cnt]; aseq := ss[cnt];
      -- the caller's candidates, as the sort has them: with an entry of the kind's term under one of their keys, or queued under one
      ord := ARRAY(SELECT c.i FROM unnest(sx) WITH ORDINALITY c(x, i)
                    WHERE EXISTS (SELECT 1 FROM unnest(ks) kq(id) JOIN public.search_idx s ON s.key = kq.id AND s.term = t1 AND s.node = c.x WHERE s.seq IS NOT NULL)
                       OR EXISTS (SELECT 1 FROM public.search_pending sp JOIN public.node qn ON qn.id = sp.node
                                   WHERE sp.node = c.x AND sp.key = ANY (ks) AND t1 = ANY (public.core_index_terms(qn.body))) ORDER BY c.i);
      IF cardinality(ord) > 0 THEN
        judged := judged + cardinality(ord);
        hit := public.core_find_judge(ARRAY(SELECT c.x FROM unnest(sx) WITH ORDINALITY c(x, i) WHERE c.i = ANY (ord) ORDER BY c.i),
                                      cond, inside, held, hk, ended, fk, res, lim - got);
        RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v FROM unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                      WHERE u.k = ANY (ARRAY(SELECT ord[j] FROM unnest(hit) j)) ORDER BY u.k;
        got := got + cardinality(hit);
      END IF;
      EXIT WHEN got >= lim OR cnt < blk;
    END LOOP;
    IF got >= lim OR (turn <> 2 AND cnt < blk) THEN RETURN; END IF;    -- enough, or the end of the order
    turn := 2; ord := NULL;
    -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
    IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its range of the index is the candidates
      SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
        FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
    ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the word index is being filled: the same candidates, read slower
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y0
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
          ) y
        ORDER BY y.seq LIMIT most + 1) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT s.seq, s.node FROM public.search_idx s
           WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                   SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
           LIMIT most + 1) y0
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
          ) y
        ORDER BY y.seq LIMIT most + 1) x;
    END IF;
    IF coalesce(cardinality(cn), 0) > most THEN
      IF turn = 2 AND walks THEN turn := 3; CONTINUE; END IF;
      RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
    END IF;
    IF cn IS NULL THEN RETURN; END IF;
    EXIT;
  END LOOP;
  -- few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first and only what the
  -- caller may see is read on; else it runs block by block below. The answer is the same: core_access judges each id on its own
  IF cardinality(cn) > 256 THEN
    stp := cardinality(cn) / 64;
    IF (SELECT count(*) FROM public.core_access(ARRAY(SELECT c.x FROM unnest(cn) WITH ORDINALITY c(x, i) WHERE c.i % stp = 0))) < 16 THEN
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.s ORDER BY c.i) INTO cn, cs
        FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a WHERE a.id = c.x;
      IF cn IS NULL THEN RETURN; END IF;
    END IF;
  END IF;
  -- (1) the order key of every candidate: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of
  -- the five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). j is the value at f,
  -- read from ONE parse of the record: h = j ->> is not NULL; v = j's text as ->> gives it (jt); e = core_epoch of the value as the
  -- json text has it. A string is the same string either way, so its epoch is core_epoch's own check and conversion written out
  -- here (a SQL function that calls a STABLE one is not inlined, and a call costs more than the check; keep the two the same):
  -- core_epoch's pattern is matched by mapping every digit to 9 and comparing with its 21 forms (7 fractions x Z, +hh:mm, -hh:mm),
  -- the same strings at a fraction of a regex's cost. A number is read from the json text with core_epoch itself (jsonb would write
  -- 1e3 as 1000); anything else has no epoch. The record is read as b2_json reads it: text whose first character after spaces is {
  -- and that is jsonb. The first try casts it straight (one parse); if any record of the set passes the { check and is no jsonb, the
  -- cast fails and the statement runs again with b2_json itself on each record, so the keys are b2_json's either way. The { check
  -- reads the first 64 characters only (the whole text only when those are all spaces). Each level is OFFSET 0: every value worked
  -- out once, and only for the candidates. The keys are kept as they come; (2) orders them
  LOOP
    BEGIN
      SELECT array_agg(m.x), array_agg(m.s), array_agg(m.h), array_agg(m.e), array_agg(m.v)   -- one aggregate: the same order in each
        INTO sx, ss, sh, se, sv FROM (
          SELECT k.x, k.s, k.h, k.e, k.v, k.e IS NOT NULL AS en, coalesce(k.e, 0) AS ec, coalesce(k.v, '') COLLATE "C" AS vc FROM (
            SELECT b.x, b.s, CASE WHEN f IS NULL THEN true ELSE b.jt IS NOT NULL END AS h,
                   CASE WHEN f IS NULL THEN extract(epoch FROM b.at)
                        WHEN b.jk = 'string'
                         AND translate(b.jt, '0123456789', '9999999999') IN (
                               '9999-99-99T99:99:99Z', '9999-99-99T99:99:99.9Z', '9999-99-99T99:99:99.99Z', '9999-99-99T99:99:99.999Z',
                               '9999-99-99T99:99:99.9999Z', '9999-99-99T99:99:99.99999Z', '9999-99-99T99:99:99.999999Z',
                               '9999-99-99T99:99:99+99:99', '9999-99-99T99:99:99.9+99:99', '9999-99-99T99:99:99.99+99:99',
                               '9999-99-99T99:99:99.999+99:99', '9999-99-99T99:99:99.9999+99:99', '9999-99-99T99:99:99.99999+99:99',
                               '9999-99-99T99:99:99.999999+99:99',
                               '9999-99-99T99:99:99-99:99', '9999-99-99T99:99:99.9-99:99', '9999-99-99T99:99:99.99-99:99',
                               '9999-99-99T99:99:99.999-99:99', '9999-99-99T99:99:99.9999-99:99', '9999-99-99T99:99:99.99999-99:99',
                               '9999-99-99T99:99:99.999999-99:99')
                         AND substr(b.jt, 18, 2) <> '60' AND pg_input_is_valid(b.jt, 'timestamptz')
                          THEN extract(epoch FROM b.jt::timestamptz)
                        WHEN b.jk = 'number' THEN public.core_epoch(b.body::json -> f) END AS e,
                   b.jt AS v
              FROM (SELECT j.x, j.s, j.at, j.body, j.j #>> '{}' AS jt, jsonb_typeof(j.j) AS jk FROM (
                      SELECT t.x, t.s, t.at, t.body,
                             CASE WHEN f IS NULL THEN NULL
                                  WHEN slow THEN public.b2_json(t.body) -> f
                                  WHEN left(ltrim(substr(t.body, 1, 64)), 1) = '{'
                                    OR (ltrim(substr(t.body, 1, 64)) = '' AND left(ltrim(t.body), 1) = '{') THEN t.body::jsonb -> f END AS j
                        FROM (SELECT c.x, c.s, n.at, n.body FROM unnest(cn, cs) c(x, s), public.node n WHERE n.id = c.x AND n.id = ANY (cn) OFFSET 0) t
                      OFFSET 0) j
                    OFFSET 0) b
            OFFSET 0) k) m
         WHERE ah IS NULL
            OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
            OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq));
      EXIT;
    EXCEPTION WHEN OTHERS THEN
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
  cnt := coalesce(cardinality(sx), 0);
  blk := greatest(2 * lim, 32);
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on a block at a time, twice the size each time,
  -- until lim match or none is left. No statement reads the candidate arrays by position per entry (each such read costs a copy of
  -- the array); they are matched by position instead.
  WHILE p <= cnt AND got < lim LOOP
    IF ord IS NULL OR cardinality(ord) < least(p + blk - 1, cnt) THEN
      ord := ARRAY(
        SELECT u.i FROM unnest(sh, se, sv, ss) WITH ORDINALITY u(h, e, v, s, i)
         ORDER BY CASE WHEN up THEN NOT u.h ELSE u.h END DESC, CASE WHEN up THEN u.e IS NULL ELSE u.e IS NOT NULL END DESC,
                  CASE WHEN up THEN -coalesce(u.e, 0) ELSE coalesce(u.e, 0) END DESC,
                  CASE WHEN up THEN NULL ELSE coalesce(u.v, '') COLLATE "C" END DESC, CASE WHEN up THEN coalesce(u.v, '') COLLATE "C" END,
                  CASE WHEN up THEN -u.s ELSE u.s END DESC
         LIMIT CASE WHEN ord IS NULL THEN blk ELSE cnt END);
      ox := ARRAY(SELECT s.x FROM unnest(ord) WITH ORDINALITY o(k, n), unnest(sx) WITH ORDINALITY s(x, k) WHERE s.k = o.k ORDER BY o.n);
    END IF;
    hit := ARRAY(SELECT j + p - 1 FROM unnest(public.core_find_judge(ox[p:p + blk - 1], cond, inside, held, hk, ended, fk, res, lim - got)) j);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int,
                           ofp text[] DEFAULT NULL, agg text DEFAULT NULL, byp text[] DEFAULT NULL, most_groups int DEFAULT NULL,
                           most_cells int DEFAULT NULL, byp2 text[] DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; sqs bigint[] := '{}'; got uuid[]; gots bigint[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint;
        judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb; ncell bigint;
        vz jsonb := CASE agg WHEN 'count' THEN '0'::jsonb WHEN 'sum' THEN '"0"'::jsonb ELSE 'null'::jsonb END;   -- v of no node
        z0 jsonb; zv jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784))
     OR (ofp IS NULL) <> (agg IS NULL)
     OR (agg IS NOT NULL AND (agg NOT IN ('count', 'sum', 'least', 'most', 'latest') OR coalesce(cardinality(ofp), 0) NOT BETWEEN 1 AND 6))
     OR (byp IS NOT NULL AND (coalesce(cardinality(byp), 0) NOT BETWEEN 1 AND 6 OR coalesce(most_groups, 0) < 1 OR coalesce(most_cells, 0) < 1))
     OR (byp2 IS NOT NULL AND (byp IS NULL OR coalesce(cardinality(byp2), 0) NOT BETWEEN 1 AND 6))
     THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial).
  -- Each node's seq with it (find's own order: latest with no tp)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), coalesce(array_agg(f.seq) FILTER (WHERE f.id IS NOT NULL), '{}'),
           count(f.id)::int, (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, gots, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; sqs := sqs || gots; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  z0 := (SELECT coalesce(jsonb_agg(0), '[]'::jsonb) FROM generate_series(1, np));
  zv := (SELECT coalesce(jsonb_agg(vz), '[]'::jsonb) FROM generate_series(1, np));
  -- the count, grouped here: each node once (core_access again, the right find judged it with), its time, each of sp, its group and value.
  -- A bucket's key is its time, or 'infinity' for the one bucket with no tp (answered at null), so every match below is an equality
  WITH q AS (SELECT z.zi, max(z.zs) AS sq FROM unnest(ids, sqs) z(zi, zs) GROUP BY z.zi),
  r AS (
    SELECT v.id, v.body, a.chg, q.sq,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM public.core_access(ARRAY(SELECT q.zi FROM q)) a JOIN public.node v ON v.id = a.id JOIN q ON q.zi = v.id),
  b AS (
    SELECT r.id, r.sq, r.e,
           CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') ELSE 'infinity'::timestamp END AS at,
           ARRAY(SELECT public.core_when_rec(public.core_rec_facts(r.j, r.id, fk, r.chg, res), r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h,
           CASE WHEN byp IS NOT NULL THEN r.j #>> byp END AS gv, CASE WHEN byp2 IS NOT NULL THEN r.j #>> byp2 END AS gv2,
           CASE WHEN ofp IS NOT NULL THEN r.j #> ofp END AS x
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  -- each node's group size first (a window over b itself), then the groups ranked on it: greatest n first, ties by value, null last
  bk AS (SELECT b.*, count(*) OVER (PARTITION BY b.at, b.gv, b.gv2) AS gk_n FROM b),
  bx AS (
    SELECT bk.*, CASE WHEN agg NOT IN ('count', 'latest') THEN coalesce(jsonb_typeof(bk.x) = 'number', false)
                      ELSE coalesce(jsonb_typeof(bk.x) <> 'null', false) END AS ok,
           CASE WHEN jsonb_typeof(bk.x) = 'number' THEN bk.x::numeric END AS xn,
           CASE WHEN byp IS NOT NULL THEN dense_rank() OVER (PARTITION BY bk.at ORDER BY bk.gk_n DESC, bk.gv COLLATE "C" NULLS LAST,
                                                                 bk.gv2 COLLATE "C" NULLS LAST) END AS rk
      FROM bk),
  ex AS (
    SELECT bx.*, l.lvl, l.gk, l.gk2, l.grk, p.i
      FROM bx
      CROSS JOIN LATERAL (SELECT 'b'::text AS lvl, NULL::text AS gk, NULL::text AS gk2, NULL::bigint AS grk
                          UNION ALL SELECT CASE WHEN bx.rk <= most_groups THEN 'g' ELSE 'o' END, CASE WHEN bx.rk <= most_groups THEN bx.gv END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.gv2 END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.rk END WHERE byp IS NOT NULL) l
      CROSS JOIN LATERAL (SELECT 0 AS i UNION ALL SELECT g.i FROM generate_series(1, np) g(i) WHERE bx.h[g.i] = 1) p),
  ag AS (
    SELECT ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i, count(*) AS n, max(ex.rk) AS mrk,
           CASE agg WHEN 'count' THEN to_jsonb(count(*) FILTER (WHERE ex.ok))
                    WHEN 'sum' THEN to_jsonb(coalesce(sum(ex.xn) FILTER (WHERE ex.ok), 0)::text)
                    WHEN 'most' THEN to_jsonb(max(ex.xn) FILTER (WHERE ex.ok)::text)
                    WHEN 'latest' THEN (array_agg(ex.x ORDER BY ex.e DESC NULLS LAST, CASE WHEN tp IS NULL THEN ex.sq END DESC NULLS LAST, ex.id DESC)
                                          FILTER (WHERE ex.ok))[1]
                    WHEN 'least' THEN to_jsonb(((array_agg(ex.xn ORDER BY ex.xn) FILTER (WHERE ex.ok))[1])::text) END AS v
      FROM ex GROUP BY ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i),
  rw AS (
    SELECT ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk, max(ag.n) FILTER (WHERE ag.i = 0) AS n, max(ag.mrk) AS mrk,
           (array_agg(ag.v) FILTER (WHERE ag.i = 0))[1] AS v,
           coalesce(jsonb_object_agg(ag.i::text, ag.n) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sn,
           coalesce(jsonb_object_agg(ag.i::text, coalesce(ag.v, 'null'::jsonb)) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sv
      FROM ag GROUP BY ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk),
  ro AS (
    SELECT rw.at, rw.lvl, rw.gk, rw.gk2, rw.grk, rw.n, rw.mrk,
           jsonb_build_object('n', rw.n) || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(rw.v, vz)) END AS nv,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sn -> g.i::text, '0'::jsonb) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sa,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sv -> g.i::text, vz) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sva
      FROM rw),
  -- a group's or other's split (and split_v) only with sp; a bucket's split always
  gs AS (
    SELECT ro.*, ro.nv || CASE WHEN np = 0 THEN '{}'::jsonb ELSE jsonb_build_object('split', ro.sa)
                            || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('split_v', ro.sva) END END AS o
      FROM ro WHERE ro.lvl <> 'b'),
  gj AS (SELECT gs.at, jsonb_agg(jsonb_build_object('value', gs.gk)
                                  || CASE WHEN byp2 IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value2', gs.gk2) END || gs.o ORDER BY gs.grk) AS groups,
                count(*) AS k
           FROM gs WHERE gs.lvl = 'g' GROUP BY gs.at),
  oj AS (SELECT gs.at, jsonb_build_object('groups', gs.mrk - most_groups) || gs.o AS o FROM gs WHERE gs.lvl = 'o'),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT 'infinity'::timestamp WHERE u IS NULL)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(
           jsonb_build_object('at', CASE WHEN u IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
                              'n', coalesce(tb.n, 0), 'split', coalesce(tb.sa, z0))
           || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(tb.nv -> 'v', vz), 'split_v', coalesce(tb.sva, zv)) END
           || CASE WHEN byp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(gj.groups, '[]'::jsonb)) END
           || CASE WHEN oj.o IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', oj.o) END ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
         || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM bx WHERE NOT bx.ok)) END,
         sum(greatest(1, coalesce(gj.k, 0) + CASE WHEN oj.o IS NULL THEN 0 ELSE 1 END))
    INTO out, ncell
    FROM s LEFT JOIN ro tb ON tb.at = s.at AND tb.lvl = 'b' LEFT JOIN gj ON gj.at = s.at LEFT JOIN oj ON oj.at = s.at;
  IF byp IS NOT NULL AND ncell > most_cells THEN
    RAISE EXCEPTION 'tally: more than % cells', most_cells USING ERRCODE = '54000';
  END IF;
  RETURN out;
END$$;

CREATE OR REPLACE FUNCTION core_node_links(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int)
RETURNS TABLE (id uuid, kind smallint, dir text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        d text; ak smallint; ai uuid; ids uuid[]; ks smallint[]; vis uuid[]; chunk int; n int := 0; got int;
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  IF NOT public.core_may_see(x) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;            -- the cursor is past every out link
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst) INTO ids, ks
          FROM (SELECT l.dst, l.kind FROM public.link l
                 WHERE l.src = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src) INTO ids, ks
          FROM (SELECT l.src, l.kind FROM public.link l
                 WHERE l.dst = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      vis := public.core_may_see_any(ids);
      RETURN QUERY SELECT u.i, u.k, d FROM unnest(ids, ks) WITH ORDINALITY AS u(i, k, o)
        WHERE u.i IN (SELECT v.v FROM unnest(vis) AS v(v))
          AND (ek IS NULL OR (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb') THEN e.body::jsonb->>'kind' END
                              FROM public.node e WHERE e.id = u.i) = ANY (ek))
        ORDER BY u.o LIMIT lim - n;
      GET DIAGNOSTICS got = ROW_COUNT;
      n := n + got;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_grant_set(x uuid, via boolean, ended boolean)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, shown boolean,
               holder_kind text, holder_ended boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; g uuid[]; vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL OR NOT public.core_may_see(x) THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the targets: x, and with via each collection x is in at any depth that the caller may see (an unseen one adds nothing, not even
  -- a count: x's filing in it is not the caller's to learn, as filed_in shows only the filings the walls show)
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    SELECT l.dst, l.src, l.kind, l.until, l.by, l.at, l.src = ANY (sid),
           (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
           OR l.src = me                                                                                     -- (b)
           OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
           OR l.dst = ANY (cid),                                                                             -- (d)
           CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END,
           l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL                                   -- the holder has ended: marked where the holder is readable
      FROM public.link_grant l
     WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now());
END$$;

CREATE OR REPLACE FUNCTION prepared_difference(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN CASE prepared_difference.name
    WHEN 'closure' THEN public.core_closure_check()
    WHEN 'node_end' THEN public.core_node_end_check()
    WHEN 'node_head' THEN public.core_node_head_check()
    WHEN 'cgrant' THEN public.core_cgrant_check()
    WHEN 'search_idx' THEN public.core_search_check()
    WHEN 'sort_entry' THEN public.core_order_idx_check()
    WHEN 'queue_open' THEN public.core_queue_open_check()
  END;
END$$;

CREATE OR REPLACE FUNCTION prepared_repair(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.prepared p WHERE p.name = prepared_repair.name) THEN
    RAISE EXCEPTION 'no prepared table %', prepared_repair.name USING ERRCODE = '22023';
  END IF;
  RETURN CASE prepared_repair.name
    WHEN 'closure' THEN public.core_closure_repair()
    WHEN 'node_end' THEN public.core_node_end_repair()
    WHEN 'node_head' THEN public.core_node_head_repair()
    WHEN 'cgrant' THEN public.core_cgrant_repair()
    WHEN 'search_idx' THEN public.core_search_repair()
    WHEN 'sort_entry' THEN public.core_order_idx_repair()
    WHEN 'queue_open' THEN public.core_queue_open_repair()
  END;
END$$;

CREATE OR REPLACE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- with kinds, when the node has fewer than 256 facts of them (counted in the kind index, fact_kind_newest
  -- (node, kind, at, id), at most 256 entries read), those facts are read from that index and sorted by id: the same answer, however far
  -- back they are. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds)
                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;

CREATE OR REPLACE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- as core_access
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- the kind probe of core_node_page, per node. With kinds, when the node has fewer than 256 facts of them
           -- (counted in fact_kind_newest (node, kind, at, id), at most 256 entries read), those facts are read from that index and
           -- sorted by id: the same answer. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so a
           -- kind the node has few or none of read every fact of the node. With 256 or more, or no kinds, the walk as before.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds)
                                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, k.body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;

CREATE OR REPLACE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
RETURNS TABLE (node uuid, seen boolean, more boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_generic_plan   -- plans that do not depend on "all"'s size: a custom plan, seeing "all" or the hub's range as
AS $$                                      -- many rows, took the dst-first index for "all"'s range read (at 100,000 people: every grant in range)
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; c int := greatest(least(coalesce(cap, 2000), 20000), 1);
        lo uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'::uuid); n int; nc int; nl int; ca uuid[]; aa uuid[];
        mn uuid; mx uuid; hi uuid; cut boolean := false;
        allid constant uuid := '00000000-0000-0000-0000-000000000001';
        bound constant int := 2000;   -- fixed: the own-side candidate count the grant-driven path may walk
BEGIN
  IF me IS NULL THEN RETURN; END IF;
  IF outward THEN SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT c + 1) s;
  ELSE            SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT c + 1) s; END IF;
  IF n > c THEN
    WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1),
    gc AS MATERIALIZED (SELECT id FROM g UNION SELECT allid),
    cand AS (SELECT x.id FROM g CROSS JOIN LATERAL (SELECT a.dst AS id FROM public.link_grant a   -- per holder on link_grant_list:
               WHERE (a.src, a.dst) > (g.id, lo) AND a.src = g.id AND (a.until IS NULL OR a.until > now())) x   -- a join seq-scanned every grant (at 100,000 people)
             UNION ALL SELECT cl.node FROM public.cgrant cg JOIN gc ON cg.src = gc.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
              WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0))
    SELECT array_agg(DISTINCT q.id), count(*) INTO ca, nc FROM (SELECT id FROM cand LIMIT bound + 1) q;   -- UNION ALL: an upper bound
    IF nc <= bound THEN   -- fewer own candidates than links? count x's links only up to nc + 1
      IF outward THEN SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT nc + 1) s;
      ELSE            SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT nc + 1) s; END IF;
    END IF;
    IF nc <= bound AND nl > nc THEN
      ca := coalesce(ca, '{}');
      -- "all"'s part: only ids inside x's link range after lo, in id order, at most c per call
      IF outward THEN
        SELECT l.dst INTO mn FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT 1;
        SELECT l.dst INTO mx FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst DESC LIMIT 1;
      ELSE
        SELECT l.src INTO mn FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT 1;
        SELECT l.src INTO mx FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src DESC LIMIT 1;
      END IF;
      aa := ARRAY(SELECT a.dst FROM public.link_grant a   -- the row bound only link_grant_list (src, dst) serves, with src = and the
                    WHERE (a.src, a.dst) >= (allid, mn) AND a.src = allid AND a.dst <= mx   -- upper bound as its stop keys; plain dst bounds
                    AND (a.until IS NULL OR a.until > now()) ORDER BY a.src, a.dst LIMIT c + 1);   -- took the dst-first index (at 100,000 people)
      IF cardinality(aa) > c THEN cut := true; hi := aa[c]; aa := aa[1:c]; END IF;
      IF outward THEN
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)   -- linked first: core_may_see only on
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst = u.id LIMIT 1) e   -- x's links; one probe each
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      ELSE
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src = u.id LIMIT 1) e
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      END IF;
      RETURN;
    END IF;
  END IF;
  IF outward THEN
    RETURN QUERY SELECT s.dst, public.core_may_see(s.dst), n > c FROM (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT c) s ORDER BY s.dst;
  ELSE
    RETURN QUERY SELECT s.src, public.core_may_see(s.src), n > c FROM (SELECT l.src FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT c) s ORDER BY s.src;
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- a holder's lapse half
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

CREATE OR REPLACE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.lease, greatest(l.until, (SELECT max(o.renewed_until) FROM public.queue_open o WHERE o.item = $1 AND o.renewed = l.lease)),
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = $1 AND f.source = 'queue' AND f.body->>'op' = 'done')
    FROM (SELECT 1) one LEFT JOIN LATERAL (
      SELECT (f.body->>'lease')::uuid AS lease, (f.body->>'until')::timestamptz AS until FROM public.fact f
       WHERE f.node = $1 AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1) l ON true
$$;

CREATE OR REPLACE FUNCTION core_claim_next(queue uuid, seconds int, in_order boolean) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  -- rows with no class yet: classed here, 500 a call, rows another claim holds skipped
  UPDATE public.queue_open o SET seq = n.seq, sched = public.core_item_sched(n.body) FROM public.node n
   WHERE n.id = o.item AND o.queue = core_claim_next.queue AND o.seq IS NULL
     AND o.item IN (SELECT c.item FROM public.queue_open c WHERE c.queue = core_claim_next.queue AND c.seq IS NULL LIMIT 500 FOR UPDATE SKIP LOCKED);
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim_next.queue
     AND (NOT in_order OR o.ord IS NULL OR NOT EXISTS (SELECT 1 FROM public.queue_open e
          WHERE e.queue = o.queue AND e.ord = o.ord AND (e.sched, e.seq, e.item) < (o.sched, o.seq, o.item)))
   ORDER BY o.sched, o.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$ SELECT * FROM public.core_claim_next($1, $2, false) $$;

CREATE OR REPLACE FUNCTION core_claim_in_order(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$ SELECT * FROM public.core_claim_next($1, $2, true) $$;

CREATE OR REPLACE FUNCTION core_queue_own(item uuid, lease uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp()
     OR (SELECT f.by FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
        IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_queue_own(item, lease);
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;

CREATE OR REPLACE FUNCTION core_renew(item uuid, lease uuid, seconds int) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  PERFORM public.core_queue_own(item, lease);
  u := greatest(clock_timestamp() + make_interval(secs => greatest(least(coalesce(seconds, 60), 3600), 1)), (SELECT s.until FROM public.core_queue_state(item) s));
  UPDATE public.queue_open o SET renewed = core_renew.lease, renewed_until = u WHERE o.item = core_renew.item;
  RETURN u;
END$$;

CREATE OR REPLACE FUNCTION core_release(item uuid, lease uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done OR st.lease IS DISTINCT FROM core_release.lease OR st.until <= clock_timestamp() THEN RETURN false; END IF;
  IF (SELECT f.by FROM public.fact f WHERE f.node = core_release.item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN RETURN false; END IF;
  UPDATE public.queue_open o SET renewed = NULL, renewed_until = NULL WHERE o.item = core_release.item AND o.renewed IS NOT NULL;
  INSERT INTO public.fact (node, body, source)
  VALUES (core_release.item, jsonb_build_object('op', 'lease', 'lease', core_release.lease, 'until', clock_timestamp(), 'released', true), 'queue');
  RETURN true;
END$$;

CREATE OR REPLACE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.src FOR SHARE;
    IF NOT public.core_item_done(NEW.src) THEN
      INSERT INTO public.queue_open (queue, item) VALUES (NEW.dst, NEW.src) ON CONFLICT DO NOTHING;
    END IF;
  ELSE
    DELETE FROM public.queue_open WHERE queue = OLD.dst AND item = OLD.src;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION queue_open_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.node FOR NO KEY UPDATE;
    DELETE FROM public.queue_open WHERE item = NEW.node;
  ELSIF NOT public.core_item_done(OLD.node) THEN
    INSERT INTO public.queue_open (queue, item) SELECT k.dst, k.src FROM public.link k WHERE k.src = OLD.node AND k.kind = 5 ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_item_sched(b text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(strpos(b, '"trigger"') > 0 AND left(public.b2_json(b)->>'trigger', 6) IN ('every/', 'daily/'), false)
$$;

CREATE OR REPLACE FUNCTION core_item_order(b text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN strpos(b, '"order"') > 0 AND jsonb_typeof(public.b2_json(b)->'order') = 'string'
              THEN nullif(left(public.b2_json(b)->>'order', 80), '') END
$$;

CREATE OR REPLACE FUNCTION queue_open_class() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s bigint;
BEGIN
  SELECT n.body, n.seq INTO b, s FROM public.node n WHERE n.id = NEW.item;
  NEW.seq := s; NEW.sched := public.core_item_sched(b); NEW.ord := public.core_item_order(b);
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_queue_open_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.queue_open IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_queue_open_rb;
  CREATE TEMP TABLE core_queue_open_rb ON COMMIT DROP AS SELECT * FROM public.core_queue_open_rebuilt();
  DELETE FROM public.queue_open o WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_queue_open_rb r WHERE r.queue = o.queue AND r.item = o.item);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.queue_open (queue, item) SELECT * FROM pg_temp.core_queue_open_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.queue_open;
  RETURN a + b;
END$$;

CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH lg AS MATERIALIZED (                                                                  -- landed on the caller's side: the current version only
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),
    s AS MATERIALIZED (
      SELECT h.node AS sid FROM public.record_head h WHERE h.node IN (SELECT lg.dst FROM lg) AND h.kind IN ('Setup', 'Collection')
      UNION
      SELECT o.id FROM (SELECT n.id, public.b2_json(n.body) AS j FROM public.record_head h JOIN public.node n ON n.id = h.node   -- an operator's, unless superseded on the caller's side
                         WHERE h.kind IN ('Setup', 'Collection') AND n.by = ANY (ops)
                           AND EXISTS (SELECT 1 FROM public.link l JOIN public.record_head t ON t.node = l.src AND t.kind = 'Tool' WHERE l.dst = n.id AND l.kind = 5) OFFSET 0) o
       WHERE NOT EXISTS (
                SELECT 1 FROM public.landed d
                 WHERE d.scope = ANY (g) AND d.setup <> o.id AND d.name = o.j->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(o.j->'version') = 'number' THEN (o.j->>'version')::numeric ELSE 0 END
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops))))),   -- or a Setup the operator wrote
    k AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, sn.id AS sid, sn.by AS sby
        FROM s JOIN public.node sn ON sn.id = s.sid JOIN public.link l ON l.dst = s.sid AND l.kind = 5
             JOIN public.record_head h ON h.node = l.src AND h.kind = 'Tool' JOIN public.node t ON t.id = h.node
       WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)                  -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = sn.id)),               -- ended: its Setup or Collection
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT lg.seq FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a) ORDER BY lg.seq LIMIT 1),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid))
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.record_head h ON h.node = l.src AND h.kind = 'Tool' JOIN public.node t ON t.id = h.node
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id, t.by
$$;

CREATE OR REPLACE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core')
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%'
                 OR EXISTS (SELECT 1 FROM (SELECT h.node AS id FROM public.record_head h WHERE h.kind IN ('Tool', 'Setup') OFFSET 0) t
                             WHERE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = t.id AND c.kind = 5 AND c.anc = f.node)))))
$$;

CREATE OR REPLACE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- the vouch names the revision the operator saw; a node already at another revision is refused
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only a member of the operator''s group vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_release_pattern() RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT '(@space[{]([^|}]+)[|]([^}]+)[}]|@seed[{]([^}]+)[}]|@seed:([A-Za-z0-9_:/.-]+)|@identity:([A-Za-z0-9_:/.-]+))' $$;

CREATE OR REPLACE FUNCTION core_release_names(t text) RETURNS SETOF text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT m FROM (SELECT DISTINCT m FROM regexp_matches(t, public.core_release_pattern(), 'g') m
                   WHERE position('@seed' IN t) > 0 OR position('@space{' IN t) > 0 OR position('@identity:' IN t) > 0) x ORDER BY length(m[1]) DESC, m[1]
$$;

CREATE OR REPLACE FUNCTION core_release_unquoted(t text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN position(chr(92) IN t) = 0 THEN t ELSE ('"' || t || '"')::jsonb #>> '{}' END $$;

CREATE OR REPLACE FUNCTION core_release_at(me uuid, k text, grp text) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text := k; m text[];
BEGIN
  IF k IS NULL THEN RETURN NULL; END IF;
  IF grp IS NULL AND k = '@broker' THEN RETURN (public.core_setting_get('broker_identity')->>'value')::uuid; END IF;
  IF grp IS NULL AND k LIKE '@identity:%' THEN
    RETURN public.core_apply_id(me, NULL, 'automation-identity:' || public.core_release_at(me, substr(k, 11), NULL));
  END IF;
  FOR m IN SELECT * FROM public.core_release_names(t) LOOP t := replace(t, m[1], public.core_release_name(me, m)::text); END LOOP;
  IF length(t) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters: %', left(t, 80) USING ERRCODE = '22023'; END IF;
  RETURN public.core_apply_id(me, CASE WHEN pg_input_is_valid(grp, 'uuid') THEN grp::uuid ELSE public.core_release_at(me, grp, NULL) END, t);
END$$;

CREATE OR REPLACE FUNCTION core_release_name(me uuid, m text[]) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN m[2] IS NOT NULL THEN public.core_release_at(me, public.core_release_unquoted(m[3]), public.core_release_unquoted(m[2]))
              WHEN m[6] IS NOT NULL THEN public.core_release_at(me, '@identity:' || m[6], NULL)
              ELSE public.core_release_at(me, coalesce(public.core_release_unquoted(m[4]), m[5]), NULL) END
$$;

CREATE OR REPLACE FUNCTION core_release_put(t text, names text[], ids jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
DECLARE m text;
BEGIN
  FOREACH m IN ARRAY names LOOP t := replace(t, m, ids->>m); END LOOP;
  RETURN t;
END$$;

CREATE OR REPLACE FUNCTION core_release_kind(k text, held boolean) RETURNS smallint LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int := CASE k WHEN 'member' THEN 1 WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'same-as' THEN 4 WHEN 'in' THEN 5 WHEN 'owned_by' THEN 6
                        WHEN 'keeps' THEN 7 ELSE CASE WHEN k ~ '^[0-9]{1,5}$' THEN k::int END END;
BEGIN
  IF n IS NULL THEN SELECT l.code INTO n FROM public.core_link_names() l WHERE l.name = k; END IF;
  IF n IS NULL OR NOT (n BETWEEN 1 AND 7 OR n BETWEEN 100 AND 32767) THEN RAISE EXCEPTION 'no link is called %', coalesce(k, 'nothing') USING ERRCODE = '22023'; END IF;
  IF held AND n NOT IN (2, 3) THEN RAISE EXCEPTION 'a grant is see or change' USING ERRCODE = '22023'; END IF;
  IF NOT held AND n IN (2, 3) THEN RAISE EXCEPTION 'see and change go in grants, by their holder' USING ERRCODE = '22023'; END IF;
  IF n = 110 THEN RAISE EXCEPTION 'what is in force is not a link of a release' USING ERRCODE = '22023'; END IF;
  RETURN n;
END$$;

CREATE OR REPLACE FUNCTION core_release_ends(me uuid, list json, fld text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE x jsonb; out jsonb := '[]'; at uuid; nm text;
BEGIN
  IF list IS NULL OR json_typeof(list) = 'null' THEN RETURN out; END IF;
  IF json_typeof(list) <> 'array' OR json_array_length(list) > 200 THEN
    RAISE EXCEPTION 'links and grants are lists of at most 200' USING ERRCODE = '22023';
  END IF;
  FOR x IN SELECT e::jsonb FROM json_array_elements(list) e LOOP
    IF jsonb_typeof(x) <> 'object' OR (x->>fld IS NULL) = (x->>(fld || '_key') IS NULL) OR (x->>fld IS NOT NULL AND x->>(fld || '_space') IS NOT NULL)
       OR (x->>fld IS NOT NULL AND NOT pg_input_is_valid(x->>fld, 'uuid')) THEN
      RAISE EXCEPTION 'a link names its other end by %, an id, or by %_key and %_space', fld, fld, fld USING ERRCODE = '22023';
    END IF;
    nm := coalesce(x->>fld, x->>(fld || '_key'));
    at := CASE WHEN x->>fld IS NOT NULL THEN (x->>fld)::uuid ELSE public.core_release_at(me, nm, x->>(fld || '_space')) END;
    out := out || jsonb_build_object('kind', public.core_release_kind(x->>'kind', fld = 'holder'), 'at', at, 'name', nm);
  END LOOP;
  RETURN out;
END$$;

CREATE OR REPLACE FUNCTION core_release_shape(releases json) RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE r json; x json; bad text;
BEGIN
  IF json_typeof(releases) IS DISTINCT FROM 'array' OR json_array_length(releases) < 1 THEN
    RAISE EXCEPTION 'releases is a list of at least one' USING ERRCODE = '22023';
  END IF;
  FOR r IN SELECT json_array_elements(releases) LOOP
    IF json_typeof(r) <> 'object' OR json_typeof(r->'records') IS DISTINCT FROM 'array' THEN
      RAISE EXCEPTION 'a release is {package, scope, version, records}' USING ERRCODE = '22023';
    END IF;
    bad := CASE
      WHEN coalesce(length(r->>'package'), 0) NOT BETWEEN 1 AND 200 THEN 'a package is a name of 1 to 200 characters'
      WHEN coalesce(r->>'version', '') !~ '^[0-9]{1,9}([.][0-9]{1,9}){2}$' THEN 'a version is three numbers joined by dots'
      WHEN coalesce(r->>'scope', 'all') NOT IN ('all', '00000000-0000-0000-0000-000000000001') THEN 'a release is put in force for everyone: scope is all'
      WHEN json_array_length(r->'records') > 5000 THEN 'a release has at most 5000 records'
      WHEN r->'uses' IS NOT NULL AND json_typeof(r->'uses') <> 'object' THEN 'uses names packages and their versions' END;
    IF bad IS NOT NULL THEN RAISE EXCEPTION '%: %', coalesce(left(r->>'package', 80), 'a release'), bad USING ERRCODE = '22023'; END IF;
    SELECT u.value INTO bad FROM json_each_text(coalesce(r->'uses', '{}')) u WHERE u.value !~ '^[[.circumflex.]]?[0-9]{1,9}([.][0-9]{1,9}){0,2}$' LIMIT 1;
    IF FOUND THEN RAISE EXCEPTION '%: % is no range of versions', r->>'package', left(bad, 40) USING ERRCODE = '22023'; END IF;
    FOR x IN SELECT json_array_elements(r->'records') LOOP
      IF json_typeof(x) <> 'object' OR json_typeof(x->'key') IS DISTINCT FROM 'string' OR length(x->>'key') NOT BETWEEN 1 AND 512
         OR coalesce(json_typeof(x->'body'), '') NOT IN ('object', 'string') THEN
        RAISE EXCEPTION '%: a record is {key, body, links, grants}, and its body an object or the text of one', r->>'package' USING ERRCODE = '22023';
      END IF;
    END LOOP;
  END LOOP;
  IF (SELECT count(DISTINCT e->>'package') < count(*) FROM json_array_elements(releases) e) THEN
    RAISE EXCEPTION 'a package is named once in a request' USING ERRCODE = '22023';
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_release_read(me uuid, releases json) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE out public.core_release_record[]; bad text;
BEGIN
  WITH raw AS MATERIALIZED (
    SELECT z.*, ARRAY(SELECT m[1] FROM public.core_release_names(CASE WHEN NOT z.lit THEN z.t END) m) AS names, ARRAY(SELECT m[1] FROM public.core_release_names(z.c) m) AS shut FROM (
      SELECT r.o AS rel, x.o, x.e, coalesce((x.e->>'literal')::boolean, false) AS lit, CASE WHEN json_typeof(x.e->'closed') = 'object' THEN (x.e->'closed')::text END AS c,
             CASE json_typeof(x.e->'body') WHEN 'string' THEN x.e->>'body' ELSE (x.e->'body')::text END AS t
        FROM json_array_elements(releases) WITH ORDINALITY r(e, o), json_array_elements(r.e->'records') WITH ORDINALITY x(e, o) OFFSET 0) z),
  found AS MATERIALIZED (SELECT coalesce(jsonb_object_agg(n.name, public.core_release_name(me, m)), '{}') AS ids
                           FROM (SELECT DISTINCT unnest(raw.names || raw.shut) AS name FROM raw) n CROSS JOIN LATERAL public.core_release_names(n.name) m),
  put AS MATERIALIZED (
    SELECT raw.*, found.ids, public.core_release_put(raw.t, raw.names, found.ids) AS said,
           CASE WHEN raw.e->>'space' IS NULL THEN NULL WHEN pg_input_is_valid(raw.e->>'space', 'uuid') THEN (raw.e->>'space')::uuid
                ELSE public.core_release_at(me, raw.e->>'space', NULL) END AS sp,
           public.core_release_ends(me, raw.e->'links', 'dst') AS ls, public.core_release_ends(me, raw.e->'grants', 'holder') AS gs FROM raw CROSS JOIN found),
  k AS MATERIALIZED (SELECT put.*, (SELECT public.core_release_put(put.e->>'key', coalesce(array_agg(m[1]), '{}'), coalesce(jsonb_object_agg(m[1], public.core_release_name(me, m)), '{}'))
                                             FROM public.core_release_names(put.e->>'key') m) AS key FROM put)
  SELECT array_agg(ROW(k.rel, k.o, k.e->>'key', k.key, k.sp, public.core_apply_id(me, k.sp, k.key), k.said, public.b2_json(k.said),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', l->'kind', 'dst', l->'at')), '[]') FROM jsonb_array_elements(k.ls) l WHERE l->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', g->'kind', 'holder', g->'at')), '[]') FROM jsonb_array_elements(k.gs) g WHERE g->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_object_agg(u.n, u.i), '{}') FROM (
         SELECT m AS n, k.ids->m AS i FROM unnest(k.names) m
         UNION ALL SELECT z->>'name', z->'at' FROM jsonb_array_elements(k.ls || k.gs) z) u),
      coalesce((k.e->>'once')::boolean, false),
      ARRAY(SELECT json_array_elements_text(CASE WHEN json_typeof(k.e->'owns') = 'array' THEN k.e->'owns' ELSE '[]' END)),
      public.core_release_put(k.c, k.shut, k.ids)::jsonb)::public.core_release_record ORDER BY k.rel, k.o)
    INTO out FROM k;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE jsonb_typeof(r.body) IS DISTINCT FROM 'object' OR length(r.key) > 200 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record %: its key is at most 200 characters and its body a JSON object', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT min(r.sent) INTO bad FROM unnest(out) r GROUP BY r.rel, r.id HAVING count(*) > 1 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'two records of a release are one: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE r.body->>'kind' = 'Setup' AND (r.space IS NOT NULL OR EXISTS (
     SELECT 1 FROM unnest(out) q WHERE q.rel = r.rel AND q.o <> r.o AND q.body->>'kind' = 'Setup')) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a release has one setup, at a key of the caller''s own: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  RETURN coalesce(out, '{}');
END$$;

CREATE OR REPLACE FUNCTION core_release_without(said text, field text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{' || coalesce(string_agg(to_json(e.key)::text || ':' || e.value::text, ',' ORDER BY e.o), '') || '}'
    FROM json_each(said::json) WITH ORDINALITY e(key, value, o) WHERE e.key <> field $$;

CREATE OR REPLACE FUNCTION core_release_with(said text, moved jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{' || coalesce(string_agg(to_json(x.key)::text || ':' || x.value, ',' ORDER BY x.o), '') || '}' FROM (
    SELECT e.key, coalesce((moved->e.key)::text, e.value::text) AS value, e.o FROM json_each(said::json) WITH ORDINALITY e(key, value, o)
    UNION ALL SELECT m.key, m.value::text, 1000000 + m.o FROM jsonb_each(moved) WITH ORDINALITY m(key, value, o) WHERE NOT said::jsonb ? m.key) x $$;

CREATE OR REPLACE FUNCTION core_release_version(v text) RETURNS numeric[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN v ~ '^[0-9]+([.][0-9]+)*$' THEN string_to_array(v, '.')::numeric[] END $$;

CREATE OR REPLACE FUNCTION core_release_satisfies(v text, range text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH p AS (SELECT public.core_release_version(v) AS h, public.core_release_version(ltrim(range, '^')) AS l),
  w AS (SELECT h, l, greatest(cardinality(h), cardinality(l)) AS n FROM p),
  z AS (SELECT n, ARRAY(SELECT coalesce(h[i], 0) FROM generate_series(1, n) i ORDER BY i) AS h, ARRAY(SELECT coalesce(l[i], 0) FROM generate_series(1, n) i ORDER BY i) AS l FROM w)
  SELECT coalesce(CASE WHEN left(range, 1) <> '^' THEN h = l
    ELSE h >= l AND (h[1:x.at] = l[1:x.at]) END, false)
    FROM z, LATERAL (SELECT coalesce((SELECT min(i) FROM generate_series(1, n) i WHERE l[i] > 0), n) AS at) x $$;

CREATE OR REPLACE FUNCTION core_release_key(me uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN k <> '' THEN public.core_apply_id(me, NULL, k) END $$;

CREATE OR REPLACE FUNCTION core_release_body(me uuid, k text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.b2_json(n.body) FROM public.node n WHERE n.id = public.core_release_key(me, k)
     AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) $$;

CREATE OR REPLACE FUNCTION core_release_others(me uuid, about jsonb) RETURNS TABLE (package text, installed jsonb, release jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.b->>'package', i.b, public.core_release_body(me, 'release:' || (i.b->>'release'))
    FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node
           WHERE h.kind = 'Installed' AND public.core_may_see(n.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) OFFSET 0) i
   WHERE NOT about ? (i.b->>'package') $$;

CREATE OR REPLACE FUNCTION core_release_declares(release jsonb, installed jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(release->'names') = 'object' THEN release->'names' ELSE jsonb_build_object(
    'Type', coalesce(release->'types', '[]'), 'Kind', coalesce(release->'types', '[]'),
    'label', coalesce(jsonb_path_query_array(installed, 'lax $.sidebar[*].entries[*].label'), '[]')) END $$;

CREATE OR REPLACE FUNCTION core_release_setup_names(b jsonb) RETURNS TABLE (sort text, name text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.sort, z.v FROM (VALUES ('Kind', b->'kinds'), ('Kind', b#>'{declares,kinds}'), ('tool', b->'tools'), ('tool', b#>'{declares,tools}')) s(sort, v)
    CROSS JOIN LATERAL (
      SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(s.v) = 'object' THEN s.v ELSE '{}' END)
      UNION SELECT CASE jsonb_typeof(e) WHEN 'string' THEN e #>> '{}' WHEN 'object' THEN coalesce(e->>'kind', e->>'name') END
              FROM jsonb_array_elements(CASE WHEN jsonb_typeof(s.v) = 'array' THEN s.v ELSE '[]' END) e) z(v)
   WHERE z.v IS NOT NULL $$;

CREATE OR REPLACE FUNCTION core_release_older(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'older', ver, format('%s %s is in force, which is newer than %s', pkg, i->>'version', ver)
    FROM public.core_release_body(me, 'installed:' || lower(pkg)) i
   WHERE public.core_release_version(i->>'version') > public.core_release_version(ver)
  UNION ALL SELECT 'older', ver, format('%s %s is here with other contents: a change needs a new version', pkg, ver)
    FROM unnest(recs) r JOIN public.node n ON n.id = r.id
   WHERE r.body->>'kind' = 'PackageRelease' AND public.b2_json(n.body)->>'digest' IS DISTINCT FROM r.body->>'digest'
  UNION ALL SELECT 'older', ver, format('the setup of %s in force has number %s, and this one %s', pkg, l.version, r.body->>'version')
    FROM unnest(recs) r JOIN public.landed l ON l.scope = '00000000-0000-0000-0000-000000000001' AND l.name = r.body->>'name' AND l.setup <> r.id
   WHERE r.body->>'kind' = 'Setup' AND jsonb_typeof(r.body->'version') = 'number' AND (r.body->>'version')::numeric <= l.version
$$;

CREATE OR REPLACE FUNCTION core_release_needs(me uuid, pkg text, uses jsonb, recs public.core_release_record[], about jsonb, made uuid[])
RETURNS TABLE (what text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  -- the identity an automation runs as is found through a name with no record of its own
  WITH used AS (SELECT u.key AS name, u.value AS id, min(r.sent) AS by FROM unnest(recs) r, jsonb_each_text(r.names) u WHERE u.key NOT LIKE '@seed:automations:%' GROUP BY 1, 2)
  SELECT 'needs', used.name, format('%s names %s, which nobody declares', used.by, used.name) FROM used
   WHERE used.id IS NULL OR (used.id::uuid <> ALL (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = used.id::uuid))
  UNION ALL SELECT 'needs', u.key, format('%s uses %s %s, and this brain has %s', pkg, u.key, u.value, coalesce(h.v, 'none'))
    FROM jsonb_each_text(uses) u CROSS JOIN LATERAL (SELECT CASE WHEN about ? u.key THEN CASE WHEN NOT (about->u.key->>'ends')::boolean THEN about->u.key->>'version' END
                                                                 ELSE public.core_release_body(me, 'installed:' || lower(u.key))->>'version' END AS v) h
   WHERE h.v IS NULL OR NOT public.core_release_satisfies(h.v, u.value)
  UNION ALL SELECT 'needs', pkg, format('%s uses %s: end them together', o.package, pkg)
    FROM (SELECT x.package, x.release->'uses' AS uses FROM public.core_release_others(me, about) x WHERE (about->pkg->>'ends')::boolean
          UNION ALL SELECT a.key, a.value->'uses' FROM jsonb_each(about) a WHERE (about->pkg->>'ends')::boolean AND NOT (a.value->>'ends')::boolean) o
   WHERE jsonb_typeof(o.uses) IN ('object', 'array') AND o.uses ? pkg
$$;

CREATE OR REPLACE FUNCTION core_release_taken(me uuid, pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH mine AS MATERIALIZED (SELECT w.key AS sort, x.v AS name FROM jsonb_each(about->pkg->'names') w, jsonb_array_elements_text(w.value) x(v)),
  theirs AS MATERIALIZED (
    SELECT o.package, w.key AS sort, x.v AS name
      FROM (SELECT x.package, public.core_release_declares(x.release, x.installed) AS names FROM public.core_release_others(me, about) x
            UNION ALL SELECT a.key, a.value->'names' FROM jsonb_each(about) a WHERE a.key <> pkg AND NOT (a.value->>'ends')::boolean) o,
           jsonb_each(o.names) w, jsonb_array_elements_text(CASE WHEN jsonb_typeof(w.value) = 'array' THEN w.value ELSE '[]' END) x(v)),
  own AS MATERIALIZED (SELECT s.* FROM public.landed l JOIN public.node n ON n.id = l.setup, public.core_release_setup_names(public.b2_json(n.body)) s
                        WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.name = pkg),
  fresh AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.sort = 'tool' THEN 'tool' ELSE 'Kind' END AS sort, m.name FROM mine m WHERE m.sort IN ('Kind', 'Type', 'tool')
                         EXCEPT SELECT * FROM own),
  setups AS MATERIALIZED (SELECT b->>'name' AS of, s.* FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node
                                    WHERE h.kind = 'Setup' AND EXISTS (SELECT 1 FROM fresh) AND public.core_may_see(n.id) OFFSET 0) x, public.core_release_setup_names(x.b) s
                           WHERE x.b->>'name' IS DISTINCT FROM pkg)
  SELECT 'taken', m.name, format('the %s %s is already %s''s', m.sort, m.name, min(t.package)) FROM mine m JOIN theirs t USING (sort, name) GROUP BY m.sort, m.name
  UNION ALL SELECT 'taken', f.name, format('a setup of %s has the %s %s', min(s.of), f.sort, f.name) FROM fresh f JOIN setups s USING (sort, name)
   WHERE NOT EXISTS (SELECT 1 FROM theirs t WHERE t.name = f.name AND (t.sort = f.sort OR (f.sort = 'Kind' AND t.sort = 'Type'))) GROUP BY f.sort, f.name
  UNION ALL SELECT 'taken', h.id::text, format('%s holds %s: one setup an id', h.name, h.id) FROM unnest(recs) r
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(r.body->'holds') = 'array' THEN r.body->'holds' ELSE '[]' END) x(v)
    JOIN public.landed_hold h ON h.id::text = x.v AND h.name <> r.body->>'name' WHERE r.body->>'kind' = 'Setup' AND NOT about ? h.name
  -- a record that is written beside the setup, and is filed in another package's
  UNION ALL SELECT 'taken', r.sent, format('the record %s is %s''s', r.sent, l.name) FROM unnest(recs) r JOIN public.link f ON f.src = r.id AND f.kind = 5
    JOIN public.landed l ON l.setup = f.dst AND l.scope = '00000000-0000-0000-0000-000000000001' AND l.name <> pkg
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup')
$$;

CREATE OR REPLACE FUNCTION core_release_declared(pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT 'declared', d.key, format('%s declares %s already: a key is one package''s', d.name, d.key)
    FROM jsonb_array_elements_text(about->pkg->'declares') k JOIN public.landed_decl d ON d.key = k AND d.name <> pkg
   WHERE NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' AND s.body->>'name' = d.name)
     -- one that gives the key up in this request goes in first
     AND NOT (about ? d.name AND NOT about->d.name->'declares' ? d.key)
$$;

CREATE OR REPLACE FUNCTION core_release_leaves(w jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x FROM jsonb_path_query(w, 'strict $.** ? (@.type() == "object" && exists (@.path))', silent => true) x $$;

CREATE OR REPLACE FUNCTION core_release_never_runs(me uuid, recs public.core_release_record[], made uuid[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a record; sc uuid; who uuid; hooks text[]; c uuid;
BEGIN
  what := 'never_runs';
  FOR a IN SELECT r.* FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' ORDER BY r.o LOOP
    name := coalesce(a.body->>'name', a.sent);
    sc := CASE WHEN pg_input_is_valid(a.body->>'scope', 'uuid') THEN (a.body->>'scope')::uuid END;
    who := CASE WHEN pg_input_is_valid(a.body->>'run_as', 'uuid') THEN (a.body->>'run_as')::uuid END;
    IF NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.grants) g WHERE r.id = sc AND g->>'kind' = '3' AND g->>'holder' = who::text) THEN
      IF sc IS NULL OR (sc <> ALL (made) AND public.core_ended_at(sc) IS NOT NULL) OR NOT (sc = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc)) THEN
        why := format('its scope %s is no record here', coalesce(a.body->>'scope', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF who IS NULL OR NOT (who = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = who)) THEN
        why := format('its identity %s is no record here', coalesce(a.body->>'run_as', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc) THEN CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = sc AND l.kind = 3 AND l.until IS NULL
                          AND (l.src = who OR EXISTS (SELECT 1 FROM public.link m WHERE m.src = who AND m.dst = l.src AND m.kind = 1))) THEN
        why := format('its identity %s may not change its scope %s, so it could never write there', who, sc); RETURN NEXT; CONTINUE;
      END IF;
    END IF;
    CONTINUE WHEN a.body#>>'{trigger,on}' IS DISTINCT FROM 'fact' OR a.body#>>'{trigger,kind}' IS DISTINCT FROM 'Connection';
    hooks := ARRAY(SELECT l->>'value' FROM public.core_release_leaves(a.body->'when') l
                    WHERE l->>'path' = 'fact.connection' AND l->>'op' = 'eq' AND jsonb_typeof(l->'value') = 'string');
    IF cardinality(hooks) <> 1 THEN
      why := 'a connection sets it off, and it names none, or more than one'; RETURN NEXT; CONTINUE;
    END IF;
    c := public.core_release_key(me, 'connection:' || hooks[1]);
    CONTINUE WHEN c = ANY (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c);
    IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = c AND l.dst = sc AND l.kind = 5)
       AND NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.links) l WHERE r.id = c AND l->>'kind' = '5' AND l->>'dst' = sc::text) THEN
      why := format('the connection %s is not filed in its scope, so its events never reach it', hooks[1]); RETURN NEXT;
    END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_release_open(me uuid, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH a AS (SELECT r.*, public.core_may_see(r.id) AS seen FROM unnest(recs) r WHERE r.closed IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.id)),
       c AS (SELECT * FROM a WHERE seen),
       g AS (SELECT c.id, c.sent, k.key, k.value, public.core_may_see(k.key::uuid) AS seen FROM c, jsonb_each(c.closed) k WHERE pg_input_is_valid(k.key, 'uuid'))
  SELECT 'closed', a.sent, format('%s is closed, and is not there or not yours to see', a.sent) FROM a WHERE NOT a.seen
  UNION ALL SELECT 'closed', g.sent, format('%s is closed, and its holder %s is not there or not yours to see', g.sent, g.key) FROM g WHERE NOT g.seen
  UNION ALL SELECT 'closed', c.sent, format('%s is closed, and %s could read it', c.sent, l.src) FROM c JOIN public.link l ON l.dst = c.id AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
   WHERE l.src <> me AND NOT c.closed ? l.src::text AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(c.grants) g WHERE g->>'kind' = '3' AND g->>'holder' = l.src::text)
  UNION ALL SELECT 'closed', c.sent, format('%s is closed, and is filed in %s, whose holders would read it', c.sent, l.dst) FROM c JOIN public.link l ON l.src = c.id AND l.kind = 5
  UNION ALL SELECT 'closed', g.sent, format('%s is closed, and its holder %s has a member it does not name', g.sent, g.key) FROM g
   WHERE g.seen AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = g.key::uuid AND l.dst = g.id AND l.kind IN (2, 3))
     AND (SELECT count(*) > jsonb_array_length(g.value) OR coalesce(bool_or(NOT g.value ? f.by::text), false) FROM public.fact f
           WHERE f.node = g.key::uuid AND f.source = 'core' AND f.body->>'op' = 'link.add' AND f.body->>'kind' = '1' AND f.body->>'side' = 'dst')
$$;

CREATE OR REPLACE FUNCTION core_release_setups(pkg text) RETURNS TABLE (id uuid, body jsonb, tx xid8, fact bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body), f.tx, f.id FROM public.record_head h JOIN public.node n ON n.id = h.node
    JOIN public.fact f ON f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' AND starts_with(f.body->>'key', 'setup:' || lower(pkg) || '/')
   WHERE h.kind = 'Setup' AND public.core_apply_operator(f.by) AND public.core_apply_operator(n.by) AND public.b2_json(n.body)->>'name' = pkg $$;

CREATE OR REPLACE FUNCTION core_release_groups_made(me uuid, pkg text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN i.b IS NULL THEN '{}'::text[]
              ELSE (SELECT ARRAY(SELECT g #>> '{}' FROM jsonb_array_elements(CASE WHEN jsonb_typeof(x.b->'groups_made') = 'array' THEN x.b->'groups_made' ELSE '[]' END) g
                                  WHERE jsonb_typeof(g) = 'string')
                      FROM (SELECT public.b2_json(n.body) AS b, n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'release:' || (i.b->>'release'))) x
                     WHERE public.core_apply_operator(x.by) AND public.core_apply_operator((SELECT n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg))))
                       AND (EXISTS (SELECT 1 FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.name = pkg)
                             OR NOT EXISTS (SELECT 1 FROM public.core_release_setups(pkg)))) END   -- a package without a setup lands nothing
    FROM (SELECT public.core_release_body(me, 'installed:' || lower(pkg)) AS b) i $$;

CREATE OR REPLACE FUNCTION core_release_made_first(pkg text, k text, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact g CROSS JOIN LATERAL (SELECT * FROM public.core_release_setups(pkg) s ORDER BY s.fact LIMIT 1) s
    WHERE g.node = grp AND g.source = 'core' AND g.body->>'op' = 'node.create' AND g.body->>'key' = k AND NOT g.body ? 'space' AND public.core_apply_operator(g.by)
      AND g.tx = s.tx AND (coalesce(s.body->'owns' ? k, false) OR coalesce(s.body->'holds' ? grp::text, false))
      AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = grp AND e.source = 'core' AND e.body->>'op' = 'node.edit' AND NOT public.core_apply_operator(e.by))) $$;

CREATE OR REPLACE FUNCTION core_release_adopts(me uuid, pkg text, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p jsonb; g uuid; i uuid; made text[]; other text;
BEGIN
  what := 'adopts';
  FOR p IN SELECT m FROM unnest(recs) r, jsonb_array_elements(CASE WHEN jsonb_typeof(r.body->'members') = 'array' THEN r.body->'members' ELSE '[]' END) m
            WHERE r.body->>'kind' = 'PackageRelease' LOOP
    name := p->>1; i := public.core_release_at(me, p->>0, NULL); g := public.core_release_at(me, p->>1, NULL);
    SELECT x.b->>'name' INTO other FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node WHERE h.kind = 'Setup' OFFSET 0) x
     WHERE (x.b->'owns' ?| ARRAY[p->>0, p->>1] OR x.b->'holds' ?| ARRAY[i::text, g::text]) AND x.id NOT IN (SELECT s.id FROM public.core_release_setups(pkg) s)
       AND x.id NOT IN (SELECT r.id FROM unnest(recs) r) LIMIT 1;
    IF FOUND THEN why := format('a setup of %s has the group or the identity: a package puts only its own identity in only its own group', other); RETURN NEXT; CONTINUE; END IF;
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = g);     -- this release makes it
    made := public.core_release_groups_made(me, pkg);
    IF made IS NULL THEN why := 'the release in force cannot be read, so nobody knows which groups it made'; RETURN NEXT; CONTINUE; END IF;
    IF p->>1 <> ALL (made) AND NOT public.core_release_made_first(pkg, p->>1, g) THEN
      why := format('the group %s was here before, and this package did not make it', p->>1); RETURN NEXT; CONTINUE;
    END IF;
    why := CASE WHEN (SELECT public.b2_json(n.body)->>'kind' FROM public.node n WHERE n.id = g) IS DISTINCT FROM 'Group' THEN 'it is no group'
                WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = g AND l.kind = 5) THEN 'it is filed in a collection'
                WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = g AND l.kind = 1) THEN 'it is in another group: its identity would see what that group sees' END;
    IF why IS NOT NULL THEN RETURN NEXT; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_release_value(f text, v jsonb, spec jsonb) RETURNS SETOF text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE sh jsonb := spec->'shape'; e record; one jsonb;
BEGIN
  IF jsonb_typeof(sh) = 'array' AND jsonb_typeof(sh->0) = 'object' THEN one := sh->0;
  ELSIF jsonb_typeof(sh) = 'object' AND sh <> '{}' THEN
    IF jsonb_typeof(v) <> 'object' THEN RETURN NEXT f || ': an object is declared'; RETURN; END IF;
    RETURN QUERY SELECT f || '.' || s.key || ': required, missing' FROM jsonb_each(sh) s
      WHERE s.value->'required' = 'true' AND coalesce(v->s.key, 'null') IN ('null', '""', '[]');
    FOR e IN SELECT x.key, x.value, sh->x.key AS spec FROM jsonb_each(v) x LOOP
      IF e.spec IS NULL THEN RETURN NEXT f || ': undeclared ' || e.key;
      ELSIF e.value <> 'null' AND jsonb_typeof(e.spec) = 'object' THEN RETURN QUERY SELECT * FROM public.core_release_value(f || '.' || e.key, e.value, e.spec); END IF;
    END LOOP;
    RETURN;
  ELSIF spec->'many' = 'true' THEN one := spec - 'many' - 'shape' - 'required';
  END IF;
  IF one IS NOT NULL THEN
    IF jsonb_typeof(v) <> 'array' THEN RETURN NEXT f || ': a list is declared'; RETURN; END IF;
    FOR e IN SELECT x.value, x.o FROM jsonb_array_elements(v) WITH ORDINALITY x(value, o) LOOP
      RETURN QUERY SELECT * FROM public.core_release_value(format('%s[%s]', f, e.o - 1), e.value,
        CASE WHEN jsonb_typeof(sh) = 'array' THEN jsonb_build_object('shape', one) ELSE one END);
    END LOOP;
    RETURN;
  END IF;
  IF jsonb_typeof(spec->'values') = 'array' AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(spec->'values') x WHERE x = v) THEN
    RETURN NEXT format('%s: %s is not one of %s', f, v, spec->'values');
  END IF;
  IF jsonb_typeof(spec->'max') = 'number' AND jsonb_typeof(v) = 'string' AND length(v #>> '{}') > (spec->>'max')::numeric THEN
    RETURN NEXT format('%s: %s characters, at most %s', f, length(v #>> '{}'), spec->>'max');
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_release_misses(b jsonb, t jsonb, k jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(
    SELECT f.key || ': required, missing' FROM jsonb_each(t->'fields') f WHERE f.value->'required' = 'true' AND coalesce(b->f.key, 'null') IN ('null', '""', '[]')
    UNION ALL SELECT x.key || ': not a field of ' || (t->>'name') FROM jsonb_each(b) x WHERE t IS NOT NULL AND x.key <> 'kind' AND NOT coalesce(t->'fields' ? x.key, false)
    UNION ALL SELECT w FROM jsonb_each(b) x, public.core_release_value(x.key, x.value, t->'fields'->x.key) w
               WHERE t IS NOT NULL AND x.key <> 'kind' AND x.value <> 'null' AND jsonb_typeof(t->'fields'->x.key) = 'object'
    UNION ALL SELECT w FROM unnest(CASE WHEN k IS NOT NULL THEN public.b2_shape(b, k, b) END) w
    UNION ALL SELECT 'field:' || x.key FROM jsonb_object_keys(b) x(key) WHERE k IS NOT NULL AND x.key NOT IN ('kind', 'shape') AND NOT coalesce(k->'fields' ? x.key, false)) $$;

CREATE OR REPLACE FUNCTION core_release_stage(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'stage' FROM public.fact f WHERE f.node = n AND f.source <> 'core' AND f.body->>'kind' = 'substrate' AND public.core_apply_operator(f.by)
   ORDER BY f.id DESC LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_release_fit(recs public.core_release_record[]) RETURNS TABLE (kind text, records bigint, misfits jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH d AS MATERIALIZED (
    SELECT r.body->>'name' AS kind, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Type'))->0 AS t, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Kind'))->0 AS k
      FROM unnest(recs) r WHERE r.body->>'name' IS NOT NULL AND ((r.body->>'kind' = 'Type' AND r.body->'strict' = 'true') OR (r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2'))
     GROUP BY 1),
  mine AS MATERIALIZED (SELECT r.id FROM unnest(recs) r),
  x AS MATERIALIZED (SELECT d.kind, d.t, d.k, n.id, public.b2_json(n.body) AS b FROM d JOIN public.record_head h ON h.kind = d.kind JOIN public.node n ON n.id = h.node
                      WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AND n.id NOT IN (SELECT mine.id FROM mine)
                        AND public.core_may_see(n.id) AND public.core_release_stage(n.id) IS NULL OFFSET 0),
  m AS MATERIALIZED (SELECT x.kind, x.id, public.core_release_misses(x.b, x.t, x.k) AS why FROM x)
  SELECT d.kind, count(m.id), coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'why', to_jsonb(m.why[1:5])) ORDER BY m.id) FILTER (WHERE cardinality(m.why) > 0), '[]')
    FROM d LEFT JOIN m ON m.kind = d.kind GROUP BY d.kind $$;

CREATE OR REPLACE FUNCTION core_release_waits(k jsonb) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT count(*) FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node WHERE h.kind = k->>'name' OFFSET 0) x
   WHERE cardinality(public.core_release_misses(x.b, NULL, k)) > 0 $$;

CREATE OR REPLACE FUNCTION core_release_beside(recs public.core_release_record[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('i', r.i - 1, 'id', r.id, 'rev', n.rev, 'kind', r.body->>'kind',
      'state', CASE WHEN n.id IS NULL THEN 'create' WHEN r.body->>'kind' = 'PackageRelease' OR public.b2_json(n.body) = r.body THEN 'same' ELSE 'edit' END,
      'unend', EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id),
      'links', (SELECT coalesce(jsonb_agg(l ORDER BY l->'kind', l->>'dst'), '[]') FROM jsonb_array_elements(r.links) l WHERE NOT EXISTS (
          SELECT 1 FROM public.link x WHERE x.src = r.id AND x.dst = (l->>'dst')::uuid AND x.kind = (l->>'kind')::smallint AND (x.until IS NULL OR x.until > now()))),
      'grants', (SELECT coalesce(jsonb_agg(g ORDER BY g->'kind', g->>'holder'), '[]') FROM jsonb_array_elements(r.grants) g WHERE NOT EXISTS (
          SELECT 1 FROM public.link x WHERE x.src = (g->>'holder')::uuid AND x.dst = r.id AND x.kind = (g->>'kind')::smallint AND (x.until IS NULL OR x.until > now())))) ORDER BY r.i), '[]')
    FROM unnest(recs) WITH ORDINALITY r(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) LEFT JOIN public.node n ON n.id = r.id $$;

CREATE OR REPLACE FUNCTION core_release_unlink(ls jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.link l USING (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(ls) x) e
   WHERE l.src = e.src AND l.dst = e.dst AND l.kind = e.kind $$;

CREATE OR REPLACE FUNCTION core_release_link(ls jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE part int[]; hidden uuid;
BEGIN
  IF jsonb_array_length(ls) = 0 THEN RETURN; END IF;
  WITH w AS (SELECT DISTINCT (x->>'dst')::uuid AS dst FROM jsonb_array_elements(ls) x WHERE (x->>'kind')::int = 4 OR (x->>'kind')::int >= 100)
  SELECT w.dst INTO hidden FROM w WHERE w.dst <> ALL (public.core_may_see_any(ARRAY(SELECT w.dst FROM w))) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a link to %: not there, or not yours to see', hidden USING ERRCODE = '42501'; END IF;
  UPDATE public.link l SET until = NULL FROM jsonb_array_elements(ls) x
   WHERE l.src = (x->>'src')::uuid AND l.dst = (x->>'dst')::uuid AND l.kind = (x->>'kind')::smallint AND l.kind IN (2, 3) AND l.until <= now();
  FOREACH part SLICE 1 IN ARRAY ARRAY[[1, 1], [2, 3], [5, 5], [4, 4], [6, 32767]] LOOP
    INSERT INTO public.link (src, dst, kind)
      SELECT e.src, e.dst, e.kind FROM (SELECT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind, min(o) AS o
                                          FROM jsonb_array_elements(ls) WITH ORDINALITY y(x, o) GROUP BY 1, 2, 3) e
       WHERE e.kind BETWEEN part[1] AND part[2] AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = e.src AND l.dst = e.dst AND l.kind = e.kind) ORDER BY e.o;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_release_write(recs public.core_release_record[], plan jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE r record; made record; c bigint;
BEGIN
  FOR r IN SELECT x.*, (p.e->>'id')::uuid AS at FROM jsonb_array_elements(plan) WITH ORDINALITY p(e, n) JOIN unnest(recs) WITH ORDINALITY
             x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) ON x.i = (p.e->>'i')::int + 1
            WHERE p.e->>'state' = 'create' ORDER BY p.n LOOP
    IF r.space IS NULL THEN SELECT * INTO made FROM public.core_node_key(r.key, r.said);
    ELSE SELECT * INTO made FROM public.core_node_space_key(r.space, r.key, r.said); END IF;
    IF NOT made.created OR made.id <> r.at THEN RAISE EXCEPTION 'a record appeared at % meanwhile: look again', r.sent USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since'; END IF;
  END LOOP;
  PERFORM public.core_unend((e->>'id')::uuid, 'apply') FROM jsonb_array_elements(plan) e WHERE (e->>'unend')::boolean;
  UPDATE public.node n SET body = x.said, rev = (e->>'rev')::int + 1
    FROM jsonb_array_elements(plan) e JOIN unnest(recs) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) ON x.i = (e->>'i')::int + 1
   WHERE n.id = x.id AND e->>'state' = 'edit';
  GET DIAGNOSTICS c = ROW_COUNT;
  IF c <> (SELECT count(*) FROM jsonb_array_elements(plan) e WHERE e->>'state' = 'edit') THEN
    RAISE EXCEPTION 'a record to change is gone: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since';
  END IF;
  PERFORM public.core_release_link(public.core_release_adds(plan));
END$$;

CREATE OR REPLACE FUNCTION core_release_adds(plan jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(z.l ORDER BY z.o, z.h, z.p), '[]') FROM (
    SELECT jsonb_build_object('src', e->>'id', 'dst', l->>'dst', 'kind', l->'kind') AS l, o, 0 AS h, p
      FROM jsonb_array_elements(plan) WITH ORDINALITY i(e, o), jsonb_array_elements(e->'links') WITH ORDINALITY x(l, p)
    UNION ALL SELECT jsonb_build_object('src', g->>'holder', 'dst', e->>'id', 'kind', g->'kind'), o, 1, p
      FROM jsonb_array_elements(plan) WITH ORDINALITY i(e, o), jsonb_array_elements(e->'grants') WITH ORDINALITY x(g, p)) z $$;

CREATE OR REPLACE FUNCTION core_release_say(n uuid, body jsonb, source text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT (public.core_may_see(n) AND public.core_may_change(n)) THEN
    RAISE EXCEPTION 'caller % may not write on node %', public.core_caller(), n USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (n, body, source);
END$$;

CREATE OR REPLACE FUNCTION core_release_ready(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.core_release_record; i int; old text; ob jsonb; moved jsonb; was jsonb; st uuid; landed boolean; made text[];
BEGIN
  SELECT x.id INTO st FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup';
  landed := EXISTS (SELECT 1 FROM public.landed l WHERE l.setup = st AND l.scope = '00000000-0000-0000-0000-000000000001');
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

CREATE OR REPLACE FUNCTION core_release_dropped(me uuid, pkg text, ver text, release jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  o AS (SELECT i.r, public.core_release_body(me, 'release:' || i.r) AS b FROM i WHERE i.r IS NOT NULL AND i.r <> pkg || '@' || ver OR release IS NULL),
  gone AS (
    SELECT public.core_release_at(me, m->>0, NULL) AS src, public.core_release_at(me, m->>1, NULL) AS dst, 1 AS kind
      FROM o, jsonb_array_elements(CASE WHEN jsonb_typeof(o.b->'members') = 'array' THEN o.b->'members' ELSE '[]' END) m
     WHERE NOT coalesce(release->'members' @> jsonb_build_array(m), false)
    UNION ALL SELECT '00000000-0000-0000-0000-000000000001', public.core_release_at(me, p, NULL), 2
      FROM o, jsonb_array_elements_text(CASE WHEN jsonb_typeof(o.b->'public') = 'array' THEN o.b->'public' ELSE '[]' END) p
     WHERE NOT coalesce(release->'public' ? p, false)
    UNION ALL SELECT '00000000-0000-0000-0000-000000000001', public.core_release_key(me, 'release:' || o.r), 2 FROM o
     WHERE release IS NOT NULL AND 'release:' || o.r IS DISTINCT FROM release->>'base')
  SELECT coalesce(jsonb_agg(to_jsonb(g) ORDER BY g.kind, g.dst, g.src), '[]') FROM gone g JOIN public.link l ON l.src = g.src AND l.dst = g.dst AND l.kind = g.kind AND l.until IS NULL $$;

CREATE OR REPLACE FUNCTION core_release_kept(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b->>'kind' = 'Automation' AND (EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = 6)
    OR EXISTS (SELECT 1 FROM jsonb_path_query(b, 'lax $.steps[*].action') a WHERE a IN ('"snapshot"', '"put_copies"'))
    OR EXISTS (SELECT 1 FROM jsonb_path_query(b, 'lax $.on_fail[*].action') a WHERE a IN ('"snapshot"', '"put_copies"'))) $$;

CREATE OR REPLACE FUNCTION core_release_may_end(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key', 'key.alias') AND f.body->>'key' IS NOT NULL)
     AND NOT public.core_release_kept(n, b) $$;

CREATE OR REPLACE FUNCTION core_release_retired(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  c AS (SELECT n.id, k AS key, 'retired by release:' || pkg || '@' || ver AS says
          FROM i, jsonb_array_elements_text(coalesce(public.core_release_body(me, 'release:' || i.r)->'contributions', '[]')) k JOIN public.node n ON n.id = public.core_release_key(me, k)
         WHERE k LIKE 'contribution:%' AND public.b2_json(n.body)->>'kind' = 'Contribution' AND public.b2_json(n.body)->>'package' = pkg AND public.core_apply_operator(n.by)
        UNION ALL SELECT n.id, NULL, 'replaced by release:' || pkg || '@' || ver || ': a copy in worker:automations'
          FROM public.link l JOIN public.node n ON n.id = l.src
         WHERE l.dst = public.core_release_key(me, 'worker:automations') AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.src = l.src AND o.kind = 5 AND o.dst <> l.dst)
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'name' = public.b2_json(n.body)->>'name')
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'run_as' = public.b2_json(n.body)->>'run_as')
           AND public.b2_json(n.body)->>'kind' = 'Automation' AND NOT public.core_release_kept(n.id, public.b2_json(n.body)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', c.id, 'key', c.key, 'says', c.says) ORDER BY c.id), '[]') FROM c
   WHERE public.core_may_see(c.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = c.id) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c.id) $$;

CREATE OR REPLACE FUNCTION core_release_marks(recs public.core_release_record[], fit jsonb, rname text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH s AS (SELECT l.code FROM public.core_link_names() l WHERE l.name = 'Supersedes'),
  x AS MATERIALIZED (SELECT n.id, public.core_release_stage(n.id) AS stage FROM (SELECT DISTINCT r.body->>'name' AS kind FROM unnest(recs) r WHERE r.body->>'kind' = 'Type') t
                      JOIN public.record_head h ON h.kind = t.kind JOIN public.node n ON n.id = h.node
                      WHERE public.core_may_see(n.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)),
  m AS (
    SELECT (w->>'id')::uuid AS id, 'substrate' AS stage, (SELECT jsonb_agg(left(y, 300)) FROM jsonb_array_elements_text(w->'why') y) AS why,
           format('install: %s does not fit %s', f->>'kind', rname) AS source FROM jsonb_array_elements(fit) f, jsonb_array_elements(f->'misfits') w
    UNION ALL SELECT x.id, 'elaborated', (SELECT jsonb_agg('superseded by ' || q.src) FROM (SELECT l.src FROM public.link l, s WHERE l.dst = x.id AND l.kind = s.code
                      AND public.core_may_see(l.src) AND public.core_release_stage(l.src) IS NULL ORDER BY l.src LIMIT 5) q), 'install: rebuilt, ' || rname FROM x WHERE x.stage = 'substrate'
    UNION ALL SELECT x.id, 'marked for deletion', '["nothing links to it but what superseded it"]', 'install: unread, ' || rname FROM x
     WHERE x.stage = 'elaborated' AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = x.id AND l.kind >= 100
                                                     AND NOT EXISTS (SELECT 1 FROM public.link y, s WHERE y.dst = x.id AND y.src = l.src AND y.kind = s.code)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'stage', m.stage, 'why', m.why, 'source', m.source) ORDER BY m.id), '[]') FROM m WHERE m.why IS NOT NULL $$;

CREATE OR REPLACE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE st public.core_release_record; own public.core_release_record[]; rel jsonb; rname text; d jsonb := '{}'; f jsonb; ended jsonb := '[]'; moved jsonb := '[]'; marks jsonb; again jsonb := '[]'; bad jsonb;
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  SELECT r.* INTO st FROM unnest(recs) r WHERE r.body->>'kind' = 'Setup';
  SELECT r.body INTO rel FROM unnest(recs) r WHERE r.body->>'kind' = 'PackageRelease';
  rname := pkg || '@' || ver;
  own := public.core_release_own(recs);
  IF st.id IS NOT NULL THEN
    d := public.core_apply_diff(st.body->>'name', (SELECT jsonb_agg(jsonb_build_object('key', r.key, 'space', r.space, 'body', r.body, 'links', r.links, 'grants', r.grants) ORDER BY i)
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
    SELECT coalesce(jsonb_agg(jsonb_build_object('src', everyone, 'dst', n.id, 'kind', 2)), '[]') INTO again FROM public.node n
     WHERE n.id = public.core_release_key(me, rel->>'base') AND rel->>'base' LIKE 'release:%'
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = everyone AND l.dst = n.id AND l.kind = 2 AND l.until IS NULL);
  END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]') INTO f FROM public.core_release_fit(recs) x;
  marks := public.core_release_marks(recs, f, rname);
  RETURN jsonb_build_object('ways', '[]'::jsonb, 'plan', coalesce(d->'items', '[]'), 'base', d->'base', 'landing', coalesce(d->'landing', 'false'), 'setup', d->'setup', 'ended', ended, 'moved', moved,
    'beside', public.core_release_beside(public.core_release_rest(recs)), 'dropped', CASE WHEN rel IS NULL THEN '[]' ELSE public.core_release_dropped(me, pkg, ver, rel) END, 'again', again, 'fit', f, 'marks', marks,
    'held', (SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'what', 'misfits', 'name', m->>'id', 'why', format('%s does not fit (%s), and only who made it may take back the rights on it', m->>'id', m#>>'{why,0}')) ORDER BY m->>'id'), '[]')
               FROM jsonb_array_elements(marks) m WHERE NOT public.core_may_change((m->>'id')::uuid) OR (m->>'stage' = 'substrate' AND EXISTS (
                 SELECT 1 FROM public.link l JOIN public.core_creator c ON c.node = l.dst AND c.holder <> me WHERE l.dst = (m->>'id')::uuid AND l.kind = 3 AND l.src <> me AND c.holder IN (l.src, l.by)))),
    'taken', (SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 3) ORDER BY l.dst, l.src), '[]') FROM jsonb_array_elements(marks) m JOIN public.link l ON l.dst = (m->>'id')::uuid AND l.kind = 3
                WHERE m->>'stage' = 'substrate' AND l.src <> me));
END$$;

CREATE OR REPLACE FUNCTION core_release_own(recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(r ORDER BY (r.body->>'kind' = 'Setup') DESC, r.o), '{}') FROM unnest(recs) r
   WHERE EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup') AND r.body->>'kind' IS DISTINCT FROM 'Installed' AND r.body->>'kind' IS DISTINCT FROM 'PackageRelease' $$;

CREATE OR REPLACE FUNCTION core_release_rest(recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(r ORDER BY r.o), '{}') FROM unnest(recs) r
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup') $$;

CREATE OR REPLACE FUNCTION core_release_leaves_with(me uuid, pkg text, ver text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH l AS (SELECT ld.*, n.by AS writer, n.at AS written, public.b2_json(n.body) AS b FROM public.landed ld JOIN public.node n ON n.id = ld.setup
              WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = pkg AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)),
  o AS (SELECT f.src AS id, 1 AS o FROM l JOIN public.link f ON f.dst = l.setup AND f.kind = 5
        UNION SELECT public.core_key_id_of(l.by, k), 1 FROM l, unnest(public.core_apply_owns(l.b)) k WHERE l.written <= l.at AND public.core_apply_operator(l.writer)
        UNION SELECT l.setup, 2 FROM l
        UNION SELECT n.id, 3 FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg)) AND public.b2_json(n.body)->>'kind' = 'Installed'),
  e AS (SELECT o.*, public.b2_json(n.body)->>'kind' AS kind, (SELECT f.body->>'key' FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) AS key
          FROM o JOIN public.node n ON n.id = o.id WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)
           AND (o.o > 1 OR public.core_release_may_end(n.id, public.b2_json(n.body)))
           -- another package holds it too: it stays
           AND NOT EXISTS (SELECT 1 FROM public.link x JOIN public.landed y ON y.setup = x.dst AND y.scope = '00000000-0000-0000-0000-000000000001' WHERE x.src = o.id AND x.kind = 5 AND y.name <> pkg))
  SELECT jsonb_build_object('ways', '[]'::jsonb, 'plan', '[]'::jsonb, 'base', (SELECT jsonb_build_object('setup', l.setup, 'version', l.version) FROM l), 'landing', false, 'moved', '[]'::jsonb,
    'ended', coalesce((SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e.id, 'key', e.key, 'says', CASE WHEN e.kind IN ('Automation', 'Contribution') THEN 'retired with ' || pkg || ' ' || ver END))
                                        ORDER BY e.o, e.id) FROM e), '[]'),
    'beside', '[]'::jsonb, 'dropped', public.core_release_dropped(me, pkg, ver, NULL), 'again', '[]'::jsonb, 'fit', '[]'::jsonb, 'marks', '[]'::jsonb, 'taken', '[]'::jsonb) $$;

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
  IF (p->>'landing')::boolean THEN
    INSERT INTO public.link (src, dst, kind) VALUES ('00000000-0000-0000-0000-000000000001', (p->>'setup')::uuid, 110);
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

CREATE OR REPLACE FUNCTION core_release_waiting(recs public.core_release_record[], ids uuid[], rels int[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH at AS (SELECT e.id, min(e.rel) AS rel FROM unnest(ids, rels) e(id, rel) GROUP BY e.id),
  later AS MATERIALIZED (SELECT at.id::text AS id FROM at WHERE at.rel > (SELECT min(r.rel) FROM unnest(recs) r) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = at.id))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', w.id, 'key', w.sent, 'links', w.ls, 'grants', w.gs) ORDER BY w.o), '[]') FROM (
    SELECT r.id, r.sent, r.o, (SELECT coalesce(jsonb_agg(l), '[]') FROM jsonb_array_elements(r.links) l WHERE l->>'dst' IN (SELECT id FROM later)) AS ls,
           (SELECT coalesce(jsonb_agg(g), '[]') FROM jsonb_array_elements(r.grants) g WHERE g->>'holder' IN (SELECT id FROM later)) AS gs
      FROM unnest(recs) r WHERE EXISTS (SELECT 1 FROM later)) w WHERE w.ls <> '[]' OR w.gs <> '[]' $$;

CREATE OR REPLACE FUNCTION core_release_until_then(recs public.core_release_record[], waits jsonb) RETURNS public.core_release_record[] LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE i int; w jsonb;
BEGIN
  IF waits = '[]' THEN RETURN recs; END IF;
  FOR i IN 1 .. cardinality(recs) LOOP
    SELECT x INTO w FROM jsonb_array_elements(waits) x WHERE x->>'id' = recs[i].id::text;
    CONTINUE WHEN NOT FOUND;
    recs[i].links := (SELECT coalesce(jsonb_agg(l ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].links) WITH ORDINALITY x(l, o) WHERE NOT w->'links' @> jsonb_build_array(l));
    recs[i].grants := (SELECT coalesce(jsonb_agg(g ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].grants) WITH ORDINALITY x(g, o) WHERE NOT w->'grants' @> jsonb_build_array(g));
  END LOOP;
  RETURN recs;
END$$;

CREATE OR REPLACE FUNCTION core_release_access(me uuid, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH i AS MATERIALIZED (SELECT e FROM jsonb_array_elements((p->'plan') || (p->'beside')) e),
  plain AS MATERIALIZED (SELECT (e->>'id')::uuid AS id FROM i WHERE e->>'state' = 'create' AND e->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool', 'Installed', 'PackageRelease')),
  adds AS (SELECT public.core_release_adds((p->'plan') || (p->'beside')) || (p->'again')
               || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.space, 'dst', r.id, 'kind', 3)) FROM unnest(recs) r JOIN i ON i.e->>'id' = r.id::text WHERE r.space IS NOT NULL AND i.e->>'state' = 'create'), '[]') AS l),
  m AS (SELECT * FROM adds, public.core_access_moves(adds.l, (p->'moved') || (p->'dropped') || (p->'taken')))
  SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'may', x.may, 'moves', x.moves) ORDER BY m.record, m.who, x.may), '[]')
    FROM m CROSS JOIN LATERAL (SELECT array_position(ARRAY['nothing', 'member', 'see', 'change'], m.was) AS w, array_position(ARRAY['nothing', 'member', 'see', 'change'], m.now) AS n) k
    CROSS JOIN LATERAL (SELECT CASE WHEN k.n > k.w THEN m.now ELSE m.was END AS may, CASE WHEN k.n > k.w THEN 'gains' ELSE 'loses' END AS moves) x
   WHERE m.who <> me AND NOT (m.record IN (SELECT plain.id FROM plain) AND ((m.who = '00000000-0000-0000-0000-000000000001' AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))) $$;

CREATE OR REPLACE FUNCTION core_release_uncounted(fit jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(f - 'records' ORDER BY o), '[]') FROM jsonb_array_elements(fit) WITH ORDINALITY x(f, o) $$;

CREATE OR REPLACE FUNCTION core_release_changes(pkg text, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'key', z.key, 'change', z.change) ORDER BY z.o, z.n), '[]') FROM (
    SELECT r.sent AS key, CASE WHEN e->>'state' = 'create' OR (e->>'unend')::boolean THEN 'new' ELSE 'changed' END AS change, 0 AS o, r.o AS n
      FROM jsonb_array_elements((p->'plan') || (p->'beside')) e JOIN unnest(recs) r ON r.id::text = e->>'id'
     WHERE e->>'state' <> 'same' OR (e->>'unend')::boolean OR e->'links' <> '[]' OR e->'grants' <> '[]'
    UNION ALL SELECT coalesce(e->>'key', e->>'id'), 'gone', 1, n FROM jsonb_array_elements(p->'ended') WITH ORDINALITY x(e, n)) z $$;

CREATE OR REPLACE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one at a time for each package, before any other lock; then one at a time for the names that are the whole brain's
  FOR mgr IN SELECT e->>'package' FROM jsonb_array_elements(heads) e ORDER BY 1 LOOP
    PERFORM pg_advisory_xact_lock(20261217, hashtext('apply:' || mgr));
  END LOOP;
  PERFORM pg_advisory_xact_lock(20261217, hashtext('apply'));
  every := public.core_release_read(me, releases);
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
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks') WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      deeper := deeper || jsonb_build_object('plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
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
                                           UNION SELECT 'misfits' WHERE jsonb_array_length(marked) > 0) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

CREATE OR REPLACE FUNCTION core_statistics() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.oid::regclass::text FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relowner = 'core_owner'::regrole
              AND pg_relation_size(c.oid) > 2 * 8192::bigint * greatest(c.relpages, 25) ORDER BY 1 LOOP
    EXECUTE format('ANALYZE (SKIP_LOCKED) %s', t);
  END LOOP;
END$$;

CREATE VIEW prepared AS
  SELECT 'closure'::text AS name, 'who is in which group, and what is filed in what, at any depth'::text AS says, true AS complete
  UNION ALL SELECT 'node_end', 'which records are ended', true
  UNION ALL SELECT 'node_head', 'one short line for each record: its kind, size and time', public.core_heads_filled()
  UNION ALL SELECT 'cgrant', 'which collections a holder has a right to', true
  UNION ALL SELECT 'search_idx', 'which records hold a word', EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done)
  UNION ALL SELECT 'sort_entry', 'the fields a kind is sorted and bounded by', NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE NOT f.done)
  UNION ALL SELECT 'queue_open', 'the work that is not finished', true;
REVOKE ALL ON prepared FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_may_see(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN 2 AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- an ended caller may nothing
    END$$;
CREATE OR REPLACE FUNCTION core_may_change(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN 3 AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- an ended caller may nothing
    END$$;
GRANT EXECUTE ON FUNCTION core_write_locks(jsonb, boolean), core_apply(json, text, boolean, text[]), core_apply_access(text, jsonb), core_act(jsonb), core_context(),
  core_may(text, uuid, uuid, integer, timestamptz), core_claim_in_order(uuid, integer), core_erase_hooks(), core_renew(uuid, uuid, integer) TO core_app;

CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault: live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
END$$;

CREATE INDEX fact_made ON fact (node) WHERE source = 'core' AND body->>'op' = 'node.create';
CREATE TRIGGER link_rec_i__t AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rec');

-- these write the core's own source, so they belong to core_rec (records/writers.sql)
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION core_end_rec(n uuid, op text, b jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF op NOT IN ('node.end', 'node.unend') THEN RAISE EXCEPTION 'not an end record' USING ERRCODE = '22023'; END IF;
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (records/history.sql)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', op) || b, 'core');
  RETURN r;
END$$;
CREATE OR REPLACE FUNCTION core_lapse_rec(s uuid, d uuid, k smallint, u timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true);
BEGIN   -- the same two half-facts link_rec writes (records/history.sql), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$$;
CREATE OR REPLACE FUNCTION core_lost_rec(n uuid, owner uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (records/history.sql)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', 'owner.lost', 'owner', owner), 'core');
  RETURN r;
END$$;
CREATE OR REPLACE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
GRANT EXECUTE ON FUNCTION link_rec() TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;

-- the history of links is written once per statement
SET ROLE core_owner;
CREATE TRIGGER link_rec_i AFTER INSERT ON link REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_u AFTER UPDATE ON link REFERENCING OLD TABLE AS gone NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();

-- link_rights decides now what these decided, and link_rec_i, link_rec_d and link_rec_u write the history: the old ones stay by name, for the
-- way back, and never fire (steps/leftovers). Whoever runs the step holds link alone before it begins, and until it ends, so nobody writes a
-- link between the two; and each is switched off only after what takes its place is there
CREATE OR REPLACE TRIGGER link_public BEFORE INSERT OR UPDATE ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION link_public();
CREATE OR REPLACE TRIGGER link_public__t BEFORE INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION core_timing_probe('trg_link_public');
CREATE OR REPLACE TRIGGER link_no_group_in BEFORE INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION link_no_group_in();
CREATE OR REPLACE TRIGGER link_no_group_in__t BEFORE INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION core_timing_probe('trg_link_no_group_in');
CREATE OR REPLACE TRIGGER link_rights_life BEFORE INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION link_life_add();
CREATE OR REPLACE TRIGGER link_rights_life__t BEFORE INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION core_timing_probe('trg_link_rights_life');
CREATE OR REPLACE TRIGGER link_rec AFTER INSERT OR UPDATE OR DELETE ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION link_rec();
CREATE OR REPLACE TRIGGER link_rec__t AFTER INSERT ON link FOR EACH ROW WHEN (false) EXECUTE FUNCTION core_timing_probe('trg_link_rec');
RESET ROLE;
