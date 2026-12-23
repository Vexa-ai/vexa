-- deploy/migrations/91.sql . step 90 -> 91 (core/sql/86-timing.sql, 17 Dec 2026), **NODATA**: speed only. Catalog only: two
-- functions (core_timing_add, core_timing_probe) and 20 probes on link that fire only WHEN core.timing is 'on'; no table, column,
-- constraint or stored record is touched; one function altered in place (core_find: its steps timed, same answers). Code of step 56 on runs on it unchanged (it does not set
-- core.timing, so no probe fires).
-- Undo: CREATE OR REPLACE core_find as step 90 had it, DROP the 20 probes below ON link, then DROP FUNCTION core_timing_probe(),
-- core_timing_add(text, numeric).
-- from_sql: 519f3d186461a0e1
-- compat_min: 56
SET ROLE core_owner;

-- The accumulator, one entry per name: "name:ms:calls;" in the transaction-local setting core.timing_acc. Adds only while
-- core.timing is 'on' in this transaction, else returns at once. A name is 1 to 64 of [A-Za-z0-9_.-]; anything else is dropped.
-- The setting stays below 8000 characters (a guard on one oversized value, not a limit): a new name past that is dropped.
CREATE FUNCTION core_timing_add(name text, ms numeric) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE acc text; p int; q int; e text[];
BEGIN
  IF current_setting('core.timing', true) IS DISTINCT FROM 'on' THEN RETURN; END IF;
  IF name IS NULL OR name !~ '^[A-Za-z0-9_.-]{1,64}$' OR ms IS NULL THEN RETURN; END IF;
  ms := round(greatest(ms, 0), 3);
  acc := coalesce(current_setting('core.timing_acc', true), '');
  p := strpos(';' || acc, ';' || name || ':');
  IF p = 0 THEN
    IF length(acc) > 8000 THEN RETURN; END IF;
    acc := acc || name || ':' || ms || ':1;';
  ELSE
    q := p + strpos(substr(acc, p), ';') - 1;                    -- the entry's closing ';'
    e := string_to_array(substr(acc, p, q - p), ':');
    acc := left(acc, p - 1) || name || ':' || (e[2]::numeric + ms) || ':' || (e[3]::bigint + 1) || ';' || substr(acc, q + 1);
  END IF;
  PERFORM set_config('core.timing_acc', acc, true);
END$$;
GRANT EXECUTE ON FUNCTION core_timing_add(text, numeric) TO core_app, core_rec;

-- A probe: the time since the previous probe at the same trigger depth (core.timing_t<depth>, transaction-local) is added under
-- TG_ARGV[0], the name of what ran between the two ('' = a run starts here, nothing added). Then it stamps the clock again, so its
-- own work is not counted. A BEFORE ROW probe returns NEW unchanged; the others return NULL (ignored).
CREATE FUNCTION core_timing_probe() RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := 'core.timing_t' || pg_trigger_depth(); t numeric := extract(epoch FROM clock_timestamp()); prev text;
BEGIN
  IF TG_ARGV[0] <> '' THEN
    prev := current_setting(k, true);
    IF prev IS NOT NULL AND prev <> '' THEN PERFORM public.core_timing_add(TG_ARGV[0], (t - prev::numeric) * 1000); END IF;
  END IF;
  PERFORM set_config(k, extract(epoch FROM clock_timestamp())::text, true);
  IF TG_LEVEL = 'ROW' AND TG_WHEN = 'BEFORE' THEN RETURN NEW; END IF;
  RETURN NULL;
END$$;

-- Probes on INSERT INTO link. Those of one timing and level fire in name order (byte order), so each probe is named to sort
-- right after the one it closes (<name>__t: '_' sorts before any letter), and each run opens with a probe that sorts before
-- all others of the run. Every probe fires only WHEN core.timing is 'on': off, a probe costs that one check.
--   BEFORE STATEMENT  a_timing_bs | link_guard | link_guard__t
--   BEFORE ROW        a_timing_br | lease_guard_link | link_no_group_in | link_public | link_rights | link_rights_life | rules_land,
--                     each closed by its __t probe. a_timing_br adds to trg_row_write the time since the previous probe: for the
--                     first one the statement's start, for each next one the previous write.
--   (RLS WITH CHECK, constraints, heap and index writes: trg_row_write, closed by "A_timing_ar")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_c_* (the foreign keys by, dst, src) | a_timing_ri (trg_fk_checks) | b2_in |
--                     link_cgrant_i | link_closure_iud | link_end_due_i | link_queue_open_i | link_rec | link_search_i, each closed
--                     by its __t probe. Upper case sorts before "RI_", "a_" after it.
--   AFTER STATEMENT   a_timing_as | zz_durable_link | zz_durable_link__t
-- One that does not fire (its WHEN) shows as about 0 ms. Time of a nested statement counts in the one that ran it (its own probes
-- use the next depth's stamp).
CREATE TRIGGER a_timing_bs BEFORE INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER link_guard__t BEFORE INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_guard');
CREATE TRIGGER a_timing_br BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_row_write');
CREATE TRIGGER lease_guard_link__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_link');
CREATE TRIGGER link_no_group_in__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_no_group_in');
CREATE TRIGGER link_public__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_public');
CREATE TRIGGER link_rights__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rights');
CREATE TRIGGER link_rights_life__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rights_life');
CREATE TRIGGER rules_land__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_rules_land');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fk_checks');
CREATE TRIGGER b2_in__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_in');
CREATE TRIGGER link_cgrant_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_cgrant_i');
CREATE TRIGGER link_closure_iud__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_closure_iud');
CREATE TRIGGER link_end_due_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_end_due_i');
CREATE TRIGGER link_queue_open_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_queue_open_i');
CREATE TRIGGER link_rec__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rec');
CREATE TRIGGER link_search_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_search_i');
CREATE TRIGGER a_timing_as AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_link__t AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_link');

-- core_find (55-end.sql): same signature, settings and grants; its three steps timed with core_timing_add when core.timing is on:
-- core_find.keys (the keys it reads by), core_find.cands (the candidates), core_find.filter (the filters). Off: one setting read.
CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        fx text := public.core_where_needs_fact(cond);   -- step 88: a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 91: its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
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
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (step 60: before,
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
