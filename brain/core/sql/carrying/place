-- The worker's place in a carried base: run once by the carry (sql/carry, step 3), as the owner, with the door shut, on the new base after
-- the rows are copied. Nothing of it stays in the core: the function is the session's own.
SET ROLE core_owner;
-- Positions go with the facts, so a worker's place that is a position stands as it is. A worker that read by transactions kept its place
-- as a transaction and the last fact read of it: every transaction below lo was read whole, and lo up to the fact `after`. Such a place is
-- turned into a position once, by the carry, as the owner, with the door shut: the place is the position just below the first fact not
-- read; the stream's rows above it are given again, the facts not read in the order (transaction, id) and none that was read, so the worker
-- goes on from where it stood, nothing skipped, nothing twice. It reads no more than the stream holds: a fact older than the term went with
-- its piece, as for any worker stopped that long. The place is where the worker kept it: in run_kept, or, in a base that kept it as
-- a fact, its newest stream_place fact (the worker's own, else the operator's from before the worker had an identity). One that reads as
-- neither is refused, and so is none at all while the base holds facts: a carried worker never begins from now. The worker is the node at
-- the operator's key core:worker, for core_worker_id is made again only after this step. A fact the older base gave no position is given
-- one here when it was not read. The place is written where the worker reads it, run_kept. -> the worker's place as a position.
CREATE FUNCTION pg_temp.stream_place() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE worker uuid := coalesce(public.core_worker(), public.core_key_id_of(public.core_operator(), 'core:worker'));
        node uuid; body jsonb; lo xid8; after bigint; place bigint;
BEGIN
  SELECT k.node, k.body INTO node, body FROM public.run_kept k WHERE k.slot = 'stream_place' AND k.by = worker ORDER BY k.id DESC LIMIT 1;
  IF node IS NULL THEN
    SELECT f.node, f.body INTO node, body FROM public.fact f
     WHERE f.source = 'worker' AND f.by IN (worker, public.core_operator()) AND f.body->>'kind' = 'stream_place'
     ORDER BY f.by = worker DESC, f.id DESC LIMIT 1;
  END IF;
  IF node IS NULL AND NOT EXISTS (SELECT 1 FROM public.fact) THEN RETURN public.core_change_mark(); END IF;   -- nothing was ever written
  IF node IS NULL THEN
    RAISE EXCEPTION 'the worker kept no place, so where it stood cannot be told' USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(body->'pos') = 'number' THEN place := (body->>'pos')::bigint;
  ELSIF coalesce(body->>'lo' ~ '^[0-9]{1,20}$', false) AND coalesce(body->>'after', '0') ~ '^[0-9]{1,19}$' THEN
    lo := (body->>'lo')::xid8; after := coalesce(body->>'after', '0')::bigint;
    PERFORM pg_advisory_xact_lock(7120);                 -- no pass of the sequencer meanwhile
    CREATE TEMP TABLE change_again ON COMMIT DROP AS     -- the facts not read, with their position where the older base gave one
      SELECT c.pos, f.id, f.node, coalesce(c.day, (now() AT TIME ZONE 'UTC')::date) AS day, f.tx
        FROM public.fact f LEFT JOIN public.change c ON c.node = f.node AND c.id = f.id WHERE (f.tx, f.id) > (lo, after);
    place := coalesce((SELECT min(a.pos) - 1 FROM pg_temp.change_again a), public.core_change_mark());
    DELETE FROM public.change c WHERE c.pos > place;
    DELETE FROM public.change_in i USING public.fact f WHERE f.node = i.node AND f.id = i.id AND (f.tx, f.id) <= (lo, after);   -- read already
    INSERT INTO public.change (pos, id, node, day)
      SELECT nextval('public.change_pos'), a.id, a.node, a.day FROM (SELECT * FROM pg_temp.change_again ORDER BY tx, id) a;
    DROP TABLE pg_temp.change_again;
    UPDATE public.change_top SET pos = greatest(pos, (SELECT coalesce(max(c.pos), 0) FROM public.change c)), at = now();
  ELSE
    RAISE EXCEPTION 'the worker kept no place that reads as one: neither pos nor lo and after are numbers' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.run_kept AS k (node, slot, id, body, by, at, since)
  VALUES (node, 'stream_place', nextval('public.fact_id_seq'), jsonb_build_object('kind', 'stream_place', 'pos', place), worker, now(), now())
  ON CONFLICT ON CONSTRAINT run_kept_pkey DO UPDATE SET id = EXCLUDED.id, body = EXCLUDED.body, by = EXCLUDED.by, at = EXCLUDED.at, since = EXCLUDED.since;
  RETURN place;
END$$;
SELECT pg_temp.stream_place();
