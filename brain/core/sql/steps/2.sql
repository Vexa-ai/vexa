-- deploy/migrations/2.sql · step 1 -> 2: every core/sql change between step 1 and step 2, all additive.
--   a. the cgrant lock fix (core/sql/11-cgrant.sql): cgrant_keep() serialises on advisory lock 7005 instead of row
--      locks on node d. Same signature and triggers; CREATE OR REPLACE keeps owner and grants.
--   b. the new files added in the same span, verbatim: 13-erase, 14-join, 15-walk,
--      16-queue and 17-stream. New functions only, plus one index (fact_at, built inside this step's transaction:
--      it holds a SHARE lock on fact while it builds; fine at today's size, a large brain needs it built CONCURRENTLY first).
-- Code of step 1 runs unchanged on the result.
-- from_sql: 4d021cb76c93486b
-- compat_min: 1
SET ROLE core_owner;
CREATE OR REPLACE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst = r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst = r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst = r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;
RESET ROLE;

-- ==== core/sql/13-erase.sql (main) ====
-- core/sql/13-erase.sql · erase: the one door through append-only (operation 4; B6, B7).
-- Not a spike-proven mechanism yet: built 20 Nov 2026 for brain-api's `erase` call, proven by core/api/doors_test.py.
--
-- What it erases (the caller erases THEMSELVES; any other case of who may erase whom is not decided):
--   * the caller's own content: every node the caller alone holds a lasting `change` on, that is not `in` any collection
--     (a node others co-own, or one filed into a shared collection, is shared content and survives: OPEN, redaction);
--   * every fact on those nodes and on the caller's own node, the change record included (the record of an edit carries the
--     previous body, so it IS content);
--   * every fact the caller wrote anywhere else that is not the change record;
--   * every link touching those nodes or the caller (memberships, grants held or given), and their derived rows
--     (closure, cgrant, search_idx, meter) through the usual triggers plus an explicit sweep.
-- What it keeps:
--   * the caller's node, as a tombstone with body {"kind":"Erased"} and only its own lasting change link: the person's id is the
--     key of "who did what", so the change record of the caller's acts on OTHER people's nodes survives, stamped `by` that id;
--   * a receipt: one fact (source `erase`) on the tombstone with the act's hash, the counts, and every act by OTHERS on the
--     erased nodes (by, op, kind, at) without their content.
-- OPEN: text the caller wrote into others' nodes (current bodies, and `prev` bodies in others' records) is not redacted.
-- Cost: it takes ACCESS EXCLUSIVE on fact and link for the act (the append-only trigger is lifted for this transaction only).
SET ROLE core_owner;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit part: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node holds no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;
GRANT EXECUTE ON FUNCTION core_erase_self(text) TO core_app;
RESET ROLE;

-- ==== core/sql/14-join.sql (main) ====
-- core/sql/14-join.sql · the two-press join (B6). A `member` link needs change on BOTH ends in one caller
-- (rule 7). When the two rights sit with two people, both press (sign) the same content; brain-api verifies both signatures
-- (core/api/doors.py) and calls this door once. Built 20 Nov 2026, proven by core/api/doors_test.py.
--
-- How it lands WITHOUT lifting any rule: inside one transaction the end's holder `a` grants `b` change on a's end, `b` (now
-- holding change on both ends) adds the member link under the ordinary rules and walls, and `b` gives the temporary grant up.
-- Nobody else ever sees the grant (it lives only inside the transaction); the change record keeps all three acts, stamped by who
-- made each. One press suffices when the same person holds both rights (a = b): then it is the plain member link.
--
-- Trust: the database cannot check Ed25519, so it trusts the API for the presses exactly as it trusts it for core.caller.
-- The door requires that the caller the API set is one of the two signers. OPEN: holding a first press until the second
-- arrives (today the client brings both presses in one call).
SET ROLE core_owner;

CREATE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;            -- x holds the person's end, y the group's
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);                       -- y already holds a change grant on the person
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);          -- temporary: y may change the person's end
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);        -- the member link, by y, under the ordinary rules
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;    -- y gives the temporary grant up
  END IF;
  PERFORM set_config('core.caller', me::text, true);
