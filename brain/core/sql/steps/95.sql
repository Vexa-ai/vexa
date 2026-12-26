-- deploy/migrations/95.sql . step 94 -> 95 (core/sql/64-declarations.sql, 17 Dec 2026), **NODATA**: speed only.
-- core_declared (the declared tools a caller is offered, read on every tool listing) checked each operator-written Setup a Tool is
-- filed in for being superseded on the caller's side by parsing that Setup's body up to three times for every landing in the
-- caller's scopes. A Tool is filed in every version's Setup, so the check ran over every older version, each parse again per landing.
-- Now each such Setup's body is read once, its name and version kept (sp), and the same check compares the landings to those.
-- The same answers: the same name, the same version (a number, else 0), the same landings, the same operator check. The first
-- landing seq is read as the lowest by ORDER BY ... LIMIT 1 (link seq is NOT NULL: the same value).
-- Bench host (rolled back), with the history built as a full-size brain has it (26 landed Setups, 30 older versions of each, every tool filed
-- in each: 812 Setups, 9215 tool filings), old against new for the installer, the operator and a person, with no shared collection
-- and with a Setup as it: 1828 answers each, 0 differ. One call: 500 ms to 265 ms.
-- One function replaced in place (same signature, settings, owner and grants); no table, column, index or constraint touched;
-- nothing stored is written or deleted. Code of step 56 on runs on it unchanged.
-- Undo: CREATE OR REPLACE core_declared as step 94 had it.
-- from_sql: 9b5a75e779f870d4
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one (C16)
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    sp AS MATERIALIZED (                                                                       -- step 95: each operator-written Setup
      SELECT s.id, j->>'name' AS nm,                                                          -- of c read once: its name and version
             CASE WHEN jsonb_typeof(j->'version') = 'number' THEN (j->>'version')::numeric ELSE 0 END AS ver
        FROM public.node s, LATERAL (SELECT public.b2_json(s.body) AS j) b
       WHERE s.id IN (SELECT c.sid FROM c WHERE c.sby = ANY (ops))),
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = ANY (ops) AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM sp JOIN public.landed d ON d.scope = ANY (g)
                 WHERE sp.id = c.sid AND d.setup <> c.sid
                   AND d.name = sp.nm
                   AND d.version >= sp.ver
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops)))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT lg.seq FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a) ORDER BY lg.seq LIMIT 1),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;
