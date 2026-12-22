-- deploy/migrations/15.sql · step 14 -> 15 (core/sql/25-authority.sql): schema step 15: who may write the core's own state, who may end an owner, what a container reaches,
-- and the search index's per-pair lock (rights plan R4, R6, R5).
-- The device: inside a core SECURITY DEFINER function current_user is core_owner; a caller's own statement runs as core_app.
-- from_sql: 4625f1bd4ecda3b0
-- compat_min: 15
SET ROLE core_owner;

-- ---- the operator: one definition, the id named at install (R1/R13); written by bootstrap or, on an upgrade, from "all"'s creator
CREATE TABLE core_operator_id (id uuid PRIMARY KEY);
INSERT INTO core_operator_id (id)
  SELECT l.src FROM link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1;
CREATE FUNCTION core_operator() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT id FROM public.core_operator_id LIMIT 1),
                  (SELECT l.src FROM public.link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1))
$$;

-- ---- R6: identity and creator, recorded by the core
-- an identity node: one that holds change on itself. Only core_node_self makes that link (a node's id = its creator's), and a
-- self link on any other node is refused below, so the link marks identities exactly from step 15 on.
CREATE VIEW core_identity AS SELECT l.src AS id FROM link l WHERE l.kind = 3 AND l.src = l.dst AND l.until IS NULL
  AND l.src <> '00000000-0000-0000-0000-000000000001';
CREATE TABLE core_creator (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, holder uuid NOT NULL);
-- B1: the creator is who the node's own create record names (07: node.create, stamped `by` the creator), never link order
INSERT INTO core_creator SELECT DISTINCT ON (f.node) f.node, f.by FROM fact f
 WHERE f.source = 'core' AND f.body->>'op' = 'node.create' AND EXISTS (SELECT 1 FROM node n WHERE n.id = f.node) ORDER BY f.node, f.id;
INSERT INTO core_creator SELECT DISTINCT ON (l.dst) l.dst, l.src FROM link l WHERE l.kind = 3 ORDER BY l.dst, l.at, l.src
  ON CONFLICT (node) DO NOTHING;   -- only for a node with no create record (fixtures loaded around the record)
CREATE TABLE core_pass (xid xid8 NOT NULL, person uuid NOT NULL);      -- core_join's signed pass for one transaction (owner only)

CREATE OR REPLACE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.link (src, dst, kind) VALUES (public.core_caller(), NEW.id, 3);
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, public.core_caller());
  RETURN NULL;
END$$;

-- rule 3, counted on holders someone can act as: an identity, "all", or a node with at least one member
CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND (l.src = '00000000-0000-0000-0000-000000000001' OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src)
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

-- ---- rule 7 with step 15's lines (R6, R5; step 14's consent mark moves to the reserved source consent-used)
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
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;


-- core_join: the person's own press passes rule 7's "joins a person" line for this transaction only (x = the person's end holder)
CREATE OR REPLACE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = person THEN INSERT INTO public.core_pass VALUES (pg_current_xact_id(), person); END IF;
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
    PERFORM set_config('core.caller', x::text, true);
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;
  END IF;
  DELETE FROM public.core_pass WHERE xid = pg_current_xact_id();
  PERFORM set_config('core.caller', me::text, true);
END$$;

-- ---- R4: reserved facts. A caller's own statement (core_app) may not write a source the core reads as its state.
CREATE TABLE core_reserved_source (source text PRIMARY KEY);
INSERT INTO core_reserved_source VALUES ('queue'), ('erase'), ('sign'), ('worker'), ('consent-used'), ('brain-api:loop-cap');
GRANT SELECT ON core_reserved_source TO core_app;
CREATE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE r.source = NEW.source) THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_a_reserved BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_reserved();

