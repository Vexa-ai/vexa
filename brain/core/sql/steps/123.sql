-- What         an erase gives no stranger a right: a record that would be left with nobody else to change it stays readable to whom it is now and
--              changeable by nobody, with no link to the person left on it; and an erase is not refused any more when a record of the
--              person's own wrote on others' records. An install says such a record when it no longer fits its kind, and passes it by
-- Rows         none is written, changed or deleted by the step. The health report gets two numbers, no fault: core_stranded_count, the records an
--              erase left that nobody may change, and core_stranded_timed_count, those of them read only by rights that end.
--              A third number, core_creator_count: records whose erased maker still has the maker's place while a living person had a lasting
--              right to change them; core_creator_repair gives the place on, only when whoever runs the brain calls it
-- Access       at an erase, from this step on. WIDER, two things only: the maker's place on a record goes to the living person who had a lasting
--              right of their own to change it before the erase, the longest held; and where nobody had, the place stays with the tombstone and
--              whoever may still change the record may end what the erased maker gave. NARROWER: what the erased person gave on others'
--              records ends, but for the last right to change one. Nobody new reads or changes anything.
--              NARROWER also: the first right to change a record is let in only for a record made in that statement, so a record an erase left with
--              no right to change on it cannot be taken by anyone, whatever function writes the link
--              GONE with the person, where it stayed before: a record on which somebody else's right to change ran out and nobody else sees;
--              records of a kind declared erase.person:<Kind> that nobody else reads; a group only they were in; what
--              their own records wrote on others' records, but the change record, limits and the sum of what was used; the tool sessions of
--              their records; and the whole erase, where that refusal stopped it. A record that stays named as a writer keeps its id only
--              STAYS, where it went before: the limits the person set on others' records and one sum of what they used there, and a mark that says
--              how many facts went. None of the three names the person: they stand in the name of "all"
--              STOPPED first: an erase marks the person 'begin' in a transaction of its own before the broker is told, and every door refuses
--              them as ended from then on; 'resume' takes it back when the erase did not run (core_erase_stop, the person's own only)
-- Use          a use given back (zero or less) on a meter whose limit a newer setup dropped goes through, so long as the sum stays at zero or more
-- Speed        the tools landed for the caller are found by the records' heads, and only a record with no head is read for its kind
-- Way back     a new step with the functions of step 122; the functions this step adds are then called by nothing
-- from_sql: 31cc4c6e7942417d
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_laws(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE told boolean := false; me uuid := public.core_caller(); adding boolean := op <> 'end'; ok boolean; why text; opg boolean := false; g uuid; passed boolean := false;
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF op = 'make' THEN
    ok := l.dst IS NULL OR public.core_in_group(me, l.dst);
    RETURN (ok, CASE WHEN NOT ok THEN 'only a member of the group writes a node in its key space' END, false)::public.core_answer;
  END IF;
  IF l.kind IN (1, 5) THEN
    why := CASE WHEN adding THEN 'it needs the right to change both ends' ELSE 'it needs the right to change either end, or to be the one that leaves' END;
    IF l.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF l.kind = 1 AND g IS NOT NULL AND (l.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members', and so is every group inside it, at any depth: a member adds and removes any member, a member
      -- leaves. Its first member only is added by the group's creator, while it has none
      opg := public.core_is_operator(me)
             OR (adding AND l.dst = g AND public.core_may_change(l.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(l.src) AND opg ELSE l.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator unseen
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = l.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
      IF NOT ok THEN why := 'only an operator changes who is in the operators'' group, and each person agrees to it'; END IF;
    ELSE
      opg := public.core_may_change(l.dst);
      ok := CASE WHEN adding THEN public.core_may_change(l.src) AND opg
                 ELSE l.src = me OR public.core_may_change(l.src) OR opg END;
    END IF;
    -- a holder of change on the group adds a person who consented to exactly this group
    IF op = 'add' AND l.kind = 1 AND opg AND (NOT ok OR (l.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src))) THEN
      passed := public.core_consent(l.src, l.dst) IS NOT NULL;
      ok := ok OR passed;
    END IF;
  ELSIF l.kind IN (2, 3) THEN
    why := CASE WHEN adding THEN 'it needs the right to change the record' ELSE 'a right is ended by its holder or by one who may change the record; what the maker gave, by the maker or the holder' END;
    IF op = 'add' AND l.kind = 3 AND l.src = me AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3)
       AND pg_trigger_depth() > 1 AND current_setting('core.new_node', true) = l.dst::text
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.dst) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(l.dst);
    ELSE
      ok := l.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = l."by"
                                                   AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = k.holder AND e.source = 'erase' AND e.body->>'op' = 'erase'))
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = me)
                               ELSE public.core_may_change(l.dst) END;
    END IF;
  ELSIF l.kind = 110 AND l.src = everyone THEN
    ok := public.core_is_operator(me); why := 'only an operator puts a setup in force for everyone';
  ELSE
    ok := CASE WHEN l.kind = 7 AND NOT adding THEN public.core_may_change(l.src) OR public.core_may_change(l.dst)
               ELSE public.core_may_change(l.src) AND (NOT adding OR CASE l.kind WHEN 6 THEN public.core_may_see(l.dst) WHEN 7 THEN public.core_may_change(l.dst) ELSE true END) END;
    why := CASE WHEN l.kind = 7 AND adding THEN 'it needs the right to change both ends' ELSE 'it needs the right to change the record the link starts from' END;
  END IF;
  -- checked after the rights above, for every caller
  IF ok AND l.kind = 3 AND NOT adding AND l.src <> me THEN
    IF l.src = l.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = l.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND l.kind = 3 AND op = 'add' AND l.src = l.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
     AND EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3) THEN
    ok := false; why := 'only a person holds a right on itself';                 -- a holder nobody can act as
  END IF;
  IF ok AND l.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) AND l.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = l.src) THEN
      ok := false; why := 'a person joins a group by their own hand, by their consent or with a signed pass';
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.dst) AND l.dst <> me THEN
      ok := false; why := 'nobody joins a person but by that person''s own hand';
    ELSIF EXISTS (SELECT 1 FROM public.link x WHERE x.src = l.dst AND x.kind = 5) THEN
      ok := false; told := true; why := 'a group is never filed in a collection';
    END IF;
  END IF;
  -- landing a setup takes the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND l.kind = 110 AND adding THEN
    IF NOT (CASE WHEN l.src = everyone THEN public.core_is_operator(me)
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.src AND k.holder = me) END) THEN
      ok := false; why := 'a setup is put in force by the one who made the group or collection';
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      ok := false; told := true; why := 'a setup is landed only when its body carries a number from 1 to 1,000,000';
    END IF;
  END IF;
  IF ok AND l.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
                                       OR EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.src AND x.kind = 1)) THEN
    ok := false; why := 'a person or a group is never filed in a collection';
  END IF;
  IF l.kind = 5 AND adding AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.src AND public.b2_json(n.body)->>'kind' = 'Group') THEN
    ok := false; told := true; why := 'a group is never filed in a collection';  -- one with no member yet
  END IF;
  -- a new record's first change link may be of "all" when "all" writes it
  IF adding AND l.src = everyone AND l.kind IN (2, 3) AND NOT public.core_public_grantor(me)
     AND NOT (op = 'add' AND l.kind = 3 AND me = everyone AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = l.dst AND x.kind = 3)) THEN
    ok := false; told := true; why := 'only the operator group makes a record readable by everyone';
  END IF;
  IF adding AND l.kind = 5 AND l.dst <> everyone
     AND EXISTS (SELECT 1 FROM public.link a
                  WHERE a.dst = ANY (ARRAY[l.dst] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = l.dst AND c.kind = 5))
                    AND a.kind IN (2, 3) AND a.src = everyone AND (a.until IS NULL OR a.until > now())) AND NOT public.core_public_grantor(me) THEN
    ok := false; told := true; why := 'everyone may see that collection: filing a record there makes it readable by everyone, and only the operator group does that';
  END IF;
  -- a right given until a time is not made longer by the one it was given to, alone or through a group
  IF ok AND op = 'renew' AND l.kind IN (2, 3)
     AND (l.src = me OR (EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.kind = 1 AND c.anc = l.src)
                         AND NOT public.core_changes_apart(me, l.src, l.kind, l.dst))) THEN
    ok := false; why := 'nobody moves the end of a right they hold to a later time';
  END IF;
  -- a bounded caller gives up its own grant or leaves; it adds none, and removes nobody else's. What it may add is its own person
  -- node's first change link, which the core writes
  IF ok AND l.kind IN (1, 2, 3, 5) AND public.core_bounded_until() IS NOT NULL THEN
    ok := CASE WHEN NOT adding THEN l.src = me
               ELSE op = 'add' AND l.kind = 3 AND pg_trigger_depth() > 1 AND l.src = me AND l.dst = me AND l.until IS NULL
                    AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.dst = me AND x.kind IN (2, 3)) END;
    told := false; why := 'a session with a time bound gives no right, joins and files nothing, and ends only its own';
  END IF;
  RETURN (ok, CASE WHEN ok IS NOT TRUE THEN why END, told)::public.core_answer;   -- a link with an end missing is not known here: the table refuses it
