-- Erase: the one door through append-only. A caller erases themselves, nobody else.
--   goes    every node that is theirs alone (below) with every fact on it; every fact they, or such a node, wrote elsewhere that is not the
--           change record;
--           every link that touches these nodes or the caller, with what is derived from them; their tool sessions
--   stays   the caller's node as a tombstone, body {"kind":"Erased"}: the change record of their acts on other people's nodes names that
--           id; and a receipt, one fact (source `erase`) with the act's hash and counts
--           a node that goes but wrote on a record that stays leaves a tombstone too, for the same reason: no link, no text, one `erase` fact
--           a setup of theirs that others put in force on their own group or collection: its rules stay in force there, from the copy the
--           database made then (packages/kinds.sql), and only the link to the setup goes
--           a record nobody else may change for good: it stays readable to whom it is now and changeable by nobody, with no link to the
--           caller left on it, and nobody gets a new right; the health report counts such records (core_stranded_count)
--   open    text the caller wrote into other people's nodes is not redacted
-- It locks only the rows of what it erases; the guards on fact and link are lifted by a row of core_erasing, for this erase's transaction
-- only (access/guard.sql). The first operator is refused.
SET ROLE core_owner;

-- A "machine" is an identity that is no person's: an automation, the worker.
-- The machines among h. A machine is an identity that is no person's and stands for nobody:
--   · the connections identity, or an identity the operator or a keeper made of kind Identity (an automation's), with no member at all
--   · the keeper of a place (packages/places.sql)
--   · a group the operator or a keeper made, with members, all of them such identities at any depth
CREATE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); c uuid := public.core_rule_connections(); r uuid[];
BEGIN
  WITH k AS (SELECT n.id, n.by, CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END AS kind
               FROM public.node n WHERE n.id = ANY (h)),
       lone AS (                                  -- an identity that stands for nobody: no member closure at all
         SELECT n.id FROM public.node n
          WHERE (n.id = c OR public.core_keeps_place(n.id) OR ((n.by = op OR public.core_keeps_place(n.by)) AND (CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END) = 'Identity'))
            AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = n.id AND m.kind = 1 AND m.node <> n.id))
  SELECT coalesce(array_agg(DISTINCT x), '{}') INTO r FROM (
    SELECT k.id AS x FROM k WHERE EXISTS (SELECT 1 FROM lone WHERE lone.id = k.id)
    UNION ALL
    SELECT k.id FROM k WHERE (k.by = op OR public.core_keeps_place(k.by)) AND k.kind = 'Group'
       AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id)
       AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id
                          AND NOT EXISTS (SELECT 1 FROM lone WHERE lone.id = m.node))) u WHERE x IS NOT NULL;
  RETURN r;
END$$;

-- The nodes among ns that somebody outside `us` may change, see or is a member of while it lasts; the operator counts only for change.
CREATE FUNCTION core_erase_held(ns uuid[], us uuid[], op uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT o.dst), '{}') FROM public.link o
   WHERE o.dst = ANY (ns) AND o.kind IN (1, 2, 3) AND (o.until IS NULL OR o.until > now()) AND o.src <> ALL (us) AND (o.kind = 3 OR o.src <> op) $$;

-- A node is the caller's alone when only the caller and machines may change it, and only they and the operator itself see it or are
-- members of it. Of those, these go:
--   A  each one the caller may change for good, in no collection
--   B  each one the caller may see and some machine may change, in no collection: what an automation keeps for the caller
--   C  then, until nothing is added, each one filed only in collections already taken
--   D  what the core keeps about the caller: their sign-in's record and their budget; and each record of a kind declared erase.person:<Kind>
--      whose named field holds the caller's id, when no other person sees or changes it. The setup that declares it declares the kind too
-- Any other node somebody else may change, see or is a member of stays, and so does what is filed in a shared collection. So does a node of a
-- kind declared erase.keep:<Kind>, with no link to the caller, but for kinds the core itself writes: a permission, a connection and a credential
-- of theirs are never kept. A right that ran out counts for nobody. A group only the caller is in and may change
-- stands for the caller here, and its keeper for nobody: what a release put there goes with the group, under the same tests, and the keeper too.
CREATE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

-- The webhooks an erase of the caller must switch off first, whatever the caller sees now: those the caller made, on any group, and every one
-- on a group that goes. The API writes each hook of a group as a fact on it (source `connections`, kind `group-hook`).
CREATE FUNCTION core_erase_hooks() RETURNS TABLE (node uuid, hook text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE me uuid := public.core_caller(); t uuid[] := public.core_erase_set(me);
BEGIN
  RETURN QUERY SELECT DISTINCT f.node, f.body->>'hook_id' FROM public.fact f
    WHERE f.body->>'kind' = 'group-hook' AND f.source = 'connections' AND (f.by = me OR f.by = ANY (t) OR f.node = ANY (t));
END$$;

-- The mark on a record that stays: how many facts an erase took out of it. Who may change the record reads it. Returns that number.
CREATE FUNCTION core_erased_rec(n uuid, facts bigint) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_build_object('op', 'removed', 'facts', facts), 'core:erase') RETURNING facts $$;

-- The maker's place on a record gives rights nobody else has: to end what the maker gave, and to put a setup in force on it. When the maker was
-- erased the place goes to the living person who had a lasting right to change the record of their own before the erase, the longest held.
-- When nobody had, the place stays with the maker's tombstone, and whoever may still change the record ends what the maker gave.
CREATE FUNCTION core_creator_heir(n uuid, gone uuid[]) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src FROM public.link l JOIN public.node h ON h.id = l.src
   WHERE l.dst = n AND l.kind = 3 AND l.until IS NULL AND public.b2_json(h.body)->>'kind' = 'Person' AND l.src <> ALL (gone)
     AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)
     AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = l.src AND e.source = 'erase' AND e.body->>'op' = 'erase')
   ORDER BY l.seq LIMIT 1 $$;
