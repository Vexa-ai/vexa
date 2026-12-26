-- deploy/migrations/97.sql . step 96 -> 97 (core/sql/87-node-timing.sql; 23-own-ids.sql re-bodied, 17 Dec 2026), **NODATA**: speed
-- only. Catalog only: 36 probes on node and fact, step 91's probe function, firing only WHEN core.timing is 'on' (brain-api
-- sets it only for a signed-in request with Prefer: timing=statements); one function re-bodied in place (core_node_key: same
-- signature, settings, grants and answers; its two steps timed as core_node_key.alias, the caller's key and alias lookup, and
-- core_node_key.insert, the INSERT with every trigger it fires). No table, column, constraint or index touched, no trigger
-- function changed, nothing stored written or deleted. Code of step 56 on runs on it unchanged (it does not set core.timing, so no
-- probe fires). Why: core_node_key costs ~465 ms a call, and step 91 timed only link.
-- Each CREATE TRIGGER locks node or fact in SHARE ROW EXCLUSIVE mode for the moment of the catalog write.
-- (Numbered 97: 95 and 96 are core_declared and its fix.)
-- Undo: CREATE OR REPLACE core_node_key as step 96 had it (23-own-ids.sql), then DROP the 36 probes below (ON node, ON fact).
-- from_sql: 61348f013209b955
-- compat_min: 56
SET ROLE core_owner;

-- Probes on INSERT and UPDATE of node and on INSERT into fact, the pattern of step 91 (86-timing.sql) on link: those of one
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

-- core_node_key (23-own-ids.sql): same signature, settings and grants (CREATE OR REPLACE keeps owner and grants); its two steps
-- timed with core_timing_add when core.timing is on. Off: one setting read.
CREATE OR REPLACE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 97: its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  SELECT f.node INTO a FROM public.fact f                    -- an alias in the caller's own space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = me::text
     AND NOT f.body ? 'space' AND f.body->>'key' = key;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;
