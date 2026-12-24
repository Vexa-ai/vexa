-- Write rules by class of session: which links a session of one class may add or end.
--
-- The class is set by the API, per transaction, from the way the caller signed in: automation, task, elevated, connector, open, plain.
-- What the classes open and connector may not do is in the code (access/decision.sql, core_rules) and always decides. The rest are rows. A row
-- names a class, a link kind, add or end, who the link's source must be, and what its target must be. It is one of two things:
--   gate   holder any or self, target any. It narrows: link_rights refuses a link the core allows when a gate names that class, kind
--          and act and none says yes. With no gate the core's answer stands.
--   lift   anything else. An exception to what is closed to open and connector. It never gives what the laws refuse.
-- Rows come from a schema step (core_write_row) or from a package's declaration write.rule:… for its own kind.
--
-- The gates of a class decide once the setting write_rules_enforce lists it. Until then they are a shadow: their answer is compared with
-- the core's own and counted in core_write_decision.
SET ROLE core_owner;

-- An older form of the rows below: empty, and read by nothing.
CREATE TABLE core_write_rule (
  class  text NOT NULL CHECK (class IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')),
  kind   smallint NOT NULL,
  op     text NOT NULL CHECK (op IN ('add', 'end')),          -- add: a new link, or a later end or none; end: gone, or an earlier end
  holder text NOT NULL CHECK (holder IN ('any', 'self')),
  PRIMARY KEY (class, kind, op, holder)
);
ALTER TABLE core_write_rule ENABLE ROW LEVEL SECURITY;        -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_rule FROM PUBLIC, core_app;
-- The rows of the rules a schema step declares.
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

-- The class of the session that writes, NULL when it is not known: the setting names the caller it was set for, so it never carries
-- over to another identity.
CREATE FUNCTION core_class() RETURNS text LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := coalesce(current_setting('core.class', true), ''); me text := coalesce(current_setting('core.caller', true), '');
BEGIN
  IF me = '' OR split_part(v, ':', 2) <> me THEN RETURN NULL; END IF;
  RETURN CASE WHEN split_part(v, ':', 1) IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain') THEN split_part(v, ':', 1) END;
END$$;

-- The connections identity: the setting broker_identity, else the one the deployment names (core.broker); NULL when it holds operator rights.
CREATE FUNCTION core_rule_connections() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb; e text; b uuid;
BEGIN
  SELECT s.value INTO v FROM public.core_settings() s WHERE s.key = 'broker_identity';
  IF v IS NULL OR jsonb_typeof(v) = 'null' THEN                -- unset: the deploy's broker, as brain-api falls back to it
    e := nullif(current_setting('core.broker', true), '');
    IF e IS NULL THEN RETURN NULL; END IF;
    v := to_jsonb(e);
  END IF;
  IF jsonb_typeof(v) <> 'string' OR NOT (v #>> '{}') ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  b := (v #>> '{}')::uuid;
  RETURN CASE WHEN public.core_broker_ok(b) THEN b END;
END$$;

-- Whether the link's source is the one a row names. No ELSE: a value not known here is an error, never "any".
CREATE FUNCTION core_rule_holder(holder text, src uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b uuid;
BEGIN
  CASE holder
    WHEN 'any' THEN RETURN true;
    WHEN 'self' THEN RETURN coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
    WHEN 'connections' THEN b := public.core_rule_connections(); RETURN coalesce(b IS NOT NULL AND src = b, false);
  END CASE;
END$$;

-- Nobody but the caller and its own group holds a live right on collection d or on any it is in, and the caller may change each of them.
CREATE FUNCTION core_unheld_by_others(d uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF d IS NULL THEN RETURN false; END IF;
  xs := ARRAY[d] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = d AND c.kind = 5);
  RETURN NOT EXISTS (SELECT 1 FROM unnest(xs) x WHERE NOT public.core_may_change(x))
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = ANY (xs) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                       AND l.src <> me AND l.src <> public.core_key_id_of(me, 'account-group:' || me::text));
END$$;

-- The connections identity holds no live right on collection d nor on any it is in.
CREATE FUNCTION core_unheld_by_connections(d uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b uuid := public.core_rule_connections();
BEGIN
  RETURN d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
           SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
              AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
END$$;

-- ---- The rules' answer: true, false, or NULL for no opinion
-- The one evaluator. No rule of the role for (class, kind, op): NULL.
--   role   all: every row, and an error answers NULL, no opinion (the shadow). gate, lift: only the rows of that role, and an error answers
--          false
--   lock   take the record's row lock in own_record; only core_write_rule_lift passes true
CREATE FUNCTION core_write_rule_eval(k integer, src uuid, d uuid, adding boolean, rl text, lck boolean) RETURNS boolean LANGUAGE plpgsql
VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean;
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
      h := public.core_rule_holder(w.holder, src);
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
          t := public.core_unheld_by_connections(d);
      END CASE;
      says := says OR coalesce(t, false);
    END LOOP;
    RETURN says;                                              -- no rule of the role: NULL
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% role=% error=%', c, k, o, rl, SQLSTATE;
    RETURN CASE WHEN rl = 'all' THEN NULL ELSE false END;     -- the shadow has no opinion; a gate or a lift that fails says no
  END;
END$$;

-- What the decision asks: gate rows only; NULL when none names (class, kind, op).
CREATE FUNCTION core_write_rule_gate(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'gate', false) $$;

-- What is asked where a class is closed (access/decision.sql): lift rows only, under own_record's row lock; true only when one says yes.
CREATE FUNCTION core_write_rule_lift(k integer, src uuid, d uuid) RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT coalesce(public.core_write_rule_eval(k, src, d, true, 'lift', true), false) $$;

-- The shadow: every row, gate or lift. It never decides. Without a target, a rule that asks about the target answers false.
CREATE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'all', false) $$;

CREATE FUNCTION core_write_rule_says(k integer, src uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_says(k, src, NULL::uuid, adding) $$;

-- ---- Deciding, and what was decided
-- the classes the operator listed in write_rules_enforce; a class not there, or no setting, is a shadow
-- Asked for every link a session writes, so it reads the one setting itself; the list of all settings is only asked when there is no value.
CREATE FUNCTION core_write_enforced(c text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb;
BEGIN
  IF c IS NULL THEN RETURN false; END IF;
  SELECT s.value INTO v FROM public.core_setting s WHERE s.key = 'write_rules_enforce';
  IF v IS NULL THEN SELECT s.fallback INTO v FROM public.core_setting_defaults() s WHERE s.key = 'write_rules_enforce'; END IF;
  RETURN coalesce(v ? c, false);
END$$;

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
-- Counts, for one link a session wrote, what its class's gates said beside what the laws said, by (class, kind, op, both answers): both
-- directions apart. An answer that is not known lets the link through, so it counts as allowed. No id is kept or said.
CREATE FUNCTION core_write_count(op text, l public.link, allowed boolean) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); o text := CASE WHEN op = 'end' THEN 'end' ELSE 'add' END; says boolean := public.core_write_rule_gate(l.kind, l.src, l.dst, op <> 'end');
BEGIN
  IF says IS NULL AND NOT public.core_write_enforced(c) THEN RETURN; END IF;
  INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(c, 'none'), l.kind, o,
    CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END, CASE WHEN allowed THEN 'allow' ELSE 'refuse' END)
    ON CONFLICT ON CONSTRAINT core_write_decision_pkey DO UPDATE SET n = w.n + 1, last_at = now();
  IF says <> allowed THEN
    RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', c, l.kind, o, CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN allowed THEN 'allow' ELSE 'refuse' END;
  END IF;
END$$;

-- What the shadow counted, for the operator only. It holds no id.
CREATE FUNCTION core_write_decisions() RETURNS TABLE (class text, kind smallint, op text, rules text, core text, n bigint, first_at timestamptz,
    last_at timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads the write-rule decisions' USING ERRCODE = '42501'; END IF;
  RETURN QUERY SELECT w.class, w.kind, w.op, w.rules, w.core, w.n, w.first_at, w.last_at FROM public.core_write_decision w ORDER BY 1, 2, 3, 4, 5;
END$$;

-- ---- Turning a class off
-- Where the operators have their group, no session changes the list of enforced classes, not even to take one off: whoever runs the database does.
CREATE FUNCTION core_write_enforce_off(classes text[], reason text) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE known text[] := ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']; me uuid := public.core_caller();
        cur jsonb; nxt jsonb; x text;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN       -- a member of the operator's group (its agents act for one)
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, takes a class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF public.core_bounded_until() IS NOT NULL THEN                -- a bounded caller (a task) never brakes
    RAISE EXCEPTION 'a bounded session takes no class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF classes IS NULL OR cardinality(classes) NOT BETWEEN 1 AND 7 THEN RAISE EXCEPTION 'name the classes to take off, or all' USING ERRCODE = '22023'; END IF;
  FOREACH x IN ARRAY classes LOOP
    IF x IS NULL OR NOT (x = 'all' OR x = ANY (known)) THEN RAISE EXCEPTION 'not a session class: %', x USING ERRCODE = '22023'; END IF;
  END LOOP;
  IF reason IS NULL OR length(reason) NOT BETWEEN 3 AND 400 THEN RAISE EXCEPTION 'reason: 3 to 400 characters' USING ERRCODE = '22023'; END IF;
  IF public.core_operator_group() IS NOT NULL THEN
    RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
  END IF;
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'write_rules_enforce' FOR UPDATE;   -- held to the end of the transaction
  IF cur IS NULL OR jsonb_typeof(cur) <> 'array' THEN cur := '[]'::jsonb; END IF;
  nxt := CASE WHEN 'all' = ANY (classes) THEN '[]'::jsonb
              ELSE coalesce((SELECT jsonb_agg(a.e ORDER BY a.o) FROM jsonb_array_elements(cur) WITH ORDINALITY a(e, o)
                             WHERE NOT ((a.e #>> '{}') = ANY (classes))), '[]'::jsonb) END;
  IF nxt IS DISTINCT FROM cur THEN
    UPDATE public.core_setting SET value = nxt WHERE key = 'write_rules_enforce';      -- only ever a subset of cur
  END IF;
  RETURN jsonb_build_object('before', cur, 'after', nxt);
END$$;

-- A live lift for (class, kind, add) on records of kind nk (NULL: any), from core_write_row or a landed declaration. An own_record lift lifts
-- only records of its node_kind, so a lift on `see` is asked kind by kind.
CREATE FUNCTION core_write_has_lift(c text, k integer, nk text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = 'add' AND (nk IS NULL OR r.node_kind = nk)
                   AND NOT (r.holder IN ('any', 'self') AND r.dst = 'any') AND NOT (k IN (1, 2, 3) AND r.holder = 'any'))
      OR EXISTS (SELECT 1 FROM public.landed_decl dc
                  WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = 'add'
                    AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                    AND (nk IS NULL OR split_part(dc.key, ':', 6) = nk)
                    AND NOT (k IN (1, 2, 3) AND split_part(dc.key, ':', 5) = 'any')
                    AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                    AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                  AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) $$;

CREATE FUNCTION core_write_missing_lifts(v jsonb, kinds text[]) RETURNS text[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE miss text[] := '{}'; c text; nk text;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, reads the write rules'' lifts' USING ERRCODE = '42501';
  END IF;
  IF v IS NULL OR jsonb_typeof(v) <> 'array' THEN RETURN miss; END IF;
  FOREACH c IN ARRAY ARRAY['open', 'connector'] LOOP
    CONTINUE WHEN NOT v ? c;
    IF cardinality(coalesce(kinds, '{}')) = 0 THEN miss := miss || (c || ':see:?'); END IF;
    FOREACH nk IN ARRAY coalesce(kinds, '{}') LOOP
      IF NOT public.core_write_has_lift(c, 2, nk) THEN miss := miss || (c || ':see:' || nk); END IF;
    END LOOP;
  END LOOP;
  IF v ? 'connector' AND NOT public.core_write_has_lift('connector', 5, NULL) THEN miss := miss || 'connector:in'::text; END IF;
  RETURN miss;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_write_rule_lift(int, uuid, uuid), core_write_rule_says(int, uuid, uuid, boolean), core_write_rule_says(int, uuid, boolean),
  core_write_enforced(text), core_write_decisions(), core_write_enforce_off(text[], text), core_write_missing_lifts(jsonb, text[])
 TO core_app;
