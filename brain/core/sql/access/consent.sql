-- The consents that hold now: one row for each consent to join a group that is not used and has not run out, so that a join reads the
-- consents of one person for one group and not all that person ever wrote. The facts stay the truth; this table is made from them.
--   written   a `consent` fact a person writes on their own node, {consent: member, group, until}, until at most 7 days after it
--   used      the `consent-used` fact that the member link it let in writes (access/guard.sql) takes the row away
--   erased    a deleted consent fact takes its row; a deleted consent-used fact gives the row back while its consent is there and unused
--   ran out   the reader leaves rows past their end out; the drain clears them, a few at a time (core_consent_fill_more)
-- Only these functions read it: no policy, no grant to the application.
SET ROLE core_owner;

CREATE TABLE consent_open (
  consent bigint PRIMARY KEY,      -- the consent fact's id
  who     uuid NOT NULL,           -- the person, whose node the fact is on
  joins   text NOT NULL,           -- the group, as the fact names it
  until   timestamptz NOT NULL
);
CREATE INDEX consent_open_of ON consent_open (who, joins, consent);
CREATE INDEX consent_open_until ON consent_open (until);
REVOKE ALL ON consent_open FROM PUBLIC;
ALTER TABLE consent_open ENABLE ROW LEVEL SECURITY;

-- The uses of the last 8 days, so that the fill knows a consent was used without reading the person's facts: the trigger adds each use as it
-- is written, the fill's first walk those written before. Older ones go a few at a time once the fill is done (core_consent_fill_more).
CREATE TABLE consent_used (who uuid NOT NULL, consent bigint NOT NULL, at timestamptz NOT NULL, PRIMARY KEY (who, consent));
CREATE INDEX consent_used_at ON consent_used (at);
REVOKE ALL ON consent_used FROM PUBLIC;
ALTER TABLE consent_used ENABLE ROW LEVEL SECURITY;

-- The fill of a database whose consents are older than the table stands in the setting consent_fill: {since, done, pass, tx, id}, the
-- facts before (tx, id) being those left to walk. It walks twice from the newest back, each time until it passes facts older than a consent
-- can hold: the first walk notes the uses, the second opens the consents that none of them names.
-- A consent lasts 7 days, so the table is whole 8 days after the fill began even if it stopped. A database that gets this table by a step
-- has no such setting: core_consent reads the facts until the first call of the fill makes it and the fill is done. The fill stops while
-- the setting holds stop: true; the 8 days count on.
CREATE FUNCTION core_consents_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT (s.value->>'done')::boolean OR (s.value->>'since')::timestamptz < now() - interval '8 days'
                     FROM public.core_setting s WHERE s.key = 'consent_fill'), false) $$;
INSERT INTO core_setting (key, value) VALUES ('consent_fill', '{"done": true}');   -- a new brain has no consent yet

-- When a consent fact is one a join could use, its end; else NULL. The same test core_consent made of the facts.
CREATE FUNCTION core_consent_until(f public.fact) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.source = 'consent' AND f.by = f.node AND f.body->>'consent' = 'member' AND f.body->>'group' IS NOT NULL
               AND pg_input_is_valid(f.body->>'until', 'timestamptz') AND (f.body->>'until')::timestamptz <= f.at + interval '7 days'
              THEN (f.body->>'until')::timestamptz END $$;

-- The id of the consent a consent-used fact names, when it is written as the id is
CREATE FUNCTION core_consent_named(f public.fact) RETURNS bigint LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.body->>'consent_used' ~ '^(0|[1-9][0-9]{0,17})$' THEN (f.body->>'consent_used')::bigint END $$;

-- Whether the consent `c` of `who` is unused. A use names a consent that was written before it, so it is among the person's facts after
-- it: a consent holds 7 days, so this reads at most 7 days of one person's facts, by the key.
CREATE FUNCTION core_consent_unused(who uuid, c bigint) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = who AND u.id > c AND u.source = 'consent-used' AND u.body->>'consent_used' = c::text) $$;

