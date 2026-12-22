-- core/sql/12-search.sql · private text search: the audience-keyed index search_idx(key, term, node) and core_search(q, lim).
-- Derived, written only by the database, rebuildable from node, link and closure.
-- Proven by: A8 (D3: common-term search 0.67 to 0.71 ms for callers who see 1,000 to 1,000,000 nodes, spread 1.07x; every answer
-- equal to the unindexed LIKE answer; 2.5x the data at 9-word bodies; there the maintenance ran as explicit statements and the
-- trigger was planned, not run). The triggers below are that plan, tested in core/tests/10_derived.py and 11_search.py.
--
-- THE KEY IS WHERE THE GRANT SITS, never who receives it. A row (key, term, node) exists when the node's body has the term and
--   · key holds a `see` or `change` link to the node (any end time: whether it is live is read at query time), or
--   · key is a collection the node is `in` (closure kind 5, any depth).
-- So sharing a collection of 100,000 documents with a group writes the collection's own terms only (A8: 0.34 ms, against 910,017
-- rows if the index were keyed by the grantee). Putting a document in a collection writes its terms once per collection above it.
--
-- The index is a candidate list, never an authority: core_search filters each candidate by the live grant or containment it came
-- from, and ends with the normal access check, core_may_see. A stale row cannot return a node the caller may not see.
SET ROLE core_owner;

-- What a term is: the body lower-cased, split on anything that is not a letter, a digit or _, each word once.
-- Words over 100 characters are left out (a btree key has a size limit; nobody searches for them).
CREATE FUNCTION core_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
  $$ SELECT ARRAY(SELECT DISTINCT t FROM unnest(regexp_split_to_array(lower(coalesce(b, '')), '[^[:alnum:]_]+')) t WHERE t <> '' AND length(t) <= 100) $$;

CREATE TABLE search_idx (
  key  uuid NOT NULL,
  term text NOT NULL,
  node uuid NOT NULL,
  PRIMARY KEY (key, term, node)            -- the only index: "newest matches of one term under one key" is one backward range
);
ALTER TABLE search_idx ENABLE ROW LEVEL SECURITY; ALTER TABLE search_idx FORCE ROW LEVEL SECURITY;   -- owner only, like cgrant

-- the keys of a node, as defined above
CREATE FUNCTION core_search_keys(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT a.src FROM public.link a WHERE a.dst = n AND a.kind BETWEEN 2 AND 3
               UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5)
$$;

-- 1. A body changes: under every key of the node, drop the terms it lost and add the ones it gained. The node's row lock (the
--    UPDATE holds it) is what grant and `in` writes wait on before they read the body (FOR SHARE below), so no write reads a
--    body that is about to change. A new node needs no trigger: its creator's `change` link (06, node_owner) indexes it.
CREATE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_terms(OLD.body); n text[] := public.core_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  INSERT INTO public.search_idx SELECT k, t, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o)) ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_search AFTER UPDATE OF body ON node FOR EACH ROW WHEN (OLD.body IS DISTINCT FROM NEW.body) EXECUTE FUNCTION search_body();

-- 2. A grant is added or removed: the target's terms under the holder. A removal deletes only when no other link still keys the
--    pair (the other grant kind, or the holder being a collection the node is in).
CREATE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    SELECT body INTO b FROM public.node WHERE id = NEW.dst FOR SHARE;
    INSERT INTO public.search_idx SELECT NEW.src, t, NEW.dst FROM unnest(public.core_terms(b)) t ON CONFLICT DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = OLD.src AND a.dst = OLD.dst AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = OLD.dst AND c.kind = 5 AND c.anc = OLD.src) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = OLD.dst FOR SHARE;
    DELETE FROM public.search_idx WHERE key = OLD.src AND term = ANY (public.core_terms(b)) AND node = OLD.dst;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_search_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION search_grant();
CREATE TRIGGER link_search_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION search_grant();