END$$;

CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b timestamptz := public.core_bounded_until(); bt text := current_setting('core.bounded', true); op uuid;
BEGIN
  IF public.core_caller_ended() THEN RAISE EXCEPTION 'caller % has ended: no new node', me USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.new_node', NEW.id::text, true);   -- the one node whose first change link core_laws lets in
  IF b IS NULL OR NEW.id = me THEN
    INSERT INTO public.link (src, dst, kind) VALUES (me, NEW.id, 3);
    INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, me);
    RETURN NULL;
  END IF;
  op := public.core_operator();
  IF op IS NULL OR op = me THEN RAISE EXCEPTION 'a bounded caller needs an operator other than itself' USING ERRCODE = '42501'; END IF;
  -- the two links are the operator's acts, stamped by = operator (as core_join acts as each side): the sweep never counts
  -- them as the maker's, and the laws protect them as the creator's. The caller and the mark are put back before anything else runs.
  PERFORM set_config('core.caller', op::text, true); PERFORM set_config('core.bounded', '', true);
  INSERT INTO public.link (src, dst, kind) VALUES (op, NEW.id, 3);               -- the node's first change link: the operator's, lasting
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, op);
  INSERT INTO public.link (src, dst, kind, until) VALUES (me, NEW.id, 3, b);     -- the maker's change, ending at the bounded time
  PERFORM set_config('core.caller', me::text, true); PERFORM set_config('core.bounded', bt, true);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_filing_stale() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.w, q.n FROM (SELECT DISTINCT l.by AS w, CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AS n FROM public.link l
            WHERE l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = l.by)
              AND NOT (EXISTS (SELECT 1 FROM public.fact e WHERE e.node = l.by AND e.source = 'erase' AND e.body->>'op' = 'erase')
                       AND EXISTS (SELECT 1 FROM public.fact m WHERE m.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND m.by = l.by
                                      AND m.source = 'core' AND m.body->>'op' = 'node.create'))) q
   WHERE NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = q.n AND a.kind = 3 AND a.by <> q.w AND (a.until IS NULL OR a.until > now())
                        AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT q.w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = q.w AND c.kind = 1
                                                                UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)))
     AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.src = q.n AND i.kind = 5 AND i.by <> q.w AND (i.until IS NULL OR i.until > now())
                        AND public.core_changes_as(q.w, i.dst))
