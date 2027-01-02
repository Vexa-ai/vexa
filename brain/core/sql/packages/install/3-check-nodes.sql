-- What is in the way in the Nodes people wrote?
--
-- An install changes none of them. It says how many do not fit a new form, what a new term takes out, and who is left behind when a Kind goes; the person decides, and the
-- Worker does it later. Each part gives the lines of the answer that are about these Nodes (4-tell.sql), and what of them is in the way.
-- Counted and tried is only what the asker sees. Who asks writes the form too, so a count of the others would answer them anything about what stands in closed Groups. That there may be
-- others is always so, and is said in the page and not by the answer. Those keep their old form until it is turned, and stay when nobody decided about them.
SET ROLE core_owner;

-- One Kind whose form this install brings or changes, and the living Nodes there are of it.
CREATE TYPE core_kind_fit AS (
  package text,
  kind    text,
  nodes   bigint,     -- how many there are
  old     bigint,     -- of these, in the old form
  by      text,       -- the Automation that turns them; none: the Worker, as the Kind says itself
  misfits bigint,     -- how many do not fit even then
  why     text        -- what one of them misses
);

-- ---- Whose is what stands at a name

-- Nothing comes beside a Node of the same name that no install made, when the asker sees it: whoever made it under that name wrote it. Of one that they do not see nothing is said, and the
-- Package's own comes beside it. The same holds for the Package itself and for the version that is kept: such names only the Brain gives, so they tell of nobody's.
CREATE FUNCTION core_not_its_own(packs public.core_sent_package[], nodes public.core_sent_node[], at_group uuid) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.package, x.name, 'it is there already, and no install made it' FROM (
    SELECT n.package, n.name FROM unnest($2) n WHERE (EXISTS (SELECT 1 FROM public.node v WHERE v.id = n.id) OR public.core_seen_at(n.name, $3) IS NOT NULL)
                                             AND NOT EXISTS (SELECT 1 FROM public.core_installed() i WHERE i.at_group = $3 AND i.body->'owns' ? n.id::text)
    UNION ALL SELECT p.name, 'setup:' || lower(p.name) FROM unnest($1) p JOIN public.node v ON v.id = p.setup WHERE p.setup NOT IN (SELECT i.id FROM public.core_installed() i)
    UNION ALL SELECT p.name, r.name FROM unnest($1) p CROSS JOIN LATERAL (SELECT 'release:' || p.name || '@' || p.version AS name WHERE p.version IS NOT NULL) r
                JOIN public.node v ON v.id = public.core_id_of_key($3, r.name) AND v.kind <> 'PackageRelease') x $$;

-- ---- Do they fit

-- For each Kind that is new here, or says other fields or another turn than before. Every Node its word reaches and the asker sees is asked; not those the request brings.
CREATE FUNCTION core_fits(nodes public.core_sent_node[], steps public.core_install_step[], at_group uuid) RETURNS SETOF public.core_kind_fit LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH k AS MATERIALIZED (SELECT s.package, s.body->>'name' AS kind, s.body AS form FROM unnest($2) s
                           WHERE s.kind = 'Kind' AND public.core_gets_text(s.act) AND public.core_kind_wrong(s.body) IS NULL
                             AND (s.act <> 'changed' OR s.before - '{keep,takes,leave,written_by}'::text[] IS DISTINCT FROM s.body - '{keep,takes,leave,written_by}'::text[])),
  seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT v.id FROM public.node v WHERE v.kind IN (SELECT k.kind FROM k) AND v.ended IS NULL)) a),
  x AS MATERIALIZED (SELECT k.kind, k.form, v.id, public.core_json(v.body) AS body FROM k JOIN public.node v ON v.kind = k.kind AND v.ended IS NULL JOIN seen ON seen.id = v.id
                      WHERE v.id NOT IN (SELECT n.id FROM unnest($1) n) AND $3 = ANY (public.core_kind_groups(k.kind, v.id, NULL, $3)) OFFSET 0),
  o AS MATERIALIZED (SELECT x.*, public.core_text_misses(x.body, x.form, x.body) <> '{}' AS is_old FROM x),
  m AS MATERIALIZED (SELECT o.kind, o.is_old, CASE WHEN NOT o.is_old OR coalesce(o.form->'turn' ? 'by', false) THEN '{}' ELSE public.core_text_misses(t.body, o.form, t.body) END AS misses
                       FROM o CROSS JOIN LATERAL (SELECT public.core_turned(o.kind, o.body, o.form->'turn') AS body) t),
  g AS (SELECT m.kind, count(*) AS nodes, count(*) FILTER (WHERE m.is_old) AS old, count(*) FILTER (WHERE m.misses <> '{}') AS misfits,
               min(array_to_string(m.misses, ', ')) FILTER (WHERE m.misses <> '{}') AS why FROM m GROUP BY m.kind)
  SELECT k.package, k.kind, coalesce(g.nodes, 0), coalesce(g.old, 0), k.form#>>'{turn,by}', coalesce(g.misfits, 0), g.why FROM k LEFT JOIN g ON g.kind = k.kind $$;

