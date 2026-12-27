-- What         an erase locks only the rows it erases and lifts the guards by a row for its own transaction
-- Rows         none written; one new table, empty outside an erase's own transaction. node, link and fact are not rewritten
-- Access       nobody gains or loses a right: core_erasing has no policy and no right for the application, and only core_erase_self
--              writes it, for its own transaction; the guards pass only while that row is there
-- Way back     steps/164.undo.sql: the functions of step 163 put back, the table dropped
-- from_sql: 72e0e6d7f5b6bdf3
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE core_erasing (xid xid8 PRIMARY KEY, person uuid NOT NULL, last_change boolean NOT NULL);
ALTER TABLE core_erasing ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL)
     AND NOT EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id() AND e.last_change) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND NOT public.core_keeps_place(l.src, l.dst)
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id)
                              AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = i.id AND e.source = 'erase' AND e.body->>'op' = 'erase')
                              AND (NOT public.core_keeps_place(i.id) OR EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = i.id)))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1 AND NOT public.core_keeps_place(m.src)))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); op text := 'add'; a public.core_answer; c bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_OP = 'INSERT' THEN r := NEW;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; op := 'end';
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; op := CASE WHEN NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until) THEN 'end' ELSE 'renew' END;
  END IF;
  -- Under the core's own mark (a sweep, or an account's record filed by its declaration in access/joining.sql) the caller's rights are not
  -- asked: what ends, ends. What is added still keeps the laws that hold whoever asks: nothing is made public, and no group is filed.
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN
    IF op = 'end' THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
    a := public.core_laws(op, r);
    IF NOT a.told THEN RETURN NEW; END IF;
  ELSE
    a := public.core_decide(op, r, pg_trigger_depth() = 1, true);
  END IF;
  -- a right to change with an end makes no right on the record last longer than it
  IF a.allowed AND TG_OP = 'UPDATE' AND op = 'renew' AND r.kind IN (2, 3) AND public.core_change_end(r.dst) < 'infinity'::timestamptz
     AND (NEW.until IS NULL OR NEW.until > public.core_change_end(r.dst)) THEN
    RAISE EXCEPTION 'a right to change that ends gives no more time than it has' USING ERRCODE = '42501';
  END IF;
  IF NOT a.allowed THEN
    IF a.told THEN RAISE EXCEPTION '%', a.reason USING ERRCODE = '42501'; END IF;
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN op = 'end' THEN 'end' ELSE 'add' END, r.src, r.kind, r.dst
      USING ERRCODE = '42501', DETAIL = CASE WHEN public.core_may_see(r.src) AND public.core_may_see(r.dst) THEN a.reason ELSE 'not there, or not yours to do' END;
  END IF;
  -- a consent lets one membership in: it is used up by the link it allowed
  IF TG_OP = 'INSERT' AND r.kind = 1 AND (NOT public.core_may_change(r.src) OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src))) THEN
    c := public.core_consent(r.src, r.dst);
    IF c IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

CREATE OR REPLACE FUNCTION fact_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_LEVEL = 'ROW' AND EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  RAISE EXCEPTION 'facts are append-only' USING ERRCODE = '23514';
END$$;

