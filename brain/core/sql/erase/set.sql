-- What an erase takes: the records that are the caller's alone, the machines that stand for nobody, and the hooks to switch
-- off first. The erase itself is erase/erase.sql.
SET ROLE core_owner;

-- The machines among h. A machine is an identity that is no person's and stands for nobody:
--   · the connections identity, or an identity the operator or a keeper made of kind Identity (an automation's), with no member at all
--   · the keeper of a place (packages/places.sql)
--   · a group the operator or a keeper made, with members, all of them such identities at any depth
CREATE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); c uuid := public.core_rule_connections(); r uuid[];
BEGIN
  WITH k AS (SELECT n.id, n.by, w.kind FROM public.node n LEFT JOIN public.node_now w ON w.node = n.id WHERE n.id = ANY (h)),   -- kinds as the heads hold them
       near AS (SELECT x FROM unnest(h) x UNION SELECT m.node FROM public.closure m WHERE m.anc = ANY (h) AND m.kind = 1),   -- h and its members
       lone AS (                                  -- an identity among them that stands for nobody: no member closure at all
         SELECT n.id FROM near JOIN public.node n ON n.id = near.x
          WHERE (n.id = c OR public.core_keeps_place(n.id) OR ((n.by = op OR public.core_keeps_place(n.by)) AND (SELECT w.kind FROM public.node_now w WHERE w.node = n.id) = 'Identity'))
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
   WHERE o.dst = ANY (ns) AND o.kind IN (1, 2, 3) AND (o.until IS NULL OR o.until > now()) AND o.src <> ALL (us) AND (o.kind = 3 OR o.src IS DISTINCT FROM op) $$;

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
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst IS DISTINCT FROM op;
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
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src IS DISTINCT FROM op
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
              WHERE dc.key LIKE 'erase.person:%' AND public.b2_json(n.body) ->> (dc.value #>> '{}') = me::text AND n.id <> me AND n.id IS DISTINCT FROM op
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.kind IN (1, 2, 3) AND (s.until IS NULL OR s.until > now()) AND s.src IS DISTINCT FROM op AND s.src <> ALL (self)
                                   AND s.dst = ANY (ARRAY(SELECT n.id UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n.id AND c.kind = 5))
                                   AND s.src <> ALL (public.core_erase_machines(ARRAY[s.src]))));
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as a landing reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing,
  -- nor does one on a permission, a connection or a credential: those are the core's kinds, and a person's end with them.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN public.node_now k ON k.node = n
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
