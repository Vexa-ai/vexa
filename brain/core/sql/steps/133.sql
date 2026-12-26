-- What         a release is put in force at any place, and holds there and below
-- Rows         none is written, changed or deleted by the step; three tables are made and are empty after it: no place has a keeper until
--              something is put in force there
-- Access       nobody gains or loses a right on anything that is there. New: the person who made a group may put a release in force for it, and
--              it reaches that group and the groups inside it. What the operator puts in force goes on as before
-- Way back     a new step with the functions of step 132 and those made here dropped; the three tables may stay, closed. A group's members are then
--              still offered what was put in force there, and nobody files any more in a collection that every place keeps for itself; its
--              records and what people wrote there stay, and nobody sees more than before
-- from_sql: 5a041d856680f116
-- compat_min: 56
-- locks_shared: node link
SET ROLE core_owner;

-- Every id here is a node's. No foreign key says so, since one would put its own triggers on node: core_nodes_stay holds the nodes while a row is
-- written, and core_place_gone takes the row away with any of them.
CREATE TABLE core_place (id uuid PRIMARY KEY, keeper uuid NOT NULL UNIQUE);
CREATE TABLE core_boxes (of uuid NOT NULL, place uuid NOT NULL, box uuid NOT NULL UNIQUE, PRIMARY KEY (of, place));
CREATE TABLE core_waits (node uuid PRIMARY KEY);     -- the new nodes that wait for their filing: a row lives inside one transaction (b2_node, b2_node_filed)
ALTER TABLE core_place ENABLE ROW LEVEL SECURITY;    -- and no policy: only the functions below read them
ALTER TABLE core_boxes ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_waits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON core_place, core_boxes, core_waits FROM PUBLIC, core_app;

DROP FUNCTION b2_check(uuid, jsonb, uuid[], jsonb, boolean);
DROP FUNCTION core_release_at(uuid, text, text);
DROP FUNCTION core_release_name(uuid, text[]);
DROP FUNCTION core_release_ends(uuid, json, text);
DROP FUNCTION core_apply(json, text, boolean, text[]);

CREATE OR REPLACE FUNCTION core_nodes_stay(ids uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE there int;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = ANY (ids) ORDER BY n.id FOR KEY SHARE;
  GET DIAGNOSTICS there = ROW_COUNT;
  IF there <> cardinality(ids) THEN RAISE EXCEPTION 'a record that this names was removed meanwhile' USING ERRCODE = '23503'; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_place_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.core_boxes b WHERE b.of IN (SELECT o.id FROM gone o) OR b.place IN (SELECT o.id FROM gone o) OR b.box IN (SELECT o.id FROM gone o);
  DELETE FROM public.core_place p WHERE p.id IN (SELECT o.id FROM gone o) OR p.keeper IN (SELECT o.id FROM gone o);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_keeper_id(place uuid) RETURNS uuid LANGUAGE plpgsql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:keeper:' || place::text, 'UTF8')) from 1 for 16);
BEGIN
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128); h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);
  RETURN encode(h, 'hex')::uuid;
END$$;

CREATE OR REPLACE FUNCTION core_laws(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE told boolean := false; me uuid := public.core_caller(); adding boolean := op <> 'end'; ok boolean; why text; opg boolean := false; g uuid; passed boolean := false;
        e timestamptz;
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
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.src AND k.holder = me) OR EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = l.src AND p.keeper = me) END) THEN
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
  -- a right to change with an end gives no more time than it has
  IF ok AND op = 'add' AND l.kind IN (1, 2, 3, 5) THEN
    e := public.core_change_end(CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END);
    IF e < 'infinity'::timestamptz AND (l.kind IN (1, 5) OR l.until IS NULL OR l.until > e) THEN
      ok := false; told := true; why := 'a right to change that ends gives no more time than it has';
    END IF;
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

CREATE OR REPLACE FUNCTION core_keeps_place(h uuid, n uuid DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = h AND (n IS NULL OR p.id = n)); END$$;

CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND NOT public.core_keeps_place(l.src, l.dst)
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id)
                              AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = i.id AND e.source = 'erase' AND e.body->>'op' = 'erase'))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1 AND NOT public.core_keeps_place(m.src)))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; self uuid[]; kept uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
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

CREATE OR REPLACE FUNCTION core_changed_by_someone(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_erase_locked(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder <> n
                    AND EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.holder AND e.source = 'erase' AND e.body->>'op' = 'erase'))
          OR (EXISTS (SELECT 1 FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase')
              AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = n AND c.kind = 3 AND c.until IS NULL AND NOT public.core_keeps_place(c.src, c.dst)
                                 AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = c.src AND e.source = 'erase' AND e.body->>'op' = 'erase'))))
     AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = n AND e.source = 'erase' AND e.body->>'op' = 'erase')
     AND NOT public.core_changed_by_someone(n) $$;

CREATE OR REPLACE FUNCTION core_stranded() RETURNS TABLE (locked bigint, timed bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION b2_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE want text; s jsonb;
BEGIN
  IF k IS NULL OR jsonb_typeof(b->(k->>'field')) IS DISTINCT FROM 'string' THEN RETURN '{}'; END IF;
  want := coalesce(k->>'prefix', '') || (b->>(k->>'field'));
  IF length(want) NOT BETWEEN 1 AND 200 THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;   -- no key is longer
  IF old IS NULL THEN
    s := nullif(current_setting('core.key', true), '')::jsonb;
    IF s IS NULL THEN
      IF nid <> public.core_key_id_of(public.core_caller(), want) AND NOT EXISTS (
           SELECT 1 FROM (SELECT unnest(public.core_scopes(nid)) AS id UNION SELECT c.anc FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1) x
            WHERE nid = public.core_space_key_id(x.id, want)) THEN
        RETURN ARRAY['key:' || (k->>'field')];
      END IF;
      RETURN '{}';
    END IF;
    IF s->>'key' IS DISTINCT FROM want THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;
    IF nid IS DISTINCT FROM (CASE WHEN s ? 'space' THEN public.core_space_key_id((s->>'space')::uuid, want)
                                  ELSE public.core_key_id_of(public.core_caller(), want) END) THEN
      RETURN ARRAY['key:' || (k->>'field')];
    END IF;
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT EXISTS (
      SELECT 1 FROM public.fact f WHERE f.node = nid AND f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = want) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

CREATE OR REPLACE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false, going uuid DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.core_kind_rules(k, nid, going) lk
  LOOP
    IF r.frozen THEN
      RAISE EXCEPTION 'kind % is frozen in a scope this node is in: a newer setup dropped it; items stay readable, not writable', k USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN leaving;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF r.spec IS NULL AND bad IS NOT NULL THEN                       -- Kind/1: refused, word for word as before
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    -- Relation names and retired properties are write-protected even in warn mode.
    -- In warn mode only, legacy values may remain unchanged inside their old scope.
    -- Strict landing and strict edits still require all undeclared properties removed.
    -- b2_in visits every descendant before link_closure_iud adds the new paths.
    -- On entry the old body equals b, but its values are new to the destination.
    -- Existing paths and the implicit global scope are already covered.
    IF jsonb_typeof(r.spec #> '{base,reserved_fields}') = 'array' AND EXISTS (
      SELECT 1 FROM jsonb_object_keys(b) AS prop(field_name)
      WHERE (r.spec #> '{base,reserved_fields}') ? field_name
        AND (old IS NULL OR old->>'kind' IS DISTINCT FROM k
             OR b->field_name IS DISTINCT FROM old->field_name
             OR (r.scope = ANY(extra)
                 AND r.scope <> '00000000-0000-0000-0000-000000000001'::uuid
                 AND NOT EXISTS (SELECT 1 FROM public.closure c
                                 WHERE c.node = nid AND c.kind = 5 AND c.anc = r.scope)))
    ) THEN
      RAISE EXCEPTION 'kind %: cannot write a reserved property', k USING ERRCODE = '23514';
    END IF;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  IF TG_OP = 'INSERT' AND public.core_kind_waits(NEW.body) THEN INSERT INTO public.core_waits (node) VALUES (NEW.id); RETURN NULL; END IF;     -- b2_node_filed asks
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION b2_node_filed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.b2_check(n.id, public.b2_json(n.body), '{}') FROM public.node n WHERE n.id = NEW.node;
  DELETE FROM public.core_waits w WHERE w.node = NEW.node;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT unnest(public.core_scopes(NEW.dst)));
  IF NOT public.core_kind_of_all(ext) THEN ext := array_remove(ext, '00000000-0000-0000-0000-000000000001'); END IF;     -- else everyone's kinds held for them before
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5) LOOP
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body), false, NEW.dst);   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION b2_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; dk text; r record; l jsonb;
BEGIN
  SELECT public.b2_json(n.body)->>'kind' INTO k FROM public.node n WHERE n.id = s;
  IF k IS NULL OR NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k AND spec ? 'links') THEN RETURN; END IF;
  SELECT public.b2_json(n.body)->>'kind' INTO dk FROM public.node n WHERE n.id = d;
  FOR r IN SELECT lk.* FROM public.core_kind_rules(k, s) lk WHERE lk.spec ? 'links' LOOP
    l := r.spec->'links'->(code::text);
    CONTINUE WHEN l IS NULL AND r.spec->>'other_links' = 'free';
    CONTINUE WHEN l IS NOT NULL AND (NOT l ? 'to' OR coalesce(l->'to' @> to_jsonb(dk), false));
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: link % to a % is not declared for it in a scope this node is in', k, code, coalesce(dk, 'node')
        USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n
           WHERE n.id = l.src AND l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM (SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n WHERE n.id = l.src AND l.dst = st AND l.kind = 5) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again
  SELECT jsonb_object_agg(lk.kname, jsonb_build_object('spec', lk.spec, 'mode', lk.mode, 'frozen', lk.frozen)) INTO prev
    FROM public.landed_kind lk WHERE lk.scope = sc;
  -- kinds: the older setup's stay read-only unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND public.core_place_of(lo.scope) IN (SELECT u.place FROM public.core_places_up(public.core_place_of(sc)) u) AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters: only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- the records of those kinds, found by their heads and read once, whatever the number of kinds: each body is parsed once (OFFSET 0 keeps
  -- the parse inside the read) and met with the kinds by name; the first kind by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = ANY (todo)) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND public.core_kind_reaches(sc, lk.kname, x.id)
     AND (cardinality(public.b2_shape(x.b, lk.spec, x.b)) > 0
          OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f
                      WHERE f NOT IN ('kind', 'shape') AND NOT (lk.spec->'fields') ? f))
   GROUP BY lk.kname ORDER BY lk.kname LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, d.vis,
      coalesce(d.ids, '{}')
      USING ERRCODE = '23514';
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_places_up(here uuid) RETURNS TABLE (place uuid, far bigint) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.id, row_number() OVER (ORDER BY x.o, (SELECT count(*) FROM public.closure c WHERE c.node = x.id AND c.kind = 1) DESC, x.id) - 1 FROM (
    SELECT here AS id, 0 AS o
    UNION ALL SELECT c.anc, 1 FROM public.closure c WHERE c.node = here AND c.kind = 1
    UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid, 2 WHERE here <> '00000000-0000-0000-0000-000000000001') x $$;