-- 3. Containment changes: closure kind 5 gains or loses (node, anc) pairs (04 writes them; 10's repair too). One statement-level
--    trigger per direction, over the pairs that statement added or removed. Nesting a collection of n documents writes n x terms
--    rows here, under the `in` lock that closure already holds.
CREATE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.search_idx
    SELECT x.anc, t, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x
      JOIN LATERAL (SELECT body FROM public.node WHERE id = x.node FOR SHARE) n ON true, unnest(public.core_terms(n.body)) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  -- First wait for any body edit in flight on these nodes (see 1.), in its own statement: the DELETE below then starts with a
  -- snapshot that includes that edit's rows. (One statement that both waited and deleted would not see rows written meanwhile.)
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.node, x.anc, public.core_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x JOIN public.node n ON n.id = x.node
      WHERE NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  RETURN NULL;
END$$;
CREATE TRIGGER closure_search_i AFTER INSERT ON closure REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION search_in_add();
CREATE TRIGGER closure_search_d AFTER DELETE ON closure REFERENCING OLD TABLE AS dropped FOR EACH STATEMENT EXECUTE FUNCTION search_in_drop();

-- core_search(q, lim): ids of the newest nodes (by id) the caller may see whose body has every term of q, at most 500.
-- Same style as core_list: reads core.caller, never takes a caller id, returns ids only. With no caller, no terms or lim 0: no rows.
-- The caller's keys: the caller, every group it is a member of, "all", and every collection its side holds a live grant on
-- (from cgrant). A8's shape: per key, the newest lim rows of (key, first term) straight from the primary key (index only, no
-- per-row check); merged newest first; the normal access check runs on the merged list only until lim pass (early stop).
-- Exact in every case: a row whose grant ended (or a stale row) fails core_may_see, and when any candidate failed AND fewer than
-- lim passed, a key's deeper rows may have been cut off, so the search runs again with each key's rows filtered by the live
-- grant or containment they came from (the exact pass). The fast pass decides almost always.
-- A3 part 2 (20 Nov): one pass that checked every row and every candidate cost 30 ms for a caller in 200 groups.
CREATE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 20), 0), 500);
        ts text[] := public.core_terms(q);
        ks uuid[]; bx uuid[]; got uuid[]; ncand int;
BEGIN
  IF me IS NULL OR k = 0 OR cardinality(ts) = 0 THEN RETURN; END IF;
  ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
              UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  bx := ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                 AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now())));
  -- fast pass
  WITH cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM unnest(ks || bx) kk(id), LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.node = s.node))
         ORDER BY s.node DESC LIMIT k) x)
  SELECT ARRAY(SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k),
         (SELECT count(*) FROM cand)
    INTO got, ncand;
  IF cardinality(got) = k OR cardinality(got) = ncand THEN RETURN QUERY SELECT unnest(got); RETURN; END IF;
  -- exact pass: some candidate failed the check and fewer than k passed
  RETURN QUERY
    WITH keys AS MATERIALIZED (SELECT u.id, false AS box FROM unnest(ks) u(id) UNION SELECT u.id, true FROM unnest(bx) u(id)),
    cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM keys, LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = keys.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = keys.id AND s2.term = w.t AND s2.node = s.node))
           AND CASE WHEN keys.box THEN EXISTS (SELECT 1 FROM public.closure c WHERE c.node = s.node AND c.kind = 5 AND c.anc = keys.id)
                    ELSE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = keys.id AND a.dst = s.node AND (a.until IS NULL OR a.until > now())) END
         ORDER BY s.node DESC LIMIT k) x)
    SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k;
END$$;
GRANT EXECUTE ON FUNCTION core_search(text, int) TO core_app;

-- Upkeep, for the owner, like closure's: what the index must be, the difference, the count, the repair. Never TRUNCATE.
-- The rebuild reads closure kind 5 as it stands: check closure first (10-upkeep), then this.
CREATE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, node uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k
    JOIN public.node n ON n.id = k.node, unnest(public.core_terms(n.body)) t
$$;
CREATE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(s.key, r.key), coalesce(s.term, r.term), coalesce(s.node, r.node), CASE WHEN s.key IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.search_idx s FULL JOIN public.core_search_rebuilt() r ON s.key = r.key AND s.term = r.term AND s.node = r.node
  WHERE s.key IS NULL OR r.key IS NULL
$$;
CREATE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_search_diff() $$;
-- The repair holds SHARE on search_idx: body, grant and `in` writes wait for it, reads and searches do not. Returns rows changed.
CREATE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.search_idx IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_search_rb;
  CREATE TEMP TABLE core_search_rb ON COMMIT DROP AS SELECT * FROM public.core_search_rebuilt();
  DELETE FROM public.search_idx s WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_search_rb r WHERE r.key = s.key AND r.term = s.term AND r.node = s.node);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.search_idx SELECT * FROM pg_temp.core_search_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.search_idx;
  RETURN a + b;
END$$;
