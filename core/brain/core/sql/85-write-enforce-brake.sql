-- core/sql/85-write-enforce-brake.sql · step 87 (write-rules brake, 17 Dec 2026): the operator's
-- agents may take session classes OFF write_rules_enforce, never put one on; and the operator reads a core setting. **NO DATA**.
--   core_write_enforce_off(classes, reason)  for a member of the operator's group or a session acting for one (core_is_operator of the
--                         caller: an agent's token acts for its person). Under the setting's row lock, so a concurrent set can neither lose
--                         the off nor bring a class back in the same moment, it writes the current list minus classes ("all": every one):
--                         always a subset, never a class added, no other key touched. Unknown class names refuse (22023). Each call is a
--                         fact on the operator's group (source core:write-rules, the core's own: op off, who, before, after, reason). Returns {before, after}.
--                         Putting a class on stays core_setting_set, the operator's own hand.
--   core_setting_set      80's, with three more checks on write_rules_enforce (enforce-switch): each class named once; open only
--                         once a see lift row is there, connector once a see and a filing lift row are (core_write_has_lift; rules-lifts,
--                         or enforcing them drops their lifts); and a core:write-rules fact (op set, before, after) on the operator's group,
--                         taken under the setting's row lock. The lift check runs at set time only: a lift row that goes later (its package
--                         retired, its Setup ended) while open or connector is enforced drops that lift again; the answer is the brake
--                         A landed declaration already had its core_write_rule_yes row (81 refuses the landing without it).
--   core_setting_get(key)  one core setting {key, value, default} for the operator (and its agents); any other caller 42501.
--   core_write_missing_lifts(v, kinds)  the lifts LIFTS gives today that enforcing the classes in v would drop: for open and
--                         connector a see lift per kind in kinds (own_keys.KINDS, passed in by brain-api: the core names no package kind),
--                         and connector's filing lift; each "class:see:Kind" or "connector:in". brain-api refuses a set that misses any,
--                         naming them (v_setting), and GET /v1/setting?key=write_rules_enforce answers them as "missing" (a lift
--                         that went after the set shows there). The operator (and its agents) only.
-- Effect: link_rights reads the setting per link (the next transaction); brain-api's open_guard within SETTING_TTL_S (5 s).
SET ROLE core_owner;

CREATE FUNCTION core_write_enforce_off(classes text[], reason text) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE known text[] := ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']; me uuid := public.core_caller();
        cur jsonb; nxt jsonb; x text; g uuid;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN       -- a member of the operator's group (its agents act for one)
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, takes a class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF public.core_bounded_until() IS NOT NULL THEN                -- a bounded caller (a task) never brakes (B1, 33-bounded.sql)
    RAISE EXCEPTION 'a bounded session takes no class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF classes IS NULL OR cardinality(classes) NOT BETWEEN 1 AND 7 THEN RAISE EXCEPTION 'name the classes to take off, or all' USING ERRCODE = '22023'; END IF;
  FOREACH x IN ARRAY classes LOOP
    IF x IS NULL OR NOT (x = 'all' OR x = ANY (known)) THEN RAISE EXCEPTION 'not a session class: %', x USING ERRCODE = '22023'; END IF;
  END LOOP;
  IF reason IS NULL OR length(reason) NOT BETWEEN 3 AND 400 THEN RAISE EXCEPTION 'reason: 3 to 400 characters' USING ERRCODE = '22023'; END IF;
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'write_rules_enforce' FOR UPDATE;   -- held to the end of the transaction
  IF cur IS NULL OR jsonb_typeof(cur) <> 'array' THEN cur := '[]'::jsonb; END IF;
  nxt := CASE WHEN 'all' = ANY (classes) THEN '[]'::jsonb
              ELSE coalesce((SELECT jsonb_agg(a.e ORDER BY a.o) FROM jsonb_array_elements(cur) WITH ORDINALITY a(e, o)
                             WHERE NOT ((a.e #>> '{}') = ANY (classes))), '[]'::jsonb) END;
  IF nxt IS DISTINCT FROM cur THEN
    UPDATE public.core_setting SET value = nxt WHERE key = 'write_rules_enforce';      -- only ever a subset of cur
  END IF;
  g := public.core_operator_group();
  IF g IS NOT NULL THEN
    INSERT INTO public.fact (node, body, source) VALUES (g, jsonb_build_object('kind', 'WriteRulesEnforce', 'op', 'off', 'before', cur,
      'after', nxt, 'reason', reason), 'core:write-rules');
  END IF;
  RETURN jsonb_build_object('before', cur, 'after', nxt);
END$$;

CREATE FUNCTION core_setting_get(k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads a core setting' USING ERRCODE = '42501'; END IF;
  SELECT s.key, s.value, s.fallback INTO r FROM public.core_settings() s WHERE s.key = k;
  IF NOT FOUND THEN RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023'; END IF;
  RETURN jsonb_build_object('key', r.key, 'value', coalesce(r.value, r.fallback), 'default', r.fallback);
END$$;

-- a live lift row for (class, kind, add) on records of kind nk (NULL: any): core_write_row's or a landed package declaration's, of the
-- lift role (83-write-rule-roles.sql); an own_record lift lifts only records of its node_kind, so a see lift is asked per kind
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
REVOKE ALL ON FUNCTION core_write_has_lift(text, integer, text) FROM PUBLIC;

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

-- 80's core_setting_set, with the write_rules_enforce checks and log above (marked "write-brake")
CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was jsonb;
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
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    SELECT s.value INTO was FROM public.core_setting s WHERE s.key = k FOR UPDATE;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  IF k = 'write_rules_enforce' AND public.core_operator_group() IS NOT NULL THEN   -- write-brake: who set it, before and after
    INSERT INTO public.fact (node, body, source) VALUES (public.core_operator_group(), jsonb_build_object('kind', 'WriteRulesEnforce',
      'op', 'set', 'before', coalesce(was, '[]'::jsonb), 'after', v), 'core:write-rules');
  END IF;
END$$;


REVOKE ALL ON FUNCTION core_write_enforce_off(text[], text), core_setting_get(text), core_write_missing_lifts(jsonb, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_enforce_off(text[], text), core_setting_get(text), core_write_missing_lifts(jsonb, text[]) TO core_app;