CREATE OR REPLACE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' AND public.core_meter_day(k) IS NULL THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF NOT NEW.body ? 'limit' AND a IS NULL THEN RETURN NEW; END IF;
  -- an erase folds the uses it takes away into one sum, which the counter already holds
  IF a IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN RETURN NEW; END IF;
  IF NOT public.core_may_change(NEW.node) THEN RAISE EXCEPTION 'no change right on the node' USING ERRCODE = '42501'; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
  ELSE
    PERFORM public.core_meter_add(NEW.node, k, a);
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN   -- but by the erase of one of its ends
    IF OLD.kind = 110 AND NOT EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
      RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind = 110 THEN PERFORM public.b2_land_at(NEW.src, NEW.dst, false); END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; held uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- the mark first, before any row is locked: a fill holds core_erasing in share mode to the end of its transaction, so the erase
  -- waits for it with empty hands. The mark lets the guards through for this transaction: facts may go, a sum written below is
  -- already in the counter, links end without the caller's rights and a landing goes with one of its ends; and a record may lose its
  -- last change right until the links are deleted
  INSERT INTO public.core_erasing (xid, person, last_change) VALUES (pg_current_xact_id(), me, true);
  -- then the search's locks of the ties that go (search_grant), in one order and before any row is locked: a writer that holds one and
  -- then waits for a row of these records ends first, and two erases at once take them in one order
  t := public.core_erase_set(me);
  PERFORM pg_advisory_xact_lock(20261122, b) FROM unnest(ARRAY(SELECT DISTINCT hashtext(l.src::text || ':' || l.dst::text) & 255 FROM public.link l
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3) ORDER BY 1)) b;
  PERFORM 1 FROM public.node WHERE id = me FOR NO KEY UPDATE;   -- one erase of a person at a time; what refers to the person goes on
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- The records that go are locked by row, in id order, and the set is worked out again under the locks until every record in it was
  -- locked before it was read. A write that adds a link or a fact on one of them waits for this transaction (its foreign key needs the
  -- row) and then finds the record gone. Writes on every other record go on beside.
  held := ARRAY[me]; t := public.core_erase_set(me);
  WHILE NOT t <@ held LOOP
    PERFORM 1 FROM public.node WHERE id = ANY (t) AND id <> ALL (held) ORDER BY id FOR UPDATE;
    held := held || t;
    t := public.core_erase_set(me);
  END LOOP;
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM (SELECT x.by, x.body, x.at FROM public.fact x WHERE x.node = ANY (t) OR x.node = me
                    UNION ALL SELECT r.by, r.said, coalesce(r.ended, r.at) FROM public.run r WHERE r.automation = ANY (t) AND r.said IS NOT NULL
                    UNION ALL SELECT k.by, k.body, k.at FROM public.run_kept k WHERE (k.node = ANY (t) OR k.node = me) AND k.body->>'kind' <> 'run') f
   WHERE f.by <> me;

  -- the nodes that go and are named as the writer of a row that stays: the text goes now, under a change right of the caller's that the
  -- delete of the links takes away again; the row itself is a tombstone
  named := ARRAY(SELECT x FROM unnest(t) x
                  WHERE EXISTS (SELECT 1 FROM public.node o WHERE o.by = x AND o.id <> ALL (t))
                     OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = x AND l.src <> ALL (t || me) AND l.dst <> ALL (t || me))
                     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = x AND f.node <> ALL (t || me)
                                AND (f.source = 'core' OR left(f.source, 5) = 'core:')));
  FOREACH n IN ARRAY named LOOP
    INSERT INTO public.link (src, dst, kind) VALUES (me, n, 3) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
    UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = n;
  END LOOP;

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  -- the search's locks of the ties the set gained under its row locks, in the same order
  PERFORM pg_advisory_xact_lock(20261122, b) FROM unnest(ARRAY(SELECT DISTINCT hashtext(l.src::text || ':' || l.dst::text) & 255 FROM public.link l
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3) ORDER BY 1)) b;
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  UPDATE public.core_erasing SET last_change = false WHERE xid = pg_current_xact_id();
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  -- What they wrote on records that stay. A limit is a rule of that record and stays (work/limits.sql). What they used stays counted, as one
  -- sum without the acts, so an erase frees no limit. Each such record says that facts were taken out, so that who keeps a copy reads it again.
  -- None of the three names the person: they stand in the name of "all".
  WITH gone AS (DELETE FROM public.fact f WHERE (f.by = me OR f.by = ANY (t)) AND f.source <> 'core' AND left(f.source, 5) <> 'core:'
                   AND NOT (f.body->>'meter' IS NOT NULL AND f.body ? 'limit') RETURNING f.node, f.body),
       used AS (INSERT INTO public.fact (node, body, source)
                SELECT g.node, jsonb_build_object('meter', g.body->>'meter', 'use', sum((g.body->>'use')::bigint)), 'meter' FROM gone g
                 WHERE g.body->>'meter' IS NOT NULL AND g.body->>'use' IS NOT NULL GROUP BY g.node, g.body->>'meter' HAVING sum((g.body->>'use')::bigint) <> 0),
       told AS (SELECT public.core_erased_rec(g.node, count(*)) AS facts FROM gone g GROUP BY g.node)
  SELECT coalesce(sum(t.facts), 0) INTO nf2 FROM told t;
  UPDATE public.fact SET by = '00000000-0000-0000-0000-000000000001'
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.run_kept WHERE node = ANY (t);     -- an automation's runs, and what is kept of them (work/runs.sql)
  DELETE FROM public.run WHERE automation = ANY (t);
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and at a place that stays, what a release put there and that goes now with its maker
  DELETE FROM public.landed_name n WHERE n.scope = ANY (t) OR n.scope = me
     OR EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = n.scope AND d.name = n.package AND d.setup = ANY (t) AND d.scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  DELETE FROM public.run_due d WHERE d.automation = ANY (t) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = d.automation);
  DELETE FROM public.consent_used u WHERE u.who = me;

  DELETE FROM public.core_erasing WHERE xid = pg_current_xact_id();

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('core_erasing', 'work', 'with its transaction'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_fill', 'now', 'never'),
  ('search_doc_due', 'work', 'with its transaction'),  -- written and taken by the transaction that changed the record
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never')             -- the place of a fill; it holds no record
  ) t(name, class, ends) $$;