END$$;
GRANT EXECUTE ON FUNCTION core_join(uuid, uuid, uuid, uuid) TO core_app;
RESET ROLE;

-- ==== core/sql/15-walk.sql (main) ====
-- core/sql/15-walk.sql · one step of `walk` (A12's design; proven by core/api/walk_test.py, 20 Nov 2026).
-- core_walk_step(x, kind, outward, after, lim, cap): the links of one kind from (outward) or to x, after `after` in id order,
-- each with the access check (core_may_see) on its other end. Two ways to find them; both are exact and in the same order:
--   * link-driven: read at most `cap` links from x's index range and check each. When x has at most `cap` links after `after`,
--     this is the whole answer; otherwise the rows end at the cap and `more` is true (the caller resumes after the last row).
--   * grant-driven (the sparse case, A12's failure): when x has more than `cap` links but the caller's side reaches at most `cap`
--     candidate nodes (live grants held by the caller, its groups or "all", plus the contents of collections they hold grants on,
--     the same keys core_search uses), walk those candidates and keep the ones x links to. Then only visible rows come back and
--     the answer is whole (`more` false).
-- Hidden ends come back with seen = false only to the API, which never shows them (its cursor is sealed).
SET ROLE core_owner;

CREATE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
RETURNS TABLE (node uuid, seen boolean, more boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; c int := greatest(least(coalesce(cap, 2000), 20000), 1);
        lo uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'::uuid); n int; nc int; ca uuid[];
BEGIN
  IF me IS NULL THEN RETURN; END IF;
  IF outward THEN SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT c + 1) s;
  ELSE            SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT c + 1) s; END IF;
  IF n > c THEN
    WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1
                            UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid),
    cand AS (SELECT a.dst AS id FROM public.link_grant a JOIN g ON a.src = g.id WHERE a.dst > lo AND (a.until IS NULL OR a.until > now())
             UNION ALL SELECT cl.node FROM public.cgrant cg JOIN g ON cg.src = g.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
              WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now())))
    SELECT count(*) INTO nc FROM (SELECT 1 FROM cand LIMIT c + 1) s;   -- UNION ALL: an upper bound, never a full sort
    IF nc <= c THEN
      WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1
                              UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid)
      SELECT coalesce(array_agg(DISTINCT q.id), '{}') INTO ca FROM (
        SELECT a.dst AS id FROM public.link_grant a JOIN g ON a.src = g.id WHERE a.dst > lo AND (a.until IS NULL OR a.until > now())
        UNION ALL SELECT cl.node FROM public.cgrant cg JOIN g ON cg.src = g.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
         WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()))) q;
      IF outward THEN
        RETURN QUERY SELECT u.id, true, false FROM unnest(ca) u(id)
          CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst = u.id LIMIT 1) e
          WHERE public.core_may_see(u.id) ORDER BY u.id;
      ELSE
        RETURN QUERY SELECT u.id, true, false FROM unnest(ca) u(id)
          CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src = u.id LIMIT 1) e
          WHERE public.core_may_see(u.id) ORDER BY u.id;
      END IF;
      RETURN;
    END IF;
  END IF;
  IF outward THEN
    RETURN QUERY SELECT s.dst, public.core_may_see(s.dst), n > c FROM (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT c) s ORDER BY s.dst;
  ELSE
    RETURN QUERY SELECT s.src, public.core_may_see(s.src), n > c FROM (SELECT l.src FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT c) s ORDER BY s.src;
  END IF;
END$$;
GRANT EXECUTE ON FUNCTION core_walk_step(uuid, smallint, boolean, uuid, int, int) TO core_app;
RESET ROLE;

