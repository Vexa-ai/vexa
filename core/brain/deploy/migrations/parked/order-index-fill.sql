-- deploy/migrations/parked/order-index-fill.sql · the order index's one fill, a DATA step, parked: it has no step number and no tool
-- reads it here (deploy/bin/migrate, the gate and the step runner read deploy/migrations/<n>.sql alone). A number is claimed when the step is applied: it then
-- becomes the next <n>.sql with its from_sql and compat_min lines, and changes no core/sql. Until 15 Dec 2026 it was kept as the number
-- after the last step and moved at every step (72 to 77).
-- (One bounded fill of the order index only; P8 stays off for everything else.) Split out of
-- step 65 on 13 Dec 2026 so steps 64-70 roll with no data step: step 65 now creates only the trigger node_order_idx (nodata).
-- The block below is step 65's fill, unchanged. For every Type at the operator's key type:<name> that lists a field in list_orders
-- (core_order_type, core_order_list: the core names no kind), it gets the kind's fill lock, then calls core_order_fill(kind, 5000)
-- until it answers done (NULL). Writes order_idx and order_fill only. Bounded: at most 2000 batches a kind (10,000,000 nodes), else it
-- raises and the step rolls back whole; the runner's data line bounds its seconds ("<n>:<s>:public.order_idx,public.order_fill").
-- A new brain gets none (its kinds read the old way). Prints, per kind, the entries written and the time.
-- The trigger is already live (step 65), so the fill tolerates entries it finds: core_order_fill inserts ON CONFLICT DO NOTHING on
-- order_idx; a record write or delete gets its kind's lock shared (node_order_idx) and this step gets every kind's lock exclusive
-- first, in hashtext order (the order core_order_drop and node_order_idx use), so a write either commits before the fill reads its
-- record or waits and rewrites its entries after the fill commits; and a kind's place is order_fill.upto, so a fill stopped early
-- resumes from it (a kind done answers NULL at once: run again, the step writes nothing).
-- No lock on node. Step 65's first text kept node's SHARE ROW EXCLUSIVE (from its CREATE TRIGGER) to its commit so that no write
-- could fall between the trigger and the fill; with the trigger committed by step 65 there is no such gap, so correctness does not
-- need it. Nor does the advisory-lock order: the fill reads node and writes only order_idx and order_fill (order_idx has no key into
-- node, so its inserts lock no node record), so it does not wait on a record a writer locked; writers wait only on its advisory
-- locks. Without it node writes go on during the fill; a write of a kind being filled waits for this step's commit. One case is
-- left to Postgres: a write of a Type that drops one kind's index while this step is still getting its locks can deadlock it;
-- Postgres stops one side, and when it is this step, the step rolls back whole and is run again.
-- Perf (13 Dec 2026): this step keeps every indexed kind's lock exclusive until its one commit, so writes of those kinds wait
-- for the whole fill. Time it on a copy of production's data (the pre-production stand) before P8; if it is more than a few seconds,
-- run one kind per transaction instead (resumable from order_fill.upto). The block is unchanged for now.
-- Undo: core_order_drop(<the kinds>): every kind is read the old way again (the answers are the same records either way), as at 71.
-- compat_min is step 56's (additive, as step 65 was); its line, with the frozen word count it brings in deploy/seal/words.json, is added
-- in a reviewed seal when this step gets its number.
SET ROLE core_owner;
DO $$
DECLARE ks text[]; k text; r bigint; n bigint; b int; t0 timestamptz;
BEGIN
  SELECT coalesce(array_agg(DISTINCT t), '{}') INTO ks FROM (SELECT public.core_order_type(x.id, x.r) AS t, x.r FROM (SELECT n.id, public.b2_json(n.body) AS r FROM public.node n) x) y
   WHERE y.t IS NOT NULL AND cardinality(public.core_order_list(y.r)) > 0;
  -- every kind's lock first, in hashtext order: the order core_order_drop and node_order_idx take them (70-order-index.sql), so no deadlock
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ks) x ORDER BY 1) z;
  FOREACH k IN ARRAY ks LOOP
    n := 0; b := 0; t0 := clock_timestamp();
    LOOP
      r := public.core_order_fill(k, 5000); b := b + 1;
      EXIT WHEN r IS NULL;
      n := n + r;
      IF b >= 2000 THEN RAISE EXCEPTION 'order fill: kind % not done after % batches', k, b USING ERRCODE = '54000'; END IF;
    END LOOP;
    RAISE NOTICE 'order fill: % entries=% batches=% ms=%', k, n, b, round(extract(epoch FROM clock_timestamp() - t0) * 1000);
  END LOOP;
END$$;
