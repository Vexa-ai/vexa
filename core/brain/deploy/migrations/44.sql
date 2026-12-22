-- deploy/migrations/44.sql · step 43 -> 44 (core/sql/56-ended-holders.sql; C16): an ended caller has no rights, and an ended node is
-- not served publicly. Adds core_caller_ended, core_may_change_kept, core_writer_kept, fact_end_kept (a trigger on fact),
-- core_ended_holder_check and core_ended_grants; the walls closure_see, link_see and creator_mine get the ended guard; new bodies for
-- the read checks (core_groups, core_may_see, core_may_change, core_list, core_find, core_find_sorted, core_may_see_any, core_access,
-- core_declared, core_landed_tools), core_sweep, node_owner, link_last_change and verify_report; core_grant_set and core_grant_list
-- are dropped and created again (their answer gains holder_ended). Structure only: nothing is stored.
-- Code of step 40..43 runs on it: its NODE_REST names 8 of core_grant_list's 9 columns, so until the step-44 image serves, its
-- grants are ordered by the new column. Undo: none (forward-only); C10's core_unend gives an ended caller back.
-- from_sql: d6772ca2dff34d70
-- compat_min: 40
SET ROLE core_owner;

-- ---- core/sql/56-ended-holders.sql
-- true when this transaction's caller is an ended node; read as the owner, so node_end's wall does not apply. It answers about the
-- caller only. The walls below read it as the caller, so core_app may call it.
-- plpgsql, not sql: an sql body with SET is not cached between calls (07_speed).
CREATE FUNCTION core_caller_ended() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = nullif(current_setting('core.caller', true), '')::uuid);
END$$;
REVOKE ALL ON FUNCTION core_caller_ended() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_caller_ended() TO core_app;
-- the caller's own change on x, its end aside: core_may_change's answer read from links alone, as core_filing_stale reads it. The
-- sweep reads it as X, so the grants an ended X gave stay (O1); core_writer_kept reads it for the public read path (O2). It answers
-- about the caller only. COALESCE(a.src, a.src) is 05-access.sql's pin, kept as in the body it copies (27-filing.sql:65).
CREATE FUNCTION core_may_change_kept(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT nullif(current_setting('core.caller', true), '')::uuid
                             UNION ALL SELECT c.anc FROM public.closure c
                                        WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1
                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;
REVOKE ALL ON FUNCTION core_may_change_kept(uuid) FROM PUBLIC;
-- the caller has change on group g or is a member of it, its end aside: the public read's writer check (server.py by_owner and
-- owner_bytes), so a writer's end does not unpublish what it wrote, whichever arm granted (O2). Read as the owner: no wall decides
-- it. Every other writer check in the API reads through the walls, where an ended caller has nothing.
CREATE FUNCTION core_writer_kept(g uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_kept(g)
      OR EXISTS (SELECT 1 FROM public.closure c
                  WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1 AND c.anc = g)
$$;
REVOKE ALL ON FUNCTION core_writer_kept(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_writer_kept(uuid) TO core_app;
-- an ended caller reads nothing, its own memberships, links and created nodes included (C16, read 1). The other arms of these
-- walls already read link_grant under grant_mine, empty once the caller has ended; the own arms (closure_see node = caller,
-- link_see src = caller, link_see's creator arm, creator_mine) get the guard here, read once per query as a subquery, as the
-- walls read core_groups. Here and not in 08-walls.sql or 27-filing.sql: a policy names its functions when it is made.
ALTER POLICY closure_see ON closure USING (((((kind = 1) AND (node = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)) OR (EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.dst = closure.anc) AND ((a.until IS NULL) OR (a.until > now())))))) AND (NOT ( SELECT public.core_caller_ended() AS core_caller_ended))));
ALTER POLICY link_see ON link USING (((((kind = ANY (ARRAY[2, 3])) AND (src = ANY (( SELECT public.core_groups() AS core_groups)::uuid[])) AND ((until IS NULL) OR (until > now()))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND (src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)) OR (((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 5) AND (EXISTS ( SELECT 1
   FROM public.core_creator c
  WHERE ((c.node = link.src) AND (c.holder = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)))))) AND (NOT ( SELECT public.core_caller_ended() AS core_caller_ended))));
ALTER POLICY creator_mine ON core_creator USING (((holder = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) AND (NOT ( SELECT public.core_caller_ended() AS core_caller_ended))));
-- the operator and the worker are never ended: an ended one could not act, so nothing could undo it (C16). Every end is this one
-- fact shape (core_end_rec writes it for core_end, the cascade and erase), so one check covers every writer.
CREATE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_end_kept BEFORE INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND NEW.body->>'op' = 'node.end') EXECUTE FUNCTION fact_end_kept();
-- verify: an ended node that a core read still answers for (SR1's check, access census E1). Zero on a sound store.
CREATE FUNCTION core_ended_holder_check() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  FOR r IN SELECT DISTINCT ON (e.node) e.node AS h, a.dst AS t FROM public.node_end e, public.link a
            WHERE a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
              AND (a.src = e.node OR a.src IN (SELECT c.anc FROM public.closure c WHERE c.node = e.node AND c.kind = 1))
            ORDER BY e.node, a.dst LOOP
    PERFORM set_config('core.caller', r.h::text, true);
    IF public.core_may_see(r.t) OR cardinality(public.core_groups()) > 0 THEN n := n + 1; END IF;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN n;
END$$;
REVOKE ALL ON FUNCTION core_ended_holder_check() FROM PUBLIC;
-- the list beside it (O1): live grants an ended identity gave. They stay in force on nodes their owners control, as an ended
-- group's do (decision 11); the owner can revoke them, or C7's cascade can end the nodes. Not a fault, so not a core_*check:
-- verify_report lists their count on its own line, and deploy/bin/verify prints it without failing.
CREATE FUNCTION core_ended_grants() RETURNS TABLE (gave uuid, holder uuid, target uuid, kind int) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.by, a.src, a.dst, a.kind FROM public.link a
   WHERE a.kind BETWEEN 2 AND 3 AND a.src <> a.dst AND (a.until IS NULL OR a.until > now())
     AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = a.by)