CREATE FUNCTION core_creator_pass(gone uuid[]) RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH moved AS (UPDATE public.core_creator c SET holder = h.heir
                   FROM (SELECT c2.node, public.core_creator_heir(c2.node, gone) AS heir FROM public.core_creator c2
                          WHERE c2.holder = ANY (gone) AND c2.node <> c2.holder) h
                  WHERE c.node = h.node AND h.heir IS NOT NULL RETURNING 1)
  SELECT count(*) FROM moved $$;

-- Records whose maker was erased and still has the place while somebody could take it on. Nothing calls the repair: it changes who may end a
-- right, so whoever runs this brain decides, after the check.
CREATE FUNCTION core_creator_count() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_creator c WHERE c.node <> c.holder
     AND (NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
          OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase'))
     AND public.core_creator_heir(c.node, ARRAY[c.holder]) IS NOT NULL $$;
CREATE FUNCTION core_creator_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_creator_pass(ARRAY(SELECT DISTINCT c.holder FROM public.core_creator c
           WHERE NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
              OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase'))) $$;

-- Whether somebody may still change record n for good, on it or on a collection it is in: "all", a living identity that was not erased, or a
-- group with such a member.
CREATE FUNCTION core_changed_by_someone(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link c WHERE c.kind = 3 AND c.until IS NULL
                    AND c.dst = ANY (ARRAY(SELECT n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = n AND a.kind = 5))
                    AND NOT public.core_keeps_place(c.src, c.dst)
                    AND (c.src = '00000000-0000-0000-0000-000000000001'
                         OR EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = c.src AND m.kind = 1 AND NOT public.core_keeps_place(m.node)
                                       AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = m.node)
                                       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = m.node)
                                       AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = m.node AND f.source = 'erase' AND f.body->>'op' = 'erase'))
                         OR (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = c.src)
                             AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = c.src)
                             AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.src AND f.source = 'erase' AND f.body->>'op' = 'erase')))) $$;

-- Whether record n is one an erase left that nobody may change for good: its maker's place is a tombstone's, or no lasting right to change
-- it is left but a tombstone's, and nobody may change it.
CREATE FUNCTION core_erase_locked(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder <> n
                    AND EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.holder AND e.source = 'erase' AND e.body->>'op' = 'erase'))
          OR (EXISTS (SELECT 1 FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase')
              AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = n AND c.kind = 3 AND c.until IS NULL AND NOT public.core_keeps_place(c.src, c.dst)
                                 AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.src AND e.source = 'erase' AND e.body->>'op' = 'erase'))))
     AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = n AND e.source = 'erase' AND e.body->>'op' = 'erase')
     AND NOT public.core_changed_by_someone(n) $$;

-- Records an erase left that nobody may change for good: still read by whom they were, changed by nobody: those whose maker is a tombstone,
-- those a tombstone still holds a right to change on, and, once anyone was erased, those with no lasting right to change left on them.
-- locked counts them; timed, those of them nobody reads but by rights that end, so that no one reads them once the last runs out.
CREATE FUNCTION core_stranded() RETURNS TABLE (locked bigint, timed bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH gone AS (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase'),
       s AS (SELECT x.n FROM (SELECT l.dst AS n FROM public.link l JOIN gone g ON g.node = l.src WHERE l.kind = 3 AND l.dst <> l.src
                               UNION SELECT c.node FROM public.core_creator c JOIN gone g ON g.node = c.holder WHERE c.node <> c.holder
                               UNION SELECT o.id FROM public.node o WHERE EXISTS (SELECT 1 FROM gone)
                                        AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = o.id AND c.kind = 3 AND c.until IS NULL AND NOT public.core_keeps_place(c.src, c.dst)
                                                           AND c.src NOT IN (SELECT node FROM gone))) x
              WHERE x.n NOT IN (SELECT node FROM gone) AND NOT public.core_changed_by_someone(x.n))
  SELECT count(*), count(*) FILTER (WHERE
           EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until > now() AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5)))
           AND NOT EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until IS NULL AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5))))
    FROM s $$;

-- An erase stops the person first, in a transaction of its own, before anything outside the brain is told to end what is theirs: from the
-- mark 'begin' on, every door of the API refuses them as ended, so no connection, hook or sign-in is made between those calls and the erase.
-- 'resume' takes the stop back when the erase did not run. Only the person marks themselves; the erase itself reads neither.
CREATE FUNCTION core_erase_stop(stop boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); now_op text;
BEGIN
  IF me IS NULL OR me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION 'only a person stops themselves for an erase' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN RETURN false; END IF;
  now_op := (SELECT f.body->>'op' FROM public.fact f WHERE f.node = me AND f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume')
              ORDER BY f.id DESC LIMIT 1);
  IF (now_op = 'begin') = stop THEN RETURN false; END IF;
  IF NOT stop AND now_op IS NULL THEN RETURN false; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (me, jsonb_build_object('op', CASE WHEN stop THEN 'begin' ELSE 'resume' END), 'erase');
  RETURN true;
END$$;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  DELETE FROM public.release_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named)) OR holder = me OR scope = ANY (t) OR scope = me;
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

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_erase_self(text), core_erase_hooks(), core_erase_stop(boolean) TO core_app;
