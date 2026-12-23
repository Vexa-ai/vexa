-- core/sql/86-timing.sql . step 91 (trigger timing, 17 Dec 2026), **NO DATA**: speed only. Catalog only (two functions, probe
-- probes on link); no table, column or stored record is written.
-- On a full-size brain one INSERT INTO link costs ~160 ms (under 5 ms on a small one) and about 14 functions fire on it, plus the
-- foreign keys and policies; nothing names which costs the time. With core.timing 'on' in a transaction (brain-api sets it
-- only for a signed-in request with Prefer: timing=statements), probes around each trigger add each trigger's time by name to
-- core.timing_acc, and brain-api answers the names and times in Server-Timing. Names and times only, no value.
--   core_timing_add(name, ms)  the shared accumulator: any core function may time its own steps with it (no-op unless 'on').
--   core_timing_probe()        the probe function; the functions already on link are untouched.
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