-- ---- What a new term takes out

-- [{package, kind, goes: {texts, nodes, ends}}], for a term that is new or shorter than the one in force: when something goes or ends, and of a Kind that was
-- here always, for it takes from what the asker does not see as well. A text stays while either of its two rules keeps it, so a term that drops one of them and keeps the other is shorter too. A Kind that goes leaves its Nodes to the term of the nearest Group around that has it.
-- One that stays word for word has another term all the same when a Setting says how long, and the Package gives that one another usual value or other bounds.
CREATE FUNCTION core_goes(steps public.core_install_step[], at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH sent AS (SELECT coalesce(jsonb_object_agg(lower(s.package) || '.' || (s.body->>'key'), s.body), '{}') AS settings FROM unnest($1) s
                 WHERE s.kind = 'Setting' AND s.act <> 'gone' AND public.core_new_setting_wrong(s.body) IS NULL),
  k AS MATERIALIZED (SELECT s.package, s.body->>'name' AS kind, s.act <> 'new' AS was_here, public.core_term_said(s.body->'keep', $2, sent.settings) AS keep,
                            CASE WHEN s.act IN ('changed', 'kept') THEN public.core_term_said(s.before->'keep', $2) ELSE '{}' END AS was
               FROM unnest($1) s CROSS JOIN sent WHERE s.kind = 'Kind' AND s.act <> 'gone' AND public.core_kind_wrong(s.body) IS NULL
             UNION ALL SELECT s.package, s.before->>'name', true, around.keep, public.core_term_said(s.before->'keep', $2) FROM unnest($1) s CROSS JOIN LATERAL (
                 SELECT public.core_term_said(d.form->'keep', d.at_group) AS keep FROM public.core_groups_around(ARRAY[$2]) w JOIN public.core_kinds_declared() d ON d.at_group = w."group" AND d.name = s.before->>'name'
                  WHERE NOT d.read_only AND w.steps > 0 ORDER BY w.steps LIMIT 1) around WHERE s.kind = 'Kind' AND s.act = 'gone'),
  t AS MATERIALIZED (SELECT k.package, k.kind, k.was_here, public.core_would_go(k.kind, k.keep, $2) AS goes FROM k
                      WHERE k.keep <> '{}' AND ((k.keep ? 'rests' AND k.keep->'rests' IS DISTINCT FROM k.was->'rests') OR (k.keep ? 'unnamed' AND k.keep->'unnamed' IS DISTINCT FROM k.was->'unnamed')
                             OR EXISTS (SELECT 1 FROM jsonb_each(k.keep - '{rests,unnamed}'::text[]) e WHERE NOT k.was ? e.key OR public.core_term_number(e.value) < public.core_term_number(k.was->e.key))
                             OR (k.keep ?| '{texts_days,texts_last}' AND k.was - ARRAY(SELECT jsonb_object_keys(k.keep)) ?| '{texts_days,texts_last}')))
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', t.package, 'kind', t.kind, 'goes', t.goes) ORDER BY t.kind), '[]') FROM t WHERE t.was_here OR t.goes <> '{"texts": 0, "nodes": 0, "ends": 0}' $$;

-- ---- Who is left behind

-- [{package, kind, nodes, theirs, advice, days, takers, do, why}], one for each Kind that goes and has living Nodes that the asker sees and that do not go with the Package. `why`: what is wrong with
-- the decision, or that there is none. A "go" ends what stands in this Group and in the open ones inside; what stands in a closed one is theirs (`theirs`), and stays to be read.
CREATE FUNCTION core_left(nodes public.core_sent_node[], steps public.core_install_step[], at_group uuid, decided jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH k AS MATERIALIZED (SELECT s.package, s.before->>'name' AS kind, s.before->>'leave' AS advice, public.core_term_number(public.core_term_said(s.before->'keep', $3)->'ended_days') AS days FROM unnest($2) s
                           WHERE s.kind = 'Kind' AND s.act = 'gone' AND NOT EXISTS (SELECT 1 FROM unnest($1) n WHERE n.kind = 'Kind' AND n.body->>'name' = s.before->>'name')),   -- another Package takes it
  seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT v.id FROM public.node v WHERE v.kind IN (SELECT k.kind FROM k) AND v.ended IS NULL)) a),
  v AS MATERIALIZED (SELECT k.kind, v.id, public.core_left_means('go', $3, k.kind, v.id) AS may_go FROM k JOIN public.node v ON v.kind = k.kind AND v.ended IS NULL JOIN seen ON seen.id = v.id
                      WHERE v.id NOT IN (SELECT s.id FROM unnest($2) s) AND $3 = ANY (public.core_kind_groups(k.kind, v.id, NULL, $3))),
  -- the Kinds in force here afterwards that take them. Not one whose Nodes an Automation turns: the Worker moves nothing there
  takes AS MATERIALIZED (SELECT n.body AS form FROM unnest($1) n WHERE n.kind = 'Kind'
                         UNION ALL SELECT d.form FROM public.core_groups_around(ARRAY[$3]) w JOIN public.core_kinds_declared() d ON d.at_group = w."group" WHERE NOT d.read_only AND d.kind NOT IN (SELECT s.id FROM unnest($2) s)),
  c AS (SELECT k.*, d.said, x.nodes, x.may_go,
               ARRAY(SELECT DISTINCT t.form->>'name' FROM takes t WHERE t.form->'takes' ? k.kind AND NOT coalesce(t.form->'turn' ? 'by', false) ORDER BY 1) AS takers
          FROM k CROSS JOIN LATERAL (SELECT $4->k.package->k.kind AS said) d
               CROSS JOIN LATERAL (SELECT count(*) AS nodes, count(*) FILTER (WHERE v.may_go) AS may_go FROM v WHERE v.kind = k.kind) x
         WHERE x.nodes > 0 OR coalesce(d.said->>'nodes', '0') <> '0'),
  j AS (SELECT c.*, c.said->>'do' AS act, CASE WHEN c.said->>'do' = 'go' THEN c.may_go ELSE c.nodes END AS counts FROM c),
  w AS (SELECT j.*, CASE
          WHEN j.said IS NULL THEN format('%s Nodes are left behind: say whether they stay, move or go', j.nodes)
          WHEN coalesce(j.act, '') NOT IN ('stay', 'move', 'go') THEN 'the Nodes stay, move or go'
          WHEN j.said->'nodes' IS DISTINCT FROM to_jsonb(j.counts) THEN format('it was decided for %s Nodes, and there are %s: look again', coalesce(j.said->>'nodes', 'no number of'), j.counts)
          WHEN j.act = 'move' AND cardinality(j.takers) <> 1 THEN format('they move to the one Kind that takes them, and there is %s', coalesce(nullif(array_to_string(j.takers, ', '), ''), 'none'))
          WHEN j.act <> 'go' AND j.said ? 'days' THEN 'days go with "go" alone'
          WHEN j.act = 'go' AND public.core_term_number(j.said->'days') IS NULL THEN 'say how many days they are kept once they have ended' END AS why FROM j)
  SELECT coalesce(jsonb_agg(z.line ORDER BY z.line->>'kind'), '[]') FROM (
    SELECT jsonb_build_object('package', w.package, 'kind', w.kind, 'nodes', w.nodes, 'theirs', w.nodes - w.may_go, 'advice', w.advice, 'takers', to_jsonb(w.takers),
                              'days', CASE WHEN coalesce(w.act, 'go') = 'go' THEN coalesce(public.core_term_number(w.said->'days'), w.days) END, 'do', CASE WHEN w.act IN ('stay', 'move', 'go') THEN w.act END)
           || CASE WHEN w.why IS NULL THEN '{}' ELSE jsonb_build_object('why', w.why) END AS line FROM w
    UNION ALL SELECT jsonb_build_object('package', p.key, 'kind', d.key, 'nodes', 0, 'theirs', 0, 'advice', NULL, 'takers', '[]'::jsonb, 'why', 'something was decided for it, and it does not go: look again')
      FROM jsonb_each($4) p CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(p.value) = 'object' THEN p.value END) d
     WHERE d.value->'nodes' IS DISTINCT FROM '0' AND NOT EXISTS (SELECT 1 FROM k WHERE k.package = p.key AND k.kind = d.key)) z $$;
