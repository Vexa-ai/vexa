-- deploy/migrations/90.sql . step 89 -> 90 (core/sql/47-find.sql, 64-declarations.sql, 17 Dec 2026), **NODATA**: speed only.
-- On a full-size brain INSERT INTO link costs ~200 ms per link (under 5 ms on a small one). Two costs on that path:
-- (1) landed_decl_write_rule: step 84's evaluator reads landed_decl with the LIKE below on each link written; the key's own index
--     serves no LIKE unless the collation is C, so it read every declaration. A partial index on exactly that predicate,
--     text_pattern_ops, keeps only those keys.
-- (2) core_index_terms (same signature, settings, grants): the same terms, core_terms(b) || core_find_terms(b), with the body parsed
--     as JSON once instead of six times (core_find_terms inlined names b2_json three times, each a validity check and a cast).
--     search_in_add (same signature, settings): each node's terms once per statement, not once per (node, collection) pair; the same
--     advisory locks in the same order, the same FOR SHARE on the same nodes, the same entries (key, term, seq, node), ON CONFLICT DO
--     NOTHING. search_grant runs once per link and calls core_index_terms once: unchanged, faster through (2).
-- One index added; no table, column or constraint touched; nothing stored is written or deleted. Code of step 56 on runs on it
-- unchanged.
-- Undo: DROP INDEX landed_decl_write_rule; core_index_terms and search_in_add as core/sql/47-find.sql had them at
-- step 89.
-- from_sql: 877813d7b7d0a883
-- compat_min: 56
SET ROLE core_owner;

CREATE INDEX landed_decl_write_rule ON public.landed_decl (key text_pattern_ops) WHERE key LIKE 'write.rule:%';

CREATE OR REPLACE FUNCTION core_index_terms(b text) RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS
  $$ SELECT public.core_terms(b) || CASE WHEN jsonb_typeof(x.j -> 'kind') = 'string' AND length(x.j ->> 'kind') BETWEEN 1 AND 94
                                         THEN ARRAY['#all', '#kind:' || (x.j ->> 'kind')] ELSE ARRAY['#all'] END
       FROM (SELECT public.b2_json(b) AS j OFFSET 0) x $$;
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  -- step 90 (speed): each node's terms once (MATERIALIZED, once per distinct node), not once per (node, collection) pair: the
  -- same entries (key, term, seq, node), the same FOR SHARE on the same nodes, the same locks first
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_index_terms(b.body) AS ts
                            FROM d, LATERAL (SELECT body, seq FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
