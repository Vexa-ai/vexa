-- core/sql/33-bounded.sql · a bounded caller: acts only on what it was granted, passes no right on, and owns nothing it makes
-- (R13, 24 Nov 2026). Changes no stored data: two replaced functions
-- and one new one, no table, no column, no row.
-- The mark: brain-api sets the transaction setting core.bounded to an end time, for a request whose signed token says so, the same
-- way it sets core.caller (the database trusts brain-api for both). Empty or unset: today's rules, unchanged, for every caller.
-- For a bounded caller:
--   B1  it adds no see, change, member or in link, and makes no grant last longer. It may end only links it is the source of (give
--       up its own grant, leave). Other link kinds keep today's rule (change on the source).
--   B2  a node it makes (other than its own person node) is the operator's: node_owner, acting as the operator (unbounded, as
--       core_join acts as each side), records the operator as creator, writes the operator's lasting change and gives the maker a
--       change that ends at the bounded time; both links are stamped by = operator. The create record still names the maker (07).
--   B3  the only see/change insert it can cause as itself is its own person node's first change link (core_node_self, node_owner,
--       trigger depth > 1). (Review 1: rev 3's first text wrote the operator's link as the maker, so the sweep could end it.)
SET ROLE core_owner;

-- the bounded end time of this transaction's caller, or NULL (not bounded). An unreadable, past or more-than-3-hours-away value is
-- refused rather than ignored: a request meant to be bounded never runs unbounded.
CREATE FUNCTION core_bounded_until() RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := nullif(current_setting('core.bounded', true), ''); t timestamptz;
BEGIN
  IF v IS NULL THEN RETURN NULL; END IF;
  IF NOT pg_input_is_valid(v, 'timestamptz') THEN RAISE EXCEPTION 'core.bounded is not a time' USING ERRCODE = '42501'; END IF;
  t := v::timestamptz;
  IF t <= now() OR t > now() + interval '3 hours' THEN RAISE EXCEPTION 'core.bounded is past or over 3 hours away' USING ERRCODE = '42501'; END IF;
  RETURN t;
END$$;
REVOKE ALL ON FUNCTION core_bounded_until() FROM PUBLIC;

-- B2: node_owner (25-authority.sql) with the bounded branch. Unbounded callers, and a bounded caller's own person node
-- (core_node_self: id = caller), take today's path.
CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b timestamptz := public.core_bounded_until(); bt text := current_setting('core.bounded', true); op uuid;
BEGIN
  IF public.core_caller_ended() THEN RAISE EXCEPTION 'caller % has ended: no new node', me USING ERRCODE = '42501'; END IF;   -- C16
  IF b IS NULL OR NEW.id = me THEN
    INSERT INTO public.link (src, dst, kind) VALUES (me, NEW.id, 3);
    INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, me);
    RETURN NULL;
  END IF;
  op := public.core_operator();
  IF op IS NULL OR op = me THEN RAISE EXCEPTION 'a bounded caller needs an operator other than itself' USING ERRCODE = '42501'; END IF;
  -- the two links are the operator's acts, stamped by = operator (as core_join acts as each side): the step-17 sweep never counts
  -- them as the maker's, and S6/R6 protect them as the creator's. The caller and the mark are put back before anything else runs.
  PERFORM set_config('core.caller', op::text, true); PERFORM set_config('core.bounded', '', true);
  INSERT INTO public.link (src, dst, kind) VALUES (op, NEW.id, 3);               -- the node's first change link: the operator's, lasting
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, op);
  INSERT INTO public.link (src, dst, kind, until) VALUES (me, NEW.id, 3, b);     -- the maker's change, ending at the bounded time
  PERFORM set_config('core.caller', me::text, true); PERFORM set_config('core.bounded', bt, true);
  RETURN NULL;
END$$;

-- B1, B3: rule 7 as of 27-filing.sql, unchanged above the marked block, plus the bounded block before the final refusal
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz;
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
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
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
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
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
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