-- ==== core/sql/16-queue.sql (main) ====
-- core/sql/16-queue.sql · the work queue: claim and done (B4/B5). Built 20 Nov 2026, proven by
-- core/api/stream_test.py. No new table: a queue is a node; a work item is a node `in` it; a lease and a result are facts
-- (source `queue`) on the item, so the change record already holds the whole history.
--   core_claim(queue, seconds): the first item in the queue (id order) that the caller may change, that has no result and no live
--     lease, taken under a row lock on the item (SKIP LOCKED: two workers never wait on or take the same one); writes a lease fact
--     {op: lease, lease: <uuid>, until} stamped by the caller. A lease past its `until` is no lease: the item is claimable again.
--   core_done(item, lease, result): under the same lock, only for the item's newest lease, still live, and no result yet;
--     writes {op: done, lease, result}. So an item is done exactly once, and a worker whose lease ran out cannot finish it.
-- NOT BUILT: the run pass (claim answering a pass that writes as the work's owner). Claim and done run as the claiming caller's
-- own identity; the pass waits for identity's design. Known gap: a caller who may change an item can also add a `queue` fact
-- by hand (it could block or fake its own item, never another's).
SET ROLE core_owner;

CREATE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT (f.body->>'lease')::uuid FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         (SELECT (f.body->>'until')::timestamptz FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;

CREATE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT k.src FROM public.link k WHERE k.dst = queue AND k.kind = 5 ORDER BY k.src LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;                                   -- another worker holds it right now
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

CREATE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;
GRANT EXECUTE ON FUNCTION core_claim(uuid, int), core_done(uuid, uuid, jsonb) TO core_app;
RESET ROLE;

-- ==== core/sql/17-stream.sql (main) ====
-- core/sql/17-stream.sql · stream: events derived from the facts at read time (the change record and every appended fact),
-- filtered by the caller's access check when read. No events table. Built 20 Nov 2026, proven by core/api/stream_test.py.
--
-- Why the cursor is not a fact id: ids come from a sequence, and transactions commit out of id order, so "id > last seen"
-- loses a fact that a slow transaction commits later with a lower id. The cursor is a WINDOW OF TRANSACTIONS instead:
--   h   = the snapshot's xmin when the window was opened: every transaction below it has finished, so the window
--         [previous h, h) is complete and the next one starts where it ends (no loss, no repeat);
--   t   = the earliest start time of any transaction still running then (or now): every fact of a later window was written by
--         a transaction that started at or after t, and fact.at is its transaction's start (now()), so the scan of a window
--         reads facts with at >= t only (index fact_at).
-- Inside a window facts come in id order, `after` resuming a window that was larger than one page.
-- Row xids are 32-bit; they are widened against the current xid8 (exact for rows younger than 2^31 transactions; frozen rows,
-- xid 2, are older than any window).
SET ROLE core_owner;

CREATE INDEX fact_at ON fact (at);

CREATE FUNCTION core_xid_full(x xid, cur xid8) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT cur::text::numeric - ((((cur::text::numeric % 4294967296) - x::text::numeric) + 4294967296) % 4294967296)
$$;

-- a new window's top: (h, t) now
CREATE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric,
         least(now(), coalesce((SELECT min(a.xact_start) FROM pg_stat_activity a WHERE a.backend_xid IS NOT NULL OR a.backend_xmin IS NOT NULL), now()))
$$;

-- the facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first
CREATE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH cur AS (SELECT pg_snapshot_xmax(pg_current_snapshot()) AS c)
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f, cur
   WHERE f.at >= t AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND public.core_xid_full(f.xmin, cur.c) >= lo AND public.core_xid_full(f.xmin, cur.c) < hi
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL AND public.core_may_see(f.node)
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;
GRANT EXECUTE ON FUNCTION core_stream_mark(), core_stream(numeric, numeric, timestamptz, bigint, uuid[], int) TO core_app;

-- core_stream_mark reads other sessions' transaction start times: pg_read_all_stats on core_owner. Granting it needs a superuser
-- or ADMIN on pg_read_all_stats. A migrating role with neither (a managed server's administrator; spikes/o3-managed-pg) skips it:
-- step 6 replaces the function with one that reads no other session, and migrate goes on to that step in the same run. A database
-- left at steps 2 to 5 without this grant would have a stream that can miss events: do not stop there.
RESET ROLE;
DO $$ BEGIN
  IF pg_has_role(current_user, 'pg_read_all_stats', 'MEMBER WITH ADMIN OPTION') THEN GRANT pg_read_all_stats TO core_owner;
  ELSE RAISE NOTICE 'step 2: % may not grant pg_read_all_stats; skipped (step 6 no longer needs it)', current_user; END IF;
END $$;
RESET ROLE;