$$;

CREATE OR REPLACE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; self uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  -- a group only the caller is in and only the caller may change stands for the caller
  self := me || ARRAY(SELECT DISTINCT g.dst FROM public.link g WHERE g.src = me AND g.kind IN (1, 3) AND g.dst <> me
     AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node = me)
     AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node NOT IN (me, g.dst))
     AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = g.dst AND c.kind = 3 AND c.src NOT IN (me, g.dst) AND (c.until IS NULL OR c.until > now())));
  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = ANY (self) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self);

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                      AND o.src <> ALL (self || mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> op AND s.src <> ALL (self || mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3
                                                                            AND (l.until IS NULL OR l.until > now()))));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self) AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                          AND o.src <> ALL (self || mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> op AND s.src <> ALL (self || mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  t := ARRAY(SELECT x FROM unnest(t) x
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
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
END$$;

CREATE OR REPLACE FUNCTION core_creator_heir(n uuid, gone uuid[]) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src FROM public.link l JOIN public.node h ON h.id = l.src
   WHERE l.dst = n AND l.kind = 3 AND l.until IS NULL AND public.b2_json(h.body)->>'kind' = 'Person' AND l.src <> ALL (gone)
     AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)
     AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = l.src AND e.source = 'erase' AND e.body->>'op' = 'erase')
   ORDER BY l.seq LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_creator_pass(gone uuid[]) RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH moved AS (UPDATE public.core_creator c SET holder = h.heir
                   FROM (SELECT c2.node, public.core_creator_heir(c2.node, gone) AS heir FROM public.core_creator c2
                          WHERE c2.holder = ANY (gone) AND c2.node <> c2.holder) h
                  WHERE c.node = h.node AND h.heir IS NOT NULL RETURNING 1)
  SELECT count(*) FROM moved $$;

CREATE OR REPLACE FUNCTION core_creator_count() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_creator c WHERE c.node <> c.holder
     AND (NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
          OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase'))
     AND public.core_creator_heir(c.node, ARRAY[c.holder]) IS NOT NULL $$;

CREATE OR REPLACE FUNCTION core_creator_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_creator_pass(ARRAY(SELECT DISTINCT c.holder FROM public.core_creator c
           WHERE NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.holder)
              OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.holder AND f.source = 'erase' AND f.body->>'op' = 'erase'))) $$;