$$;
REVOKE ALL ON FUNCTION core_ended_grants() FROM PUBLIC;
-- 28-verify.sql's verify_report, its body plus the last two lines
CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on, step 13): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault (C16, O1): live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
END$$;


-- ---- C1's grant list gains holder_ended (CREATE OR REPLACE cannot change a function's answer)
DROP FUNCTION core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int);
DROP FUNCTION core_grant_set(uuid, boolean, boolean);
-- core_grant_set (46)
CREATE FUNCTION core_grant_set(x uuid, via boolean, ended boolean)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, shown boolean,
               holder_kind text, holder_ended boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; g uuid[]; vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL OR NOT public.core_may_see(x) THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the targets: x, and with via each collection x is in at any depth that the caller may see (an unseen one adds nothing, not even
  -- a count: x's filing in it is not the caller's to learn, as filed_in shows only the filings the walls show)
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    SELECT l.dst, l.src, l.kind, l.until, l.by, l.at, l.src = ANY (sid),
           (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
           OR l.src = me                                                                                     -- (b)
           OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
           OR l.dst = ANY (cid),                                                                             -- (d)
           CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END,
           l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL                                   -- the holder has ended (C16): marked where the holder is readable
      FROM public.link_grant l
     WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now());
END$$;
-- core_grant_list (46)
CREATE FUNCTION core_grant_list(x uuid, via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, holder_ended boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.dst, s.holder, s.kind, s.until, s.by, s.at, s.readable, s.holder_ended FROM public.core_grant_set(x, via, ended) s
   WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
   ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)
$$;
REVOKE ALL ON FUNCTION core_grant_set(uuid, boolean, boolean), core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int) TO core_app;

-- ---- the new bodies, each from the last core/sql file that has it, after C16
-- core_may_see, core_may_change (05-access.sql builds both from one text)
CREATE OR REPLACE FUNCTION public.core_may_see(x uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN 2 AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- C16: an ended caller may nothing
    END$function$;
CREATE OR REPLACE FUNCTION public.core_may_change(x uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN 3 AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- C16: an ended caller may nothing
    END$function$;
-- core_groups (05)
CREATE OR REPLACE FUNCTION core_groups() RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16: an ended caller's side is empty
  RETURN ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
               UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
END$$;
-- core_list (05)
CREATE OR REPLACE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  RETURN QUERY
    WITH g AS MATERIALIZED (SELECT u.id FROM unnest(ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1)) u(id)),
    m AS MATERIALIZED (SELECT greatest(1, ceil(2.0 * k / greatest(1, (SELECT count(*) FROM g))))::int AS m),
    top AS MATERIALIZED (SELECT g.id, x.dst FROM g,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = g.id AND a.dst < bf AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT (SELECT m.m FROM m)) x),
    b AS MATERIALIZED (SELECT coalesce((SELECT d.dst FROM (SELECT DISTINCT top.dst FROM top) d ORDER BY d.dst DESC OFFSET k - 1 LIMIT 1),
                                       '00000000-0000-0000-0000-000000000000') AS b),
    hot AS (SELECT DISTINCT top.id FROM top WHERE top.dst >= (SELECT b.b FROM b)),
    direct AS (SELECT DISTINCT x.dst FROM hot h,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = h.id AND a.dst < bf AND COALESCE(a.dst, a.dst) >= (SELECT b.b FROM b)   -- pin: the floor is no index key (A17: link_back scanned every recent grant)
                        AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT k) x
             ORDER BY x.dst DESC LIMIT k),
    box AS (SELECT DISTINCT cg.dst FROM public.cgrant cg JOIN g ON cg.src = g.id
             WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0)),
    inbox AS (SELECT x.node AS dst FROM box,
             LATERAL (SELECT c.node FROM public.closure c WHERE c.anc = box.dst AND c.kind = 5 AND c.node < bf ORDER BY c.node DESC LIMIT k) x)
    SELECT u.dst FROM (SELECT direct.dst FROM direct UNION SELECT inbox.dst FROM inbox) u
    ORDER BY u.dst DESC LIMIT k;