CREATE OR REPLACE FUNCTION core_place_below(a uuid, b uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT a <> b AND CASE WHEN b = '00000000-0000-0000-0000-000000000001' THEN EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = a)
                         ELSE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = a AND c.anc = b AND c.kind = 1) END $$;

CREATE OR REPLACE FUNCTION core_keeper(here uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN public.core_operator()
              WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = here) THEN here
              ELSE (SELECT p.keeper FROM public.core_place p WHERE p.id = here) END $$;

CREATE OR REPLACE FUNCTION core_place_now() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce((SELECT p.id FROM public.core_place p WHERE p.keeper = nullif(current_setting('core.caller', true), '')::uuid), '00000000-0000-0000-0000-000000000001');
END$$;

CREATE OR REPLACE FUNCTION core_keeper_now() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce((SELECT p.keeper FROM public.core_place p WHERE p.keeper = nullif(current_setting('core.caller', true), '')::uuid), public.core_operator());
END$$;

CREATE OR REPLACE FUNCTION core_place_made(n uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT p.id FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE c.node = n), '00000000-0000-0000-0000-000000000001') $$;

CREATE OR REPLACE FUNCTION core_place_of(scope uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = scope) THEN scope ELSE public.core_place_made(scope) END $$;

CREATE OR REPLACE FUNCTION core_place_hand(h uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN public.core_apply_operator(h) ELSE h = public.core_caller() END;
END$$;

CREATE OR REPLACE FUNCTION core_place_keeper(here uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid := public.core_keeper(here);
BEGIN
  IF k IS NOT NULL THEN RETURN k; END IF;
  PERFORM pg_advisory_xact_lock(20261226, hashtext(here::text));
  k := public.core_keeper(here);
  IF k IS NOT NULL THEN RETURN k; END IF;
  k := public.core_keeper_id(here);
  PERFORM set_config('core.caller', k::text, true);
  PERFORM public.core_node_self('{"kind": "Keeper"}');
  PERFORM set_config('core.caller', me::text, true);
  PERFORM public.core_nodes_stay(ARRAY[here, k]);
  INSERT INTO public.core_place (id, keeper) VALUES (here, k);
  RETURN k;
END$$;

CREATE OR REPLACE FUNCTION core_may_publish(here uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(public.core_caller())
    ELSE public.core_is_operator_scope(public.core_caller()) AND public.core_bounded_until() IS NULL AND NOT public.core_caller_ended()
     AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = public.core_caller()) AND public.core_may_change(here) AND public.core_ended_at(here) IS NULL
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = here AND c.holder = public.core_caller())
     AND EXISTS (SELECT 1 FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1 AND c.anc = here)
     AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = here AND public.b2_json(n.body)->>'kind' = 'Group')
     AND here IS DISTINCT FROM public.core_operator_group() AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = here AND c.kind = 1 AND c.anc = public.core_operator_group()) END $$;

CREATE OR REPLACE FUNCTION core_place_enter(here uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k uuid;
BEGIN
  IF NOT public.core_may_publish(here) THEN
    RAISE EXCEPTION '%', CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN 'apply is the operator''s: a member of the operator''s group, acting for itself'
                              ELSE 'only the person who made a group, while a member of it, puts anything in force there' END USING ERRCODE = '42501';
  END IF;
  IF here = '00000000-0000-0000-0000-000000000001' THEN RETURN public.core_caller(); END IF;
  k := public.core_place_keeper(here);
  IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = k AND l.dst = here AND l.kind = 3 AND l.until IS NULL) THEN
    INSERT INTO public.link (src, dst, kind) VALUES (k, here, 3);
  END IF;
  PERFORM set_config('core.caller', k::text, true);
  IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = k AND l.dst = here AND l.kind = 1) THEN
    INSERT INTO public.link (src, dst, kind) VALUES (k, here, 1);
  END IF;
  RETURN k;
END$$;

CREATE OR REPLACE FUNCTION core_scopes(n uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (WITH f AS (SELECT c.anc AS id FROM public.closure c WHERE c.node = n AND c.kind = 5),
  g AS (SELECT f.id FROM f UNION SELECT p.id FROM (SELECT n AS id UNION SELECT f.id FROM f) x JOIN public.core_creator c ON c.node = x.id JOIN public.core_place p ON p.keeper = c.holder)
  SELECT ARRAY(SELECT g.id FROM g UNION SELECT c.anc FROM g JOIN public.closure c ON c.node = g.id AND c.kind = 1 UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid));
END$$;

CREATE OR REPLACE FUNCTION core_kind_near(k text, n uuid, going uuid DEFAULT NULL, also uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001'; said uuid[];
BEGIN
  said := ARRAY(SELECT lk.scope FROM public.landed_kind lk WHERE lk.kname = k UNION SELECT also WHERE also IS NOT NULL);
  IF said = '{}' OR said = ARRAY[everyone] THEN RETURN said; END IF;
  RETURN (WITH i AS (SELECT n AS id UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5
                     UNION SELECT going WHERE going IS NOT NULL UNION SELECT c.anc FROM public.closure c WHERE c.node = going AND c.kind = 5),
    own AS (SELECT i.id AS way, i.id FROM i WHERE i.id <> n
            UNION SELECT i.id, p.id FROM i JOIN public.core_creator c ON c.node = i.id JOIN public.core_place p ON p.keeper = c.holder),
    up AS (SELECT own.way, own.id FROM own UNION SELECT own.way, c.anc FROM own JOIN public.closure c ON c.node = own.id AND c.kind = 1 UNION SELECT i.id, everyone FROM i),
    near AS (SELECT u.way, u.id FROM up u WHERE u.id = ANY (said)
              AND NOT EXISTS (SELECT 1 FROM up x WHERE x.way = u.way AND x.id = ANY (said) AND public.core_place_below(x.id, u.id)))
    SELECT ARRAY(SELECT near.id FROM near WHERE near.id <> everyone
                 UNION SELECT everyone FROM near WHERE near.id = everyone
                    AND ((near.way <> n AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = near.way AND c.holder = public.core_operator()))
                         OR NOT EXISTS (SELECT 1 FROM near x JOIN public.core_place p ON p.id = x.id))));
END$$;

CREATE OR REPLACE FUNCTION core_kind_rules(k text, n uuid, going uuid DEFAULT NULL) RETURNS SETOF public.landed_kind LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT lk.* FROM public.landed_kind lk WHERE lk.kname = k AND lk.scope = ANY (public.core_kind_near(k, n, going)); END$$;

CREATE OR REPLACE FUNCTION core_kind_reaches(here uuid, k text, n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN here = ANY (public.core_kind_near(k, n, NULL, here)); END$$;

CREATE OR REPLACE FUNCTION core_kind_waits(b text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_place) THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.landed_kind lk JOIN public.core_place p ON p.id = lk.scope WHERE lk.kname = public.b2_json(b)->>'kind'
                    AND (p.keeper = me OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.kind = 1 AND c.anc = p.id)));
END$$;

CREATE OR REPLACE FUNCTION core_kind_of_all(scopes uuid[]) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.landed_kind lk JOIN public.core_place p ON p.id = lk.scope)
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = ANY (scopes) AND c.holder = public.core_operator());
END$$;

CREATE OR REPLACE FUNCTION core_place_mine(above uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); said uuid := nullif(current_setting('core.at', true), '')::uuid; g uuid[]; everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF said IS NOT NULL THEN
    IF NOT (said = me OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.kind = 1 AND c.anc = said))
       OR NOT (above = everyone OR above = said OR public.core_place_below(said, above)) THEN
      RAISE EXCEPTION 'not a place you work in, or not one where this holds' USING ERRCODE = '42501';
    END IF;
    RETURN said;
  END IF;
  g := ARRAY(SELECT l.dst FROM public.link l WHERE l.src = me AND l.kind = 1 AND (above = everyone OR above = l.dst OR public.core_place_below(l.dst, above)));
  g := ARRAY(SELECT x FROM unnest(g) x WHERE NOT EXISTS (SELECT 1 FROM unnest(g) y JOIN public.closure c ON c.node = y AND c.kind = 1 AND c.anc = x));
  IF cardinality(g) > 1 THEN RAISE EXCEPTION 'you work in several places where this holds: say which' USING ERRCODE = 'VX006', DETAIL = to_jsonb(g)::text; END IF;
  RETURN coalesce(g[1], CASE WHEN above = everyone THEN me END);
END$$;

CREATE OR REPLACE FUNCTION core_kept_apart(c uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node n JOIN public.core_creator o ON o.node = n.id WHERE n.id = c AND public.b2_json(n.body)->>'kind' = 'Collection'
                    AND public.b2_json(n.body)->'each' = 'true' AND (public.core_apply_operator(o.holder) OR EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = o.holder)));
END$$;

CREATE OR REPLACE FUNCTION core_box_read(c uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c IS NULL OR NOT public.core_kept_apart(c) THEN c
              ELSE (SELECT b.box FROM public.core_boxes b WHERE b.of = c AND b.place = public.core_place_mine(public.core_place_made(c))) END $$;

CREATE OR REPLACE FUNCTION core_box(c uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); here uuid; k uuid; b uuid; said text;
BEGIN
  IF NOT public.core_may_see(c) OR NOT public.core_kept_apart(c) THEN RETURN c; END IF;     -- the laws answer for it
  here := public.core_place_mine(public.core_place_made(c));
  IF here IS NULL THEN RAISE EXCEPTION 'this is kept by places you work in none of' USING ERRCODE = '42501'; END IF;
  k := public.core_place_keeper(here);
  SELECT x.box INTO b FROM public.core_boxes x WHERE x.of = c AND x.place = here;
  IF FOUND THEN RETURN b; END IF;
  SELECT (public.b2_json(n.body) - 'each')::text INTO said FROM public.node n WHERE n.id = c;
  PERFORM set_config('core.caller', k::text, true);
  SELECT n.id INTO b FROM public.core_node_key('box:' || c, said) n;
  IF here <> k AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = here AND l.dst = b AND l.kind = 3) THEN INSERT INTO public.link (src, dst, kind) VALUES (here, b, 3); END IF;
  PERFORM set_config('core.caller', me::text, true);
  PERFORM public.core_nodes_stay(ARRAY[c, here, b]);
  INSERT INTO public.core_boxes (of, place, box) VALUES (c, here, b) ON CONFLICT DO NOTHING;
  RETURN b;
END$$;

