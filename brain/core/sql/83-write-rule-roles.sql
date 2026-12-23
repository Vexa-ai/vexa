-- core/sql/83-write-rule-roles.sql · step 84 (rules-lifts, 16 Dec 2026): the write rules give LIFTS' answers when a class is enforced, so
-- the owner can turn write_rules_enforce on one class at a time (16 Dec 2026).
-- A row of core_write_row or a package's write.rule declaration plays one of two roles, read from its shape alone:
--   gate   holder any or self, dst any: it narrows. For an enforced class, link_rights refuses a link the core allows only when some gate
--          row names that (class, kind, op) and none says yes. No gate row for it: the core's answer stands, which is today's answer.
--          (80 refused every add and end of an enforced class that had no row.) A gate that errors refuses (E2).
--   lift   holder connections, or dst own_record or unheld_by_connections (every package declaration is one): an exception to brain-api's
--          open fence, read only by open_guard (core_write_rule_lift), never by link_rights. These are LIFTS' two exceptions as rows:
--          lift_filing = (connector, 5, add, any, unheld_by_connections), lift_own_see = (open|connector, 2, add, connections,
--          own_record, <the record kind>). A lift never narrows: a fenced class's other links keep the core's answer.
--          Because open_guard asks lift rows only, a gate row's yes can never skip the fence (the structural trap).
--          A lift of kind 1, 2 or 3 (membership, see, change) must name its holder (connections or self): holder any there would lift the
--          fence for every holder, so such a row is no lift. Kind 5 keeps any.
-- own_record takes lifted_see's row lock (SELECT ... FOR UPDATE on the record, once the holder matched, and only when the lift asks), before
-- it checks that nothing is filed in it, so a filing being made into the record now waits (the own-key-save race fix). It keeps
-- core_creator (the first writer, never a later one); lifted_see in brain-api now reads core_creator too, so both say the same.
-- core_write_rule_says (the shadow, /readyz) still reads every row, as before. NO DATA: no table or row touched; functions only.
SET ROLE core_owner;

-- the one evaluator. role: 'all' (every row; an error answers NULL, no opinion: the shadow), 'gate' or 'lift' (only the rows of that
-- role; an error answers false: fail closed). lock: take the record's row lock in own_record (only core_write_rule_lift passes true).
-- No rule of the role for (class, kind, op): NULL.
CREATE FUNCTION core_write_rule_eval(k integer, src uuid, d uuid, adding boolean, rl text, lck boolean) RETURNS boolean LANGUAGE plpgsql
VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF rl IS NULL OR rl NOT IN ('all', 'gate', 'lift') THEN RAISE EXCEPTION 'a write rule''s role is all, gate or lift' USING ERRCODE = '22023'; END IF;
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM (
               SELECT r.holder, r.dst, r.node_kind FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = o
               UNION ALL                                      -- a package's rows: its landed write.rule declarations, while it holds the kind
               SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
                WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                  AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                  AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                  AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) x
             WHERE rl = 'all' OR (rl = 'gate' AND x.holder IN ('any', 'self') AND x.dst = 'any')
                OR (rl = 'lift' AND NOT (x.holder IN ('any', 'self') AND x.dst = 'any')
                    AND NOT (k IN (1, 2, 3) AND x.holder = 'any')) LOOP   -- a lift of a grant or membership names its holder
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      says := coalesce(says, false);
      CONTINUE WHEN NOT h;                                    -- the target is judged (and locked) only once the holder matched
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me);
          IF t AND lck THEN
            PERFORM 1 FROM public.node n WHERE n.id = d FOR UPDATE;   -- lifted_see's lock, on the caller's own record only: a filing into it now (KEY SHARE) waits
          END IF;
          t := t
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
      says := says OR coalesce(t, false);
    END LOOP;
    RETURN says;                                              -- no rule of the role: NULL
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% role=% error=%', c, k, o, rl, SQLSTATE;
    RETURN CASE WHEN rl = 'all' THEN NULL ELSE false END;     -- the shadow has no opinion; a gate or a lift that fails says no
  END;
END$$;

-- the shadow (/readyz, writerules.ask): every row, as 79's was; never decides
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'all', false) $$;

-- link_rights' narrowing: gate rows only; NULL when none names (class, kind, op)
CREATE FUNCTION core_write_rule_gate(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'gate', false) $$;

-- open_guard's fence exceptions, for adding a link: lift rows only, with own_record's row lock; true only when one says yes
CREATE FUNCTION core_write_rule_lift(k integer, src uuid, d uuid) RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT coalesce(public.core_write_rule_eval(k, src, d, true, 'lift', true), false) $$;

REVOKE ALL ON FUNCTION core_write_rule_eval(integer, uuid, uuid, boolean, text, boolean), core_write_rule_gate(integer, uuid, uuid, boolean),
  core_write_rule_lift(integer, uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_rule_lift(integer, uuid, uuid) TO core_app;

-- link_rights as 80 left it, but for its write-rule block: gate rows only, and no gate leaves the core's answer (rules-lifts)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean; enf boolean;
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
  -- ---- write rules: a shadow, or, for a class the operator lists in write_rules_enforce (write-rules-enforce), the answer. Only for a
  -- link a statement wrote (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link
  -- through below, so it counts as allowed. Every time a gate answers, or the class is enforced, core_write_decision counts it by
  -- (class, kind, op, gate's answer, the core's answer): the agreement the flip waits on, both directions apart. Only gate
  -- rows are read here (rules-lifts, 83-write-rule-roles.sql): a lift row is an exception to brain-api's open fence, never a narrowing.
  -- When the class is enforced, a gate that names (class, kind, op) narrows the core's answer (an error in it refuses: E2);
  -- no gate for it leaves the core's answer, as before enforcing. No id is kept or said.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_gate(r.kind, r.src, r.dst, adding);
    enf := public.core_write_enforced(public.core_class());
    IF says IS NOT NULL OR enf THEN
      INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(public.core_class(), 'none'), r.kind,
        CASE WHEN adding THEN 'add' ELSE 'end' END, CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END,
        CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END)
        ON CONFLICT (class, kind, op, rules, core) DO UPDATE SET n = w.n + 1, last_at = now();
    END IF;
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
    IF enf AND says IS NOT NULL THEN ok := coalesce(ok, true) AND says; END IF;   -- a gate only narrows: the core's refusal stands
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
