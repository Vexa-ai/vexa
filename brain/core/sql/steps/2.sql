-- What         a carried base whose counters began again near 1 (the fill left them never called; carry step 2 read NULL): every counter goes
--              a gap above the highest number its tables hold; the counts of what was written since the switch, numbers only
-- Access       nobody sees or changes anything they could not before; no row is written, added or deleted, in any table
-- Way back     none: a counter only goes up, and every number given stays unique. A new row takes a number above the gap at once (setval
--              is not undone with the transaction, and needs no lock: a write beside the step takes a low number before it or a high one
--              after it, never a low one after it)
-- The gap      each counter that stood under its numbers goes to its tables' highest number (the carried top) plus a gap: 1 000 000,
--              or twice the counter's own last number when that is larger. The numbers the server gave since the switch are all below the
--              counter's last number, so a later step that moves them in order between the carried top and the gap finds room; it
--              computes the carried top again from the rows written before the switch, and the room as the lowest number above it.
-- Rehearsal  the lane runs the step first in a transaction it rolls back, on the live base: setval is not undone, so the counters rise
--              then, and the step that follows prints «stands at» for each and the same counts. A rehearsal alone (the roll stopped after
--              it) leaves a sound base: every counter above its numbers, no row written, the ledger at step 1; the step after it changes
--              no counter and records step 2.
-- from_sql: 82d61fe4d0bc16f6
-- compat_min: 1
-- the switch: the fill's ledger row, read only when the login that runs the step may read the ledger (migrate's may, core_owner may not);
-- else the counts since the switch are left out and the step says so. Nothing core_owner reads holds the moment surely.
DO $switch$ BEGIN
  IF to_regnamespace('brain_deploy') IS NOT NULL THEN
    IF has_schema_privilege('brain_deploy', 'USAGE') THEN
      IF to_regclass('brain_deploy.schema_version') IS NOT NULL THEN
        IF has_table_privilege('brain_deploy.schema_version', 'SELECT') THEN
          EXECUTE $q$SELECT set_config('core.step2_switch', coalesce((SELECT v.applied_at::text FROM brain_deploy.schema_version v
                                                                      WHERE v.build = 'carried' ORDER BY v.seq LIMIT 1), ''), true)$q$;
          RETURN;
        END IF;
      END IF;
    END IF;
  END IF;
  PERFORM set_config('core.step2_switch', 'unread', true);