CREATE OR REPLACE FUNCTION core_box_first() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  NEW.dst := public.core_box_read(NEW.dst);
  IF NEW.dst IS NULL THEN RAISE EXCEPTION 'every place keeps its own of this collection, and yours is not made yet (core_box)' USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_place_reader(here uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here <> '00000000-0000-0000-0000-000000000001' AND public.core_may_publish(here) THEN public.core_keeper(here) END $$;

CREATE OR REPLACE FUNCTION core_apply_op_written(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.node m
           CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE f.body->>'op' = 'node.create') AS made,
                                      count(*) FILTER (WHERE f.body->>'op' = 'node.edit') AS edits,
                                      coalesce(bool_and(f.by = (SELECT public.core_keeper_now()) AND NOT (f.body ? 'cause')), false) AS byop
                                 FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' IN ('node.create', 'node.edit')) h
     WHERE m.id = n AND m.by = (SELECT public.core_keeper_now()) AND h.made = 1 AND h.edits = m.rev - 1 AND h.byop)
$$;

CREATE OR REPLACE FUNCTION core_apply_folder(x uuid, word text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(m.key) <= 200 AND m.key ~ '^[a-z]+:[^/:]+/[^/]+$' AND split_part(m.key, ':', 1) = word
              THEN CASE WHEN public.core_key_id_of((SELECT public.core_keeper_now()), m.key) = x THEN split_part(split_part(m.key, ':', 2), '/', 1) END END
    FROM (SELECT f.body->>'key' AS key FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) m
$$;

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of((SELECT public.core_keeper_now()), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
   ORDER BY l.dst LIMIT 1;
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF k = 'Collection' THEN
    SELECT ld.setup INTO s FROM public.landed ld JOIN public.node m ON m.id = ld.setup
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr AND NOT public.b2_json(m.body) ? 'owns'
       AND public.core_apply_op_written(ld.setup) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)
       AND public.core_apply_folder(ld.setup, 'setup') = public.core_apply_folder(x, 'collection')
       AND NOT EXISTS (SELECT 1 FROM public.landed o WHERE o.scope = ld.scope AND o.name <> mgr
                          AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(x, 'collection')
                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup));
  END IF;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'key', 'setup', s) END;
END$$;

CREATE OR REPLACE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); place CONSTANT uuid := public.core_place_now();
        cur uuid; base jsonb; lby uuid; st uuid; landing boolean; sb jsonb; towns text[]; unread jsonb; mwhy text;
        ids uuid[]; states text[]; back boolean[]; revs int[];          -- of each desired record, in the order they came
        lists jsonb; mine uuid[]; nown uuid[] := '{}'; filed uuid[]; gone_ids uuid[]; unowned jsonb;
        got jsonb; conflicts jsonb := '[]'; adopted jsonb; retire jsonb;
        adds jsonb;                                                     -- every link the apply adds: {src, dst, kind, key}
        k record; kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb; carried text[] := '{}';
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]';
        decls jsonb := '{}'; hids jsonb := '{}'; nh uuid[]; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
