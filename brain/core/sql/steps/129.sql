-- What         the list of tools a caller is offered starts from the tools, not from every version of a setup
-- Rows         none is written, changed or deleted by the step; one function is replaced
-- Access       nobody sees or changes anything they could not before: the function answers the same rows to every caller
-- Way back     a new step with core_declared of step 128 (it stands in 121.sql); nothing written meanwhile depends on it
-- from_sql: eb8868e634a3e3b3
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; tools uuid[]; hold uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the tools, and of the setups and collections those that hold one
  SELECT array_agg(h.node) FILTER (WHERE h.kind = 'Tool'), array_agg(h.node) FILTER (WHERE h.kind <> 'Tool') INTO tools, hold
    FROM public.record_head h WHERE h.kind IN ('Setup', 'Collection', 'Tool');
  hold := ARRAY(SELECT f.dst FROM unnest(tools) t(id), LATERAL (SELECT l.dst FROM public.link l WHERE l.src = t.id AND l.kind = 5 OFFSET 0) f
                INTERSECT SELECT unnest(hold));
  RETURN QUERY
    WITH lg AS MATERIALIZED (                                                                  -- landed on the caller's side: the current version only
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),
    s AS MATERIALIZED (
      (SELECT lg.dst AS sid FROM lg INTERSECT SELECT unnest(hold))
      UNION
      SELECT o.id FROM (SELECT n.id, public.b2_json(n.body) AS j FROM unnest(hold) u(id) JOIN public.node n ON n.id = u.id   -- an operator's, unless superseded on the caller's side
                         WHERE n.by = ANY (ops) OFFSET 0) o
       WHERE NOT EXISTS (
                SELECT 1 FROM public.landed d
                 WHERE d.scope = ANY (g) AND d.setup <> o.id AND d.name = o.j->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(o.j->'version') = 'number' THEN (o.j->>'version')::numeric ELSE 0 END
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops))))),   -- or a Setup the operator wrote
    k AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, sn.id AS sid, sn.by AS sby
        FROM s JOIN public.node sn ON sn.id = s.sid JOIN public.link l ON l.dst = s.sid AND l.kind = 5
             JOIN public.node t ON t.id = l.src
       WHERE (l.src IN (SELECT unnest(tools))) IS TRUE   -- IS TRUE: looked up in a hash of the tools, never a join
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)                  -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = sn.id)),               -- ended: its Setup or Collection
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
