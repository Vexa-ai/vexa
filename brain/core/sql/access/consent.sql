-- The consents that hold now: one row for each consent to join a group that is not used and has not run out, so that a join reads the
-- consents of one person for one group and not all that person ever wrote. The facts stay the truth; this table is made from them.
--   written   a `consent` fact a person writes on their own node, {consent: member, group, until}, until at most 7 days after it
--   used      the `consent-used` fact that the member link it let in writes (access/guard.sql) takes the row away
--   erased    a deleted consent fact takes its row; a deleted consent-used fact gives the row back while its consent is there and unused
--   ran out   the reader leaves rows past their end out; they go with the other terms (core_consents_end)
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

-- The uses of the last 8 days, so that a consent is known used without reading the person's facts: the trigger adds each use as it is
-- written. Older ones go with the other terms (core_consents_end).
CREATE TABLE consent_used (who uuid NOT NULL, consent bigint NOT NULL, at timestamptz NOT NULL, PRIMARY KEY (who, consent));
CREATE INDEX consent_used_at ON consent_used (at);
REVOKE ALL ON consent_used FROM PUBLIC;
ALTER TABLE consent_used ENABLE ROW LEVEL SECURITY;


-- When a consent fact is one a join could use, its end; else NULL.
CREATE FUNCTION core_consent_until(f public.fact) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.source = 'consent' AND f.by = f.node AND f.body->>'consent' = 'member' AND f.body->>'group' IS NOT NULL
               AND pg_input_is_valid(f.body->>'until', 'timestamptz') AND (f.body->>'until')::timestamptz <= f.at + interval '7 days'
              THEN (f.body->>'until')::timestamptz END $$;

-- The id of the consent a consent-used fact names, when it is written as the id is
CREATE FUNCTION core_consent_named(f public.fact) RETURNS bigint LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.body->>'consent_used' ~ '^(0|[1-9][0-9]{0,17})$' THEN (f.body->>'consent_used')::bigint END $$;

-- Whether the consent `c` of `who` is unused: no use of it in consent_used. A consent holds at most 7 days and its use comes within them,
-- while consent_used keeps 8 days of uses, so a consent that still holds has its use there, if it has one. One row, by the key.
CREATE FUNCTION core_consent_unused(who uuid, c bigint) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT NOT EXISTS (SELECT 1 FROM public.consent_used u WHERE u.who = $1 AND u.consent = $2) $$;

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
    IF EXISTS (SELECT 1 FROM public.fact y WHERE y.node = OLD.node AND y.id <> OLD.id AND y.source = 'consent-used'
                  AND public.core_consent_named(y) = public.core_consent_named(OLD)) THEN RETURN NULL; END IF;   -- another use stands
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
CREATE FUNCTION core_consent_open_from_facts() RETURNS TABLE (consent bigint, who uuid, joins text, until timestamptz) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body->>'group', public.core_consent_until(f) FROM public.fact f
   WHERE f.source = 'consent' AND public.core_consent_until(f) > now()
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.id > f.id AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text) $$;
CREATE FUNCTION core_consent_open_diff() RETURNS TABLE (consent bigint, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.consent, o.consent), CASE WHEN o.consent IS NULL THEN 'missing' WHEN r.consent IS NULL THEN 'used or no consent' ELSE 'differs' END
    FROM public.core_consent_open_from_facts() r
    FULL JOIN (SELECT * FROM public.consent_open x WHERE x.until > now()) o ON o.consent = r.consent
   WHERE (o.consent, o.who, o.joins, o.until) IS DISTINCT FROM (r.consent, r.who, r.joins, r.until) $$;
CREATE FUNCTION core_consent_open_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_consent_open_diff() $$;
-- Only core_made_rebuild runs it, with the door shut (operating/made.sql): no lock of its own, the facts read once.
CREATE FUNCTION core_consent_open_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  CREATE TEMP TABLE core_consent_open_rb ON COMMIT DROP AS SELECT * FROM public.core_consent_open_from_facts();
  SELECT count(*) INTO c FROM pg_temp.core_consent_open_rb r FULL JOIN (SELECT * FROM public.consent_open x WHERE x.until > now()) o ON o.consent = r.consent
   WHERE (o.consent, o.who, o.joins, o.until) IS DISTINCT FROM (r.consent, r.who, r.joins, r.until);
  DELETE FROM public.consent_open; INSERT INTO public.consent_open SELECT * FROM pg_temp.core_consent_open_rb;
  DROP TABLE pg_temp.core_consent_open_rb;
  RETURN c;
END$$;

-- Consents that ran out and uses older than a consent can hold go, at most lim of each: one of the ends of terms (api/runs/upkeep.py).
CREATE FUNCTION core_consents_end(lim integer) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o bigint; u bigint;
BEGIN
  DELETE FROM public.consent_open c WHERE c.consent IN (SELECT x.consent FROM public.consent_open x WHERE x.until <= now() LIMIT lim);
  GET DIAGNOSTICS o = ROW_COUNT;
  DELETE FROM public.consent_used c WHERE (c.who, c.consent) IN
    (SELECT x.who, x.consent FROM public.consent_used x WHERE x.at < now() - interval '8 days' LIMIT lim);
  GET DIAGNOSTICS u = ROW_COUNT;
  RETURN greatest(o, u);                -- the fuller of the two: a batch of lim says call again (api/records/terms.py)
END$$;
REVOKE ALL ON FUNCTION core_consents_end(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_consents_end(integer) TO core_app;