BEGIN
  IF me IS NULL OR (place = '00000000-0000-0000-0000-000000000001' AND NOT public.core_is_operator(public.core_caller())) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  sb := items->0->'body';
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = place AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = place AND s.at <= ld.at AND public.core_place_hand(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = place AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_place_hand(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. whose each desired record is, and what becomes of it. A record no manager holds is a person's own, or hidden from the caller, unless
  --    it is the operator's alone and this manager's (core_apply_adoptable): then it is taken in here
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  fl AS MATERIALIZED (SELECT it.id, array_agg(DISTINCT ld.name ORDER BY ld.name) AS names FROM it JOIN public.link l ON l.src = it.id AND l.kind = 5
                             JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place GROUP BY 1),
  rd AS MATERIALIZED (SELECT it.i, it.e, it.id, n.id IS NOT NULL AS here, n.rev, public.b2_json(n.body) AS b,
                             EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AS ended, coalesce(fl.names, '{}') AS fm,
                             ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(it.id::text), '[]')) ORDER BY 1) AS lm,
                             CASE WHEN it.i = 0 THEN (SELECT ld.name FROM public.landed ld WHERE ld.setup = it.id AND ld.scope = place LIMIT 1) END AS other
                        FROM it LEFT JOIN public.node n ON n.id = it.id LEFT JOIN fl ON fl.id = it.id),
  ow AS MATERIALIZED (SELECT rd.*, ARRAY(SELECT DISTINCT u FROM unnest(rd.fm || rd.lm) u ORDER BY 1) AS mgrs FROM rd),
  ad AS MATERIALIZED (SELECT ow.*, CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0
                                          THEN public.core_apply_adoptable(id, mgr, e->'body'->>'kind') END AS adopt,
       -- filed in nothing landed, and in the names of a group that this manager alone lists: it goes with the group. It is the group's own
       -- record at that key, not one an alias leads to, the operator wrote every revision, the caller sees it, its kind is the desired one
       -- and none of access, and its body names no other package
       CASE WHEN here AND i > 0 AND cardinality(mgrs) = 0 AND lists->(e->>'space') = jsonb_build_array(mgr) THEN
              id = public.core_space_key_id((e->>'space')::uuid, e->>'key') AND b->>'kind' = e->'body'->>'kind' AND b->>'kind' <> ALL ('{Setup,Person,PersonIdentity,Credential,Invites,SigninPairs,Group,Grant,Connection,Identity}'::text[])
              AND (NOT b ? 'package' OR b->>'package' = mgr) AND public.core_may_see(id) AND public.core_apply_op_written(id)
              AND NOT EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = id OR ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = id AND l.kind = 5
                                                                                      UNION SELECT c.anc FROM public.closure c WHERE c.node = id AND c.kind = 5))
            ELSE false END AS in_group FROM ow),
  ju AS MATERIALIZED (SELECT ad.*, CASE
      WHEN NOT here THEN 'create'
      WHEN i = 0 THEN                                              -- the setup: M's landed one, or a Setup named M landed nowhere
        CASE WHEN id = cur OR (other IS NULL AND b->>'kind' = 'Setup' AND b->>'name' = mgr AND public.core_may_see(id)) THEN 'owned' END
      WHEN mgrs = ARRAY[mgr] OR adopt IS NOT NULL OR in_group THEN 'owned' END AS was FROM ad)
  SELECT array_agg(CASE WHEN was = 'owned' THEN CASE WHEN b IS NOT DISTINCT FROM e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END   -- an
                        ELSE was END ORDER BY i),                  -- adopted record is an edit, even of the same body: its rev is checked as it is written
         array_agg(was = 'owned' AND ended ORDER BY i), array_agg(rev ORDER BY i),
         conflicts || coalesce(jsonb_agg(jsonb_strip_nulls(CASE
           WHEN i = 0 THEN jsonb_build_object('key', e->>'key', 'id', id, 'holder', other,
                  'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(id) THEN 'not this manager''s setup' ELSE 'hidden' END)
           WHEN cardinality(mgrs) > 0 THEN                         -- owned by another manager too, or only: refused, not picked
             jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                  'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END)
           ELSE jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id,
                  -- a collection whose key is in the folder of other packages' Setups in force: they are named, also when one is this
                  -- package under an older name, since that Setup is to be ended first (core_apply_adoptable)
                  'folder_held_by', CASE WHEN e->'body'->>'kind' = 'Collection' AND public.core_may_see(id) THEN
                     (SELECT jsonb_agg(jsonb_build_object('name', o.name, 'setup', o.setup) ORDER BY o.name) FROM public.landed o
                       WHERE o.scope = place AND o.name <> mgr AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(ju.id, 'collection')
                         AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup)) END,
                  'why', CASE WHEN public.core_may_see(id) THEN 'in no setup' ELSE 'hidden' END) END) ORDER BY i) FILTER (WHERE was IS NULL), '[]'),
         coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('key', e->>'key', 'space', e->>'space', 'id', id, 'kind', b->>'kind', 'rev', rev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = ju.id OR l.src = ju.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = ju.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM (SELECT public.core_keeper_now()) LIMIT 1000) z)),
                     -- every record under it (closure): the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = ju.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = ju.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || coalesce(adopt, jsonb_build_object('by', 'group', 'group', e->>'space')) ORDER BY i) FILTER (WHERE adopt IS NOT NULL OR in_group), '[]')
    INTO states, back, revs, conflicts, adopted FROM ju;

  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  WITH x AS MATERIALIZED (
    SELECT o.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5 UNION SELECT u FROM unnest(mine) u) o
     WHERE o.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = o.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)),
  h AS MATERIALIZED (SELECT x.id, ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                                         WHERE l.src = x.id AND l.kind = 5 ORDER BY 1) AS fm,
                            ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(x.id::text), '[]')) ORDER BY 1) AS lm FROM x),
  m AS MATERIALIZED (SELECT h.*, ARRAY(SELECT DISTINCT u FROM unnest(h.fm || h.lm) u ORDER BY 1) AS mgrs FROM h)
  SELECT coalesce(array_agg(m.id ORDER BY m.id) FILTER (WHERE m.mgrs = ARRAY[mgr]), '{}'),
         conflicts || coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', m.id, 'holder', to_jsonb(m.mgrs), 'filed_in', to_jsonb(m.fm),
                     'listed_by', to_jsonb(m.lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1)))
                     ORDER BY m.id) FILTER (WHERE m.mgrs IS DISTINCT FROM ARRAY[mgr]), '[]')
    INTO gone_ids, conflicts FROM m;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    WITH o AS MATERIALIZED (SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v)),
    f AS MATERIALIZED (SELECT DISTINCT o.id, ld.name FROM o JOIN public.link l ON l.src = o.id AND l.kind = 5
                              JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = place
                       UNION SELECT o.id, jsonb_array_elements_text(coalesce(lists->(o.id::text), '[]')) FROM o),
    h AS MATERIALIZED (SELECT f.id, jsonb_agg(f.name ORDER BY f.name) AS names FROM f WHERE f.name <> mgr GROUP BY 1)
    SELECT coalesce(array_agg(o.id ORDER BY o.key), '{}'),
           conflicts || coalesce(jsonb_agg(jsonb_build_object('key', o.key, 'id', o.id, 'holder', h.names, 'why', 'moving between managers')
                                           ORDER BY o.key) FILTER (WHERE h.id IS NOT NULL), '[]')
      INTO nown, conflicts FROM o LEFT JOIN h ON h.id = o.id;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
  END IF;
  -- the links and grants the set names that are not there live, each name looked up once
  WITH it AS MATERIALIZED (SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)),
  asked AS MATERIALIZED (
    SELECT it.i, false AS held, (x->>'kind')::smallint AS kind, nullif(x->>'dst', '')::uuid AS at, nullif(x->>'dst_space', '')::uuid AS sp, x->>'dst_key' AS k
      FROM it, jsonb_array_elements(coalesce(it.e->'links', '[]')) x
    UNION ALL SELECT it.i, true, (x->>'kind')::smallint, nullif(x->>'holder', '')::uuid, nullif(x->>'holder_space', '')::uuid, x->>'holder_key'
      FROM it, jsonb_array_elements(coalesce(it.e->'grants', '[]')) x),
  named AS MATERIALIZED (SELECT d.sp, d.k, public.core_apply_id(me, d.sp, d.k) AS id FROM (SELECT DISTINCT a.sp, a.k FROM asked a WHERE a.at IS NULL) d),
  wanted AS MATERIALIZED (SELECT DISTINCT a.i, a.held, a.kind, ids[a.i + 1] AS me, coalesce(a.at, n.id) AS other
                            FROM asked a LEFT JOIN named n ON a.at IS NULL AND n.k = a.k AND n.sp IS NOT DISTINCT FROM a.sp),
  miss AS MATERIALIZED (SELECT w.* FROM wanted w WHERE NOT EXISTS (
      SELECT 1 FROM public.link l WHERE l.src = CASE WHEN w.held THEN w.other ELSE w.me END AND l.dst = CASE WHEN w.held THEN w.me ELSE w.other END
         AND l.kind = w.kind AND (l.until IS NULL OR l.until > now()))),
  per AS MATERIALIZED (SELECT m.i, jsonb_agg(jsonb_build_object('kind', m.kind, 'dst', m.other) ORDER BY m.kind, m.other) FILTER (WHERE NOT m.held) AS ml,
                              jsonb_agg(jsonb_build_object('kind', m.kind, 'holder', m.other) ORDER BY m.kind, m.other) FILTER (WHERE m.held) AS mg,
                              coalesce(bool_or(NOT m.held AND m.kind = 5 AND m.other = st), false) AS files FROM miss m GROUP BY 1)
  SELECT jsonb_agg(jsonb_build_object('i', it.i, 'id', it.id, 'state', states[it.i + 1], 'unend', back[it.i + 1], 'rev', revs[it.i + 1],
                                      'kind', it.e->'body'->>'kind', 'links', coalesce(per.ml, '[]'), 'grants', coalesce(per.mg, '[]')) ORDER BY it.i),
         coalesce((SELECT jsonb_agg(jsonb_build_object('src', CASE WHEN m.held THEN m.other ELSE m.me END, 'dst', CASE WHEN m.held THEN m.me ELSE m.other END,
                                                       'kind', m.kind, 'key', items->m.i->>'key') ORDER BY m.i, m.held, m.kind, m.other) FROM miss m), '[]'),
         -- carried by the target setup once the apply is written
         coalesce(array_agg(it.id ORDER BY it.i) FILTER (WHERE it.i > 0 AND (per.files
             OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = it.id AND l.dst = st AND l.kind = 5))), '{}')
    INTO got, adds, filed FROM it LEFT JOIN per ON per.i = it.i;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict, unless they go with a group it lists (in_group)
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what this manager alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_place_hand(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_place_hand(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_place_hand(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing THEN
    -- a kind reads its own records only, by their heads
    FOR k IN SELECT e->'body' AS b, e->'body'->>'name' AS name, e->'body'->>'shape' AS shape
               FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
              WHERE t.o > 1 AND e->'body'->>'kind' = 'Kind' AND e->'body'->>'name' IS NOT NULL AND ids[t.o::int] = ANY (filed)
              ORDER BY 2 LOOP
      carried := carried || k.name;
      IF k.shape = 'Kind/2' THEN
        kspec := k.b - 'kind' - 'name' - 'shape' - 'mode';
        flds := ARRAY(SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(k.b->'fields') = 'object' THEN k.b->'fields' ELSE '{}' END));
      ELSE
        kspec := NULL;
        flds := ARRAY(SELECT jsonb_array_elements_text(CASE WHEN jsonb_typeof(k.b->'fields') = 'array' THEN k.b->'fields' ELSE '[]' END));
      END IF;
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = place AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
       WHERE x.b->>'kind' = k.name
         AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.b2_shape(x.b, kspec, x.b)) > 0 ELSE false END
              OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
      IF cnt > 0 THEN
        misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                     'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      END IF;
      gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
      IF cardinality(gone) > 0 THEN
        SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
          SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = place AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = k.name) OFFSET 0) x
       WHERE x.b->>'kind' = k.name;
      frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
    END LOOP;
    -- declarations the landing alters: the GlobalDeclarations the target setup carries (keys the core reads) against landed_decl
    WITH nw AS (SELECT DISTINCT ON (e->'body'->>'key') e->'body'->>'key' AS key, e->'body'->'value' AS value
                  FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                 WHERE t.o > 1 AND e->'body'->>'kind' = 'GlobalDeclaration' AND jsonb_typeof(e->'body'->'key') = 'string'
                   AND ids[t.o::int] = ANY (filed) AND public.b2_decl_key(e->'body'->>'key') IS NOT NULL ORDER BY e->'body'->>'key'),
         od AS (SELECT d.key, d.value FROM public.landed_decl d WHERE d.name = mgr)
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw WHERE nw.key NOT IN (SELECT od.key FROM od)), '[]'),
             'changed', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw JOIN od ON od.key = nw.key WHERE od.value IS DISTINCT FROM nw.value), '[]'),
             'removed', coalesce((SELECT jsonb_agg(od.key ORDER BY od.key) FROM od WHERE od.key NOT IN (SELECT nw.key FROM nw)), '[]'))
      INTO decls;
    -- held ids the landing alters: the target setup's list against landed_hold
    nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                     WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
             'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  -- 4. access: every grant, membership and filing the apply adds, links reaching outside the set, and what the core cannot judge
  WITH p AS MATERIALIZED (SELECT x->>'key' AS key, (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind
                            FROM jsonb_array_elements(adds) x),
  f AS MATERIALIZED (SELECT p.key, p.src, p.dst FROM p WHERE p.kind = 5),
  onto AS MATERIALIZED (SELECT d.dst, a.src, a.kind FROM (SELECT DISTINCT f.dst FROM f) d CROSS JOIN LATERAL public.core_apply_reach(d.dst) a
                        UNION SELECT p.dst, p.src, p.kind FROM p WHERE p.kind IN (2, 3)),
  -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
  more AS MATERIALIZED (SELECT f.src AS node, f.dst, o.src, o.kind FROM f JOIN onto o ON o.dst = f.dst
                        EXCEPT SELECT f.src, f.dst, b.src, b.kind FROM f CROSS JOIN LATERAL public.core_apply_reach(f.src) b),
  inh AS MATERIALIZED (SELECT m.node, m.dst, jsonb_agg(jsonb_build_object('holder', m.src, 'kind', CASE WHEN m.kind = 2 THEN 'see' ELSE 'change' END)
                                                       ORDER BY m.src, m.kind) AS holders FROM more m GROUP BY 1, 2)
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'node', p.dst, 'kind', CASE WHEN p.kind = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p.src) ORDER BY p.key, p.kind::text, p.src::text) FROM p WHERE p.kind IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'group', p.dst) ORDER BY p.key, p.dst::text) FROM p WHERE p.kind = 1), '[]'),
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', f.key, 'into', f.dst, 'inherits', coalesce(inh.holders, '[]')) ORDER BY f.key, f.dst::text)
                           FROM f LEFT JOIN inh ON inh.node = f.src AND inh.dst = f.dst), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p.key, 'kind', p.kind, 'dst', p.dst) ORDER BY p.key, p.kind::text, p.dst::text)
                           FROM p WHERE p.kind NOT IN (2, 3) AND p.dst <> ALL (ids)), '[]'))
    INTO acc;
  -- what the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), link kinds whose
  -- meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities, credentials,
  -- invites, sign-in pairs, groups, grants, connections) written or retired
  IF decls <> '{}' AND (jsonb_array_length(decls->'added') + jsonb_array_length(decls->'changed') + jsonb_array_length(decls->'removed')) > 0 THEN
    unk := unk || to_jsonb('declarations altered'::text);
  END IF;
  IF hids <> '{}' AND (jsonb_array_length(hids->'added') + jsonb_array_length(hids->'removed')) > 0 THEN
    unk := unk || to_jsonb('held ids altered'::text);
  END IF;
  IF jsonb_array_length(unread) > 0 THEN                       -- what another manager owns by its list is not known: one may move here
    unk := unk || to_jsonb('lists unreadable'::text);
  END IF;
  unk := unk || coalesce((SELECT jsonb_agg(DISTINCT 'link kind ' || (p->>'kind')) FROM jsonb_array_elements(adds) p
                                   WHERE (p->>'kind')::int IN (4, 6, 7)), '[]')
                     || coalesce((SELECT jsonb_agg(DISTINCT 'a ' || x.kind || ' record written or retired') FROM (
                                    SELECT w->>'kind' AS kind FROM jsonb_array_elements(got) w WHERE w->>'state' IN ('create', 'edit') OR (w->>'unend')::boolean
                                    UNION SELECT w->>'kind' FROM jsonb_array_elements(retire) w) x
                                   WHERE x.kind IN ('Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant',
                                                    'Connection')), '[]');
  -- holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
  -- or granted change on it by this apply: such a holder could file records into it, and so claim them for M
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') INTO setters FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_place_hand(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_place_hand((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;

CREATE OR REPLACE FUNCTION core_release_at(me uuid, k text, grp text, mine text[] DEFAULT '{}') RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text := k; m text[];
BEGIN
  IF k IS NULL THEN RETURN NULL; END IF;
  IF grp IS NULL AND k = '@broker' THEN RETURN public.core_rule_connections(); END IF;
  IF grp IS NULL AND k LIKE '@identity:%' THEN
    RETURN public.core_apply_id(me, NULL, 'automation-identity:' || public.core_release_at(me, substr(k, 11), NULL, mine));
  END IF;
  FOR m IN SELECT * FROM public.core_release_names(t) LOOP t := replace(t, m[1], public.core_release_name(me, m, mine)::text); END LOOP;
  IF length(t) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters: %', left(t, 80) USING ERRCODE = '22023'; END IF;
  RETURN public.core_apply_id(me, CASE WHEN pg_input_is_valid(grp, 'uuid') THEN grp::uuid ELSE public.core_release_at(me, grp, NULL, mine) END, t);
END$$;

CREATE OR REPLACE FUNCTION core_release_find(me uuid, k text, mine text[]) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE here uuid := public.core_release_at(me, k, NULL, mine); at uuid := public.core_place_now(); up uuid;
BEGIN
  IF k LIKE '@%' OR k = ANY (mine) OR at = '00000000-0000-0000-0000-000000000001' OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = here) THEN RETURN here; END IF;
  SELECT x.id INTO up FROM (SELECT u.far, public.core_release_at(public.core_keeper(u.place), k, NULL, mine) AS id FROM public.core_places_up(at) u
                             WHERE u.far > 0 AND public.core_keeper(u.place) IS NOT NULL) x
   WHERE EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id) AND public.core_ended_at(x.id) IS NULL AND public.core_may_see(x.id) ORDER BY x.far LIMIT 1;
  RETURN coalesce(up, here);