END $switch$;
SET ROLE core_owner;
DO $step$
DECLARE sw text := coalesce(current_setting('core.step2_switch', true), ''); s timestamptz; r record; nxt bigint; gap bigint; cnt bigint;
BEGIN
  -- 1. the counters: the next number each would give against the highest number of its tables (carrying/counters names the same)
  FOR r IN SELECT * FROM (VALUES
      ('public.core_seq'::regclass, greatest((SELECT max(seq) FROM public.node), (SELECT max(seq) FROM public.link), (SELECT max(seq) FROM public.fact))),
      ('public.fact_id_seq'::regclass, greatest((SELECT max(id) FROM public.fact), (SELECT max(id) FROM public.run_kept))),
      ('public.link_rec_seq'::regclass, (SELECT max((f.body->>'lid')::bigint) FROM public.fact f WHERE f.source = 'core' AND f.body->>'lid' ~ '^[0-9]{1,18}$')),
      ('public.change_pos'::regclass, (SELECT max(pos) FROM public.change)),
      (pg_get_serial_sequence('public.run', 'seq')::regclass, (SELECT max(seq) FROM public.run)),
      (pg_get_serial_sequence('public.run_note', 'n')::regclass, (SELECT max(n) FROM public.run_note))) v(sq, top) LOOP
    SELECT CASE WHEN q.last_value IS NULL THEN q.start_value ELSE q.last_value + 1 END INTO nxt
      FROM pg_sequences q WHERE format('%I.%I', q.schemaname, q.sequencename)::regclass = r.sq;
    IF coalesce(r.top, 0) >= nxt THEN
      gap := greatest(1000000, 2 * nxt);
      PERFORM setval(r.sq, r.top + gap, true);
      RAISE NOTICE 'step 2: % from % to % (top %, gap %)', r.sq, nxt, r.top + gap + 1, r.top, gap;
    ELSE
      RAISE NOTICE 'step 2: % stands at % above its top %', r.sq, nxt, coalesce(r.top, 0);
    END IF;
  END LOOP;

  -- 2. the counts, numbers only
  RAISE NOTICE 'step 2: own_delete open %, earliest due %', (SELECT count(*) FROM public.own_delete WHERE closed IS NULL),
                                                           (SELECT min(due) FROM public.own_delete WHERE closed IS NULL);
  -- a delete that a later delete-off (by time) called off, still open: said loudly, never a failure (the counters go up all the same)
  SELECT count(*) INTO cnt FROM public.own_delete d
    JOIN public.fact st ON st.node = d.person AND st.source = 'signin' AND st.body->>'kind' = 'delete-start' AND st.body->>'hash' = d.start
   WHERE d.closed IS NULL
     AND EXISTS (SELECT 1 FROM public.fact o WHERE o.node = d.person AND o.source = 'signin' AND o.by = d.person AND o.body->>'kind' = 'delete-off' AND o.at > st.at);
  IF cnt > 0 THEN
    RAISE WARNING 'step 2: CALLED-OFF DELETES STILL OPEN: % (of them due now: %)', cnt,
      (SELECT count(*) FROM public.own_delete d JOIN public.fact st ON st.node = d.person AND st.source = 'signin' AND st.body->>'kind' = 'delete-start'
                                                                    AND st.body->>'hash' = d.start
        WHERE d.closed IS NULL AND d.due <= now()
          AND EXISTS (SELECT 1 FROM public.fact o WHERE o.node = d.person AND o.source = 'signin' AND o.by = d.person
                                                    AND o.body->>'kind' = 'delete-off' AND o.at > st.at));
  ELSE
    RAISE NOTICE 'step 2: called-off deletes still open 0';
  END IF;
  IF sw = 'unread' THEN RAISE NOTICE 'step 2: this login may not read the ledger: the counts since the switch are left out'; RETURN; END IF;
  IF sw = '' THEN RAISE NOTICE 'step 2: no carried ledger row: a base made whole, nothing written since a switch'; RETURN; END IF;
  s := sw::timestamptz;
  RAISE NOTICE 'step 2: the switch %', s;
  -- since the switch, by family: how many, and how many a carried fact of the same family on the same record outnumbers (the readers
  -- that take the newest by id read that carried one instead)
  FOR r IN WITH fam AS (   -- the facts since the switch only: the carried ones are read by the record's key, (node, id)
      SELECT f.node, f.id, CASE
          WHEN f.source = 'signin' AND f.body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') THEN 'delete'
          WHEN f.source = 'signin' AND f.body->>'kind' = 'verified_email' THEN 'verified_email'
          WHEN f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume') THEN 'erase'
          WHEN f.body->>'kind' = 'grant' THEN 'grant'
          WHEN f.source = 'core' AND (f.body->>'op' IN ('owner.lost', 'node.unend')
                                      OR (f.body->>'side' = 'src' AND f.body->>'kind' = '6' AND f.body->>'op' IN ('link.add', 'link.remove'))) THEN 'owner.lost'
          WHEN f.body->>'kind' = 'loop-cap' OR (f.body ? 'meter' AND f.body ? 'limit') THEN 'limits' END AS k, f.body->>'kind' AS sub, f.body->>'op' AS op FROM public.fact f WHERE f.at > s)
    SELECT coalesce(x.k || ' ' || coalesce(x.sub, x.op), x.k) AS name, count(*) AS since,
           count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.node AND f.id > x.id AND f.at <= s AND CASE
                 WHEN f.source = 'signin' AND f.body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') THEN 'delete'
                 WHEN f.source = 'signin' AND f.body->>'kind' = 'verified_email' THEN 'verified_email'
                 WHEN f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume') THEN 'erase'
                 WHEN f.body->>'kind' = 'grant' THEN 'grant'
                 WHEN f.source = 'core' AND (f.body->>'op' IN ('owner.lost', 'node.unend')
                                             OR (f.body->>'side' = 'src' AND f.body->>'kind' = '6' AND f.body->>'op' IN ('link.add', 'link.remove'))) THEN 'owner.lost'
                 WHEN f.body->>'kind' = 'loop-cap' OR (f.body ? 'meter' AND f.body ? 'limit') THEN 'limits' END = x.k)) AS outnumbered
      FROM fam x WHERE x.k IS NOT NULL GROUP BY 1 ORDER BY 1 LOOP
    RAISE NOTICE 'step 2: since the switch % %, outnumbered by a carried one %', r.name, r.since, r.outnumbered;
  END LOOP;
  RAISE NOTICE 'step 2: since the switch records % links % facts %',
    (SELECT count(*) FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.create' AND f.at > s),
    (SELECT count(*) FROM public.link l WHERE l.at > s), (SELECT count(*) FROM public.fact f WHERE f.at > s);
END $step$;
