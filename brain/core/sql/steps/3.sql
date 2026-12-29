-- What         the readers that decide by a record's newest fact take it by time, then number: a stop of erasing, the shape warning,
--              the trim of a package's releases, a release's stage, a record's end, the owner's loss and the loop cap. A base whose
--              numbers began again after a carry held newer facts under older numbers; by time they are newest
-- Access       nobody sees or changes anything they could not before: the functions keep their names, arguments, owners and rights;
--              only which of a record's facts counts as its newest changes, and on a base whose numbers rise with time it is the same one
-- Way back     the same functions as step 2 holds them, copied here as a new step; no row is written, so nothing else goes back
-- from_sql: 82d61fe4d0bc16f6
-- compat_min: 1
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_erase_stop(stop boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); now_op text;
BEGIN
  IF me IS NULL OR me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION 'only a person stops themselves for an erase' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF public.core_erased(me) THEN RETURN false; END IF;
  now_op := (SELECT f.body->>'op' FROM public.fact f WHERE f.node = me AND f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume')
              ORDER BY f.at DESC, f.id DESC LIMIT 1);
  IF (now_op = 'begin') = stop THEN RETURN false; END IF;
  IF NOT stop AND now_op IS NULL THEN RETURN false; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (me, jsonb_build_object('op', CASE WHEN stop THEN 'begin' ELSE 'resume' END), 'erase');
  RETURN true;
END$$;

CREATE OR REPLACE FUNCTION core_kind_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.at DESC, f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;

CREATE OR REPLACE FUNCTION core_releases_trim(me uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; k int := 0; was text := current_setting('core.caller', true); head text;
BEGIN
  IF me IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.caller', me::text, true);
  FOR r IN
    WITH rel AS (
      SELECT n.id, n.rev, b.b, row_number() OVER (PARTITION BY b.b->>'package' ORDER BY (SELECT m.at FROM public.fact m WHERE m.node = n.id AND m.source = 'core'
                                        AND m.body->>'op' = 'node.create') DESC NULLS LAST, h.seq DESC) AS newer
        FROM public.node_key x JOIN public.node n ON n.id = x.node
        JOIN public.core_creator c ON c.node = n.id AND c.holder = me
        JOIN public.record_head h ON h.node = n.id AND h.kind = 'PackageRelease'
        CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) b
       WHERE x.space = me AND x.own AND x.how < 3 AND x.key LIKE 'release:%'
         AND x.key = 'release:' || (b.b->>'package') || '@' || (b.b->>'version')),
    in_force AS (
      SELECT public.core_release_key(me, 'release:' || (public.b2_json(i.body)->>'release')) AS id
        FROM public.node_key y JOIN public.node i ON i.id = y.node
       WHERE y.space = me AND y.own AND y.key LIKE 'installed:%')
    SELECT rel.* FROM rel WHERE rel.newer > 3 AND NOT rel.b ? 'trimmed'
       AND NOT EXISTS (SELECT 1 FROM in_force f WHERE f.id = rel.id)
     ORDER BY rel.id
  LOOP
    head := jsonb_build_object('kind', 'PackageRelease', 'package', r.b->'package', 'version', r.b->'version', 'digest', r.b->'digest', 'trimmed', true)::text;
    INSERT INTO public.core_trimming VALUES (pg_current_xact_id(), r.id);
    UPDATE public.node SET body = head, rev = r.rev + 1 WHERE id = r.id;
    UPDATE public.node_rev SET prev = head WHERE node = r.id AND rev <= r.rev;
    DELETE FROM public.core_trimming WHERE xid = pg_current_xact_id() AND node = r.id;
    k := k + 1;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN k;
END$$;

CREATE OR REPLACE FUNCTION core_release_stage(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'stage' FROM public.fact f WHERE f.node = n AND f.source <> 'core' AND f.body->>'kind' = 'substrate' AND public.core_place_hand(f.by)
   ORDER BY f.at DESC, f.id DESC LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_node_end_from_facts() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- an undone end is no end
   ORDER BY f.node, f.at, f.id
$$;

CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    -- a kept node leaves the queue: its kind-7 link going queues it again (end_due_link); so does the setup "all"'s landing names, which
    -- only an operator ends
    CONTINUE WHEN cardinality(public.core_keepers(d.node)) > 0 OR public.core_landed_all(d.node) IS NOT NULL;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend: one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry, whose AFTER DELETE queues its own dependents
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": the newest of its owner.lost, kind-6 link records from this node and undos is an owner.lost (read from the newest back)
    lost := coalesce((SELECT f.body->>'op' = 'owner.lost' FROM public.fact f WHERE f.node = d.node AND f.source = 'core'
                        AND (f.body->>'op' IN ('owner.lost', 'node.unend')
                             OR (f.body->>'side' = 'src' AND f.body->>'kind' = '6' AND f.body->>'op' IN ('link.add', 'link.remove')))
                      ORDER BY f.at DESC, f.id DESC LIMIT 1), false);
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;

CREATE OR REPLACE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_change(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;   -- a reader spends nothing
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.at DESC, f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  INSERT INTO public.meter AS m (node, key, lim) VALUES (core_cap_charge.node, key, cap)
    ON CONFLICT ON CONSTRAINT meter_pkey DO UPDATE SET lim = EXCLUDED.lim WHERE m.lim <> EXCLUDED.lim;
  PERFORM public.core_meter_add(core_cap_charge.node, key, 1);
END$$;