END$$;

CREATE OR REPLACE FUNCTION core_release_name(me uuid, m text[], mine text[] DEFAULT '{}') RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN m[2] IS NOT NULL THEN public.core_release_at(me, public.core_release_unquoted(m[3]), public.core_release_unquoted(m[2]), mine)
              WHEN m[6] IS NOT NULL THEN public.core_release_at(me, '@identity:' || m[6], NULL, mine)
              ELSE public.core_release_find(me, coalesce(public.core_release_unquoted(m[4]), m[5]), mine) END
$$;

CREATE OR REPLACE FUNCTION core_release_ends(me uuid, list json, fld text, mine text[] DEFAULT '{}') RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE x jsonb; out jsonb := '[]'; at uuid; nm text;
BEGIN
  IF list IS NULL OR json_typeof(list) = 'null' THEN RETURN out; END IF;
  IF json_typeof(list) <> 'array' OR json_array_length(list) > 200 THEN
    RAISE EXCEPTION 'links and grants are lists of at most 200' USING ERRCODE = '22023';
  END IF;
  FOR x IN SELECT e::jsonb FROM json_array_elements(list) e LOOP
    IF jsonb_typeof(x) <> 'object' OR (x->>fld IS NULL) = (x->>(fld || '_key') IS NULL) OR (x->>fld IS NOT NULL AND x->>(fld || '_space') IS NOT NULL)
       OR (x->>fld IS NOT NULL AND NOT pg_input_is_valid(x->>fld, 'uuid')) THEN
      RAISE EXCEPTION 'a link names its other end by %, an id, or by %_key and %_space', fld, fld, fld USING ERRCODE = '22023';
    END IF;
    nm := coalesce(x->>fld, x->>(fld || '_key'));
    at := CASE WHEN x->>fld IS NOT NULL THEN (x->>fld)::uuid
               WHEN fld = 'holder' AND nm = 'operator:group' AND x->>'holder_space' IS NULL AND public.core_place_now() <> '00000000-0000-0000-0000-000000000001' THEN me
               WHEN x->>(fld || '_space') IS NULL THEN public.core_release_find(me, nm, mine)
               ELSE public.core_release_at(me, nm, x->>(fld || '_space'), mine) END;
    IF fld = 'holder' AND at = '00000000-0000-0000-0000-000000000001' THEN at := public.core_place_now(); END IF;   -- everyone, where the release is put in force
    out := out || jsonb_build_object('kind', public.core_release_kind(x->>'kind', fld = 'holder'), 'at', at, 'name', nm);
  END LOOP;
  RETURN out;
END$$;

CREATE OR REPLACE FUNCTION core_release_shape(releases json) RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE r json; x json; bad text;
BEGIN
  IF json_typeof(releases) IS DISTINCT FROM 'array' OR json_array_length(releases) < 1 THEN
    RAISE EXCEPTION 'releases is a list of at least one' USING ERRCODE = '22023';
  END IF;
  FOR r IN SELECT json_array_elements(releases) LOOP
    IF json_typeof(r) <> 'object' OR json_typeof(r->'records') IS DISTINCT FROM 'array' THEN
      RAISE EXCEPTION 'a release is {package, scope, version, records}' USING ERRCODE = '22023';
    END IF;
    bad := CASE
      WHEN coalesce(length(r->>'package'), 0) NOT BETWEEN 1 AND 200 THEN 'a package is a name of 1 to 200 characters'
      WHEN coalesce(r->>'version', '') !~ '^[0-9]{1,9}([.][0-9]{1,9}){2}$' THEN 'a version is three numbers joined by dots'
      WHEN coalesce(r->>'scope', 'all') NOT IN ('all', '00000000-0000-0000-0000-000000000001') THEN 'a release says scope all: everyone at the place it is put in force at, which the call names'
      WHEN json_array_length(r->'records') > 5000 THEN 'a release has at most 5000 records'
      WHEN r->'uses' IS NOT NULL AND json_typeof(r->'uses') <> 'object' THEN 'uses names packages and their versions' END;
    IF bad IS NOT NULL THEN RAISE EXCEPTION '%: %', coalesce(left(r->>'package', 80), 'a release'), bad USING ERRCODE = '22023'; END IF;
    SELECT u.value INTO bad FROM json_each_text(coalesce(r->'uses', '{}')) u WHERE u.value !~ '^[[.circumflex.]]?[0-9]{1,9}([.][0-9]{1,9}){0,2}$' LIMIT 1;
    IF FOUND THEN RAISE EXCEPTION '%: % is no range of versions', r->>'package', left(bad, 40) USING ERRCODE = '22023'; END IF;
    FOR x IN SELECT json_array_elements(r->'records') LOOP
      IF json_typeof(x) <> 'object' OR json_typeof(x->'key') IS DISTINCT FROM 'string' OR length(x->>'key') NOT BETWEEN 1 AND 512
         OR coalesce(json_typeof(x->'body'), '') NOT IN ('object', 'string') THEN
        RAISE EXCEPTION '%: a record is {key, body, links, grants}, and its body an object or the text of one', r->>'package' USING ERRCODE = '22023';
      END IF;
    END LOOP;
  END LOOP;
  IF (SELECT count(DISTINCT e->>'package') < count(*) FROM json_array_elements(releases) e) THEN
    RAISE EXCEPTION 'a package is named once in a request' USING ERRCODE = '22023';
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_release_read(me uuid, releases json) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE out public.core_release_record[]; bad text; mine text[] := ARRAY(SELECT x->>'key' FROM json_array_elements(releases) r, json_array_elements(r->'records') x WHERE x->>'space' IS NULL);
BEGIN
  WITH raw AS MATERIALIZED (
    SELECT z.*, ARRAY(SELECT m[1] FROM public.core_release_names(CASE WHEN NOT z.lit THEN z.t END) m) AS names, ARRAY(SELECT m[1] FROM public.core_release_names(z.c) m) AS shut FROM (
      SELECT r.o AS rel, x.o, x.e, coalesce((x.e->>'literal')::boolean, false) AS lit, CASE WHEN json_typeof(x.e->'closed') = 'object' THEN (x.e->'closed')::text END AS c,
             CASE json_typeof(x.e->'body') WHEN 'string' THEN x.e->>'body' ELSE (x.e->'body')::text END AS t
        FROM json_array_elements(releases) WITH ORDINALITY r(e, o), json_array_elements(r.e->'records') WITH ORDINALITY x(e, o) OFFSET 0) z),
  found AS MATERIALIZED (SELECT coalesce(jsonb_object_agg(n.name, public.core_release_name(me, m, mine)), '{}') AS ids
                           FROM (SELECT DISTINCT unnest(raw.names || raw.shut) AS name FROM raw) n CROSS JOIN LATERAL public.core_release_names(n.name) m),
  put AS MATERIALIZED (
    SELECT raw.*, found.ids, public.core_release_put(raw.t, raw.names, found.ids) AS said,
           CASE WHEN raw.e->>'space' IS NULL THEN NULL WHEN pg_input_is_valid(raw.e->>'space', 'uuid') THEN (raw.e->>'space')::uuid
                ELSE public.core_release_at(me, raw.e->>'space', NULL, mine) END AS sp,
           public.core_release_ends(me, raw.e->'links', 'dst', mine) AS ls, public.core_release_ends(me, raw.e->'grants', 'holder', mine) AS gs FROM raw CROSS JOIN found),
  k AS MATERIALIZED (SELECT put.*, (SELECT public.core_release_put(put.e->>'key', coalesce(array_agg(m[1]), '{}'), coalesce(jsonb_object_agg(m[1], public.core_release_name(me, m, mine)), '{}'))
                                             FROM public.core_release_names(put.e->>'key') m) AS key FROM put)
  SELECT array_agg(ROW(k.rel, k.o, k.e->>'key', k.key, k.sp, public.core_apply_id(me, k.sp, k.key), k.said, public.b2_json(k.said),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', l->'kind', 'dst', l->'at')), '[]') FROM jsonb_array_elements(k.ls) l WHERE l->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', g->'kind', 'holder', g->'at')), '[]') FROM jsonb_array_elements(k.gs) g WHERE g->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_object_agg(u.n, u.i), '{}') FROM (
         SELECT m AS n, k.ids->m AS i FROM unnest(k.names) m
         UNION ALL SELECT z->>'name', z->'at' FROM jsonb_array_elements(k.ls || k.gs) z) u),
      coalesce((k.e->>'once')::boolean, false),
      ARRAY(SELECT json_array_elements_text(CASE WHEN json_typeof(k.e->'owns') = 'array' THEN k.e->'owns' ELSE '[]' END)),
      public.core_release_put(k.c, k.shut, k.ids)::jsonb)::public.core_release_record ORDER BY k.rel, k.o)
    INTO out FROM k;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE jsonb_typeof(r.body) IS DISTINCT FROM 'object' OR length(r.key) > 200 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record %: its key is at most 200 characters and its body a JSON object', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT min(r.sent) INTO bad FROM unnest(out) r GROUP BY r.rel, r.id HAVING count(*) > 1 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'two records of a release are one: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE r.body->>'kind' = 'Setup' AND (r.space IS NOT NULL OR EXISTS (
     SELECT 1 FROM unnest(out) q WHERE q.rel = r.rel AND q.o <> r.o AND q.body->>'kind' = 'Setup')) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a release has one setup, at a key of the caller''s own: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  RETURN coalesce(out, '{}');
END$$;

