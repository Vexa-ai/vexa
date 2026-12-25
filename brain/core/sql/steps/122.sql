-- What         rights end when they should
-- Rows         none is written, changed or deleted by the step. What outlived a right before it is counted by core_lapse_count and stays, until whoever
--              runs the brain calls core_lapse_repair, or a right on the same record runs out
-- Access       only narrower:
--              when a right to change runs out, what its holder, or a member of a holding group, filed or gave under it ends with it, as when the
--              right is ended by hand; the worker's clock does it, a little with each call
--              nobody moves the end of a right they hold to a later time; of a group's right, only who may change the record for good without it and
--              without a link they wrote themselves
--              a declared right of an account is not taken away when a later declaration no longer names it: the pass counts it, and it stays
--              a right to change that ends gives no more time than it has
--              a new record's first right to change comes only from its own making
--              nobody gives up the last right to change a record when only an erased person would hold one
--              sight given through a permission ends in the same transaction as the permission
--              an automation or a setup that has ended vouches for no identity in a release
--              a limit that a newer version of a setup drops is taken away: a use of that meter is refused, as of any meter without a limit
-- Way back     a new step with the functions of step 121, without the triggers permission_ended and permission_revoked and the index
--              fact_sight_through. core_declared_right and lapse_sweep may stay, emptied, since nothing else keeps them; meter.lim may stay
--              without its NOT NULL. A later run of this step finds the two tables, the index and the triggers there and makes each only where
--              it is not
-- from_sql: 4658bcde66ba8e41
-- compat_min: 56
-- locks_alone: meter
-- locks_shared: fact node_end
SET ROLE core_owner;

CREATE TABLE IF NOT EXISTS core_declared_right (
  node   uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  holder uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  kind   smallint NOT NULL,
  link   bigint NOT NULL,
  PRIMARY KEY (node, holder, kind));
ALTER TABLE core_declared_right ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS lapse_sweep (
  src    uuid NOT NULL,                    -- who held the right
  dst    uuid NOT NULL,                    -- the record it was on
  at     timestamptz NOT NULL DEFAULT now(),
  node   uuid,                             -- the last record looked at, and the last writer on it
  writer uuid,
  PRIMARY KEY (src, dst)
);
ALTER TABLE lapse_sweep ENABLE ROW LEVEL SECURITY;
 ALTER TABLE lapse_sweep FORCE ROW LEVEL SECURITY;

ALTER TABLE meter ALTER COLUMN lim DROP NOT NULL;

CREATE OR REPLACE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to
        more boolean;
        m_until timestamptz; m_tx xid8;                  -- the last mark on k; none yet: every past end is read
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
    FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  w_until := m_until;
  -- an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END))
              AND NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid')))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    IF r.kind = 3 THEN INSERT INTO public.lapse_sweep (src, dst) VALUES (r.src, r.dst) ON CONFLICT (src, dst) DO UPDATE SET at = now(), node = NULL, writer = NULL; END IF;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  more := public.core_lapse_sweep(200, n = 0);
  lapsed := n; next_due := CASE WHEN more THEN now() ELSE (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()) END; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_changes_apart(w uuid, s uuid, k smallint, d uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_change_end(x uuid) RETURNS timestamptz LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT max(coalesce(a.until, 'infinity'::timestamptz)) FROM public.link a
   WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
     AND a.kind = 3 AND (a.until IS NULL OR a.until > now())
     AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT public.core_caller() UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1
                                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)) $$;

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
      ok := l.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.dst AND k.holder = l."by")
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

CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id)
                              AND NOT EXISTS (SELECT 1 FROM public.fact e WHERE e.node = i.id AND e.source = 'erase' AND e.body->>'op' = 'erase'))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); op text := 'add'; a public.core_answer; c bigint;
BEGIN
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

CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; s bigint; declared text[]; whole boolean; changed integer := 0; kept integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    declared := '{}'; whole := true;
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      IF k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' THEN whole := false; CONTINUE; END IF;
      IF r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        holder := (r->>'group')::uuid;                            -- the Group's id, as a landed declaration names it
      ELSE
        PERFORM set_config('core.caller', op::text, true);
        holder := public.core_key_id(r->>'group');                -- in an older brain: the operator's node at that key
        PERFORM set_config('core.caller', person::text, true);
      END IF;
      declared := declared || (holder || ' ' || k);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k) RETURNING seq INTO s;   -- as the Person: the rules judge it as at sign-in
        INSERT INTO public.core_declared_right VALUES (n, holder, k, s)
          ON CONFLICT ON CONSTRAINT core_declared_right_pkey DO UPDATE SET link = excluded.link;
        changed := changed + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
    CONTINUE WHEN NOT whole;                                       -- an entry that cannot be read in full is not counted
    kept := kept + (SELECT count(*) FROM public.core_declared_right d WHERE d.node = n AND d.holder || ' ' || d.kind <> ALL (declared));
  END LOOP;                                                        -- a right the entry no longer declares is counted and stays
  IF kept > 0 THEN RAISE NOTICE 'declared rights kept that the declaration no longer names: %', kept; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN changed;