-- A fill now runs beside an erase only by core_fill_may: it takes core_erasing in share mode, 200 ms at most.
CREATE OR REPLACE FUNCTION core_fill_may(held boolean DEFAULT true) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE was text := current_setting('lock_timeout');
BEGIN
  IF held AND NOT public.core_fills_on() THEN RETURN false; END IF;
  PERFORM set_config('lock_timeout', '200ms', true);
  LOCK TABLE public.core_erasing IN SHARE MODE;
  PERFORM set_config('lock_timeout', was, true);
  RETURN true;
EXCEPTION WHEN lock_not_available THEN   -- the block's own setting goes back with it
  RETURN false;
END$$;
REVOKE ALL ON FUNCTION core_fill_may(boolean) FROM PUBLIC;

-- The consent fill's sweep also takes a use noted while its person was being erased.
CREATE OR REPLACE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wid bigint; i bigint; old timestamptz; walked boolean;
        who uuid[]; batch public.fact[];
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.consent IN (SELECT x.consent FROM public.consent_open x WHERE x.until <= now() LIMIT 500);
    DELETE FROM public.consent_used u WHERE (u.who, u.consent) IN
      (SELECT x.who, x.consent FROM public.consent_used x WHERE x.at < now() - interval '8 days' LIMIT 500);
    DELETE FROM public.consent_used u WHERE u.at > now() - interval '1 hour'   -- one noted while its person was being erased
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = u.who AND n.body = '{"kind":"Erased"}');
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
    wid := (v->>'id')::bigint;   -- by id, not by tx: on a database restored from a copy the copy's tx lie ahead of the new server's
    IF wid IS NULL THEN SELECT f.id + 1 INTO wid FROM public.fact f ORDER BY f.id DESC LIMIT 1; END IF;
    batch := ARRAY(SELECT x FROM public.fact x WHERE x.id < wid ORDER BY x.id DESC LIMIT 5000);
    i := cardinality(batch);
    SELECT array_agg(DISTINCT b.node) FILTER (WHERE public.core_consent_until(b) > now()), max(b.at) INTO who, old FROM unnest(batch) b;
    IF i > 0 THEN wid := batch[i].id; END IF;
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
      WHEN NOT walked THEN value || jsonb_build_object('id', wid)
      WHEN coalesce((v->>'pass')::int, 1) = 1 THEN value - 'id' || '{"pass": 2}'
      ELSE '{"done": true}' END WHERE key = 'consent_fill';   -- an ended fill leaves what a new brain has
    IF walked AND coalesce((v->>'pass')::int, 1) = 2 THEN RETURN c; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;
