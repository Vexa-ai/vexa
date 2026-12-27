-- What         a join reads the consents that hold now from a small table of their own, not every fact of the person
-- Rows         two tables are new, consent_open and consent_used, empty. No row is written: the fill makes its own setting. No row of node, link or fact is written, changed or
--              deleted. The fill (core_consent_fill_more, run by whoever runs the database) walks the facts from the newest back and writes
--              consent_open only; until it is done, or 8 days after its first call, core_consent reads the facts as before
-- Access       nobody sees more or less: the tables have no policy and no grant to the application, and who may join is decided as before
-- And          an erase asks each right once for the whole set it takes, not once for each record: the same set
-- Way back     the program of step 136, as it was: it reads the facts, which hold every consent and every use of one
-- from_sql: f387c30bdea707ab
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE consent_open (
  consent bigint PRIMARY KEY,      -- the consent fact's id
  who     uuid NOT NULL,           -- the person, whose node the fact is on
  joins   text NOT NULL,           -- the group, as the fact names it
  until   timestamptz NOT NULL
);
CREATE INDEX consent_open_of ON consent_open (who, joins, consent);
REVOKE ALL ON consent_open FROM PUBLIC;
ALTER TABLE consent_open ENABLE ROW LEVEL SECURITY;

-- The uses of consents in the last 8 days, so that the fill knows a consent was used without reading the person's facts. The trigger adds
-- each use as it is written, and the fill those it meets on its walk, where a use always comes before the consent it names. A person's
-- older rows go at their next use: a consent that old has run out.
CREATE TABLE consent_used (who uuid NOT NULL, consent bigint NOT NULL, at timestamptz NOT NULL, PRIMARY KEY (who, consent));
REVOKE ALL ON consent_used FROM PUBLIC;
ALTER TABLE consent_used ENABLE ROW LEVEL SECURITY;

-- The fill of a database whose consents are older than the table stands in the setting consent_fill: {since, done, tx, id}, the facts
-- before (tx, id) being those left to walk. It walks from the newest back and is done once it passes facts older than a consent can hold.
-- A consent lasts 7 days, so the table is whole 8 days after the fill began even if it stopped. A database that gets this table by a step
-- has no such setting: core_consent reads the facts until the first call of the fill makes it and the fill is done.
CREATE FUNCTION core_consents_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT (s.value->>'done')::boolean OR (s.value->>'since')::timestamptz < now() - interval '8 days'
                     FROM public.core_setting s WHERE s.key = 'consent_fill'), false) $$;

-- When a consent fact is one a join could use, its end; else NULL. The same test core_consent made of the facts.
CREATE FUNCTION core_consent_until(f public.fact) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.source = 'consent' AND f.by = f.node AND f.body->>'consent' = 'member' AND f.body->>'group' IS NOT NULL
               AND pg_input_is_valid(f.body->>'until', 'timestamptz') AND (f.body->>'until')::timestamptz <= f.at + interval '7 days'
              THEN (f.body->>'until')::timestamptz END $$;

-- The id of the consent a consent-used fact names, when it is written as the id is
CREATE FUNCTION core_consent_named(f public.fact) RETURNS bigint LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN f.body->>'consent_used' ~ '^(0|[1-9][0-9]{0,17})$' THEN (f.body->>'consent_used')::bigint END $$;

CREATE FUNCTION consent_open_set() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  IF TG_OP = 'INSERT' AND NEW.source = 'consent' THEN
    u := public.core_consent_until(NEW);
    IF u IS NOT NULL THEN INSERT INTO public.consent_open VALUES (NEW.id, NEW.node, NEW.body->>'group', u) ON CONFLICT DO NOTHING; END IF;
  ELSIF TG_OP = 'INSERT' THEN
    DELETE FROM public.consent_open o WHERE o.consent = public.core_consent_named(NEW) AND o.who = NEW.node;
    DELETE FROM public.consent_used o WHERE o.who = NEW.node AND o.at < now() - interval '8 days';
    INSERT INTO public.consent_used SELECT NEW.node, public.core_consent_named(NEW), NEW.at WHERE public.core_consent_named(NEW) IS NOT NULL ON CONFLICT DO NOTHING;
  ELSIF OLD.source = 'consent' THEN
    DELETE FROM public.consent_open o WHERE o.consent = OLD.id;
  ELSE
    DELETE FROM public.consent_used o WHERE o.who = OLD.node AND o.consent = public.core_consent_named(OLD);
    INSERT INTO public.consent_open
      SELECT f.id, f.node, f.body->>'group', public.core_consent_until(f) FROM public.fact f
       WHERE f.node = OLD.node AND f.id = public.core_consent_named(OLD) AND public.core_consent_until(f) IS NOT NULL
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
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
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text) $$;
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

