-- core/sql/27-filing.sql · schema step 17: filing never outlives revocation (an independent run F1, F2), and F3–F5,
-- and tools from a setup landed on a group reach its members.
-- The mechanism: when X loses a route to change a node, the core re-checks, as X, the links X wrote (link.by): an `in` link out of a
-- node and a grant on a node; each on a node X can no longer change ends in the same transaction (core_sweep). Decided at the time:
-- X's change link ended or given a past end; X's membership ended; a change grant held by a group ended (its members, any depth);
-- a change grant on a container ended. Not decided at the time (core_filing_check counts them, core_filing_repair ends them): a grant
-- that expires by the clock, a node taken out of a shared container, a membership chain broken more than one group up.
-- The check is a pure read and tests the route WITHOUT the links X wrote on the node (a filing into X's own collection gives X a
-- route by itself, so "X may still change it" says nothing). The repair is the owner's: it runs with no caller, acts as the
-- operator, and passes the link rules by a one-transaction mark only the owner can write (core_sweeping), as core_join does.
SET ROLE core_owner;

CREATE INDEX link_by_written ON link (by) WHERE kind IN (2, 3, 5);

CREATE TABLE core_sweeping (xid xid8 PRIMARY KEY);      -- core_filing_repair's mark for one transaction (owner only)

CREATE FUNCTION core_fold(s text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT lower(regexp_replace(coalesce(s, ''), '[\s_-]', '', 'g')) $$;
GRANT EXECUTE ON FUNCTION core_fold(text) TO core_app;   -- the fact guard runs as the caller
INSERT INTO core_reserved_source VALUES ('consent_used') ON CONFLICT DO NOTHING;   -- meter and loop-cap facts are guarded by their body (fact_reserved), not by source: usage is written with source "meter"

-- the sweep: links X wrote on nodes X can no longer change (X's own creations never), each node tried in its own subtransaction so
-- rule 3 (a node keeps a change link) keeps the links it needs
CREATE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; me text := current_setting('core.caller', true); ended int := 0; k int;
        actor text := coalesce(nullif(current_setting('core.caller', true), ''), public.core_operator()::text, x::text);   -- no caller: the owner's repair, recorded as the operator
BEGIN
  IF x IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.sweep', '1', true);
  FOR n IN SELECT DISTINCT CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END FROM public.link l
            WHERE l.by = x AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = x) LOOP
    BEGIN
      PERFORM set_config('core.caller', actor, true);
      DELETE FROM public.link l WHERE l.by = x AND ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n));
      GET DIAGNOSTICS k = ROW_COUNT;
      PERFORM set_config('core.caller', x::text, true);
      IF public.core_may_change_kept(n) THEN RAISE EXCEPTION 'keep' USING ERRCODE = 'VX099'; END IF;   -- X still reaches n, its end aside (C16): undo
      PERFORM set_config('core.caller', coalesce(me, ''), true);
      ended := ended + k;
    EXCEPTION WHEN OTHERS THEN PERFORM set_config('core.caller', coalesce(me, ''), true);   -- kept (still reached, or rule 3)
    END;
  END LOOP;
  PERFORM set_config('core.sweep', '', true);
  RETURN ended;
END$$;

CREATE FUNCTION link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid;
BEGIN
  IF current_setting('core.sweep', true) = '1' THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
  IF TG_OP = 'UPDATE' AND NOT (NEW.until IS NOT NULL AND NEW.until <= now()) THEN RETURN NULL; END IF;
  -- core_node_space_key drops the maker's own change on the node it just made (core.key_made names the node): no sweep, as nothing is
  -- lost but the route to that node, whose links the maker wrote as its creator (the sweep leaves those). core.key_made is only a
  -- hint; what is checked here makes the skip right whoever set it: the one losing change made the node, nothing is in it, and
  -- nobody else wrote a grant on it or a filing of it. Then this delete ends no route that a link anyone wrote stands on
  IF TG_OP = 'DELETE' AND OLD.kind = 3 AND current_setting('core.key_made', true) = OLD.dst::text
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind IN (2, 3) AND l.by <> OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = OLD.dst AND l.kind = 5 AND l.by <> OLD.src) THEN RETURN NULL; END IF;
  PERFORM public.core_sweep(OLD.src);
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER link_sweep_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 3)) EXECUTE FUNCTION link_sweep();
CREATE TRIGGER link_sweep_u AFTER UPDATE OF until ON link FOR EACH ROW WHEN (OLD.kind = 3) EXECUTE FUNCTION link_sweep();