CREATE OR REPLACE FUNCTION core_release_nearest(me uuid, k text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.b FROM (SELECT u.far, public.core_release_body(CASE WHEN u.place = public.core_place_now() THEN me ELSE public.core_keeper(u.place) END, k) AS b
                     FROM public.core_places_up(public.core_place_now()) u WHERE public.core_keeper(u.place) IS NOT NULL) x WHERE x.b IS NOT NULL ORDER BY x.far LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_release_others(me uuid, about jsonb) RETURNS TABLE (package text, installed jsonb, release jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.b->>'package', i.b, public.core_release_body(CASE WHEN i.at = public.core_place_now() THEN me ELSE public.core_keeper(i.at) END, 'release:' || (i.b->>'release'))
    FROM (SELECT public.b2_json(n.body) AS b, public.core_place_made(n.id) AS at FROM public.record_head h JOIN public.node n ON n.id = h.node
           WHERE h.kind = 'Installed' AND public.core_may_see(n.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) OFFSET 0) i
   WHERE NOT about ? (i.b->>'package') AND i.at IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u) $$;

CREATE OR REPLACE FUNCTION core_release_older(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'older', ver, format('%s %s is in force, which is newer than %s', pkg, i->>'version', ver)
    FROM public.core_release_body(me, 'installed:' || lower(pkg)) i
   WHERE public.core_release_version(i->>'version') > public.core_release_version(ver)
  UNION ALL SELECT 'older', ver, format('%s %s is here with other contents: a change needs a new version', pkg, ver)
    FROM unnest(recs) r JOIN public.node n ON n.id = r.id
   WHERE r.body->>'kind' = 'PackageRelease' AND public.b2_json(n.body)->>'digest' IS DISTINCT FROM r.body->>'digest'
  UNION ALL SELECT 'older', ver, format('the setup of %s in force has number %s, and this one %s', pkg, l.version, r.body->>'version')
    FROM unnest(recs) r JOIN public.landed l ON l.scope = public.core_place_now() AND l.name = r.body->>'name' AND l.setup <> r.id
   WHERE r.body->>'kind' = 'Setup' AND jsonb_typeof(r.body->'version') = 'number' AND (r.body->>'version')::numeric <= l.version
$$;

CREATE OR REPLACE FUNCTION core_release_used_below(pkg text) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT count(*) FROM public.core_place p JOIN public.node n ON n.id = ANY (ARRAY(SELECT c.node FROM public.core_creator c JOIN public.record_head h ON h.node = c.node AND h.kind = 'PackageRelease' WHERE c.holder = p.keeper))
   WHERE public.core_place_below(p.id, public.core_place_now()) AND public.b2_json(n.body)->'uses' ? pkg
     AND EXISTS (SELECT 1 FROM public.landed l WHERE l.scope = p.id AND l.name = public.b2_json(n.body)->>'package' AND public.core_ended_at(l.setup) IS NULL)
$$;

CREATE OR REPLACE FUNCTION core_release_needs(me uuid, pkg text, uses jsonb, recs public.core_release_record[], about jsonb, made uuid[])
RETURNS TABLE (what text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  -- the identity an automation runs as is found through a name with no record of its own
  WITH used AS (SELECT u.key AS name, u.value AS id, min(r.sent) AS by FROM unnest(recs) r, jsonb_each_text(r.names) u WHERE u.key NOT LIKE '@seed:automations:%' GROUP BY 1, 2)
  SELECT 'needs', used.name, format('%s names %s, which nobody declares', used.by, used.name) FROM used
   WHERE used.id IS NULL OR (used.id::uuid <> ALL (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = used.id::uuid AND ((SELECT public.core_is_operator(public.core_caller())) OR public.core_may_see(n.id))))
  UNION ALL SELECT 'needs', u.key, format('%s uses %s %s, and this brain has %s', pkg, u.key, u.value, coalesce(h.v, 'none'))
    FROM jsonb_each_text(uses) u CROSS JOIN LATERAL (SELECT CASE WHEN about ? u.key THEN CASE WHEN NOT (about->u.key->>'ends')::boolean THEN about->u.key->>'version' END
                                                                 ELSE public.core_release_nearest(me, 'installed:' || lower(u.key))->>'version' END AS v) h
   WHERE h.v IS NULL OR NOT public.core_release_satisfies(h.v, u.value)
  UNION ALL SELECT 'needs', pkg, format('%s uses %s: end them together', o.package, pkg)
    FROM (SELECT x.package, x.release->'uses' AS uses FROM public.core_release_others(me, about) x WHERE (about->pkg->>'ends')::boolean
          UNION ALL SELECT a.key, a.value->'uses' FROM jsonb_each(about) a WHERE (about->pkg->>'ends')::boolean AND NOT (a.value->>'ends')::boolean) o
   WHERE jsonb_typeof(o.uses) IN ('object', 'array') AND o.uses ? pkg
  -- not at the top: everybody's group is below it, and one package put in force in one of them would keep the operator's from ever ending
  UNION ALL SELECT 'needs', pkg, format('%s of the places below use %s: end it there first', public.core_release_used_below(pkg), pkg)
   WHERE (about->pkg->>'ends')::boolean AND public.core_place_now() <> '00000000-0000-0000-0000-000000000001' AND public.core_release_used_below(pkg) > 0
$$;

CREATE OR REPLACE FUNCTION core_release_taken(me uuid, pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH mine AS MATERIALIZED (SELECT w.key AS sort, x.v AS name FROM jsonb_each(about->pkg->'names') w, jsonb_array_elements_text(w.value) x(v)),
  theirs AS MATERIALIZED (
    SELECT o.package, w.key AS sort, x.v AS name
      FROM (SELECT x.package, public.core_release_declares(x.release, x.installed) AS names FROM public.core_release_others(me, about) x
            UNION ALL SELECT a.key, a.value->'names' FROM jsonb_each(about) a WHERE a.key <> pkg AND NOT (a.value->>'ends')::boolean) o,
           jsonb_each(o.names) w, jsonb_array_elements_text(CASE WHEN jsonb_typeof(w.value) = 'array' THEN w.value ELSE '[]' END) x(v)),
  own AS MATERIALIZED (SELECT s.* FROM public.landed l JOIN public.node n ON n.id = l.setup, public.core_release_setup_names(public.b2_json(n.body)) s
                        WHERE l.scope = public.core_place_now() AND l.name = pkg),
  fresh AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.sort = 'tool' THEN 'tool' ELSE 'Kind' END AS sort, m.name FROM mine m WHERE m.sort IN ('Kind', 'Type', 'tool')
                         EXCEPT SELECT * FROM own),
  setups AS MATERIALIZED (SELECT b->>'name' AS of, s.* FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node
                                    WHERE h.kind = 'Setup' AND EXISTS (SELECT 1 FROM fresh) AND public.core_may_see(n.id)
                                      AND public.core_place_made(n.id) IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u) OFFSET 0) x, public.core_release_setup_names(x.b) s
                           WHERE x.b->>'name' IS DISTINCT FROM pkg)
  SELECT 'taken', m.name, format('the %s %s is already %s''s', m.sort, m.name, min(t.package)) FROM mine m JOIN theirs t USING (sort, name) GROUP BY m.sort, m.name
  UNION ALL SELECT 'taken', f.name, format('a setup of %s has the %s %s', min(s.of), f.sort, f.name) FROM fresh f JOIN setups s USING (sort, name)
   WHERE NOT EXISTS (SELECT 1 FROM theirs t WHERE t.name = f.name AND (t.sort = f.sort OR (f.sort = 'Kind' AND t.sort = 'Type'))) GROUP BY f.sort, f.name
  UNION ALL SELECT 'taken', h.id::text, format('%s holds %s: one setup an id', h.name, h.id) FROM unnest(recs) r
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(r.body->'holds') = 'array' THEN r.body->'holds' ELSE '[]' END) x(v)
    JOIN public.landed_hold h ON h.id::text = x.v AND h.name <> r.body->>'name' WHERE r.body->>'kind' = 'Setup' AND NOT about ? h.name
  -- a record that is written beside the setup, and is filed in another package's
  UNION ALL SELECT 'taken', r.sent, format('the record %s is %s''s', r.sent, l.name) FROM unnest(recs) r JOIN public.link f ON f.src = r.id AND f.kind = 5
    JOIN public.landed l ON l.setup = f.dst AND l.scope = public.core_place_now() AND l.name <> pkg
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup')
$$;

CREATE OR REPLACE FUNCTION core_release_declared(pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT 'declared', d.key, format('%s declares %s already: a key is one package''s', d.name, d.key)
    FROM jsonb_array_elements_text(about->pkg->'declares') k JOIN public.landed_decl d ON d.key = k AND d.name <> pkg
   WHERE NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' AND s.body->>'name' = d.name)
     -- one that gives the key up in this request goes in first
     AND NOT (about ? d.name AND NOT about->d.name->'declares' ? d.key)
  UNION ALL SELECT 'declared', k, format('%s is one for the whole brain: it is declared at the top only', k)
    FROM jsonb_array_elements_text(about->pkg->'declares') k WHERE public.core_place_now() <> '00000000-0000-0000-0000-000000000001'
$$;

CREATE OR REPLACE FUNCTION core_release_setups(pkg text) RETURNS TABLE (id uuid, body jsonb, tx xid8, fact bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body), f.tx, f.id FROM public.record_head h JOIN public.node n ON n.id = h.node
    JOIN public.fact f ON f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' AND starts_with(f.body->>'key', 'setup:' || lower(pkg) || '/')
   WHERE h.kind = 'Setup' AND public.core_place_hand(f.by) AND public.core_place_hand(n.by) AND public.b2_json(n.body)->>'name' = pkg $$;

CREATE OR REPLACE FUNCTION core_release_groups_made(me uuid, pkg text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN i.b IS NULL THEN '{}'::text[]
              ELSE (SELECT ARRAY(SELECT g #>> '{}' FROM jsonb_array_elements(CASE WHEN jsonb_typeof(x.b->'groups_made') = 'array' THEN x.b->'groups_made' ELSE '[]' END) g
                                  WHERE jsonb_typeof(g) = 'string')
                      FROM (SELECT public.b2_json(n.body) AS b, n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'release:' || (i.b->>'release'))) x
                     WHERE public.core_place_hand(x.by) AND public.core_place_hand((SELECT n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg))))
                       AND (EXISTS (SELECT 1 FROM public.landed l WHERE l.scope = public.core_place_now() AND l.name = pkg)
                             OR NOT EXISTS (SELECT 1 FROM public.core_release_setups(pkg)))) END   -- a package without a setup lands nothing
    FROM (SELECT public.core_release_body(me, 'installed:' || lower(pkg)) AS b) i $$;

CREATE OR REPLACE FUNCTION core_release_made_first(pkg text, k text, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact g CROSS JOIN LATERAL (SELECT * FROM public.core_release_setups(pkg) s ORDER BY s.fact LIMIT 1) s
    WHERE g.node = grp AND g.source = 'core' AND g.body->>'op' = 'node.create' AND g.body->>'key' = k AND NOT g.body ? 'space' AND public.core_place_hand(g.by)
      AND g.tx = s.tx AND (coalesce(s.body->'owns' ? k, false) OR coalesce(s.body->'holds' ? grp::text, false))
      AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = grp AND e.source = 'core' AND e.body->>'op' = 'node.edit' AND NOT public.core_place_hand(e.by))) $$;