-- the core's own writers of those sources
CREATE FUNCTION core_sign_record(act_hash text, act text, n_ops int, relayed_by uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN   -- S3: the record's body is built here from typed values only; no caller-chosen body reaches a core writer
  INSERT INTO public.fact (node, body, source) VALUES (public.core_caller(),
    jsonb_build_object('op', 'signed-act', 'hash', act_hash, 'act', act, 'ops', n_ops, 'result', 'done', 'relayed_by', relayed_by), 'sign')
  RETURNING id INTO r;
  RETURN r;
END$$;
CREATE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
-- the keepers' daily cap: the cap is the operator's newest loop-cap fact; anyone who may see the node pays one unit
CREATE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND f.by = public.core_operator() ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;
REVOKE EXECUTE ON FUNCTION core_operator(), core_sign_record(text, text, int, uuid), core_worker_record(uuid, jsonb), core_cap_charge(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_operator(), core_sign_record(text, text, int, uuid), core_worker_record(uuid, jsonb), core_cap_charge(uuid, text) TO core_app;

-- ---- R5: a check that lists what breaks the container rule (verify fails on any row)
CREATE FUNCTION core_containment_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))
$$;

-- B2: a database from before step 15 may hold `in` links step 15 refuses (a person or a group filed in a collection). The migration
-- ends them (they would hand the container's editors rights over people) and reports how many; verify fails on any left.
CREATE FUNCTION core_containment_repair() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  PERFORM set_config('core.caller', coalesce(public.core_operator(), '00000000-0000-0000-0000-000000000001')::text, true);   -- the act is the operator's
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  DELETE FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1));
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  RETURN n;
END$$;

-- ---- search_idx: one writer per (key, node) pair at a time, the check reading committed state (the 10_derived shortfall, 22 Nov)
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks
  IF TG_OP = 'INSERT' THEN
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    INSERT INTO public.search_idx SELECT s, t, d FROM unnest(public.core_terms(b)) t ON CONFLICT DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_terms(b)) AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  INSERT INTO public.search_idx
    SELECT x.anc, t, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x
      JOIN LATERAL (SELECT body FROM public.node WHERE id = x.node FOR SHARE) n ON true, unnest(public.core_terms(n.body)) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.node, x.anc, public.core_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x JOIN public.node n ON n.id = x.node
      WHERE NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  RETURN NULL;
END$$;

-- ---- cgrant: the same class of race, closed the same way (one lock taken before the check)
CREATE OR REPLACE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  -- step 15: the target's row orders a grant write against an `in` write on the same target (a grant added while the target's
  -- first `in` link was uncommitted missed both sides: the 10_derived cgrant shortfall, 22 Nov). Grants share, `in` excludes;
  -- the checks below are new statements, so they read what the other committed.
  -- (a grant's removal takes the same strength as rule 3's own lock on the node, so the two never deadlock)
  IF r.kind = 5 OR TG_OP = 'DELETE' THEN PERFORM 1 FROM public.node WHERE id = r.dst FOR NO KEY UPDATE;
  ELSE PERFORM 1 FROM public.node WHERE id = r.dst FOR SHARE; END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;

-- B2: existing data. End `in` links step 15 refuses (people and groups filed in collections), and the seeded tools:changes in
-- tools:shared link (the keepers' route to the operator's cap); the counts are printed by migrate.
DO $$
DECLARE n bigint; op uuid := public.core_operator(); ch uuid; sh uuid; h bytea;
BEGIN
  n := public.core_containment_repair();
  RAISE NOTICE 'step 15: % `in` link(s) ended (a person or a group filed in a collection)', n;
  IF op IS NOT NULL THEN
    h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || op::text || ':tools:changes', 'UTF8')) from 1 for 16);
    h := set_byte(set_byte(h, 6, (get_byte(h, 6) & 15) | 128), 8, (get_byte(h, 8) & 63) | 128); ch := encode(h, 'hex')::uuid;
    h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || op::text || ':tools:shared', 'UTF8')) from 1 for 16);
    h := set_byte(set_byte(h, 6, (get_byte(h, 6) & 15) | 128), 8, (get_byte(h, 8) & 63) | 128); sh := encode(h, 'hex')::uuid;
    PERFORM set_config('core.caller', op::text, true);
    ALTER TABLE public.link DISABLE TRIGGER link_rights;
    DELETE FROM public.link WHERE src = ch AND dst = sh AND kind = 5;
    GET DIAGNOSTICS n = ROW_COUNT;
    ALTER TABLE public.link ENABLE TRIGGER link_rights;
    RAISE NOTICE 'step 15: % seeded tools:changes in tools:shared link(s) ended', n;
  END IF;
END$$;