END$$;
-- core_find (55)
CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[]; rs bigint[];
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO rid, rs FROM (
    SELECT c.x, c.s, c.i FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a, public.node v
     WHERE a.id = c.x AND v.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(v.body) IS NOT NULL THEN v.body::json END), cond, now()))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
     ORDER BY c.i LIMIT lim) z;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;
-- core_find_sorted (55)
CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters, the ended line among them; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- the matches with their order key: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of the
  -- five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). One statement for both
  -- directions: up flips each key
  RETURN QUERY SELECT m.x, m.s, m.h, m.e, m.v FROM (
    SELECT c.x, c.s, o.h, o.e, o.v, o.e IS NOT NULL AS en, coalesce(o.e, 0) AS ec, coalesce(o.v, '') COLLATE "C" AS vc
      FROM unnest(cn, cs) c(x, s), public.core_access(cn) a, public.node n,
           LATERAL (SELECT CASE WHEN f IS NULL THEN true ELSE (public.b2_json(n.body) ->> f) IS NOT NULL END AS h,
                           CASE WHEN f IS NULL THEN extract(epoch FROM n.at) ELSE public.core_epoch(CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json -> f END) END AS e,
                           CASE WHEN f IS NOT NULL THEN public.b2_json(n.body) ->> f END AS v) o
     WHERE a.id = c.x AND n.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json END), cond, now()))) m
   WHERE ah IS NULL
      OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
      OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
   ORDER BY CASE WHEN up THEN NOT m.h ELSE m.h END DESC, CASE WHEN up THEN NOT m.en ELSE m.en END DESC,
            CASE WHEN up THEN -m.ec ELSE m.ec END DESC, CASE WHEN up THEN NULL ELSE m.vc END DESC, CASE WHEN up THEN m.vc END,
            CASE WHEN up THEN -m.s ELSE m.s END DESC
   LIMIT lim;
END$$;
-- core_may_see_any (35)
CREATE OR REPLACE FUNCTION core_may_see_any(ids uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN ARRAY(SELECT DISTINCT u.x FROM unnest(ids) u(x) WHERE u.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
      AND a.kind BETWEEN 2 AND 3
      AND COALESCE(a.src, a.src) = ANY (g)
      AND (a.until IS NULL OR a.until > now())));
END$$;
ALTER FUNCTION core_may_see_any(uuid[]) SET plan_cache_mode = force_generic_plan;   -- CREATE OR REPLACE drops it (43, L226)
-- core_access (43)
CREATE OR REPLACE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, chg boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    SELECT t.x, t.k = 3 FROM (
      SELECT u.x, (SELECT max(a.kind) FROM public.link a
                    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
                      AND a.kind BETWEEN 2 AND 3
                      AND COALESCE(a.src, a.src) = ANY (g)
                      AND (a.until IS NULL OR a.until > now())) AS k
        FROM (SELECT DISTINCT v.x FROM unnest(ids) AS v(x) WHERE v.x IS NOT NULL) u OFFSET 0) t   -- OFFSET 0: one probe per id, not one per use of k
     WHERE t.k IS NOT NULL;
END$$;
-- core_declared (43)
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; op uuid := public.core_operator();
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')),
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)),
    k AS MATERIALIZED (SELECT c.* FROM c WHERE c.sby = op OR c.sid IN (SELECT lg.dst FROM lg)),
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = op),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = op)
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;
-- core_sweep (27)
CREATE OR REPLACE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
-- core_landed_tools (27)
CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), public.core_vouched_now(t.id)
    FROM public.link g JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
   GROUP BY t.id, t.body, t.rev, s.id
$$;
-- node_owner (33)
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
-- link_last_change (25)
CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;
