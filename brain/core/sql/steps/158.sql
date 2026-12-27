-- What         the answers kept for a resend and the uses of a limit leave the history: a kept answer is a row of receipt, a use is on
--              its counter alone, a day's counter keeps its limit on itself; both are let go after a term that is unset at first
-- Rows         none is written, changed or deleted: two tables are new and empty, receipt and receipt_fill. The answers kept as facts
--              stay and are still read; the fill, run by the worker, makes its own row on its first call and copies them into receipt in
--              batches
-- Access       nobody sees more or less. A kept answer is read by its own caller only, as before; the tables have no policy and no right
--              for the application. A use of a limit asks the change right on the node before it reads the counter, as its fact did
-- Leaves       the views meter_rebuilt and meter_diff: nothing reads them, and what they compare is no longer written
-- Way back     the program of step 157 runs on this database: it calls the same functions, so it keeps and finds answers in receipt and
--              counts uses on the counters. To have the functions of step 157 back too, 158.undo.sql first writes every kept answer back as
--              the fact step 157 reads
-- from_sql: d982f064b3fff58b
-- compat_min: 56
SET ROLE core_owner;

-- ---- Kept answers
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

CREATE OR REPLACE FUNCTION core_receipt_fact(caller uuid, rid text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body - 'kind' - 'request' FROM public.fact f
   WHERE f.node = caller AND f.by = caller AND f.source = 'core' AND f.body->>'kind' = 'receipt'
     AND (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END) = rid
$$;

CREATE OR REPLACE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT jsonb_build_object('ops', r.ops, 'answer', r.answer) FROM public.receipt r
                    WHERE r.caller = public.core_caller() AND r.request = rid),
                  public.core_receipt_fact(public.core_caller(), rid))
$$;

CREATE OR REPLACE FUNCTION receipt_erased() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.receipt WHERE caller = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_receipt_erased AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (NEW.body = '{"kind":"Erased"}' AND OLD.body IS DISTINCT FROM NEW.body) EXECUTE FUNCTION receipt_erased();
CREATE TRIGGER node_receipt_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION receipt_erased();

CREATE OR REPLACE FUNCTION core_receipts_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_receipt_rebuilt() RETURNS TABLE (caller uuid, request text, ops text, answer jsonb, at timestamptz) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node, f.body->>'request', f.body->>'ops', f.body->'answer', f.at FROM public.fact f
   WHERE f.body->>'kind' = 'receipt' AND f.source = 'core' AND f.by = f.node
$$;