CREATE OR REPLACE FUNCTION core_changed_by_someone(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link c WHERE c.kind = 3 AND c.until IS NULL
                    AND c.dst = ANY (ARRAY(SELECT n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = n AND a.kind = 5))
                    AND (c.src = '00000000-0000-0000-0000-000000000001'
                         OR EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = c.src AND m.kind = 1
                                       AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = m.node)
                                       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = m.node)
                                       AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = m.node AND f.source = 'erase' AND f.body->>'op' = 'erase'))
                         OR (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = c.src)
                             AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = c.src)
                             AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = c.src AND f.source = 'erase' AND f.body->>'op' = 'erase')))) $$;

CREATE OR REPLACE FUNCTION core_erase_locked(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder <> n
                    AND EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.holder AND e.source = 'erase' AND e.body->>'op' = 'erase'))
          OR (EXISTS (SELECT 1 FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase')
              AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = n AND c.kind = 3 AND c.until IS NULL
                                 AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.src AND e.source = 'erase' AND e.body->>'op' = 'erase'))))
     AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = n AND e.source = 'erase' AND e.body->>'op' = 'erase')
     AND NOT public.core_changed_by_someone(n) $$;

CREATE OR REPLACE FUNCTION core_stranded() RETURNS TABLE (locked bigint, timed bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH gone AS (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase'),
       s AS (SELECT x.n FROM (SELECT l.dst AS n FROM public.link l JOIN gone g ON g.node = l.src WHERE l.kind = 3 AND l.dst <> l.src
                               UNION SELECT c.node FROM public.core_creator c JOIN gone g ON g.node = c.holder WHERE c.node <> c.holder
                               UNION SELECT o.id FROM public.node o WHERE EXISTS (SELECT 1 FROM gone)
                                        AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = o.id AND c.kind = 3 AND c.until IS NULL
                                                           AND c.src NOT IN (SELECT node FROM gone))) x
              WHERE x.n NOT IN (SELECT node FROM gone) AND NOT public.core_changed_by_someone(x.n))
  SELECT count(*), count(*) FILTER (WHERE
           EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until > now() AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5)))
           AND NOT EXISTS (SELECT 1 FROM public.link r WHERE r.kind IN (2, 3) AND r.until IS NULL AND r.src NOT IN (SELECT node FROM gone)
                      AND r.dst = ANY (ARRAY(SELECT s.n UNION ALL SELECT a.anc FROM public.closure a WHERE a.node = s.n AND a.kind = 5))))
    FROM s $$;

