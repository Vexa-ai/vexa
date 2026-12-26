-- Which trigger costs the time of a write. Off unless core.timing is 'on' in the transaction: the API sets it for a request that asks for
-- its timing, and answers the names and times in Server-Timing. Names and times only, never a value.
-- PostgreSQL fires the triggers of one event in name order, so a probe named after a trigger runs right after it and measures it; a_timing_…
-- runs first. A trigger added to node, link or fact needs its probe here.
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
--   BEFORE ROW        a_timing_br | lease_guard_link | link_rights | rules_land,
--                     each closed by its __t probe. a_timing_br adds to trg_row_write the time since the previous probe: for the
--                     first one the statement's start, for each next one the previous write.
--   (RLS WITH CHECK, constraints, heap and index writes: trg_row_write, closed by "A_timing_ar")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_c_* (the foreign keys by, dst, src) | a_timing_ri (trg_fk_checks) | b2_in |
--                     link_cgrant_i | link_closure_iud | link_end_due_i | link_queue_open_i | link_search_i, each closed
--                     by its __t probe. Upper case sorts before "RI_", "a_" after it.
--   AFTER STATEMENT   a_timing_as | link_rec_i | link_rec_i__t | zz_durable_link | zz_durable_link__t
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
CREATE TRIGGER link_rights__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rights');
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
CREATE TRIGGER link_search_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_search_i');
CREATE TRIGGER a_timing_as AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER link_rec_i__t AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rec');
CREATE TRIGGER zz_durable_link__t AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_link');
-- Probes on INSERT and UPDATE of node and on INSERT into fact, as on link: those of one
-- timing and level fire in name order (byte order), each probe <name>__t (INSERT) or <name>__u (UPDATE) sorts right after the
-- trigger it closes, each run opens with a probe that sorts before all others of the run, and every probe fires only WHEN
-- core.timing is 'on' (off, a probe costs that one check). Each probe's events are its trigger's own (UPDATE OF body where the
-- trigger has it), so a trigger that does not fire leaves no entry. Entry names are trg_<trigger>; an UPDATE entry has the suffix .u;
-- the row write and the foreign keys, names link's probes also use, are trg_node.* and trg_fact.* (link keeps trg_row_write and
-- trg_fk_checks). Neither table is partitioned: the probes sit on the tables themselves.
-- node, INSERT (core_node_key, core_node_new, core_node_space_key):
--   BEFORE STATEMENT  a_timing_bs (stamps the start; no core trigger of this run)
--   BEFORE ROW        a_timing_br (trg_node.row_write) | lease_guard_node | lease_guard_node__t
--   (RLS WITH CHECK, constraints, heap and index writes: trg_node.row_write, closed by "A_timing_ar")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_c_* (node_by_fkey) | a_timing_ri (trg_node.fk_checks) | b2_node |
--                     node_order_idx | node_owner | node_rec, each closed by its __t probe
--   AFTER STATEMENT   a_timing_as | zz_durable_node | zz_durable_node__t
-- node, UPDATE:
--   BEFORE STATEMENT  a_timing_bs
--   BEFORE ROW        a_timing_bu (trg_node.row_write.u) | lease_guard_node | lease_guard_node__u | node_edit | node_edit__u
--   AFTER ROW         "A_timing_au" (trg_node.row_write.u) | RI_ConstraintTrigger_a_* (the keys that point at node) and _c_*
--                     (node_by_fkey), queued only when a key column gets a new value | a_timing_riu (trg_node.fk_checks.u) | b2_node |
--                     node_order_idx | node_rec | node_search | node_vouch_clear, each closed by its __u probe
--   AFTER STATEMENT   a_timing_as | zz_durable_node | zz_durable_node__u
-- fact, INSERT (fact is append only: fact_no_change refuses every UPDATE, so UPDATE has no probes):
--   BEFORE STATEMENT  a_timing_bs
--   BEFORE ROW        a_timing_br (trg_fact.row_write) | fact_a_reserved | fact_b_cause | fact_end_kept | fact_meter_i |
--                     fact_source_guard | lease_guard_end, each closed by its __t probe
--   AFTER ROW         "A_timing_ar" (trg_fact.row_write) | RI_ConstraintTrigger_c_* (fact_by_fkey, fact_node_fkey) | a_timing_ri
--                     (trg_fact.fk_checks) | fact_node_end_i | fact_queue_open_i, each closed by its __t probe
--   AFTER STATEMENT   a_timing_as | zz_durable_fact | zz_durable_fact__t
-- A statement a trigger runs (node_owner's link, node_rec's facts) is timed at the next depth by its own table's probes, and its
-- time also counts in the trigger that ran it.
CREATE TRIGGER a_timing_bs BEFORE INSERT OR UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER a_timing_br BEFORE INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write');
CREATE TRIGGER lease_guard_node__t BEFORE INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_node');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.fk_checks');
CREATE TRIGGER b2_node__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_node');
CREATE TRIGGER node_order_idx__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_order_idx');
CREATE TRIGGER node_owner__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_owner');
CREATE TRIGGER node_rec__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_rec');
CREATE TRIGGER a_timing_as AFTER INSERT OR UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_node__t AFTER INSERT ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_node');
CREATE TRIGGER a_timing_bu BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write.u');
CREATE TRIGGER lease_guard_node__u BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_node.u');
CREATE TRIGGER node_edit__u BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_edit.u');
CREATE TRIGGER "A_timing_au" AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write.u');
CREATE TRIGGER a_timing_riu AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.fk_checks.u');
CREATE TRIGGER b2_node__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_node.u');
CREATE TRIGGER node_order_idx__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_order_idx.u');
CREATE TRIGGER node_rec__u AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_rec.u');
CREATE TRIGGER node_search__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_search.u');
CREATE TRIGGER node_vouch_clear__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_vouch_clear.u');
CREATE TRIGGER zz_durable_node__u AFTER UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_node.u');
CREATE TRIGGER a_timing_bs BEFORE INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER a_timing_br BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.row_write');
CREATE TRIGGER fact_a_reserved__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_a_reserved');
CREATE TRIGGER fact_b_cause__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_b_cause');
CREATE TRIGGER fact_end_kept__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_end_kept');
CREATE TRIGGER fact_meter_i__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_meter_i');
CREATE TRIGGER fact_source_guard__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_source_guard');
CREATE TRIGGER lease_guard_end__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_end');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.fk_checks');
CREATE TRIGGER fact_node_end_i__t AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_node_end_i');
CREATE TRIGGER fact_queue_open_i__t AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_queue_open_i');
CREATE TRIGGER a_timing_as AFTER INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_fact__t AFTER INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_fact');

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_timing_add(text, numeric) TO core_app, core_rec;