CREATE OR REPLACE FUNCTION core_receipt_diff() RETURNS TABLE (caller uuid, request text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT b.caller, b.request, CASE WHEN r.caller IS NULL THEN 'missing' ELSE 'differs' END
    FROM public.core_receipt_rebuilt() b LEFT JOIN public.receipt r ON r.caller = b.caller AND r.request = b.request
   WHERE r.caller IS NULL AND NOT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'answers_keep_days' AND jsonb_typeof(s.value) = 'number'
                                            AND b.at < now() - make_interval(days => (s.value #>> '{}')::int))
      OR r.caller IS NOT NULL AND (r.ops, r.answer, r.at) IS DISTINCT FROM (b.ops, b.answer, b.at)
$$;

CREATE OR REPLACE FUNCTION core_receipt_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_receipt_diff() d
   WHERE d.what <> 'missing' OR EXISTS (SELECT 1 FROM public.receipt_fill f WHERE f.done) $$;

CREATE OR REPLACE FUNCTION core_receipt_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_receipt_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

-- core_receipt belongs to core_rec (records/writers.sql): it is replaced as its owner
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION core_receipt(rid text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF me IS NULL THEN RAISE EXCEPTION 'a receipt is kept for a caller' USING ERRCODE = '42501'; END IF;
  IF rid IS NULL OR rid !~ '^[A-Za-z0-9._:-]{8,128}$' OR ops IS NULL OR ops !~ '^[0-9a-f]{64}$' OR jsonb_typeof(answer) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'a receipt names a request id, the hash of what was sent and the answer' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.receipt (caller, request, ops, answer) VALUES (me, rid, ops, answer);
END$$;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
SET ROLE core_owner;

GRANT EXECUTE ON FUNCTION core_receipts_end(int), core_receipt_fill_more(numeric) TO core_app;

-- ---- Uses of a limit
CREATE OR REPLACE FUNCTION core_meter_day(key text) RETURNS date LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF key !~ '[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN RETURN NULL; END IF;
  RETURN right(key, 10)::date;
EXCEPTION WHEN datetime_field_overflow OR invalid_datetime_format THEN RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_meter_add(node uuid, key text, a bigint) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE u bigint; l bigint;
BEGIN
  UPDATE public.meter m SET used = m.used + a WHERE m.node = core_meter_add.node AND m.key = core_meter_add.key AND m.used + a <= m.lim;
  IF FOUND THEN RETURN; END IF;
  SELECT m.used, m.lim INTO u, l FROM public.meter m WHERE m.node = core_meter_add.node AND m.key = core_meter_add.key;
  IF NOT FOUND THEN RAISE EXCEPTION 'no limit declared for meter %', key USING ERRCODE = 'VX002'; END IF;
  RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
END$$;

CREATE OR REPLACE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' AND public.core_meter_day(k) IS NULL THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF NOT NEW.body ? 'limit' AND a IS NULL THEN RETURN NEW; END IF;
  IF NOT public.core_may_change(NEW.node) THEN RAISE EXCEPTION 'no change right on the node' USING ERRCODE = '42501'; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
  ELSE
    PERFORM public.core_meter_add(NEW.node, k, a);
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  INSERT INTO public.meter AS m (node, key, lim) VALUES (core_cap_charge.node, key, cap)
    ON CONFLICT ON CONSTRAINT meter_pkey DO UPDATE SET lim = EXCLUDED.lim WHERE m.lim <> EXCLUDED.lim;
  PERFORM public.core_meter_add(core_cap_charge.node, key, 1);
END$$;

CREATE OR REPLACE FUNCTION core_meters_end(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; n int;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'counters are let go by the worker' USING ERRCODE = '42501';
  END IF;
  SELECT s.value INTO d FROM public.core_setting s WHERE s.key = 'meters_keep_days';
  IF d IS NULL OR jsonb_typeof(d) <> 'number' THEN RETURN 0; END IF;
  DELETE FROM public.meter m WHERE (m.node, m.key) IN (
    SELECT o.node, o.key FROM public.meter o
     WHERE public.core_meter_day(o.key) < current_date - (d #>> '{}')::int
     LIMIT least(greatest(coalesce(most, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- meter_rebuilt and meter_diff are left (leftovers): they compare the counter with use facts that are no longer written
CREATE VIEW meter_limit_diff AS
  SELECT m.node, m.key, m.lim, d.lim AS declared FROM public.meter m
    CROSS JOIN LATERAL (SELECT (f.body->>'limit')::bigint AS lim FROM public.fact f
                         WHERE f.node = m.node AND f.body->>'meter' = m.key AND f.body ? 'limit' ORDER BY f.id DESC LIMIT 1) d
   WHERE public.core_meter_day(m.key) IS NULL AND d.lim IS DISTINCT FROM m.lim;

GRANT EXECUTE ON FUNCTION core_meters_end(int) TO core_app;

-- ---- The two terms
CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('answers_keep_days', 'null'::jsonb),
    ('meters_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('one_setup', 'true'::jsonb),
    ('fills_on', 'false'::jsonb),
    ('lists_fill_on', 'true'::jsonb) $$;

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
  ELSIF k IN ('runs_keep_days', 'answers_keep_days', 'meters_keep_days') THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$') THEN
      RAISE EXCEPTION '% is a whole number of days from 1 to 9999, or null', k USING ERRCODE = '22023';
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
  ELSIF k = 'fills_on' THEN                           -- the fills take room beside the old tables: whoever runs the database decides
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'fills_on is true or false' USING ERRCODE = '22023'; END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'fills_on is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSIF k = 'lists_fill_on' THEN                      -- the one fill fills_on does not hold: its own stop
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'lists_fill_on is true or false' USING ERRCODE = '22023'; END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'lists_fill_on is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;
