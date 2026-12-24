-- The operator's group, identities, and what only an operator may do.
--
-- Operator rights belong to the members of the operator's group, equally and at any depth: landing on "all", vouching, meter limits,
-- loop caps, publishing, core settings. A member adds a member (with that person's consent) and removes any; the last one stays.
-- Under an automation's cause nobody is an operator: what a person lends an automation never carries their place in the group.
-- core_operator() is one id, the first operator, named at install. It is used only where one id is needed: the key space that the
-- operator's group and every seed key are derived from, and the actor of the repairs.
SET ROLE core_owner;

CREATE TABLE core_operator_id (id uuid PRIMARY KEY);   -- one row, written by first-operator.sql
-- Asked twice for every member link, so it is plpgsql: its plans are kept for the session.
CREATE FUNCTION core_operator() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o uuid;
BEGIN
  SELECT id INTO o FROM public.core_operator_id LIMIT 1;
  IF o IS NULL THEN SELECT l.src INTO o FROM public.link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1; END IF;
  RETURN o;
END$$;

-- An identity is a node that holds change on itself. Only core_node_self makes that link, and a self link on any other node is refused, so
-- the link marks identities exactly.
CREATE VIEW core_identity AS SELECT l.src AS id FROM link l WHERE l.kind = 3 AND l.src = l.dst AND l.until IS NULL
  AND l.src <> '00000000-0000-0000-0000-000000000001';

-- ---- The operator's group
-- The operator's group: the node at the key operator:group in the first operator's key space; NULL with no operator.
CREATE FUNCTION core_operator_group() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o uuid := public.core_operator();
BEGIN
  RETURN CASE WHEN o IS NOT NULL THEN public.core_key_id_of(o, 'operator:group') END;
END$$;

-- The members of the operator's group at any depth, over live member links whose source has not ended. An ended group on the path breaks
-- the membership of everyone under it; closure keeps neither end times nor ends, so it is not read here. skip: a node walked as if it had
-- ended (core_operator_remains: who is left without it).
CREATE FUNCTION core_operator_walk(skip uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group();
BEGIN
  RETURN QUERY WITH RECURSIVE m(node) AS (
    SELECT l.src FROM public.link l WHERE l.dst = g AND l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip
    UNION
    SELECT l.src FROM public.link l JOIN m ON l.dst = m.node WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip)
  SELECT m.node FROM m;
END$$;

-- Without x, does a person still belong to the operator's group, at any depth? x is a member, or a group: then everyone who is a member only
-- through it goes too. An automation or the worker does not count.
CREATE FUNCTION core_operator_remains(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_operator_walk(x) w(node) JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                  WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
$$;

-- x is a member of the operator's group, at any depth, and neither it nor a group on its path has ended. When the group does not exist, or
-- no live person is in it at any depth, there is no member to count: then the first operator's own id alone is one.
CREATE FUNCTION core_operator_member(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF x IS NULL OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x) THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.core_operator_walk(NULL) w(node) WHERE w.node = x)
         OR (x = public.core_operator() AND NOT public.core_operator_remains(NULL));
END$$;

-- The act is not an automation's: the transaction has no core.cause, which the worker sets on every step it runs for somebody.
CREATE FUNCTION core_is_operator_scope(me uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT me IS NOT NULL AND coalesce(current_setting('core.cause', true), '') = ''
$$;

-- The caller holds operator rights: a member of the operator's group, acting for itself, never under an automation's cause, and stepped up.
-- Membership is a role, not an account. The first operator (core_operator(): the key space, an identity nobody signs in as) always counts;
-- any other member holds its rights only in a transaction whose core.elevated names it. The API alone sets that, and only for a session
-- that signed in again just now. With an everyday session, a connector or an agent, a member acts as an ordinary person.
CREATE FUNCTION core_is_operator(me uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_is_operator_scope(me) AND public.core_operator_member(me)
     AND (me = public.core_operator() OR coalesce(current_setting('core.elevated', true), '') = me::text)
$$;

-- d is the operator's group and the caller a member of it: the walls let such a caller read, add and end its member links.
CREATE FUNCTION core_operator_manages(d uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d = public.core_operator_group() AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;

-- s is "all" and the caller a member of the operator's group: the walls let it land a setup there and take one off. link_rights decides each.
CREATE FUNCTION core_operator_lands(s uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s = '00000000-0000-0000-0000-000000000001'::uuid AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;

-- ---- The group is never empty
-- The operator's group is never left empty: a member link of it, or of a group inside it, is not ended when no live person would remain. It
-- fires after link_closure_iud (triggers fire in name order), so closure already says what is left. A link whose source holds no person
-- passes.
CREATE FUNCTION link_operator_last() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group();
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  IF TG_OP = 'UPDATE' AND NEW.src = OLD.src AND NEW.dst = OLD.dst AND NEW.kind = OLD.kind
     AND (NEW.until IS NULL OR (OLD.until IS NOT NULL AND NEW.until >= OLD.until)) THEN RETURN NULL; END IF;
  -- a member link removed, moved or ended by time (03-tables lets kind 1 carry no until and refuses a move today; this holds if
  -- that changes) under the operator's group, at any depth: judged on the links as they are after the act (core_operator_walk)
  IF OLD.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = OLD.dst AND c.kind = 1 AND c.anc = g) THEN
    IF (OLD.src IN (SELECT n.id FROM public.node n JOIN public.core_identity i ON i.id = n.id
                     WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
        OR EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node JOIN public.node n ON n.id = c.node
                    WHERE c.anc = OLD.src AND c.kind = 1 AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person'))
       AND NOT public.core_operator_remains(NULL) THEN                -- the act took a person out, and no person is left
      RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
    END IF;
    -- the first operator's id stays a member while the seed paths act as it (brain-api: the open person's budget, the account
    -- rights pass, the Limits record); it leaves when those move to a member check
    IF public.core_operator() IS NOT NULL AND (OLD.src = public.core_operator()
         OR EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = OLD.src AND c.kind = 1 AND c.node = public.core_operator()))
       AND NOT public.core_operator_member(public.core_operator()) THEN
      RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last AFTER UPDATE ON link FOR EACH ROW WHEN (OLD.kind = 1) EXECUTE FUNCTION link_operator_last();

-- The nodes under x, x included, as they were before the statement: over live member links whose source has not ended, plus the links the
-- statement removed (gs[i] -> gd[i]).
CREATE FUNCTION core_operator_below_was(x uuid, gs uuid[], gd uuid[]) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE dn(node) AS (
    SELECT x
    UNION
    SELECT e.src FROM dn JOIN (SELECT l.src, l.dst FROM public.link l WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
                               UNION ALL SELECT u.s, u.d FROM unnest(gs, gd) u(s, d)) e ON e.dst = dn.node
     WHERE NOT EXISTS (SELECT 1 FROM public.node_end n WHERE n.node = e.src))
  SELECT node FROM dn
$$;

-- The same two checks for a DELETE, once per statement over the links it removed: a bulk delete of member links costs one check. It
-- fires after the per-link triggers, so closure says what is left.
CREATE FUNCTION link_operator_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group(); o uuid; gs uuid[]; gd uuid[]; b uuid[]; r record; took boolean := false; op_out boolean := false;
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  SELECT array_agg(x.src), array_agg(x.dst) INTO gs, gd FROM gone x WHERE x.kind = 1 AND (x.until IS NULL OR x.until > now());
  IF gs IS NULL THEN RETURN NULL; END IF;
  b := ARRAY(SELECT public.core_operator_below_was(g, gs, gd));          -- the operator's group and everything under it, before
  o := public.core_operator();
  FOR r IN SELECT DISTINCT x.src FROM unnest(gs, gd) x(src, dst) WHERE x.dst = ANY (b) LOOP   -- a removed member link that was under g
    IF NOT took AND EXISTS (SELECT 1 FROM public.core_operator_below_was(r.src, gs, gd) w(node)
                              JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                             WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person') THEN took := true; END IF;
    IF NOT op_out AND o IS NOT NULL AND o IN (SELECT public.core_operator_below_was(r.src, gs, gd)) THEN op_out := true; END IF;
  END LOOP;
  IF took AND NOT public.core_operator_remains(NULL) THEN              -- the statement took a person out, and no person is left
    RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
  END IF;
  IF op_out AND NOT public.core_operator_member(o) THEN
    RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_operator_gone();

-- ---- What only a member may do
-- Who may make a node readable by everyone (core_laws, access/decision.sql).
CREATE FUNCTION core_public_grantor(me uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN public.core_is_operator(me);
END$$;

-- Every identity.
CREATE FUNCTION core_identities() RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator lists the identities' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT i.id FROM public.core_identity i ORDER BY i.id;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_operator(), core_operator_member(uuid), core_is_operator(uuid), core_operator_manages(uuid), core_operator_lands(uuid),
  core_identities()
 TO core_app;