-- ---- The fill: 5,000 facts at a time from the newest back, for about ms milliseconds. Whoever runs the database calls it until it returns
-- NULL; the application may not. The person of each consent it finds is locked as a join locks it, so a consent being used just then is
-- seen used. Returns the rows it wrote, NULL once done.
CREATE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wtx xid8; wid bigint; i bigint; old timestamptz; done boolean; who uuid[];
        batch public.fact[];
BEGIN
  LOOP
    INSERT INTO public.core_setting (key, value) VALUES ('consent_fill', jsonb_build_object('since', now(), 'done', false)) ON CONFLICT (key) DO NOTHING;
    SELECT s.value INTO v FROM public.core_setting s WHERE s.key = 'consent_fill' FOR UPDATE;
    IF public.core_consents_filled() THEN
      UPDATE public.core_setting SET value = value || '{"done": true}' WHERE key = 'consent_fill'; RETURN NULL;
    END IF;
    wtx := (v->>'tx')::xid8; wid := (v->>'id')::bigint;
    IF wtx IS NULL THEN SELECT f.tx, f.id + 1 INTO wtx, wid FROM public.fact f ORDER BY f.tx DESC, f.id DESC LIMIT 1; END IF;
    batch := ARRAY(SELECT x FROM public.fact x WHERE (x.tx, x.id) < (wtx, wid) ORDER BY x.tx DESC, x.id DESC LIMIT 5000);
    i := cardinality(batch);
    SELECT array_agg(DISTINCT b.node) FILTER (WHERE b.source = 'consent'), max(b.at) INTO who, old FROM unnest(batch) b;
    IF i > 0 THEN wtx := batch[i].tx; wid := batch[i].id; END IF;
    INSERT INTO public.consent_used SELECT b.node, public.core_consent_named(b), b.at FROM unnest(batch) b
     WHERE b.source = 'consent-used' AND public.core_consent_named(b) IS NOT NULL ON CONFLICT DO NOTHING;
    PERFORM 1 FROM public.node n WHERE n.id = ANY (who) ORDER BY n.id FOR SHARE OF n;
    WITH made AS (
      INSERT INTO public.consent_open SELECT b.id, b.node, b.body->>'group', public.core_consent_until(b) FROM unnest(batch) b
       WHERE public.core_consent_until(b) > now()
         AND NOT EXISTS (SELECT 1 FROM public.consent_used u WHERE u.who = b.node AND u.consent = b.id)
      ON CONFLICT DO NOTHING RETURNING 1)
    SELECT c + count(*) INTO c FROM made;
    done := i = 0 OR old < (v->>'since')::timestamptz - interval '8 days';
    UPDATE public.core_setting SET value = value || jsonb_build_object('tx', wtx::text, 'id', wid, 'done', done) WHERE key = 'consent_fill';
    IF done THEN DELETE FROM public.consent_used u WHERE u.at < now() - interval '8 days'; RETURN c; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

-- A person's written consent to join this group that still holds and was not used; the oldest one. The person's record is locked, so that one
-- consent lets one membership in. It is read from the consents that hold now (access/consent.sql), and from the facts while that is filled.
CREATE OR REPLACE FUNCTION core_consent(person uuid, grp uuid) RETURNS bigint LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = person FOR NO KEY UPDATE;
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.who = person AND o.until <= clock_timestamp();
    SELECT o.consent INTO c FROM public.consent_open o WHERE o.who = person AND o.joins = grp::text ORDER BY o.consent LIMIT 1;
    RETURN c;
  END IF;
  SELECT f.id INTO c FROM public.fact f
   WHERE f.node = person AND f.source = 'consent' AND f.by = person
     AND f.body->>'consent' = 'member' AND f.body->>'group' = grp::text
     AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                   AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = person AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
   ORDER BY f.id LIMIT 1;
  RETURN c;
END$$;

-- The erase set: each right asked once for the whole set (records/erase.sql)
-- The nodes among ns that somebody outside `us` may change, see or is a member of while it lasts; the operator counts only for change.
CREATE FUNCTION core_erase_held(ns uuid[], us uuid[], op uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT o.dst), '{}') FROM public.link o
   WHERE o.dst = ANY (ns) AND o.kind IN (1, 2, 3) AND (o.until IS NULL OR o.until > now()) AND o.src <> ALL (us) AND (o.kind = 3 OR o.src <> op) $$;