CREATE OR REPLACE FUNCTION core_release_stage(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'stage' FROM public.fact f WHERE f.node = n AND f.source <> 'core' AND f.body->>'kind' = 'substrate' AND public.core_place_hand(f.by)
   ORDER BY f.id DESC LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_release_fit(recs public.core_release_record[]) RETURNS TABLE (kind text, records bigint, misfits jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH d AS MATERIALIZED (
    SELECT r.body->>'name' AS kind, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Type'))->0 AS t, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Kind'))->0 AS k,
           (array_agg(r.once IS NOT TRUE) FILTER (WHERE r.body->>'kind' = 'Kind'))[1] AND NOT EXISTS (SELECT 1 FROM public.landed l
              WHERE l.setup = (SELECT s.id FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' LIMIT 1) AND l.scope = public.core_place_now()) AS shown
      FROM unnest(recs) r WHERE r.body->>'name' IS NOT NULL AND ((r.body->>'kind' = 'Type' AND r.body->'strict' = 'true') OR (r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2'))
     GROUP BY 1),
  mine AS MATERIALIZED (SELECT r.id FROM unnest(recs) r),
  x AS MATERIALIZED (SELECT d.kind, d.t, CASE WHEN d.shown THEN NULL ELSE d.k END AS k, n.id, n.body FROM d CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = d.kind OFFSET 0) h JOIN public.node n ON n.id = h.node
                      WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AND n.id NOT IN (SELECT mine.id FROM mine)
                        AND public.core_may_see(n.id) AND public.core_release_stage(n.id) IS NULL AND public.core_kind_reaches(public.core_place_now(), d.kind, n.id) OFFSET 0),
  m AS MATERIALIZED (SELECT x.kind, x.id, CASE WHEN x.t IS NOT NULL OR x.k IS NOT NULL THEN public.core_release_misses(public.b2_json(x.body), x.t, x.k) END AS why FROM x)
  SELECT d.kind, count(m.id), coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'why', to_jsonb(m.why[1:5])) ORDER BY m.id) FILTER (WHERE cardinality(m.why) > 0), '[]')
    FROM d LEFT JOIN m ON m.kind = d.kind GROUP BY d.kind $$;

CREATE OR REPLACE FUNCTION core_release_waits(k jsonb) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT count(*) FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node WHERE h.kind = k->>'name' AND public.core_kind_reaches(public.core_place_now(), k->>'name', n.id) OFFSET 0) x
   WHERE cardinality(public.core_release_misses(x.b, NULL, k)) > 0 $$;

CREATE OR REPLACE FUNCTION core_release_ready(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.core_release_record; i int; old text; ob jsonb; moved jsonb; was jsonb; st uuid; landed boolean; made text[];
BEGIN
  SELECT x.id INTO st FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup';
  landed := EXISTS (SELECT 1 FROM public.landed l WHERE l.setup = st AND l.scope = public.core_place_now());
  FOR i IN 1 .. cardinality(recs) LOOP
    r := recs[i];
    IF r.once THEN
      SELECT n.body, public.b2_json(n.body) INTO old, ob FROM public.node n WHERE n.id = r.id AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id);
      IF NOT FOUND THEN CONTINUE; END IF;
      SELECT coalesce(jsonb_object_agg(f, r.body->f), '{}') INTO moved FROM unnest(r.owns) f WHERE r.body ? f AND ob->f IS DISTINCT FROM r.body->f;
      IF moved <> '{}' THEN
        IF ob->>'version' ~ '^v[0-9]{1,9}$' THEN moved := moved || jsonb_build_object('version', 'v' || (substr(ob->>'version', 2)::bigint + 1)); END IF;
        IF ob ? 'last_change' OR r.body ? 'last_change' THEN moved := moved || '{"last_change": "The package updated the default"}'; END IF;
        old := public.core_release_with(old, moved);
      END IF;
      r.said := old; r.body := public.b2_json(old);
    ELSIF r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2' THEN
      SELECT public.b2_json(n.body) INTO was FROM public.node n WHERE n.id = r.id;
      IF (CASE WHEN landed THEN FOUND AND was->>'mode' IS DISTINCT FROM 'refuse' ELSE public.core_release_waits(r.body) > 0 END) THEN
        r.said := public.core_release_without(r.said, 'mode'); r.body := r.body - 'mode';
      END IF;
    ELSIF r.body->>'kind' = 'PackageRelease' AND NOT r.body ? 'groups_made' THEN
      made := ARRAY(SELECT DISTINCT g FROM (
        SELECT unnest(public.core_release_groups_made(me, pkg)) AS g
        UNION SELECT m->>1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r.body->'members') = 'array' THEN r.body->'members' ELSE '[]' END) m
        UNION SELECT q.sent FROM unnest(recs) q WHERE q.body->>'kind' = 'Group' AND q.space IS NULL AND position('@' IN q.sent) = 0
                 AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = q.id)) z WHERE g IS NOT NULL ORDER BY g);
      IF cardinality(made) > 0 THEN
        r.said := public.core_release_with(r.said, jsonb_build_object('groups_made', made)); r.body := r.body || jsonb_build_object('groups_made', made);
      END IF;
    ELSE CONTINUE;
    END IF;
    recs[i] := r;
  END LOOP;
  RETURN recs;
END$$;

CREATE OR REPLACE FUNCTION core_release_dropped(me uuid, pkg text, ver text, release jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  o AS (SELECT i.r, public.core_release_body(me, 'release:' || i.r) AS b FROM i WHERE i.r IS NOT NULL AND i.r <> pkg || '@' || ver OR release IS NULL),
  gone AS (
    SELECT public.core_release_at(me, m->>0, NULL) AS src, public.core_release_at(me, m->>1, NULL) AS dst, 1 AS kind
      FROM o, jsonb_array_elements(CASE WHEN jsonb_typeof(o.b->'members') = 'array' THEN o.b->'members' ELSE '[]' END) m
     WHERE NOT coalesce(release->'members' @> jsonb_build_array(m), false)
    UNION ALL SELECT public.core_release_at(me, m->>0, NULL), public.core_release_at(me, m->>1, NULL), CASE m->>2 WHEN 'see' THEN 2 WHEN 'change' THEN 3 END
      FROM o, jsonb_array_elements(CASE WHEN jsonb_typeof(o.b->'rights') = 'array' THEN o.b->'rights' ELSE '[]' END) m
     WHERE NOT coalesce(release->'rights' @> jsonb_build_array(m), false)
    UNION ALL SELECT public.core_place_now(), public.core_release_at(me, p, NULL), 2
      FROM o, jsonb_array_elements_text(CASE WHEN jsonb_typeof(o.b->'public') = 'array' THEN o.b->'public' ELSE '[]' END) p
     WHERE NOT coalesce(release->'public' ? p, false)
    UNION ALL SELECT public.core_place_now(), public.core_release_key(me, 'release:' || o.r), 2 FROM o
     WHERE release IS NOT NULL AND 'release:' || o.r IS DISTINCT FROM release->>'base')
  SELECT coalesce(jsonb_agg(to_jsonb(g) ORDER BY g.kind, g.dst, g.src), '[]') FROM gone g JOIN public.link l ON l.src = g.src AND l.dst = g.dst AND l.kind = g.kind AND l.until IS NULL $$;

CREATE OR REPLACE FUNCTION core_release_retired(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  c AS (SELECT n.id, k AS key, 'retired by release:' || pkg || '@' || ver AS says
          FROM i, jsonb_array_elements_text(coalesce(public.core_release_body(me, 'release:' || i.r)->'contributions', '[]')) k JOIN public.node n ON n.id = public.core_release_key(me, k)
         WHERE k LIKE 'contribution:%' AND public.b2_json(n.body)->>'kind' = 'Contribution' AND public.b2_json(n.body)->>'package' = pkg AND public.core_place_hand(n.by)
        UNION ALL SELECT n.id, NULL, 'replaced by release:' || pkg || '@' || ver || ': a copy in worker:automations'
          FROM public.link l JOIN public.node n ON n.id = l.src
         WHERE l.dst = public.core_release_key(me, 'worker:automations') AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.src = l.src AND o.kind = 5 AND o.dst <> l.dst)
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'name' = public.b2_json(n.body)->>'name')
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'run_as' = public.b2_json(n.body)->>'run_as')
           AND public.b2_json(n.body)->>'kind' = 'Automation' AND NOT public.core_release_kept(n.id, public.b2_json(n.body)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', c.id, 'key', c.key, 'says', c.says) ORDER BY c.id), '[]') FROM c
   WHERE public.core_may_see(c.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = c.id) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c.id) $$;

CREATE OR REPLACE FUNCTION core_release_marks(recs public.core_release_record[], fit jsonb, rname text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH s AS (SELECT l.code FROM public.core_link_names() l WHERE l.name = 'Supersedes'),
  -- the stage first: nearly every record has none, and then nothing else of it is read
  q AS MATERIALIZED (SELECT h.node AS id, public.core_release_stage(h.node) AS stage, t.kind FROM (SELECT DISTINCT r.body->>'name' AS kind FROM unnest(recs) r WHERE r.body->>'kind' = 'Type') t
                      CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = t.kind OFFSET 0) h),
  x AS MATERIALIZED (SELECT q.id, q.stage FROM q WHERE q.stage IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = q.id) AND public.core_may_see(q.id)
                        AND public.core_kind_reaches(public.core_place_now(), q.kind, q.id)),
  m AS (
    SELECT (w->>'id')::uuid AS id, 'substrate' AS stage, (SELECT jsonb_agg(left(y, 300)) FROM jsonb_array_elements_text(w->'why') y) AS why,
           format('install: %s does not fit %s', f->>'kind', rname) AS source FROM jsonb_array_elements(fit) f, jsonb_array_elements(f->'misfits') w
    UNION ALL SELECT x.id, 'elaborated', (SELECT jsonb_agg('superseded by ' || y.src) FROM (SELECT l.src FROM public.link l, s WHERE l.dst = x.id AND l.kind = s.code
                      AND public.core_may_see(l.src) AND public.core_release_stage(l.src) IS NULL ORDER BY l.src LIMIT 5) y), 'install: rebuilt, ' || rname FROM x WHERE x.stage = 'substrate'
    UNION ALL SELECT x.id, 'marked for deletion', '["nothing links to it but what superseded it"]', 'install: unread, ' || rname FROM x
     WHERE x.stage = 'elaborated' AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = x.id AND l.kind >= 100
                                                     AND NOT EXISTS (SELECT 1 FROM public.link y, s WHERE y.dst = x.id AND y.src = l.src AND y.kind = s.code)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'stage', m.stage, 'why', m.why, 'source', m.source) ORDER BY m.id), '[]') FROM m WHERE m.why IS NOT NULL $$;

CREATE OR REPLACE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE st public.core_release_record; own public.core_release_record[]; rel jsonb; rname text; d jsonb := '{}'; f jsonb; ended jsonb := '[]'; moved jsonb := '[]'; marks jsonb; passed jsonb; again jsonb := '[]'; bad jsonb;
        place CONSTANT uuid := public.core_place_now();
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
    SELECT coalesce(jsonb_agg(jsonb_build_object('src', place, 'dst', n.id, 'kind', 2)), '[]') INTO again FROM public.node n
     WHERE n.id = public.core_release_key(me, rel->>'base') AND rel->>'base' LIKE 'release:%'
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = place AND l.dst = n.id AND l.kind = 2 AND l.until IS NULL);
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