CREATE OR REPLACE FUNCTION core_erase_stop(stop boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  t := public.core_erase_set(me);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.fact DISABLE TRIGGER fact_meter_i;     -- a sum written below is already in the counter
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  ALTER TABLE public.link DISABLE TRIGGER rules_land;       -- a landing is never taken back, but by the erase of one of its ends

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
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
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
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me;            -- what was in force on what goes
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me;
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.fact ENABLE TRIGGER fact_meter_i;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^lease[.]guard:[A-Z][A-Za-z0-9]{0,63}$' THEN true
    WHEN k ~ '^write[.]rule:(automation|task|connector|open|plain):(add|end):(see|change|in):(any|self|connections):[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true
    WHEN k ~ '^erase[.]person:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true   -- a kind whose records about a person go with them
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- a kind whose records a person's erase keeps, unlinked
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease|write|erase)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim', 'per'))
         AND (NOT v ? 'per' OR (jsonb_typeof(v->'per') = 'string' AND v->>'per' ~ '^record([.][A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$'
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- per, a record field path (reading/conditions.sql)
      THEN k || ' is {title, kind, where, show?, lim?, per?}: per is a record field path, record.<field>[.<field>]'
    WHEN k LIKE 'lease.guard:%' AND NOT coalesce(jsonb_typeof(v) = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'allow')
         AND (NOT v ? 'allow' OR (jsonb_typeof(v->'allow') = 'object' AND (SELECT count(*) FROM jsonb_object_keys(v->'allow')) BETWEEN 1 AND 8
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'allow') e WHERE e.key !~ '^[a-z][a-z0-9_]{0,63}$' OR jsonb_typeof(e.value) <> 'string'
                                                                      OR length(e.value #>> '{}') > 200))), false)
      THEN k || ' is {} or {allow: {field: text, ...}}: 1 to 8 fields'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
    WHEN k LIKE 'write.rule:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'erase.person:%' AND (jsonb_typeof(v) <> 'string' OR v #>> '{}' !~ '^[a-z][a-z0-9_]{0,63}$') THEN k || ' is the name of a field'
    WHEN k LIKE 'erase.keep:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
  END $$;

CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid))
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended
     AND (EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = l.src AND h.kind = 'Tool')          -- the head first; the body only
          OR (NOT EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = l.src) AND public.core_kind_of(l.src) = 'Tool'))   -- of a record with none
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id, t.by
$$;

CREATE OR REPLACE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE st public.core_release_record; own public.core_release_record[]; rel jsonb; rname text; d jsonb := '{}'; f jsonb; ended jsonb := '[]'; moved jsonb := '[]'; marks jsonb; passed jsonb; again jsonb := '[]'; bad jsonb;
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  SELECT r.* INTO st FROM unnest(recs) r WHERE r.body->>'kind' = 'Setup';
  SELECT r.body INTO rel FROM unnest(recs) r WHERE r.body->>'kind' = 'PackageRelease';
  rname := pkg || '@' || ver;
  own := public.core_release_own(recs);
  IF st.id IS NOT NULL THEN
    d := public.core_apply_diff(st.body->>'name', (SELECT jsonb_agg(jsonb_build_object('key', r.key, 'space', r.space, 'body', r.body, 'links', r.links, 'grants', r.grants) ORDER BY i)
                                          FROM unnest(own) WITH ORDINALITY r(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i)));
    IF jsonb_array_length(d->'conflicts') > 0 THEN
      SELECT jsonb_agg(jsonb_build_object('package', pkg, 'what', 'taken', 'name', coalesce(k.sent, c->>'key', c->>'id', st.sent), 'why',
               (c->>'why') || coalesce(': ' || CASE jsonb_typeof(c->'holder') WHEN 'array' THEN (SELECT string_agg(h, ', ') FROM jsonb_array_elements_text(c->'holder') h) ELSE c->>'holder' END, '')) ORDER BY x.o)
        INTO bad FROM jsonb_array_elements(d->'conflicts') WITH ORDINALITY x(c, o) LEFT JOIN unnest(own) k ON k.id::text = c->>'id';
      RETURN jsonb_build_object('ways', bad);
    END IF;
    IF rel IS NOT NULL THEN
      -- an automation is in one setup only: the worker runs what a setup in force holds
      SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 5) ORDER BY l.src), '[]') INTO moved FROM unnest(own) r JOIN public.link l ON l.src = r.id AND l.kind = 5
       WHERE r.body->>'kind' = 'Automation' AND (d->>'landing')::boolean AND l.dst::text = d#>>'{base,setup}';
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e->>'id', 'key', e->>'key',
             'says', CASE WHEN rel IS NOT NULL AND e->>'kind' IN ('Automation', 'Contribution') THEN 'retired by release:' || rname END)) ORDER BY o), '[]') INTO ended
      FROM jsonb_array_elements(d->'retire') WITH ORDINALITY x(e, o) JOIN public.node n ON n.id = (e->>'id')::uuid
     WHERE rel IS NULL OR public.core_release_may_end(n.id, public.b2_json(n.body));
  END IF;
  IF rel IS NOT NULL THEN
    ended := ended || coalesce((SELECT jsonb_agg(e) FROM jsonb_array_elements(public.core_release_retired(me, pkg, ver, recs)) e
                                 WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(ended) x WHERE x->>'id' = e->>'id')), '[]');
    -- everyone sees again what the release in force is kept against
    SELECT coalesce(jsonb_agg(jsonb_build_object('src', everyone, 'dst', n.id, 'kind', 2)), '[]') INTO again FROM public.node n
     WHERE n.id = public.core_release_key(me, rel->>'base') AND rel->>'base' LIKE 'release:%'
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = everyone AND l.dst = n.id AND l.kind = 2 AND l.until IS NULL);
  END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]') INTO f FROM public.core_release_fit(recs) x;
  marks := public.core_release_marks(recs, f, rname);
  SELECT coalesce(jsonb_agg(m || '{"stage": "passed by", "why": ["nobody may change it since an erase"]}'::jsonb) FILTER (WHERE public.core_erase_locked((m->>'id')::uuid)), '[]'),
         coalesce(jsonb_agg(m) FILTER (WHERE NOT public.core_erase_locked((m->>'id')::uuid)), '[]')
    INTO passed, marks FROM jsonb_array_elements(marks) m;
  RETURN jsonb_build_object('ways', '[]'::jsonb, 'plan', coalesce(d->'items', '[]'), 'base', d->'base', 'landing', coalesce(d->'landing', 'false'), 'setup', d->'setup', 'ended', ended, 'moved', moved,
    'beside', public.core_release_beside(public.core_release_rest(recs)), 'dropped', CASE WHEN rel IS NULL THEN '[]' ELSE public.core_release_dropped(me, pkg, ver, rel) END, 'again', again, 'fit', f, 'marks', marks, 'passed', passed,
    'held', (SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'what', 'misfits', 'name', m->>'id', 'why', format('%s does not fit (%s), and only who made it may take back the rights on it', m->>'id', m#>>'{why,0}')) ORDER BY m->>'id'), '[]')
               FROM jsonb_array_elements(marks) m WHERE NOT public.core_may_change((m->>'id')::uuid) OR (m->>'stage' = 'substrate' AND EXISTS (
                 SELECT 1 FROM public.link l JOIN public.core_creator c ON c.node = l.dst AND c.holder <> me WHERE l.dst = (m->>'id')::uuid AND l.kind = 3 AND l.src <> me AND c.holder IN (l.src, l.by)))),
    'taken', (SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 3) ORDER BY l.dst, l.src), '[]') FROM jsonb_array_elements(marks) m JOIN public.link l ON l.dst = (m->>'id')::uuid AND l.kind = 3
                WHERE m->>'stage' = 'substrate' AND l.src <> me));
