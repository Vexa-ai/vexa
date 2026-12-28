-- One write applies once. A receipt is one row of receipt, by caller and request id: the hash of what was sent and the answer. It is
-- work, not history: written in the write's own transaction, read only by its own caller, and let go after answers_keep_days.
SET ROLE core_owner;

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

-- the caller's own receipt for this request id, {ops, answer}, or NULL
CREATE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object('ops', r.ops, 'answer', r.answer) FROM public.receipt r WHERE r.caller = public.core_caller() AND r.request = rid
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

-- What was kept for a caller's requests goes with the caller's node; an erase deletes it itself (erase/erase.sql).
CREATE FUNCTION receipt_erased() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.receipt WHERE caller = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_receipt_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION receipt_erased();

-- Lets go at most lim receipts older than answers_keep_days; how many. With no term it refuses, so nobody misses it. A term is whole days, so a request that still runs, or
-- is sent again, finds its receipt.
CREATE FUNCTION core_receipts_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d int := public.core_keep_days('answers_keep_days'); n int;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'receipts are let go by the worker' USING ERRCODE = '42501';
  END IF;
  IF d IS NULL THEN RAISE EXCEPTION 'answers_keep_days is not set: receipts have no end' USING ERRCODE = '22023'; END IF;
  DELETE FROM public.receipt r WHERE (r.caller, r.request) IN (
    SELECT o.caller, o.request FROM public.receipt o WHERE o.at < now() - make_interval(days => d)
     ORDER BY o.at LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

GRANT INSERT ON receipt TO core_rec;
GRANT EXECUTE ON FUNCTION core_receipt_of(text), core_receipts_end(int) TO core_app;