CREATE OR REPLACE FUNCTION core_release_leaves_with(me uuid, pkg text, ver text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH l AS (SELECT ld.*, n.by AS writer, n.at AS written, public.b2_json(n.body) AS b FROM public.landed ld JOIN public.node n ON n.id = ld.setup
              WHERE ld.scope = public.core_place_now() AND ld.name = pkg AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)),
  o AS (SELECT f.src AS id, 1 AS o FROM l JOIN public.link f ON f.dst = l.setup AND f.kind = 5
        UNION SELECT public.core_key_id_of(l.by, k), 1 FROM l, unnest(public.core_apply_owns(l.b)) k WHERE l.written <= l.at AND public.core_place_hand(l.writer)
        UNION SELECT l.setup, 2 FROM l
        UNION SELECT n.id, 3 FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg)) AND public.b2_json(n.body)->>'kind' = 'Installed'),
  e AS (SELECT o.*, public.b2_json(n.body)->>'kind' AS kind, (SELECT f.body->>'key' FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) AS key
          FROM o JOIN public.node n ON n.id = o.id WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)
           AND (o.o > 1 OR public.core_release_may_end(n.id, public.b2_json(n.body)))
           -- another package holds it too: it stays
           AND NOT EXISTS (SELECT 1 FROM public.link x JOIN public.landed y ON y.setup = x.dst AND y.scope = public.core_place_now() WHERE x.src = o.id AND x.kind = 5 AND y.name <> pkg))
  SELECT jsonb_build_object('ways', '[]'::jsonb, 'plan', '[]'::jsonb, 'base', (SELECT jsonb_build_object('setup', l.setup, 'version', l.version) FROM l), 'landing', false, 'moved', '[]'::jsonb,
    'ended', coalesce((SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e.id, 'key', e.key, 'says', CASE WHEN e.kind IN ('Automation', 'Contribution') THEN 'retired with ' || pkg || ' ' || ver END))
                                        ORDER BY e.o, e.id) FROM e), '[]'),
    'beside', '[]'::jsonb, 'dropped', public.core_release_dropped(me, pkg, ver, NULL), 'again', '[]'::jsonb, 'fit', '[]'::jsonb, 'marks', '[]'::jsonb, 'taken', '[]'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_release_do(me uuid, pkg text, ver text, recs public.core_release_record[], p jsonb, source jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE rname text := pkg || '@' || ver; e jsonb; r record; inst uuid;
BEGIN
  -- a field the package still owns in a record that people edit: said on the record, for its readers
  FOR r IN SELECT x.id, x.body FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) i ON i->>'id' = x.id::text WHERE x.once AND i->>'state' = 'edit' LOOP
    PERFORM public.core_release_say(r.id, jsonb_strip_nulls(jsonb_build_object('kind', 'changed', 'what', 'The package updated the default', 'why', rname, 'where', pkg,
      'version', CASE WHEN r.body->>'version' ~ '^v[0-9]+$' THEN r.body->'version' END)), 'install: ' || rname);
  END LOOP;
  PERFORM public.core_release_write(public.core_release_own(recs), p->'plan');
  PERFORM public.core_release_unlink(p->'moved');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'ended') x LOOP
    IF e ? 'says' THEN
      PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'retired', 'release', 'release:' || rname, 'says', e->>'says'), 'install:' || rname);
    END IF;
    PERFORM public.core_end((e->>'id')::uuid, 'retired');
  END LOOP;
  IF (p->>'landing')::boolean THEN
    INSERT INTO public.link (src, dst, kind) VALUES (public.core_place_now(), (p->>'setup')::uuid, 110);
  END IF;
  PERFORM public.core_release_write(public.core_release_rest(recs), p->'beside');
  PERFORM public.core_release_unlink(p->'dropped');
  PERFORM public.core_release_link(p->'again');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'marks') x LOOP
    PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'substrate', 'stage', e->'stage', 'why', e->'why'), e->>'source');
  END LOOP;
  PERFORM public.core_release_unlink(p->'taken');
  -- which files it was made from, kept beside the release when anything of it was written
  SELECT x.id INTO inst FROM unnest(recs) x WHERE x.body->>'kind' = 'Installed';
  IF inst IS NOT NULL AND source IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_array_elements((p->'plan') || (p->'beside')) i
       WHERE i->>'state' <> 'same' OR (i->>'unend')::boolean OR i->'links' <> '[]' OR i->'grants' <> '[]') THEN
    PERFORM public.core_release_say(inst, jsonb_strip_nulls(source || jsonb_build_object('kind', 'package_installed', 'package', pkg, 'version', ver,
      'digest', (SELECT x.body->'digest' FROM unnest(recs) x WHERE x.id = inst))), 'git:' || coalesce(left(source->>'commit', 12), 'nogit'));
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_release_access(me uuid, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH i AS MATERIALIZED (SELECT e FROM jsonb_array_elements((p->'plan') || (p->'beside')) e),
  plain AS MATERIALIZED (SELECT (e->>'id')::uuid AS id FROM i WHERE e->>'state' = 'create' AND e->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool', 'Installed', 'PackageRelease')),
  adds AS (SELECT public.core_release_adds((p->'plan') || (p->'beside')) || (p->'again')
               || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.space, 'dst', r.id, 'kind', 3)) FROM unnest(recs) r JOIN i ON i.e->>'id' = r.id::text WHERE r.space IS NOT NULL AND i.e->>'state' = 'create'), '[]') AS l),
  m AS (SELECT * FROM adds, public.core_access_moves(adds.l, (p->'moved') || (p->'dropped') || (p->'taken')))
  SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'may', x.may, 'moves', x.moves) ORDER BY m.record, m.who, x.may), '[]')
    FROM m CROSS JOIN LATERAL (SELECT array_position(ARRAY['nothing', 'member', 'see', 'change'], m.was) AS w, array_position(ARRAY['nothing', 'member', 'see', 'change'], m.now) AS n) k
    CROSS JOIN LATERAL (SELECT CASE WHEN k.n > k.w THEN m.now ELSE m.was END AS may, CASE WHEN k.n > k.w THEN 'gains' ELSE 'loses' END AS moves) x
   WHERE m.who <> me AND NOT (m.record IN (SELECT plain.id FROM plain) AND ((m.who = public.core_place_now() AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))) $$;

CREATE OR REPLACE FUNCTION core_apply_busy() RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'another release is being looked at or put in force: nothing was written, ask again when it is done' USING ERRCODE = '55P03', CONSTRAINT = 'apply_another_runs';
END$$;

CREATE OR REPLACE FUNCTION core_apply_here(releases json, looked_at text, only_try boolean, only_these text[]) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE here text := CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN '' ELSE '@' || public.core_place_now() END;
        me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one call at a time at each place, a look too, before any other lock; and at the top none beside a write of core_apply_diff's of the same package.
  -- A second one is told so at once: to wait here would hold its connection for as long as the first one runs. A call at another place, above, below
  -- or beside, is not held up and is not told: whoever looks at a release at a group of their own could else keep everybody's from going in
  IF NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here)) OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(heads) e WHERE NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here || ':' || (e->>'package')))) THEN
    PERFORM public.core_apply_busy();
  END IF;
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
      -- And what is filed already in a setup that comes into force, whoever may see it: which records, and which revision of each
      deeper := deeper || jsonb_build_object('filed', (SELECT jsonb_agg(DISTINCT jsonb_build_array(n.id, n.rev)) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean),
                                             'plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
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
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")'
                                              OR ((changes <> '[]' OR access <> '[]') AND EXISTS (SELECT 1 FROM jsonb_array_elements(fit) f WHERE (f->>'misfits')::bigint * 10 > (f->>'records')::bigint))) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

CREATE OR REPLACE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL,
                           at uuid DEFAULT '00000000-0000-0000-0000-000000000001') RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE asks uuid := public.core_caller(); me uuid; answer jsonb; looked boolean := false; r record; still jsonb;
BEGIN
  BEGIN
    IF NOT public.core_may_publish(at) THEN PERFORM public.core_place_enter(at); END IF;           -- says who may
    IF at <> '00000000-0000-0000-0000-000000000001' AND NOT pg_try_advisory_xact_lock(20261217, hashtext('apply@' || at)) THEN PERFORM public.core_apply_busy(); END IF;
    me := public.core_place_enter(at);
    answer := public.core_apply_here(releases, looked_at, only_try, only_these);
    SET CONSTRAINTS public.b2_node_filed IMMEDIATE; SET CONSTRAINTS public.b2_node_filed DEFERRED;     -- its records are met with their kinds here, and not after the answer
    IF at = '00000000-0000-0000-0000-000000000001' THEN                                          -- what is ended for everyone does not wait for the groups that use it: they are counted
      SELECT jsonb_agg(jsonb_build_object('package', x.pkg, 'packages', x.n) ORDER BY x.pkg) INTO still
        FROM (SELECT e->>'package' AS pkg, public.core_release_used_below(e->>'package') AS n FROM json_array_elements(releases) e WHERE json_array_length(e->'records') = 0) x WHERE x.n > 0;
      IF still IS NOT NULL THEN answer := answer || jsonb_build_object('used_below', still); END IF;
    ELSE                                                                                         -- the worker reads what is in force for everyone, and no group's
      SELECT jsonb_agg(a->'key') INTO still FROM json_array_elements(releases) e, jsonb_array_elements((e->'records')::jsonb) a WHERE public.b2_json(a->>'body')->>'kind' = 'Automation';
      IF still IS NOT NULL THEN answer := answer || jsonb_build_object('do_not_run', still); END IF;
    END IF;
    IF me <> asks AND NOT only_try THEN
      FOR r IN SELECT public.core_release_key(me, 'installed:' || lower(e->>'package')) AS id FROM json_array_elements(releases) e WHERE json_array_length(e->'records') > 0 LOOP
        PERFORM public.core_release_say(r.id, jsonb_build_object('kind', 'put_in_force', 'asked_by', asks), 'install');
      END LOOP;
    END IF;
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;     -- a place's first look leaves no keeper behind
  EXCEPTION WHEN SQLSTATE '22023' THEN IF NOT looked THEN RAISE; END IF;
  END;
  PERFORM set_config('core.caller', asks::text, true);
  RETURN answer;
END$$;

CREATE TRIGGER a_box_first BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION core_box_first();
CREATE CONSTRAINT TRIGGER b2_node_filed AFTER INSERT ON core_waits DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION b2_node_filed();
CREATE TRIGGER place_gone AFTER DELETE ON node REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION core_place_gone();
GRANT EXECUTE ON FUNCTION core_place_reader(uuid), core_box(uuid), core_box_read(uuid), core_may_publish(uuid), core_kind_waits(text) TO core_app;
GRANT EXECUTE ON FUNCTION core_apply(json, text, boolean, text[], uuid) TO core_app;