END$$;

CREATE OR REPLACE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one at a time for each package, before any other lock; then one at a time for the names that are the whole brain's
  FOR mgr IN SELECT e->>'package' FROM jsonb_array_elements(heads) e ORDER BY 1 LOOP
    PERFORM pg_advisory_xact_lock(20261217, hashtext('apply:' || mgr));
  END LOOP;
  PERFORM pg_advisory_xact_lock(20261217, hashtext('apply'));
  every := public.core_release_read(me, releases);
  SELECT x.sent INTO mgr FROM unnest(every) x WHERE (x.body->>'kind' = 'Setup' AND x.body->>'name' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR (x.body->>'kind' IN ('Installed', 'PackageRelease') AND x.body->>'package' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR EXISTS (SELECT 1 FROM public.node n, public.b2_json(n.body) b WHERE n.id = x.id AND b->>'kind' IN ('Setup', 'Installed', 'PackageRelease')   -- what stands there now
                  AND CASE b->>'kind' WHEN 'Setup' THEN b->>'name' ELSE b->>'package' END <> heads->(x.rel - 1)->>'package') LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record % is another package''s: each names the package of its release', left(mgr, 80) USING ERRCODE = '22023'; END IF;
  SELECT array_agg(x.id ORDER BY i), array_agg(x.rel ORDER BY i) INTO made, made_in FROM unnest(every) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i);
  made := coalesce(made, '{}');
  parts := ARRAY(SELECT ROW(h.o, coalesce(y.recs, '{}'))::public.core_release_part FROM generate_series(1, jsonb_array_length(heads)) h(o)
                   LEFT JOIN (SELECT x.rel, array_agg(x ORDER BY x.o) AS recs FROM unnest(every) x GROUP BY x.rel) y ON y.rel = h.o ORDER BY h.o);
  every := NULL;
  SELECT jsonb_object_agg(e->>'package', jsonb_build_object('version', e->'version', 'ends', e->'ends', 'uses', e->'uses', 'names', public.core_release_declares(coalesce(y.release, '{}'), y.installed), 'declares', y.declares))
    INTO about FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) CROSS JOIN LATERAL (
      SELECT (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'PackageRelease'))[1] AS release, (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'Installed'))[1] AS installed,
             (SELECT coalesce(jsonb_agg(DISTINCT k), '[]') FROM unnest(parts[j.o].recs) x CROSS JOIN LATERAL (
                SELECT x.body->>'key' WHERE x.body->>'kind' = 'GlobalDeclaration'
                UNION SELECT jsonb_object_keys(x.body->'declares') WHERE x.body->>'kind' = 'Installed' AND jsonb_typeof(x.body->'declares') = 'object') d(k) WHERE k IS NOT NULL) AS declares
        FROM unnest(parts[j.o].recs) x) y;
  BEGIN
    FOR r IN SELECT o, e->>'package' AS pkg, e->>'version' AS ver, e->'uses' AS uses, nullif(e->'source', 'null') AS source FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
      recs := parts[r.o].recs;
      SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.what, c.name, c.why), '[]') INTO w FROM (
        SELECT * FROM public.core_release_needs(me, r.pkg, r.uses, recs, about, made)
        UNION SELECT * FROM public.core_release_older(me, r.pkg, r.ver, recs) WHERE cardinality(recs) > 0
        UNION SELECT 'older', r.ver, format('%s is in force in version %s', r.pkg, coalesce(i->>'version', 'none')) FROM public.core_release_body(me, 'installed:' || lower(r.pkg)) i
               WHERE cardinality(recs) = 0 AND i->>'version' <> r.ver
        UNION SELECT * FROM public.core_release_taken(me, r.pkg, recs, about) WHERE cardinality(recs) > 0
        UNION SELECT * FROM public.core_release_declared(r.pkg, recs, about)
        UNION SELECT * FROM public.core_release_never_runs(me, recs, made)
        UNION SELECT * FROM public.core_release_open(me, recs)
        UNION SELECT * FROM public.core_release_adopts(me, r.pkg, recs)) c;
      IF cardinality(recs) = 0 THEN p := public.core_release_leaves_with(me, r.pkg, r.ver);
      ELSE
        waits := public.core_release_waiting(recs, made, made_in);
        late := late || (SELECT coalesce(jsonb_agg(x || jsonb_build_object('package', r.pkg, 'state', 'same')), '[]') FROM jsonb_array_elements(waits) x);
        recs := public.core_release_ready(me, r.pkg, r.ver, public.core_release_until_then(recs, waits));
        p := public.core_release_plan(me, r.pkg, r.ver, recs);
        w := w || coalesce((SELECT jsonb_agg(x) FROM jsonb_array_elements(p->'ways') x WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(w) y WHERE y->>'what' = 'taken' AND y->>'name' = x->>'name')), '[]');
      END IF;
      ways := ways || w || coalesce(p->'held', '[]');
      CONTINUE WHEN jsonb_array_length(p->'ways') > 0;
      changes := changes || public.core_release_changes(r.pkg, recs, p);
      access := access || public.core_release_access(me, recs, p);
      fit := fit || coalesce((SELECT jsonb_agg(jsonb_build_object('kind', f->'kind', 'records', f->'records', 'misfits', jsonb_array_length(f->'misfits'), 'why', f#>'{misfits,0,why,0}') ORDER BY f->>'kind')
                                FROM jsonb_array_elements(p->'fit') f), '[]');
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks' || coalesce(p->'passed', '[]')) WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      deeper := deeper || jsonb_build_object('plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
        PERFORM public.core_kind_locks('{1,5,110}', '{}'); locked := true;
      END IF;
      PERFORM public.core_release_do(me, r.pkg, r.ver, recs, p, r.source);
    END LOOP;
    IF jsonb_array_length(ways) = 0 AND late <> '[]' THEN                             -- both ends are there now
      access := access || public.core_release_access(me, '{}', jsonb_build_object('plan', late, 'beside', '[]'::jsonb, 'again', '[]'::jsonb, 'moved', '[]'::jsonb, 'dropped', '[]'::jsonb, 'taken', '[]'::jsonb));
      changes := changes || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', x->'package', 'key', x->'key', 'change', 'changed') ORDER BY o), '[]') FROM jsonb_array_elements(late) WITH ORDINALITY z(x, o)
                              WHERE NOT changes @> jsonb_build_array(jsonb_build_object('package', x->'package', 'key', x->'key')));
      deeper := deeper || jsonb_build_object('late', late);
      PERFORM public.core_release_link(public.core_release_adds(late));
    END IF;
    IF jsonb_array_length(ways) = 0 THEN                                              -- asked of what is there now
      FOR r IN SELECT o, e->>'package' AS pkg FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
        ways := ways || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.name, c.why), '[]')
                           FROM public.core_release_never_runs(me, parts[r.o].recs, '{}') c);
      END LOOP;
    END IF;
    answer := jsonb_build_object('changes', changes, 'access', access, 'fit', fit, 'marked', marked, 'in_the_way', ways);
    answer := answer || jsonb_build_object('digest', encode(sha256(convert_to((answer || jsonb_build_object('fit', public.core_release_uncounted(fit), 'deeper', deeper))::text, 'UTF8')), 'hex'));
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;
  EXCEPTION WHEN SQLSTATE '22023' THEN                       -- everything the look wrote is taken back
    IF looked THEN RETURN answer || '{"dry_run": true}'; END IF;
    RAISE;
  END;
  IF looked_at <> answer->>'digest' THEN
    RAISE EXCEPTION 'what would happen is not what was looked at: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since', DETAIL = answer::text;
  ELSIF jsonb_array_length(ways) > 0 THEN
    RAISE EXCEPTION 'it cannot go in: %', (SELECT string_agg(format('%s: %s', x->>'package', x->>'why'), '; ') FROM jsonb_array_elements(ways) x)
      USING ERRCODE = '23514', CONSTRAINT = 'apply_in_the_way', DETAIL = answer::text;
  ELSIF only_these IS NOT NULL THEN
    kinds := ARRAY(SELECT DISTINCT k FROM (SELECT x->>'change' FROM jsonb_array_elements(changes) x UNION SELECT x->>'moves' FROM jsonb_array_elements(access) x
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")') z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

CREATE OR REPLACE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint; u bigint; l bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF a IS NULL THEN RETURN NEW; END IF;
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND (used + a <= lim OR (lim IS NULL AND a <= 0));   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF l IS NULL THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
END$$;

-- the health report: the numbers of what an erase left that nobody may change, and of makers' places that could pass on
CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint; m bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault: live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
  -- listed, not a fault: people deleted before their delete took their sign-in's record too; it still holds the verified email
  name := 'core_deleted_sign_ins'; faults := (SELECT count(*) FROM (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase') g
     WHERE EXISTS (SELECT 1 FROM public.fact v WHERE v.node = public.core_key_id_of(public.core_operator(), 'identity:' || g.node)
                      AND v.source = 'signin' AND v.body->>'kind' = 'verified_email')); RETURN NEXT;
  -- a number, not a fault: how many people signed in by the open sign-up, by their budget records; no id
  name := 'core_open_people_count'; faults := (SELECT count(*) FROM public.record_head h JOIN public.node n ON n.id = h.node
     WHERE h.kind = 'Budget' AND n.id = public.core_key_id_of(public.core_operator(), 'node-budget:' || (public.b2_json(n.body)->>'of'))); RETURN NEXT;
  -- numbers, not faults: records an erase left that nobody may change for good, and of them those read only by rights that end
  SELECT x.locked, x.timed INTO n, m FROM public.core_stranded() x;
  name := 'core_stranded_count'; faults := n; RETURN NEXT;
  name := 'core_stranded_timed_count'; faults := m; RETURN NEXT;
  -- and what was given under rights that have run out since, and still stands
  name := 'core_lapse_count'; faults := public.core_lapse_count(); RETURN NEXT;
  -- a number, not a fault: places of makers an erase took that a living holder of change could take, for core_creator_repair
  name := 'core_creator_count'; faults := public.core_creator_count(); RETURN NEXT;
END$$;

-- the stop before an erase is the person's own call, as the erase is
GRANT EXECUTE ON FUNCTION core_erase_stop(boolean) TO core_app;
RESET ROLE;

-- these write the core's own source, so they belong to core_rec (records/writers.sql)
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION core_erased_rec(n uuid, facts bigint) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_build_object('op', 'removed', 'facts', facts), 'core:erase') RETURNING facts $$;
REVOKE ALL ON FUNCTION core_erased_rec(uuid, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_erased_rec(uuid, bigint) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
