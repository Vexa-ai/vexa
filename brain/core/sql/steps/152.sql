-- What         the consent fill walks the facts by id, not by transaction number: on a database restored from a copy the copy's numbers
--              lie ahead of the new server's, and a walk by them stopped before the consents written since. The fill of schedules'
--              rows keeps its place by automation id and ends past the last one, not at a page with nothing to write
-- Rows         no row is written, changed or deleted: a function is replaced
-- Access       nobody gains or loses a right to a record
-- Way back     the image before on this database: its function finds no transaction number in the fill's place and walks again from the newest; the
--              schedules' fill of before starts from the first automation again and writes nothing twice
-- from_sql: f499bbcb7ac2ec50
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wid bigint; i bigint; old timestamptz; walked boolean;
        who uuid[]; batch public.fact[];
BEGIN
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.consent IN (SELECT x.consent FROM public.consent_open x WHERE x.until <= now() LIMIT 500);
    DELETE FROM public.consent_used u WHERE (u.who, u.consent) IN
      (SELECT x.who, x.consent FROM public.consent_used x WHERE x.at < now() - interval '8 days' LIMIT 500);
    RETURN NULL;
  END IF;
  IF coalesce(ms, 0) <= 0 THEN RETURN 0; END IF;
  LOOP
    INSERT INTO public.core_setting (key, value) VALUES ('consent_fill', jsonb_build_object('since', now(), 'done', false)) ON CONFLICT (key) DO NOTHING;
    SELECT s.value INTO v FROM public.core_setting s WHERE s.key = 'consent_fill' FOR UPDATE;
    IF (v->>'stop')::boolean THEN RETURN c; END IF;
    IF public.core_consents_filled() THEN
      UPDATE public.core_setting SET value = '{"done": true}' WHERE key = 'consent_fill'; RETURN NULL;
    END IF;
    wid := (v->>'id')::bigint;   -- by id, not by tx: on a database restored from a copy the copy's tx lie ahead of the new server's
    IF wid IS NULL THEN SELECT f.id + 1 INTO wid FROM public.fact f ORDER BY f.id DESC LIMIT 1; END IF;
    batch := ARRAY(SELECT x FROM public.fact x WHERE x.id < wid ORDER BY x.id DESC LIMIT 5000);
    i := cardinality(batch);
    SELECT array_agg(DISTINCT b.node) FILTER (WHERE public.core_consent_until(b) > now()), max(b.at) INTO who, old FROM unnest(batch) b;
    IF i > 0 THEN wid := batch[i].id; END IF;
    IF coalesce((v->>'pass')::int, 1) = 1 THEN
      INSERT INTO public.consent_used SELECT b.node, public.core_consent_named(b), b.at FROM unnest(batch) b
       WHERE b.source = 'consent-used' AND public.core_consent_named(b) IS NOT NULL ON CONFLICT DO NOTHING;
    ELSE
      PERFORM 1 FROM public.node n WHERE n.id = ANY (who) ORDER BY n.id FOR SHARE OF n;
      WITH made AS (
        INSERT INTO public.consent_open SELECT b.id, b.node, b.body->>'group', public.core_consent_until(b) FROM unnest(batch) b
         WHERE public.core_consent_until(b) > now()
           AND NOT EXISTS (SELECT 1 FROM public.consent_used u WHERE u.who = b.node AND u.consent = b.id)
        ON CONFLICT DO NOTHING RETURNING 1)
      SELECT c + count(*) INTO c FROM made;
    END IF;
    walked := i = 0 OR old < (v->>'since')::timestamptz - interval '8 days';
    UPDATE public.core_setting SET value = CASE
      WHEN NOT walked THEN value || jsonb_build_object('id', wid)
      WHEN coalesce((v->>'pass')::int, 1) = 1 THEN value - 'id' || '{"pass": 2}'
      ELSE '{"done": true}' END WHERE key = 'consent_fill';   -- an ended fill leaves what a new brain has
    IF walked AND coalesce((v->>'pass')::int, 1) = 2 THEN RETURN c; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_run_due_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int; after uuid; last uuid;
BEGIN
  PERFORM public.core_run_worker();
  IF EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'run_due_filled') THEN RETURN NULL; END IF;
  IF coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  SELECT (s.value->>'after')::uuid INTO after FROM public.core_setting s WHERE s.key = 'run_due_fill';
  WITH page AS MATERIALIZED (
    SELECT h.node FROM public.node_head h WHERE h.kind = 'Automation' AND (after IS NULL OR h.node > after) ORDER BY h.node LIMIT least(lim, 1000)),
  made AS (
    INSERT INTO public.run_due (automation, schedule, since)
    SELECT x.id, x.s, x.at FROM (
      SELECT n.id, n.at, public.core_run_schedule(public.b2_json(n.body)->'trigger') AS s
        FROM page p JOIN public.node n ON n.id = p.node WHERE NOT EXISTS (SELECT 1 FROM public.run_due d WHERE d.automation = p.node)) x
     WHERE x.s IS NOT NULL
    ON CONFLICT (automation) DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM made), (SELECT p.node FROM page p ORDER BY p.node DESC LIMIT 1) INTO n, last;
  IF last IS NULL THEN
    DELETE FROM public.core_setting WHERE key = 'run_due_fill';
    INSERT INTO public.core_setting (key, value) VALUES ('run_due_filled', 'true') ON CONFLICT (key) DO NOTHING;
    RETURN NULL;
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('run_due_fill', jsonb_build_object('after', last))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  RETURN n;
END$$;