END$$;

CREATE OR REPLACE FUNCTION core_lapse_sweep(ms numeric, wait boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); q record; r record; ns uuid[]; full_time boolean := false;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.lapse_sweep) THEN RETURN false; END IF;
  IF wait THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF NOT pg_try_advisory_xact_lock(7005) THEN RETURN true; END IF;
  t0 := clock_timestamp();
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.sweep', '1', true);
  <<rights>>
  FOR q IN SELECT s.src, s.dst, s.node, s.writer FROM public.lapse_sweep s ORDER BY s.at, s.src, s.dst LOOP
    LOOP
      ns := ARRAY(SELECT x.n FROM (SELECT q.dst AS n UNION SELECT c.node FROM public.closure c WHERE c.anc = q.dst AND c.kind = 5) x
                   WHERE q.node IS NULL OR x.n >= q.node ORDER BY x.n LIMIT 200);
      FOR r IN SELECT DISTINCT l.n, l.w FROM (SELECT i.src AS n, i.by AS w FROM public.link i WHERE i.src = ANY (ns) AND i.kind = 5
                                              UNION ALL SELECT g.dst, g.by FROM public.link g WHERE g.dst = ANY (ns) AND g.kind IN (2, 3) AND g.src <> g.dst) l
                WHERE (l.w = q.src OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.w AND c.kind = 1 AND c.anc = q.src))
                  AND NOT EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.n AND k.holder = l.w)
                  AND (q.node IS NULL OR l.n > q.node OR q.writer IS NULL OR l.w > q.writer)
                ORDER BY 1, 2 LOOP
        PERFORM public.core_sweep_node(r.w, r.n);
        IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN
          UPDATE public.lapse_sweep s SET node = r.n, writer = r.w WHERE s.src = q.src AND s.dst = q.dst;
          full_time := true; EXIT rights;
        END IF;
      END LOOP;
      IF cardinality(ns) < 200 THEN DELETE FROM public.lapse_sweep s WHERE s.src = q.src AND s.dst = q.dst; EXIT; END IF;
      q.node := ns[200]; q.writer := 'ffffffff-ffff-ffff-ffff-ffffffffffff';
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN
        UPDATE public.lapse_sweep s SET node = q.node, writer = q.writer WHERE s.src = q.src AND s.dst = q.dst;
        full_time := true; EXIT rights;
      END IF;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.sweep', '', true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN full_time;
END$$;

CREATE OR REPLACE FUNCTION core_sight_end(permission uuid) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m record; n integer := 0; k integer; was text := current_setting('core.sweep', true);
BEGIN
  FOR m IN SELECT DISTINCT f.node, f.body->>'group' AS grp, f.by AS writer FROM public.fact f
            WHERE f.source = 'grant-sight' AND f.body->>'grant' = permission::text AND pg_input_is_valid(f.body->>'group', 'uuid') ORDER BY 1, 2, 3 LOOP
    PERFORM set_config('core.sweep', '1', true);
    DELETE FROM public.link l USING LATERAL (                -- only while the newest mark of the link's writer still names this permission
        SELECT x.by, x.body FROM public.fact x WHERE x.node = m.node AND x.body->>'kind' = 'grant-sight' AND x.source = 'grant-sight' AND x.body->>'group' = m.grp AND x.by = m.writer
         ORDER BY x.at DESC, x.id DESC LIMIT 1) t
     WHERE l.src = m.grp::uuid AND l.dst = m.node AND l.kind = 2 AND l.by = t.by AND t.body->>'grant' = permission::text AND NOT t.body ? 'dropped';
    GET DIAGNOSTICS k = ROW_COUNT; n := n + k;
    PERFORM set_config('core.sweep', coalesce(was, ''), true);
  END LOOP;
  RETURN n;
END$$;

CREATE OR REPLACE FUNCTION permission_over() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN PERFORM public.core_sight_end(NEW.node); RETURN NULL; END$$;

CREATE OR REPLACE FUNCTION core_lapse_left() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.writer, s.node FROM public.core_filing_stale() s
   WHERE EXISTS (SELECT 1 FROM public.link a WHERE a.kind = 3 AND a.until <= now()
                    AND a.dst = ANY (ARRAY[s.node] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = s.node AND c.kind = 5))
                    AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT s.writer UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = s.writer AND c.kind = 1)))
$$;

