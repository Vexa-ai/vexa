-- The decision: may this caller do this. Every link that is written asks here, and so does a record made in a group's names.
--
--   core_answer   what comes back: yes or no, and why not
--   core_may      the question, as the application asks it
--   core_decide   the answer: the laws, then the rules. The question and the write (link_rights in access/guard.sql) both take it from here
--   core_laws     the part written in code: the same for every brain and every package
--   core_rules    the part kept as rows (access/rules.sql), by the class of the caller's session
--
-- What may be asked:
--   add     a new link
--   renew   a link that is there, made to last longer
--   end     a link that is there, ended or made to last less
--   make    a record in the names of the group or person l.dst
-- Editing a record, saying something on it and ending it are one law, "who may change it", and are held by the walls (access/walls.sql)
-- and by records/ends.sql.
SET ROLE core_owner;

CREATE TYPE core_answer AS (
  allowed boolean,
  reason  text,             -- in words for the caller, when the answer is no
  told    boolean           -- the reason is told whoever asks: it names nothing the caller did not send
);

-- A person's written consent to join this group that still holds and was not used; the oldest one. The person's record is locked, so that one
-- consent lets one membership in. It is read from the consents that hold now (access/consent.sql), and from the facts while that is filled.
CREATE FUNCTION core_consent(person uuid, grp uuid) RETURNS bigint LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = person FOR NO KEY UPDATE;
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.who = person AND o.until <= clock_timestamp();
    SELECT o.consent INTO c FROM public.consent_open o WHERE o.who = person AND o.joins = grp::text ORDER BY o.consent LIMIT 1;
    RETURN c;
  END IF;
  SELECT f.id INTO c FROM public.fact f
   WHERE f.node = person AND f.source = 'consent' AND f.by = person
     AND f.body->>'consent' = 'member' AND f.body->>'group' = grp::text
     AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                   AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = person AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
   ORDER BY f.id LIMIT 1;
  RETURN c;
END$$;

-- w may change d for good without the right s -kind-> d and without anything w wrote: d is w's own creation, or another change right with no
-- end reaches it, held by w, a group of theirs or everyone. A link w wrote counts only on a record w made: whoever holds a right until a time can
-- write themselves a second one, or file the record in a collection of their own, and neither may stand behind making the first one longer.
CREATE FUNCTION core_changes_apart(w uuid, s uuid, k smallint, d uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up(n) AS (
      SELECT d
      UNION
      SELECT i.dst FROM up JOIN public.link i ON i.src = up.n AND i.kind = 5
       WHERE i.by <> w OR EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = i.src AND c.holder = w)),
    held(h) AS (SELECT w UNION SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid)
  SELECT EXISTS (SELECT 1 FROM up JOIN public.link a ON a.dst = up.n AND a.kind = 3 AND a.until IS NULL AND a.src IN (SELECT h FROM held)
                  WHERE NOT (a.src = s AND a.kind = k AND a.dst = d)
                    AND (a.by <> w OR EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = a.dst AND c.holder = w)))
$$;

-- The latest end of the caller's right to change x, by every route it has: its own link, a group it is in, a collection x is filed in.
-- 'infinity' when one of them lasts; NULL when it has none.
CREATE FUNCTION core_change_end(x uuid) RETURNS timestamptz LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT max(coalesce(a.until, 'infinity'::timestamptz)) FROM public.link a
   WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
     AND a.kind = 3 AND (a.until IS NULL OR a.until > now())
     AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT public.core_caller() UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1
                                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)) $$;

-- ---- The laws
-- Who may add and who may end a link.
--   member, in    add: change on both ends.   end: the source itself (it leaves), or change on either end.
--   see, change   add: change on the target; making a grant last longer counts as adding it.
--                 end: the holder, or change on the target; one the creator wrote, only the creator or its holder.
--   owned by (6)  add: change on the source, and the owner is one the caller may see: tied to a hidden one, a record would tell when that ends.
--   keeps (7)     add: change on both ends, for the target can then not be ended.   end: change on either end.
--   any other     add and end: change on the source.
-- And, whatever rights the caller has:
--   · a person joins a group by their own hand, with their consent (a fact they wrote, used once), or with a signed pass (access/joining.sql)
--   · only the holder ends the change link of a node's creator, or a person's change on their own node
--   · nobody moves the end of a right they hold to a later time; of a right their group holds, only who may change the record for good without it
--   · a person or a group is never filed in a collection
--   · only an operator makes a record readable by everyone: by a grant to "all" on it, or by filing it where "all" may already see
--   · a setup is landed by the scope's creator or its keeper (packages/places.sql), on "all" by an operator
--   · the operator's group is its members' to change, not whoever may change the group's node
--   · a bounded caller adds no grant, membership or filing, and ends only its own links
-- The reason names the law, never what was found: a caller learns from it no link and no maker it could not read.
CREATE FUNCTION core_laws(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

-- ---- The rules
-- A person nobody let in (class open) and such a person's agent (connector) put nothing in anyone else's sight: they give rights and
-- memberships to themselves and their own group only, make records in the names of their own group only, and file only where nobody else
-- reads. The agent may be one of a person an operator let in: it files wherever its person may, but not into what the connections identity
-- holds. A lift lets more through. This always decides. A gate decides once its class is listed in write_rules_enforce
-- (core_write_enforced). A failing check stops the write.
CREATE FUNCTION core_rules(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); k smallint := CASE WHEN op = 'make' THEN 0 ELSE l.kind END; ok boolean;
        closed boolean := c IN ('open', 'connector') AND op <> 'end' AND k IN (0, 1, 2, 3, 5)
                          AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id());   -- a join that both signed
