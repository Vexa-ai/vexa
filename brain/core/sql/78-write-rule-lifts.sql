-- core/sql/78-write-rule-lifts.sql · the rule shape the open fence's two lifts need (lifts-rows, 16 Dec 2026).
-- NO DATA: the table stays as it is (empty on
-- every brain: only a schema step writes it), nothing allowed changes, the shadow still never sets an answer.
-- What it adds to 76-write-rules.sql:
--   holder "connections"   the link's source is the identity connections names: the core setting broker_identity, read at every use,
--                          and only while core_broker_ok holds (no operator rights), as connections.broker_identity() reads it
--   dst, a closed set      what the link's target must be: "any" (every rule so far); "own_record": the caller made it (core_creator,
--                          the node's first writer, never a later one), may change it, nothing is filed in it (no live "in" into it and
--                          nothing under it), and it is of the rule's node kind; "unheld_by_connections": the connections identity holds
--                          no live see or change on it nor on any collection it is in (closure kind 5): server.py held_by_identity's walk
--   node_kind              for own_record: the target's body kind ('': no kind asked). Rows for a package's kind come from that package
--                          through install, never from a schema step (D1)
-- A value the evaluator does not know is an error, caught and said: no opinion, never "any" (fail closed; the CHECKs keep them out).
-- core_write_rule_says(kind, src, dst, adding) is the one evaluator; the three-argument form asks it with no target, so a rule that asks
-- about the target answers false there. link_rights is 76's, passing the link's target (the one line marked "lifts-rows").
SET ROLE core_owner;

-- the rows live in a table of their own: the core-steps gate's nodata class changes no constraint of 76's core_write_rule, which stays,
-- empty and read by nothing, until the sealing cleanup drops it
CREATE TABLE core_write_row (
  class     text NOT NULL CHECK (class IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')),
  kind      smallint NOT NULL,
  op        text NOT NULL CHECK (op IN ('add', 'end')),
  holder    text NOT NULL CHECK (holder IN ('any', 'self', 'connections')),
  dst       text NOT NULL DEFAULT 'any' CHECK (dst IN ('any', 'own_record', 'unheld_by_connections')),
  node_kind text NOT NULL DEFAULT '' CHECK (node_kind = '' OR (dst = 'own_record' AND node_kind ~ '^[A-Za-z][A-Za-z0-9_]{0,63}$')),
  CONSTRAINT core_write_row_own_kind CHECK (dst <> 'own_record' OR node_kind <> ''),
  PRIMARY KEY (class, kind, op, holder, dst, node_kind)          -- node_kind '' is "no kind"
);
ALTER TABLE core_write_row ENABLE ROW LEVEL SECURITY;         -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_row FROM PUBLIC, core_app;

CREATE FUNCTION core_rule_connections() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb; b uuid;
BEGIN
  SELECT s.value INTO v FROM public.core_settings() s WHERE s.key = 'broker_identity';
  IF v IS NULL OR jsonb_typeof(v) <> 'string' OR NOT (v #>> '{}') ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  b := (v #>> '{}')::uuid;
  RETURN CASE WHEN public.core_broker_ok(b) THEN b END;
END$$;

CREATE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM public.core_write_row x WHERE x.class = c AND x.kind = k AND x.op = o LOOP
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL
               AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me)
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          b := public.core_rule_connections();
          t := d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
                 SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                    AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
      END CASE;
      says := coalesce(says, false) OR (h AND t);
    END LOOP;
    RETURN says;                                              -- no rule: NULL, no opinion
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% error=%', c, k, o, SQLSTATE;
    RETURN NULL;
  END;
END$$;

-- the three-argument form, as 76 made it: the same evaluator with no target (a rule that asks about the target answers false)
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_says(k, src, NULL::uuid, adding) $$;
REVOKE EXECUTE ON FUNCTION core_rule_connections(), core_write_rule_says(integer, uuid, uuid, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_rule_says(integer, uuid, uuid, boolean) TO core_app;

-- link_rights as of 76-write-rules.sql, but for the one call that now passes the link's target (lifts-rows)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write-rule shadow: says where the declared rules would answer otherwise; never sets ok. Only for a link a statement wrote
  -- (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link through below, so
  -- it counts as allowed. No id is said. The walls (08) judge the row after this, so "allow" here is this function's answer alone.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_says(r.kind, r.src, r.dst, adding);
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
