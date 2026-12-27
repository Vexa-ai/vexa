-- What         a join reads the consents that hold now from a small table of their own, not every fact of the person
-- Rows         two tables are new, consent_open and consent_used, empty. No row is written: the first call of the fill makes its own
--              setting. No row of node, link or fact is written, changed or deleted. The fill (core_consent_fill_more) runs on every
--              tick of core_search_drain and walks the facts from the newest back twice, noting the uses, then opening consents. Until
--              it is done, or 8 days after its first call, core_consent reads the facts as before. Once done, the same call clears rows
--              that have run out and uses older than 8 days, 500 at a time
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
-- consent used earlier is never open, whatever the order of the two by tx. The person of each consent is locked as a join locks it, so one
-- used just then is seen used. Once done, each call clears up to 500 rows that have run out and 500 uses older than 8 days. Returns the
-- rows it wrote, NULL once done.
CREATE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wtx xid8; wid bigint; i bigint; old timestamptz; walked boolean;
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
    wtx := (v->>'tx')::xid8; wid := (v->>'id')::bigint;
    IF wtx IS NULL THEN SELECT f.tx, f.id + 1 INTO wtx, wid FROM public.fact f ORDER BY f.tx DESC, f.id DESC LIMIT 1; END IF;
    batch := ARRAY(SELECT x FROM public.fact x WHERE (x.tx, x.id) < (wtx, wid) ORDER BY x.tx DESC, x.id DESC LIMIT 5000);
    i := cardinality(batch);
    SELECT array_agg(DISTINCT b.node) FILTER (WHERE public.core_consent_until(b) > now()), max(b.at) INTO who, old FROM unnest(batch) b;
    IF i > 0 THEN wtx := batch[i].tx; wid := batch[i].id; END IF;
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
      WHEN NOT walked THEN value || jsonb_build_object('tx', wtx::text, 'id', wid)
      WHEN coalesce((v->>'pass')::int, 1) = 1 THEN value - 'tx' - 'id' || '{"pass": 2}'
      ELSE '{"done": true}' END WHERE key = 'consent_fill';   -- an ended fill leaves what a new brain has
    IF walked AND coalesce((v->>'pass')::int, 1) = 2 THEN RETURN c; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_consent(person uuid, grp uuid) RETURNS bigint LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = person FOR NO KEY UPDATE;
  IF public.core_consents_filled() THEN
    SELECT o.consent INTO c FROM public.consent_open o
     WHERE o.who = person AND o.joins = grp::text AND o.until > clock_timestamp() ORDER BY o.consent LIMIT 1;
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

-- the drain goes on with the fill of the consents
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
      FOR r IN SELECT n.id, n.seq, n.body, n.by FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_kept_terms(r.body, r."by"); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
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
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;
