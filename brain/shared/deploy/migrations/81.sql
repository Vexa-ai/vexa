-- deploy/migrations/81.sql · step 80 -> 81 (core/sql/80-write-rules-enforce.sql): the switch that lets the declared write rules decide, per session class, and the log the flip
-- reads first (write-rules-enforce, 16 Dec 2026: a decision log with the direction
-- apart, enforce a flag, the old code held one release before it goes). **NO DATA**.
--   write_rules_enforce   one core setting more: a list of session classes, default [] (every class a shadow). Only the operator sets it
--                         (core_setting_set). Turning a class on changes who may write: the operator's own act; taking
--                         it off is the way back, in seconds, with no deploy.
--   core_write_decision   per (class, kind, op, rules' answer, the core's answer): how many links, first and last time. Written only by
--                         link_rights (owner); read by the operator through core_write_decisions().
--   link_rights           76's and 78's, with the shadow block now counting into the log and, for an enforced class, narrowing.
-- compat_min 56: code of steps 56-80 never reads the new setting, table or functions; link_rights keeps its signature. Undo: 78's
-- link_rights and 64's two setting functions, DROP the two new functions and the table.
-- from_sql: 8073cd21c33e9417
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE core_write_decision (
  class    text NOT NULL,
  kind     smallint NOT NULL,
  op       text NOT NULL CHECK (op IN ('add', 'end')),
  rules    text NOT NULL CHECK (rules IN ('allow', 'refuse', 'none')),
  core     text NOT NULL CHECK (core IN ('allow', 'refuse')),
  n        bigint NOT NULL DEFAULT 1,
  first_at timestamptz NOT NULL DEFAULT now(),
  last_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (class, kind, op, rules, core)
);
ALTER TABLE core_write_decision ENABLE ROW LEVEL SECURITY;    -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_decision FROM PUBLIC, core_app;

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers «all»'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;

-- the classes the operator listed in write_rules_enforce; a class not there, or no setting, is a shadow
CREATE FUNCTION core_write_enforced(c text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT c IS NOT NULL AND coalesce((SELECT coalesce(s.value, s.fallback) FROM public.core_settings() s WHERE s.key = 'write_rules_enforce') ? c, false) $$;
REVOKE ALL ON FUNCTION core_write_enforced(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_enforced(text) TO core_app;

-- the decision log, for the operator only (core_is_operator), the flip's evidence; no id is in it
CREATE FUNCTION core_write_decisions() RETURNS TABLE (class text, kind smallint, op text, rules text, core text, n bigint, first_at timestamptz,
    last_at timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads the write-rule decisions' USING ERRCODE = '42501'; END IF;
  RETURN QUERY SELECT w.class, w.kind, w.op, w.rules, w.core, w.n, w.first_at, w.last_at FROM public.core_write_decision w ORDER BY 1, 2, 3, 4, 5;
END$$;
REVOKE ALL ON FUNCTION core_write_decisions() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_decisions() TO core_app;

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
  -- through below, so it counts as allowed. Every time a rule answers, or the class is enforced, core_write_decision counts it by
  -- (class, kind, op, rules' answer, the core's answer): the agreement the flip waits on, both directions apart. When the
  -- class is enforced, the rules narrow the core's answer: a link they do not allow is refused (E2: NULL refuses). No id is kept or said.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_says(r.kind, r.src, r.dst, adding);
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
    IF enf THEN ok := coalesce(ok, true) AND coalesce(says, false); END IF;   -- the rules only narrow: the core's refusal stands
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
