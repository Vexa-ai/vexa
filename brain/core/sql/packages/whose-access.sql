-- Whose access an install moves: who starts or stops seeing or changing which record because of it. Worked out by the database from what
-- it holds and what would be written, before it is written.
SET ROLE core_owner;

-- What changes when these links are added and those end: both lists of {"src", "dst", "kind"}. One row for each holder (a person, a group, or
-- "all") and record whose strongest right moves: from nothing, see or change, to another of the three. A record is asked about when a right
-- on it moves or when it is filed elsewhere; `beneath` says how many live records filed in it move with it. And one row for each membership:
-- was and now are then null and member, the record is the group.
CREATE FUNCTION core_access_moves(adds jsonb, ends jsonb) RETURNS TABLE (who uuid, record uuid, was text, now text, beneath bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH RECURSIVE
  a AS MATERIALIZED (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(coalesce(adds, '[]')) x),
  e AS MATERIALIZED (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(coalesce(ends, '[]')) x),
  asked AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.kind = 5 THEN m.src ELSE m.dst END AS id FROM (SELECT * FROM a UNION SELECT * FROM e) m WHERE m.kind IN (2, 3, 5)),
  -- where each record is filed afterwards, at any depth: over the links that stay and those that come
  up AS (SELECT asked.id, asked.id AS at FROM asked
         UNION SELECT up.id, n.dst FROM up CROSS JOIN LATERAL (
             SELECT l.dst FROM public.link l WHERE l.src = up.at AND l.kind = 5 AND (l.until IS NULL OR l.until > now())
                AND NOT EXISTS (SELECT 1 FROM e WHERE e.src = l.src AND e.dst = l.dst AND e.kind = 5)
             UNION SELECT a.dst FROM a WHERE a.src = up.at AND a.kind = 5) n),
  later AS (SELECT up.id, r.src AS who, max(r.kind) AS may FROM up CROSS JOIN LATERAL (
             SELECT l.src, l.kind FROM public.link l WHERE l.dst = up.at AND l.kind BETWEEN 2 AND 3 AND (l.until IS NULL OR l.until > now())
                AND NOT EXISTS (SELECT 1 FROM e WHERE e.src = l.src AND e.dst = l.dst AND e.kind = l.kind)
             UNION SELECT a.src, a.kind FROM a WHERE a.dst = up.at AND a.kind IN (2, 3)) r GROUP BY 1, 2),
  before AS (SELECT asked.id, r.src AS who, max(r.kind) AS may FROM asked CROSS JOIN LATERAL public.core_apply_reach(asked.id) r GROUP BY 1, 2),
  moved AS (SELECT coalesce(l.who, b.who) AS who, coalesce(l.id, b.id) AS id, b.may AS was, l.may AS now
              FROM later l FULL JOIN before b ON b.id = l.id AND b.who = l.who WHERE l.may IS DISTINCT FROM b.may)
  SELECT m.who, m.id, CASE m.was WHEN 2 THEN 'see' WHEN 3 THEN 'change' ELSE 'nothing' END, CASE m.now WHEN 2 THEN 'see' WHEN 3 THEN 'change' ELSE 'nothing' END,
         (SELECT count(*) FROM public.closure c WHERE c.anc = m.id AND c.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = c.node))
    FROM moved m
  UNION ALL SELECT a.src, a.dst, 'nothing', 'member', 0 FROM a WHERE a.kind = 1
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = a.src AND l.dst = a.dst AND l.kind = 1)
  UNION ALL SELECT e.src, e.dst, 'member', 'nothing', 0 FROM e WHERE e.kind = 1 AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = e.src AND l.dst = e.dst AND l.kind = 1)
$$;

-- For one release, the setup first and then its records (as core_apply_diff takes them): whose access it would move, for the operator only.
-- Not said, because every package brings them and they say nothing about anybody's records: that all see and the operators change its setup
-- and each kind, type and tool that is new in it, filed nowhere but in the release's own records.
CREATE FUNCTION core_apply_access(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE d jsonb := public.core_apply_diff(mgr, items); adds jsonb; plain uuid[]; everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  SELECT coalesce(jsonb_agg(x.l), '[]') INTO adds FROM (
    SELECT jsonb_build_object('src', i->>'id', 'dst', l->>'dst', 'kind', l->'kind') AS l FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'links') l
    UNION ALL SELECT jsonb_build_object('src', g->>'holder', 'dst', i->>'id', 'kind', g->'kind') FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'grants') g) x;
  plain := ARRAY(SELECT (i->>'id')::uuid FROM jsonb_array_elements(d->'items') i
                  WHERE i->>'state' = 'create' AND i->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool')
                    AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(i->'links') l WHERE l->>'kind' = '5'
                                      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d->'items') o WHERE o->>'id' = l->>'dst')));
  RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'key', k.key, 'was', m.was, 'now', m.now, 'beneath', m.beneath)
                                    ORDER BY k.o, m.record, m.who, m.now), '[]')
            FROM public.core_access_moves(adds, '[]') m
            LEFT JOIN LATERAL (SELECT items->((i.o - 1)::int)->>'key' AS key, i.o FROM jsonb_array_elements(d->'items') WITH ORDINALITY i(e, o) WHERE i.e->>'id' = m.record::text LIMIT 1) k ON true
           WHERE NOT (m.record = ANY (plain) AND ((m.who = everyone AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))));
END$$;

GRANT EXECUTE ON FUNCTION core_apply_access(text, jsonb) TO core_app;