BEGIN
  IF c IS NULL OR (op = 'make' AND l.dst IS NULL) THEN RETURN (true, NULL, false)::public.core_answer; END IF;
  IF closed THEN
    ok := CASE WHEN op = 'make' THEN public.core_rule_holder('self', l.dst)
               WHEN k = 5 THEN public.core_unheld_by_others(l.dst) OR (c = 'connector' AND public.core_unheld_by_connections(l.dst))
               ELSE public.core_rule_holder('self', l.src) END;
  END IF;
  IF closed AND NOT coalesce(ok, false) AND (op = 'make' OR NOT public.core_write_rule_lift(k, l.src, l.dst)) THEN
    RETURN (false, 'an open person shares, joins and files only within its own (itself and its own group)', false)::public.core_answer;
  END IF;
  IF op <> 'make' AND public.core_write_enforced(c) AND NOT coalesce(public.core_write_rule_gate(k, l.src, l.dst, op <> 'end'), true) THEN
    RETURN (false, format('a session of class %s may not do this', c), false)::public.core_answer;
  END IF;
  RETURN (true, NULL, false)::public.core_answer;
END$$;

-- ---- The answer: the laws first, then the rules, and both must say yes.
--   session   whether a session asks. A link the core's own triggers write is nobody's session: the rules do not speak
--   counted   a link is really written: what the rules said beside the laws is counted (access/rules.sql)
CREATE FUNCTION core_decide(op text, l public.link, session boolean, counted boolean) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_answer;
BEGIN
  PERFORM public.core_bounded_until();                        -- a task whose time is over, or was never a task's, links nothing of any kind
  a := public.core_laws(op, l);
  IF session AND public.core_class() IS NOT NULL THEN
    IF counted THEN PERFORM public.core_write_count(op, l, coalesce(a.allowed, true)); END IF;
    IF coalesce(a.allowed, true) THEN a := public.core_rules(op, l); END IF;
  END IF;
  RETURN a;
END$$;

-- ---- The question, for the application. For 'end' and 'renew' the link is looked up.
-- One who may not read both ends gets one answer for every no.
CREATE FUNCTION core_may(op text, src uuid, dst uuid, kind integer, until timestamptz DEFAULT NULL) RETURNS public.core_answer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
DECLARE l public.link; a public.core_answer;
BEGIN
  IF op IS NULL OR op NOT IN ('add', 'renew', 'end', 'make') THEN RAISE EXCEPTION 'asked of the decision: add, renew, end or make' USING ERRCODE = '22023'; END IF;
  IF op IN ('add', 'make') THEN
    l.src := src; l.dst := dst; l.kind := kind; l.until := until; l."by" := public.core_caller();
  ELSE
    SELECT x.* INTO l FROM public.link x WHERE x.src = core_may.src AND x.dst = core_may.dst AND x.kind = core_may.kind;
  END IF;
  IF op = 'make' OR (l.src IS NOT NULL AND l.dst IS NOT NULL AND l.kind IS NOT NULL) THEN a := public.core_decide(op, l, true, false); END IF;
  IF a.allowed THEN RETURN a; END IF;
  IF op <> 'make' AND (l.dst IS NULL OR NOT (public.core_may_see(src) AND public.core_may_see(dst))) THEN a.reason := NULL; a.told := false; END IF;
  RETURN (false, coalesce(a.reason, 'not there, or not yours to do'), a.told)::public.core_answer;
END$$;

GRANT EXECUTE ON FUNCTION core_may(text, uuid, uuid, integer, timestamptz) TO core_app;