CREATE OR REPLACE FUNCTION core_lapse_moved() RETURNS TABLE (src uuid, dst uuid, kind smallint, given timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT m.src, m.dst, m.kind, min(g.until) FROM (
      SELECT DISTINCT l.src, l.dst, l.kind, l.until, u.by AS mover FROM public.fact u
        JOIN public.link l ON l.src = u.node AND l.kind = (u.body->>'kind')::smallint AND l.kind IN (2, 3) AND l.by <> u.by
        JOIN public.fact d ON d.node = l.dst AND d.source = 'core' AND d.body->>'lid' = u.body->>'lid' AND d.body->>'side' = 'dst'
       WHERE u.source = 'core' AND u.body->>'op' = 'link.until' AND u.body->>'side' = 'src'
         AND (u.by = u.node OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = u.by AND c.kind = 1 AND c.anc = u.node))) m
   CROSS JOIN LATERAL (
      SELECT (d.body->>'until')::timestamptz AS until FROM public.fact d
        JOIN public.fact u ON u.node = m.src AND u.source = 'core' AND u.body->>'lid' = d.body->>'lid' AND u.body->>'side' = 'src'
       WHERE d.node = m.dst AND d.source = 'core' AND d.body->>'side' = 'dst' AND d.body->>'kind' = m.kind::text
         AND (d.body->>'op' = 'link.add' OR (d.body->>'op' = 'link.until' AND d.by IS DISTINCT FROM public.core_worker())) AND d.by <> m.mover
       ORDER BY d.id DESC LIMIT 1) g
   WHERE g.until IS NOT NULL AND (m.until IS NULL OR m.until > g.until) AND NOT public.core_changes_apart(m.mover, m.src, m.kind, m.dst)
   GROUP BY m.src, m.dst, m.kind
$$;

CREATE OR REPLACE FUNCTION core_lapse_count() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_lapse_left()) + (SELECT count(*) FROM public.core_lapse_moved()) $$;

CREATE OR REPLACE FUNCTION core_lapse_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; t int := 0; k int; me text := current_setting('core.caller', true);
BEGIN
  PERFORM pg_advisory_xact_lock(7005);
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.sweep', '1', true);
  PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text), true);
  LOOP
    k := 0;
    FOR r IN SELECT * FROM public.core_lapse_moved() LOOP
      BEGIN
        UPDATE public.link l SET until = r.given WHERE l.src = r.src AND l.dst = r.dst AND l.kind = r.kind; k := k + 1;
      EXCEPTION WHEN check_violation THEN NULL;                             -- the last change link of the node
      END;
    END LOOP;
    FOR r IN SELECT * FROM public.core_lapse_left() LOOP k := k + public.core_sweep_node(r.writer, r.node); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM set_config('core.sweep', '', true); PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb; lim bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind <> 110 THEN RETURN NEW; END IF;
  IF NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst FOR SHARE;   -- the body as it is once any end or edit still open is over
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  -- an ended setup does not land. Its row is held (above): nobody ends it or brings it back until this landing is over
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = NEW.dst) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = NEW.src AND name = nm FOR UPDATE;
  IF FOUND AND v <= prev.version THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT n.id, public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src
           WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries
  PERFORM public.b2_land_decls(NEW.src, NEW.dst, nm);   -- on "all": the declarations it carries (packages/declarations.sql)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (NEW.src, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || NEW.dst || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND NEW.src = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.fact (node, body, source)
    SELECT NEW.src, jsonb_build_object('meter', x.k, 'limit', NULL), 'landed:' || NEW.dst || ' v' || v
      FROM (SELECT DISTINCT ON (f.body->>'meter') f.body->>'meter' AS k, f.body->>'limit' AS lim, f.source FROM public.fact f
             WHERE f.node = NEW.src AND f.body ? 'meter' AND f.body ? 'limit' ORDER BY f.body->>'meter', f.id DESC) x
     WHERE x.lim IS NOT NULL AND x.source = 'landed:' || prev.setup || ' v' || prev.version;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (NEW.src, nm, NEW.dst, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  RETURN NEW;
END$$;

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
       OR public.core_key_id_of(public.core_operator(), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = public.core_operator()
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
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
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'setup', 'setup', s) END;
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
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND used + a <= lim;   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF l IS NULL THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
END$$;

CREATE INDEX IF NOT EXISTS fact_sight_through ON fact ((body->>'grant')) WHERE source = 'grant-sight';

CREATE OR REPLACE TRIGGER permission_ended AFTER INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION permission_over();

CREATE OR REPLACE TRIGGER permission_revoked AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.body->>'kind' = 'grant' AND NEW.body->>'state' IN ('revoked', 'expired')) EXECUTE FUNCTION permission_over();

CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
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
  -- and what was given under rights that have run out since, and still stands
  name := 'core_lapse_count'; faults := public.core_lapse_count(); RETURN NEXT;
END$$;

RESET ROLE;