CREATE FUNCTION consent_open_set() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  IF TG_OP = 'INSERT' AND NEW.source = 'consent' THEN
    u := public.core_consent_until(NEW);
    IF u IS NOT NULL THEN INSERT INTO public.consent_open VALUES (NEW.id, NEW.node, NEW.body->>'group', u) ON CONFLICT DO NOTHING; END IF;
  ELSIF TG_OP = 'INSERT' THEN
    DELETE FROM public.consent_open o WHERE o.consent = public.core_consent_named(NEW) AND o.who = NEW.node;
    INSERT INTO public.consent_used SELECT NEW.node, public.core_consent_named(NEW), NEW.at WHERE public.core_consent_named(NEW) IS NOT NULL ON CONFLICT DO NOTHING;
  ELSIF OLD.source = 'consent' THEN
    DELETE FROM public.consent_open o WHERE o.consent = OLD.id;
  ELSE
    DELETE FROM public.consent_used o WHERE o.who = OLD.node AND o.consent = public.core_consent_named(OLD);
    INSERT INTO public.consent_open
      SELECT f.id, f.node, f.body->>'group', public.core_consent_until(f) FROM public.fact f
       WHERE f.node = OLD.node AND f.id = public.core_consent_named(OLD) AND public.core_consent_until(f) > now()
         AND public.core_consent_unused(f.node, f.id)
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER consent_open_add AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source IN ('consent', 'consent-used')) EXECUTE FUNCTION consent_open_set();
CREATE TRIGGER consent_open_gone AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source IN ('consent', 'consent-used')) EXECUTE FUNCTION consent_open_set();

-- ---- The four that every made table has: what the facts say, where the table differs, how many faults, and the repair
CREATE FUNCTION core_consent_open_rebuilt() RETURNS TABLE (consent bigint, who uuid, joins text, until timestamptz) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body->>'group', public.core_consent_until(f) FROM public.fact f
   WHERE f.source = 'consent' AND public.core_consent_until(f) > now()
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.id > f.id AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text) $$;
CREATE FUNCTION core_consent_open_diff() RETURNS TABLE (consent bigint, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.consent, o.consent), CASE WHEN o.consent IS NULL THEN 'missing' WHEN r.consent IS NULL THEN 'used or no consent' ELSE 'differs' END
    FROM public.core_consent_open_rebuilt() r
    FULL JOIN (SELECT * FROM public.consent_open x WHERE x.until > now()) o ON o.consent = r.consent
   WHERE (o.consent, o.who, o.joins, o.until) IS DISTINCT FROM (r.consent, r.who, r.joins, r.until) $$;
-- A consent the fill has not reached yet is no fault: core_consent reads the facts until the fill is done.
CREATE FUNCTION core_consent_open_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_consent_open_diff() d WHERE d.what <> 'missing' OR public.core_consents_filled() $$;
CREATE FUNCTION core_consent_open_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_consent_open_rb ON COMMIT DROP AS SELECT d.consent FROM public.core_consent_open_diff() d;
  DELETE FROM public.consent_open o USING pg_temp.core_consent_open_rb d WHERE o.consent = d.consent;
  INSERT INTO public.consent_open SELECT r.* FROM public.core_consent_open_rebuilt() r WHERE r.consent IN (SELECT d.consent FROM pg_temp.core_consent_open_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_consent_open_rb;
  DROP TABLE pg_temp.core_consent_open_rb;
  RETURN c;
END$$;

-- ---- The fill: 5,000 facts at a time from the newest back, for about ms milliseconds; the drain calls it on every tick
-- (core_search_drain). The first walk notes every use written before the trigger was there; only then does the second open consents, so a
-- consent used earlier is never open, whatever the order of the two by id. The person of each consent is locked as a join locks it, so one
-- used just then is seen used. Once done, each call clears up to 500 rows that have run out and 500 uses older than 8 days. Returns the
-- rows it wrote, NULL once done.
CREATE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wid bigint; i bigint; old timestamptz; walked boolean;
        who uuid[]; batch public.fact[];
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.consent IN (SELECT x.consent FROM public.consent_open x WHERE x.until <= now() LIMIT 500);
    DELETE FROM public.consent_used u WHERE (u.who, u.consent) IN
      (SELECT x.who, x.consent FROM public.consent_used x WHERE x.at < now() - interval '8 days' LIMIT 500);
    DELETE FROM public.consent_used u WHERE u.at > now() - interval '1 hour'   -- one noted while its person was being erased
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = u.who AND n.body = '{"kind":"Erased"}');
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