CREATE OR REPLACE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; self uuid[]; kept uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; held uuid[]; rounds int := 0;
BEGIN
  -- a group only the caller is in and only the caller may change stands for the caller
  self := me || ARRAY(SELECT DISTINCT g.dst FROM public.link g WHERE g.src = me AND g.kind IN (1, 3) AND g.dst <> me
     AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node = me)
     AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node NOT IN (me, g.dst) AND NOT public.core_keeps_place(m.node, g.dst))
     AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = g.dst AND c.kind = 3 AND c.src NOT IN (me, g.dst) AND (c.until IS NULL OR c.until > now()) AND NOT public.core_keeps_place(c.src, g.dst)));
  kept := ARRAY(SELECT p.keeper FROM public.core_place p WHERE p.id = ANY (self));
  -- and so does a group that a release made there, with nobody in it but these and machines, and nobody else who may change it
  self := self || ARRAY(SELECT h.node FROM public.record_head h JOIN public.core_creator c ON c.node = h.node WHERE h.kind = 'Group' AND c.holder = ANY (kept)
     AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = h.node AND m.kind = 1 AND m.node <> h.node AND m.node <> ALL (self) AND cardinality(public.core_erase_machines(ARRAY[m.node])) = 0)
     AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = h.node AND c.kind = 3 AND (c.until IS NULL OR c.until > now()) AND c.src <> ALL (self) AND cardinality(public.core_erase_machines(ARRAY[c.src])) = 0));
  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = ANY (self || kept) AND l.dst <> ALL (kept) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self);

  -- each right is asked once for the whole set
  held := public.core_erase_held(near, self || mach, op);
  SELECT coalesce(array_agg(n ORDER BY n), '{}') INTO t FROM (
    (SELECT DISTINCT x FROM unnest(near) x
     EXCEPT SELECT unnest(mach)
     EXCEPT SELECT c.node FROM public.closure c WHERE c.node = ANY (near) AND c.kind = 5
     EXCEPT SELECT unnest(held))
    INTERSECT
    ((SELECT l.dst FROM public.link l WHERE l.dst = ANY (near) AND l.kind = 3 AND l.src = ANY (self) AND l.until IS NULL)           -- A
     UNION
     (SELECT o.dst FROM public.link o WHERE o.dst = ANY (near) AND o.kind = 3                                                       -- B
      EXCEPT SELECT l.dst FROM public.link l WHERE l.dst = ANY (near) AND l.kind = 3 AND l.src = ANY (self) AND (l.until IS NULL OR l.until > now())))) y(n);
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self) AND o.src <> ALL (mach);
      -- filed nowhere but in what is taken: what is taken is in no collection or in taken ones only, so its collections at any depth are
      -- taken exactly when those it is filed in are
      held := public.core_erase_held(more, self || mach, op);
      SELECT coalesce(array_agg(m ORDER BY m), '{}') INTO more FROM (
        SELECT x FROM unnest(more) x
        EXCEPT SELECT unnest(mach)
        EXCEPT SELECT c.node FROM public.closure c LEFT JOIN unnest(t) k(a) ON k.a = c.anc WHERE c.node = ANY (more) AND c.kind = 5 AND c.anc <> c.node AND k.a IS NULL
        EXCEPT SELECT unnest(held)) y(m);
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  t := ARRAY(SELECT x FROM unnest(t) x
             UNION
             SELECT p.keeper FROM public.core_place p WHERE p.id = ANY (t)
             UNION
             SELECT c.node FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE p.id = ANY (t) AND c.node = ANY (mach)
             UNION
             SELECT n.id FROM public.node n                                                                               -- D
              WHERE n.id = ANY (CASE WHEN op IS NULL THEN '{}' ELSE ARRAY[public.core_key_id_of(op, 'identity:' || me), public.core_key_id_of(op, 'node-budget:' || me)] END)
             UNION
             SELECT h.node FROM public.landed_decl dc
               JOIN public.landed_kind lk ON lk.setup = dc.setup AND lk.scope = '00000000-0000-0000-0000-000000000001'
                                         AND lk.kname = substr(dc.key, length('erase.person:') + 1)
               JOIN public.record_head h ON h.kind = lk.kname
               JOIN public.node n ON n.id = h.node
              WHERE dc.key LIKE 'erase.person:%' AND public.b2_json(n.body) ->> (dc.value #>> '{}') = me::text AND n.id <> me AND n.id <> op
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.kind IN (1, 2, 3) AND (s.until IS NULL OR s.until > now()) AND s.src <> op AND s.src <> ALL (self)
                                   AND s.dst = ANY (ARRAY(SELECT n.id UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n.id AND c.kind = 5))
                                   AND s.src <> ALL (public.core_erase_machines(ARRAY[s.src]))));
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as a landing reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing,
  -- nor does one on a permission, a connection or a credential: those are the core's kinds, and a person's end with them.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR k.kind IN ('Grant', 'Connection', 'Credential') OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
END$$;
