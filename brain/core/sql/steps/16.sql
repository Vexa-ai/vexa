-- deploy/migrations/16.sql · step 15 -> 16 (core/sql/26-provenance.sql): schema step 16: provenance and order (rights plan R1, R3, R7, R9).
-- from_sql: c3da116a2e357a86
-- compat_min: 16
SET ROLE core_owner;

-- ---- R3: one core sequence, assigned at insert; "newest" and "first" order by it, never by id (ids can be chosen through keys)
CREATE SEQUENCE core_seq;
GRANT USAGE ON SEQUENCE core_seq TO core_app, core_rec;   -- core_rec writes the change record (07)
ALTER TABLE node ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
ALTER TABLE link ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
ALTER TABLE fact ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
GRANT SELECT (seq) ON node, link, fact TO core_app;

-- ---- R1: "the operator wrote it" is a mark the operator makes on purpose for one revision; any later save clears it.
-- core_vouch asks the caller to BE the operator; brain-api also refuses it to any token carrying an `agent` claim (the worker's
-- and its scripts' tokens carry agent: worker), so code running for the operator can never vouch.
CREATE TABLE core_vouched (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, rev int NOT NULL);
CREATE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- S1: the vouch names the revision the operator saw; a node already at another revision is refused
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN RAISE EXCEPTION 'only the operator vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;
CREATE FUNCTION core_vouched_now(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_vouched v JOIN public.node x ON x.id = v.node AND x.rev = v.rev WHERE v.node = n)
$$;
CREATE FUNCTION vouch_clear() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN DELETE FROM public.core_vouched WHERE node = NEW.id; RETURN NULL; END$$;
CREATE TRIGGER node_vouch_clear AFTER UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION vouch_clear();
REVOKE EXECUTE ON FUNCTION core_vouch(uuid, int), core_vouched_now(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_vouch(uuid, int), core_vouched_now(uuid) TO core_app;

-- ---- F2: claim takes open items in the core's order (seq), never by id
CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT o.item FROM public.queue_open o JOIN public.node nn ON nn.id = o.item WHERE o.queue = core_claim.queue ORDER BY nn.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

-- ---- R7: `see` gives the current body and facts written as content; the change record, reserved sources and consent need change
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''core'' OR left(fact.source, 5) = ''core:'' OR fact.source = ''consent'''
       || ' OR fact.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(fact.node) ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

-- ---- rule 7 with step 16's R9 line (otherwise step 15's)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false;
BEGIN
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
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN ok := false;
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


