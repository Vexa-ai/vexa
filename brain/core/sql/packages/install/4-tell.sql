-- What does a person see before it is installed?
--
-- The whole difference, in the form of README.md. It is worked out before anything is written, in the name of whoever asks: what they may not see is an id without a
-- name. The same answer comes back from the install itself.
SET ROLE core_owner;

CREATE FUNCTION core_tell(packs public.core_sent_package[], nodes public.core_sent_node[], steps public.core_install_step[], at_group uuid, who uuid, decided jsonb)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fits public.core_kind_fit[] := ARRAY(SELECT f FROM public.core_fits(nodes, steps, at_group) f);
        goes jsonb := public.core_goes(steps, at_group); behind jsonb := public.core_left(nodes, steps, at_group, decided); wrong jsonb;
BEGIN
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(to_jsonb(w)) ORDER BY w.package, w.what, w.name, w.why), '[]') INTO wrong FROM (
    SELECT * FROM public.core_wrong_in_packages(packs, nodes, steps, at_group)
    UNION SELECT x.package, 'not_its_own', x.name, x.why FROM public.core_not_its_own(packs, nodes, at_group) x
    UNION SELECT l->>'package', 'left', 'kind:' || (l->>'kind'), l->>'why' FROM jsonb_array_elements(behind) l WHERE l ? 'why') w;
  RETURN public.core_named(nodes, jsonb_build_object(
      'changes', public.core_tell_changes(steps), 'contents', public.core_tell_contents(steps, false), 'access', public.core_tell_access(steps), 'later', public.core_tell_later(steps)))
    || public.core_tell_fit(fits, public.core_tell_links(nodes, steps, at_group))
    || jsonb_build_object('says', public.core_tell_contents(steps, true), 'takes_away', public.core_tell_fields(steps), 'goes', goes, 'left', behind, 'do_not_run', public.core_tell_not_run(nodes, at_group),
                          'used_below', public.core_tell_below(packs, at_group), 'in_the_way', wrong, 'by', who);
END$$;

-- ---- Who is meant

-- Puts beside each id what it is called: `name`, as the request says it, and `said` and `who_said`, as the asker sees it. «all» is known to everybody.
CREATE FUNCTION core_named(nodes public.core_sent_node[], lists jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH l AS MATERIALIZED (SELECT e.key, x.line, x.o FROM jsonb_each($2) e CROSS JOIN LATERAL jsonb_array_elements(e.value) WITH ORDINALITY x(line, o)),
  called AS MATERIALIZED (SELECT n.id::text AS id, nullif(coalesce(b->>'name', b->>'title'), '') AS said
      FROM (SELECT s.id FROM public.core_access(ARRAY(SELECT (l.line->>'node')::uuid FROM l UNION SELECT (l.line->>'who')::uuid FROM l WHERE l.line ? 'who')) s
            UNION SELECT public.core_all_group()) a
           JOIN public.node n ON n.id = a.id CROSS JOIN LATERAL public.core_json(n.body) b),
  sent AS MATERIALIZED (SELECT DISTINCT ON (n.id) n.id::text AS id, n.name FROM unnest($1) n ORDER BY n.id, n.place)
  SELECT jsonb_object_agg(k, coalesce((SELECT jsonb_agg(l.line || jsonb_strip_nulls(jsonb_build_object('name', s.name, 'said', c.said, 'who_said', w.said)) ORDER BY l.o)
                                         FROM l LEFT JOIN sent s ON s.id = l.line->>'node' LEFT JOIN called c ON c.id = l.line->>'node' LEFT JOIN called w ON w.id = l.line->>'who' WHERE l.key = k), '[]'))
    FROM jsonb_object_keys($2) k $$;

-- ---- What changes

-- Each Node whose text changes (`text`), that comes or goes, or that is put into something else or tied to something else. The Package itself is told of in `says`.
-- `linked`, of one that goes: how many living Nodes that the asker sees are tied to it by a link that a Package named.
CREATE FUNCTION core_tell_changes(steps public.core_install_step[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('package', s.package, 'node', s.id, 'kind', s.kind, 'change', CASE s.act WHEN 'kept' THEN 'changed' ELSE s.act END,
                                                                'text', CASE s.act WHEN 'changed' THEN true END, 'linked', CASE s.act WHEN 'gone' THEN (
      SELECT nullif(count(*), 0) FROM public.core_access(ARRAY(SELECT DISTINCT l.src FROM public.link l JOIN public.node n ON n.id = l.src AND n.ended IS NULL
       WHERE l.dst = s.id AND l.kind >= 100 AND (l.until IS NULL OR l.until > now()) AND l.src NOT IN (SELECT x.id FROM unnest($1) x)))) END)) ORDER BY o), '[]')
    FROM unnest($1) WITH ORDINALITY s(package, place, id, name, kind, act, body, before, rev, gets, loses, o)
   WHERE s.kind <> 'Setup' AND (s.act <> 'kept' OR EXISTS (SELECT 1 FROM jsonb_array_elements(s.gets || s.loses) l WHERE l->>'kind' NOT IN ('2', '3', '7'))) $$;