-- what the moment cannot decide: counted by verify, ended by the operator's repair
-- core_may_change's body for a named person (the check reads; it never sets the caller)
CREATE FUNCTION core_changes_as(w uuid, x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1
                                              UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;
-- (writer, node): the writer wrote a filing or a grant on a node they did not create and, those links set aside, cannot change:
-- no live change grant on the node itself written by someone else, and no filing by someone else into a container they change.
-- The same answer the sweep reaches by ending the links and asking (containment has no cycles), without writing.
CREATE FUNCTION core_filing_stale() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.w, q.n FROM (SELECT DISTINCT l.by AS w, CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AS n FROM public.link l
            WHERE l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = l.by)) q
   WHERE NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = q.n AND a.kind = 3 AND a.by <> q.w AND (a.until IS NULL OR a.until > now())
                        AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT q.w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = q.w AND c.kind = 1
                                                                UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)))
     AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.src = q.n AND i.kind = 5 AND i.by <> q.w AND (i.until IS NULL OR i.until > now())
                        AND public.core_changes_as(q.w, i.dst))
$$;
-- F4 on data older than step 17: a Group node still filed in a collection
CREATE FUNCTION core_filed_groups() RETURNS TABLE (src uuid, dst uuid, wrote uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src, l.dst, l.by FROM public.link l JOIN public.node n ON n.id = l.src
   WHERE l.kind = 5 AND n.body LIKE '%"Group"%' AND CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb->>'kind' END = 'Group'
$$;
CREATE FUNCTION core_filing_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_filing_stale()) + (SELECT count(*) FROM public.core_filed_groups()) $$;
-- the owner's repair: ends what the check counts. Each pass can uncover the next level (a container swept frees its contents'
-- filings), so it runs until a pass ends nothing. What rule 3 keeps stays, and stays counted.
CREATE FUNCTION core_filing_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE w uuid; r record; t int := 0; k int; me text := current_setting('core.caller', true);
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  LOOP
    k := 0;
    FOR w IN SELECT DISTINCT writer FROM public.core_filing_stale() LOOP k := k + public.core_sweep(w); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM set_config('core.sweep', '1', true);
  FOR r IN SELECT * FROM public.core_filed_groups() LOOP
    PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text, r.wrote::text), true);
    DELETE FROM public.link l WHERE l.src = r.src AND l.dst = r.dst AND l.kind = 5; t := t + 1;
  END LOOP;
  PERFORM set_config('core.sweep', '', true); PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- F1(a): a node's creator sees every `in` link out of her node (and so can end it: the walls allow change on the source)
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'link' AND policyname = 'link_see';
  EXECUTE 'DROP POLICY link_see ON link';
  EXECUTE 'CREATE POLICY link_see ON link FOR SELECT USING ((' || q || ') OR (link.kind = 5 AND EXISTS (SELECT 1 FROM public.core_creator c'
       || ' WHERE c.node = link.src AND c.holder = nullif(current_setting(''core.caller'', true), '''')::uuid)))';
END$$;
GRANT SELECT ON core_creator TO core_app;
ALTER TABLE core_creator ENABLE ROW LEVEL SECURITY;
CREATE POLICY creator_mine ON core_creator FOR SELECT USING (holder = nullif(current_setting('core.caller', true), '')::uuid);

-- F4: a Group node is never filed in a collection, members or not
CREATE FUNCTION link_no_group_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.node n WHERE n.id = NEW.src AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Group') THEN
    RAISE EXCEPTION 'a group is never filed in a collection' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_no_group_in BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION link_no_group_in();

-- the group offering: the tools of setups landed on the caller, a group the caller is in, or "all", by the scope's creator, whether
-- or not the caller may read the setup node itself (R2)
CREATE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), public.core_vouched_now(t.id)
    FROM public.link g JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
   GROUP BY t.id, t.body, t.rev, s.id
$$;
REVOKE EXECUTE ON FUNCTION core_landed_tools(), core_sweep(uuid), core_changes_as(uuid, uuid), core_filing_stale(), core_filed_groups(), core_filing_repair() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_landed_tools() TO core_app;

-- rule 7 with step 17's sweep exemption (otherwise step 16's) and the fact guard with F3 and F5
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) ends links whose writer
  -- lost the route; no caller rule applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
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
  ELSE
    ok := public.core_may_change(r.src);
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
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- joins a person: theirs, consent or signed join
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane version
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only with a numeric version from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;


