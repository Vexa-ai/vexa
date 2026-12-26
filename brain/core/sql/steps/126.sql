-- What         the newest facts of a kind are read without reading all of that kind
-- Rows         none is written, changed or deleted by the step; three functions are replaced
-- Access       nobody gains or loses a right, and nobody sees more or less: who may read a fact is judged by the same calls as before, and
--              the answers are the same. Only how the facts are found changes: the count of a kind asks for no order, and sorting is off
--              where an index gives it
-- Way back     a new step with the three functions of step 125; nothing written meanwhile depends on them
-- from_sql: c5f4f1014c4d2916
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off SET enable_sort = off SET enable_incremental_sort = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- with kinds, when the node has fewer than 256 facts of them (counted in a kind index, at most 256 entries read: the count asks for no
  -- order, since one the index at hand does not have would read them all first), those facts are read from that index and sorted by id: the
  -- same answer, however far back they are. Sorting is off where an index gives the order, so a node's thousands of facts of a kind are not
  -- all read for its newest. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds) LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;

CREATE OR REPLACE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off SET enable_sort = off SET enable_incremental_sort = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- as core_access
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- the kind probe of core_node_page, per node. With kinds, when the node has fewer than 256 facts of them
           -- (counted in a kind index in no order, at most 256 entries read), those facts are read from that index and
           -- sorted by id: the same answer. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so a
           -- kind the node has few or none of read every fact of the node. With 256 or more, or no kinds, the walk as before.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds) LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, k.body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;

CREATE OR REPLACE FUNCTION core_rec_facts(r jsonb, n uuid, fk text[], chg boolean, res text[]) RETURNS jsonb LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_sort = off SET enable_incremental_sort = off AS $$
  SELECT CASE WHEN fk IS NULL OR cardinality(fk) = 0 OR r IS NULL OR jsonb_typeof(r) <> 'object' THEN r
    ELSE r || jsonb_build_object('facts', coalesce((
      SELECT jsonb_object_agg(k.k, f.b) FROM unnest(fk) k(k), LATERAL (
        SELECT CASE WHEN jsonb_typeof(ff.body) = 'object' THEN ff.body ELSE '{}'::jsonb END
               || jsonb_build_object('at', to_char(ff.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS b
          FROM public.fact ff
         WHERE ff.node = n AND (ff.body ->> 'kind') = k.k
           AND (coalesce(chg, false) OR NOT public.core_fact_change_only(ff.source, ff.body, coalesce(res, '{}'::text[])))
         ORDER BY ff.at DESC, ff.id DESC LIMIT 1) f), '{}'::jsonb)) END
$$;