-- The fields that a form drops, and that are not only called otherwise now.
CREATE FUNCTION core_tell_fields(steps public.core_install_step[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', s.package, 'kind', s.body->>'name', 'fields', g.fields) ORDER BY s.body->>'name'), '[]')
    FROM unnest($1) s CROSS JOIN LATERAL (SELECT jsonb_agg(f ORDER BY f) AS fields FROM unnest(public.core_form_fields(s.before)) f
                                           WHERE f <> ALL (public.core_form_fields(s.body)) AND NOT coalesce(s.body#>'{turn,rename}' ? f, false)) g
   WHERE s.kind = 'Kind' AND s.act IN ('changed', 'back') AND g.fields IS NOT NULL $$;

-- ---- What the texts say that a yes hangs on

-- A list as words; NULL when it is empty.
CREATE FUNCTION core_in_words(list jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT string_agg(w.word #>> '{}', ', ' ORDER BY w.o) FROM jsonb_path_query($1, '$[*]', silent => true) WITH ORDINALITY w(word, o) $$;

-- What a text lets happen, in plain lines: what a Package tells agents and stands on; where a Connection goes, with which permission and by which calls; what a Tool or an
-- Automation asks outside, by whose key, and what goes along; what runs in the panel of everybody.
CREATE FUNCTION core_says(body jsonb) RETURNS SETOF text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'tells agents: ' || (r #>> '{}') FROM jsonb_path_query($1, '$.rules[*]', silent => true) r WHERE $1->>'kind' = 'Setup'
  UNION ALL SELECT format('stands on %s %s', u->>'key', u->>'value') FROM jsonb_path_query($1, '$.uses.keyvalue()', silent => true) u WHERE $1->>'kind' = 'Setup'
  UNION ALL SELECT format('goes to %s, by %s', $1->>'host', CASE $1->>'auth' WHEN 'person' THEN 'a key of each person' WHEN 'service' THEN 'one key for everybody' ELSE 'no key' END)
    WHERE $1->>'kind' = 'Connection' AND $1 ? 'host'
  UNION ALL SELECT 'signs a person in at ' || a FROM unnest(ARRAY[$1#>>'{sign_in,authorize}', $1#>>'{credential,oauth2,authorize}', $1#>>'{credential,oauth2,token}']) a
    WHERE $1->>'kind' = 'Connection' AND a IS NOT NULL
  UNION ALL SELECT 'asks a person for the permission ' || (p #>> '{}') FROM jsonb_path_query($1, '$.credential.oauth2.scopes[*]', silent => true) p WHERE $1->>'kind' = 'Connection'
  UNION ALL SELECT format('is told at %s', $1#>>'{hook,path}') || coalesce(', and keeps of it ' || public.core_in_words($1#>'{hook,keep}'), '')
    WHERE $1->>'kind' = 'Connection' AND $1 ? 'hook'
  UNION ALL SELECT format('calls %s: %s %s', c->>'key', c#>>'{value,method}', c#>>'{value,path}') || coalesce(', sends ' || public.core_in_words(c#>'{value,args}'), '')
                   || coalesce(', always sends ' || (c#>>'{value,fixed}'), '') || coalesce(', keeps ' || public.core_in_words(c#>'{value,keep}'), '')
    FROM jsonb_path_query($1, '$.calls.keyvalue()', silent => true) c WHERE $1->>'kind' = 'Connection'
  UNION ALL SELECT CASE WHEN st->>'op' = 'ask_service' THEN
                     format('asks %s for %s, by ', st->>'connection', st->>'call')
                     || CASE WHEN st->>'as' = 'self' THEN 'a key of its own' WHEN st->>'as' IS NULL THEN 'one key for everybody, or none'
                             WHEN st#>>'{as,op}' = 'get' THEN 'the key of the person in ' || (st#>>'{as,args,0}') ELSE 'the key of a person it works out' END
                     || coalesce(', and sends ' || (
                          SELECT string_agg(i->>'key' || coalesce(' out of ' || public.core_in_words(jsonb_path_query_array(i->'value', 'strict $.** ? (@.op == "get").args[0]', silent => true)), ''),
                                            '; ' ORDER BY i->>'key') FROM jsonb_path_query(st->'inputs', '$.keyvalue()', silent => true) i), '')
                   ELSE format('asks the service behind a Node for %s, as whoever uses it', st->>'name') END
    FROM jsonb_path_query($1->'steps', 'strict $.** ? (@.type() == "object")', silent => true) st
    WHERE $1->>'kind' IN ('Tool', 'Automation') AND st->>'op' IN ('ask_service', 'ask_about', 'read_new')
  UNION ALL SELECT format('runs in the panel of everybody, at %s', a->>'key') FROM jsonb_path_query($1, '$.value.keyvalue()', silent => true) a
    WHERE $1->>'kind' = 'GlobalDeclaration' AND $1->>'key' = 'web.shell' $$;

-- What of a text a browser runs or draws: a file, the pages of a Kind, a part of a page. NULL: nothing.
CREATE FUNCTION core_code_of(body jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT string_agg(c.code, E'\n' ORDER BY c.o) FROM unnest(CASE $1->>'kind' WHEN 'File' THEN ARRAY[$1->>'content'] WHEN 'Type' THEN ARRAY[$1->>'page_html', $1->>'list_html']
                                                                WHEN 'Contribution' THEN ARRAY[$1#>>'{part,page_html}'] END) WITH ORDINALITY c(code, o) $$;

CREATE FUNCTION core_lines_not_in(one text, other text) RETURNS bigint LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM (SELECT string_to_table($1, E'\n') EXCEPT ALL SELECT string_to_table($2, E'\n')) x $$;

-- What is new in each text that comes or changes, and what it says no more; and by how many lines its code moved. `itself`: of the Packages, each with its sort of `change`,
-- else of their Nodes, whose sort stands in `changes`. The Setup is named by its Package alone.
-- OFFSET 0 has each text read once: without it Postgres reads it anew wherever its lines are named.
CREATE FUNCTION core_tell_contents(steps public.core_install_step[], itself boolean) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('package', s.package, 'node', CASE WHEN NOT $2 THEN s.id END, 'change', CASE WHEN $2 THEN s.act END,
                                                                'now', m.now, 'no_more', m.no_more, 'code', m.code)) ORDER BY s.o), '[]')
    FROM unnest($1) WITH ORDINALITY s(package, place, id, name, kind, act, body, before, rev, gets, loses, o)
         CROSS JOIN LATERAL (SELECT ARRAY(SELECT public.core_says(s.body)) AS says, ARRAY(SELECT public.core_says(b.body)) AS said,
                                    public.core_code_of(s.body) AS code, public.core_code_of(b.body) AS was
                               FROM (SELECT CASE s.act WHEN 'changed' THEN s.before END AS body) b OFFSET 0) t
         CROSS JOIN LATERAL (SELECT
           (SELECT jsonb_agg(x.line ORDER BY x.line COLLATE "C") FROM (SELECT unnest(t.says) EXCEPT SELECT unnest(t.said)) x(line)) AS now,
           (SELECT jsonb_agg(x.line ORDER BY x.line COLLATE "C") FROM (SELECT unnest(t.said) EXCEPT SELECT unnest(t.says)) x(line)) AS no_more,
           CASE WHEN t.code IS DISTINCT FROM t.was THEN
             jsonb_build_object('come', public.core_lines_not_in(t.code, t.was), 'go', public.core_lines_not_in(t.was, t.code)) END AS code OFFSET 0) m
   WHERE public.core_gets_text(s.act) AND (s.kind = 'Setup') = $2 AND coalesce(m.now, m.no_more, m.code) IS NOT NULL $$;

-- ---- Who sees and changes what

-- Who gets a Right in a Group that the Package brings, or loses it, and into which of these Groups one of its Nodes comes besides: whoever is there sees it then. Not said of
-- each Node: it stands in the Group where the Package is installed, and whoever is in that Group sees it.
CREATE FUNCTION core_tell_access(steps public.core_install_step[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH moves AS (SELECT l.link, l.moves FROM unnest($1) s CROSS JOIN LATERAL (SELECT x AS link, 'gains' AS moves FROM jsonb_array_elements(s.gets) x
                                                                              UNION ALL SELECT x, 'loses' FROM jsonb_array_elements(s.loses) x) l),
  m AS (SELECT m.link->>'src' AS who, m.link->>'dst' AS node, CASE m.link->>'kind' WHEN '3' THEN 3 ELSE 2 END AS may, m.moves FROM moves m WHERE m.link->>'kind' IN ('2', '3')
        UNION ALL SELECT m.link->>'dst', m.link->>'src', 2, m.moves FROM moves m WHERE m.link->>'kind' = '7'),
  w AS (SELECT m.who, m.node, coalesce(max(m.may) FILTER (WHERE m.moves = 'gains'), 0) AS now, coalesce(max(m.may) FILTER (WHERE m.moves = 'loses'), 0) AS was FROM m GROUP BY m.who, m.node)
  SELECT coalesce(jsonb_agg(jsonb_build_object('who', w.who, 'may', CASE greatest(w.was, w.now) WHEN 2 THEN 'see' ELSE 'change' END, 'node', w.node,
                                               'kind', (SELECT x.kind FROM unnest($1) x WHERE x.id::text = w.node LIMIT 1), 'moves', CASE WHEN w.now > w.was THEN 'gains' ELSE 'loses' END)
                            ORDER BY w.node, w.who), '[]') FROM w WHERE w.was <> w.now $$;

-- What a Tool does that gives, takes or uses a Right of somebody. A Step may stand inside another one.
CREATE FUNCTION core_moves_rights(tool jsonb) RETURNS SETOF text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT format('has the word %s, and so works with the Rights of somebody else', w) FROM unnest('{lease,run_as}'::text[]) w WHERE $1 ? w
  UNION ALL SELECT CASE st->>'op' WHEN 'link' THEN 'gives' ELSE 'takes back' END || ' what carries a Right: ' || (st->>'kind')
    FROM jsonb_path_query($1->'steps', 'strict $.** ? (@.type() == "object")', silent => true) st
   WHERE st->>'op' IN ('link', 'unlink') AND st->>'kind' IN ('see', 'change', 'keep', 'lies_in') $$;

-- What moves later, and not with the install.
CREATE FUNCTION core_tell_later(steps public.core_install_step[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', s.package, 'what', w.what, 'node', s.id, 'why', w.why) ORDER BY s.package, s.place, w.why), '[]')
    FROM unnest($1) s CROSS JOIN LATERAL (
      SELECT 'tool' AS what, 'when it is used it ' || string_agg(DISTINCT r, ', ' ORDER BY r) AS why FROM public.core_moves_rights(s.body) r WHERE s.kind = 'Tool' HAVING count(*) > 0
      UNION ALL SELECT 'automation', 'it acts as the Package, and not as the person whose Node it is about' WHERE s.kind = 'Automation'
      UNION ALL SELECT 'automation', format('it goes over the Nodes there are: %s', t->'for_each') FROM public.core_triggers(s.body) t WHERE s.kind = 'Automation' AND t ? 'for_each'
      UNION ALL SELECT 'account', format('every person''s Account gets it, those there are too: %s: %s', s.body->>'key', s.body->'value') WHERE s.kind = 'GlobalDeclaration' AND s.body->>'key' LIKE 'account.new:%'
      UNION ALL SELECT 'automation', 'the Package no longer brings it, but it stays and runs: what it made hangs on it, and would end with it' FROM public.node v
        WHERE s.act = 'kept' AND s.place IS NULL AND v.id = s.id AND v.kind = 'Automation' AND v.ended IS NULL) w
   WHERE public.core_gets_text(s.act) OR (s.act = 'kept' AND s.place IS NULL AND w.why LIKE 'the Package no longer%') $$;

-- ---- The Nodes people wrote

CREATE FUNCTION core_tell_fit(fits public.core_kind_fit[], links jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object(
    'fit', coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('kind', f.kind, 'nodes', f.nodes, 'misfits', f.misfits, 'why', f.why)) ORDER BY f.kind), '[]'),
    'turns', coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('package', f.package, 'kind', f.kind, 'nodes', f.old, 'left', f.misfits, 'by', f.by)) ORDER BY f.kind) FILTER (WHERE f.old > f.misfits), '[]') || $2)
    FROM unnest($1) f $$;

-- How many links between Nodes that the asker sees will go the other way: [{package, kind, links}]. By a version that says the same of them as the one before, none.
CREATE FUNCTION core_tell_links(nodes public.core_sent_node[], steps public.core_install_step[], at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH l AS MATERIALIZED (SELECT s.package, s.body->>'name' AS kind, x.src, x.dst
      FROM unnest($2) s CROSS JOIN LATERAL public.core_links_to_turn(s.body->>'name', s.body#>'{turn,links}', $3, 0, 9223372036854775807, 9223372036854775807,
             (SELECT coalesce(jsonb_object_agg(n.body->>'name', n.body->>'code'), '{}') FROM unnest($1) n WHERE n.kind = 'LinkKind')) x
     WHERE s.kind = 'Kind' AND public.core_gets_text(s.act) AND s.body->'turn' ? 'links' AND public.core_kind_wrong(s.body) IS NULL
       AND s.before#>'{turn,links}' IS DISTINCT FROM s.body#>'{turn,links}'),
  seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT l.src FROM l UNION SELECT l.dst FROM l)) a),
  t AS (SELECT l.package, l.kind, count(*) AS links FROM l JOIN seen s ON s.id = l.src JOIN seen d ON d.id = l.dst GROUP BY l.package, l.kind)
  SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.kind), '[]') FROM t $$;

-- ---- What will not work

-- The Automations that stand still once it is installed, and what a Keeper does about it.
CREATE FUNCTION core_tell_not_run(nodes public.core_sent_node[], at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', n.package, 'node', n.id, 'name', n.name, 'why', w.why) ORDER BY n.place), '[]') FROM unnest($1) n CROSS JOIN LATERAL (
      SELECT CASE WHEN $2 <> public.core_all_group() THEN public.core_not_at_a_group(n.body) END AS never) a CROSS JOIN LATERAL (
      SELECT a.never AS why WHERE a.never IS NOT NULL
      UNION ALL SELECT 'the Account it works for has no Right where it works: a Keeper gives it one' WHERE a.never IS NULL AND NOT public.core_works_somewhere($1, n.body, $2)
      UNION ALL SELECT 'it asks a service outside: a Keeper of this Group lets one in first' WHERE a.never IS NULL AND $2 <> public.core_all_group() AND NOT public.core_service_is_in(n.body, $2)) w
   WHERE n.kind = 'Automation' $$;

-- Has the Account of this Automation a Right where it works: in the Group where the Package is installed, or in one that the Package brings and its place lies in. At «all» one
-- that says no place works in what is each person's own, and asks by their Grant.
-- Decides nothing: it tells before an install what core_has would answer after it.
CREATE FUNCTION core_works_somewhere(nodes public.core_sent_node[], automation jsonb, at_group uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT ($3 = public.core_all_group() AND jsonb_typeof($2->'scope') IS DISTINCT FROM 'string')
      OR EXISTS (SELECT 1 FROM unnest($3 || ARRAY(SELECT p."group" FROM public.core_places(ARRAY[public.core_id_of_text($2->>'scope')]) p WHERE public.core_may_see(public.core_id_of_text($2->>'scope')))) g WHERE public.core_has(public.core_id_of_text($2->>'run_as'), 'see', g))
      OR EXISTS (SELECT 1 FROM unnest($1) s CROSS JOIN LATERAL jsonb_array_elements(s.links) l JOIN unnest($1) g ON g.id::text = l->>'to' CROSS JOIN LATERAL jsonb_array_elements(g.rights) r
                  WHERE s.id::text = $2->>'scope' AND l->>'kind' = '7' AND r->>'who' = $2->>'run_as') $$;

-- How many Packages at Groups inside this one use one of these, and would no longer find it: of those that the asker sees.
CREATE FUNCTION core_tell_below(packs public.core_sent_package[], at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', x.name, 'packages', x.many) ORDER BY x.name), '[]') FROM (
    SELECT p.name, count(DISTINCT i.id) AS many FROM unnest($1) p JOIN public.core_installed() i ON i.at_group <> $2 AND NOT i.gone CROSS JOIN LATERAL jsonb_each_text(coalesce(i.body->'uses', '{}')) u
     WHERE lower(u.key) = lower(p.name) AND NOT coalesce(p.sent ? 'nodes' AND public.core_version_in(p.version, u.value), false)
       AND i.id IN (SELECT a.id FROM public.core_access(ARRAY(SELECT j.id FROM public.core_installed() j WHERE NOT j.gone)) a)
       AND ($2 = public.core_all_group() OR EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[i.at_group]) w WHERE w."group" = $2))
       AND NOT EXISTS (SELECT 1 FROM public.core_packages_around(i.at_group) o      -- it finds another one, nearer to it
                        WHERE NOT o.gone AND o.at_group <> $2 AND lower(o.body->>'name') = lower(p.name) AND public.core_version_in(o.body->>'version', u.value)) GROUP BY p.name) x $$;
