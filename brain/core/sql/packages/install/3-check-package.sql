-- What is in the way in the Packages themselves?
--
-- Every reason is told, not only the first. Each part answers one word of the page (README.md, "What may be in the way"), as rows of (package, name, why); `name` is
-- that of the Node it is about. The first function is the list of them, and each has one small function under it. What is in the way in the Nodes people wrote: 3-check-nodes.sql.
SET ROLE core_owner;

CREATE FUNCTION core_wrong_in_packages(packs public.core_sent_package[], nodes public.core_sent_node[], steps public.core_install_step[], at_group uuid)
RETURNS TABLE (package text, what text, name text, why text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN QUERY SELECT x.package, 'older', x.name, x.why FROM public.core_is_older(packs, at_group) x
    UNION ALL SELECT x.package, 'needs', x.name, x.why FROM public.core_is_missing(packs, nodes, at_group) x
    UNION ALL SELECT x.package, 'taken', x.name, x.why FROM public.core_is_taken(packs, nodes, at_group) x
    UNION ALL SELECT x.package, 'miswritten', x.name, x.why FROM public.core_is_miswritten(nodes, at_group) x
    UNION ALL SELECT x.package, 'miswritten', x.name, x.why FROM public.core_works_disagree(packs, nodes) x
    UNION ALL SELECT x.package, 'never_runs', x.name, x.why FROM public.core_never_runs(nodes, at_group) x
    UNION ALL SELECT x.package, 'settled', x.name, x.why FROM public.core_is_settled(steps) x
    UNION ALL SELECT x.package, 'one_provider', x.name, x.why FROM public.core_has_provider(packs, nodes) x
    UNION ALL SELECT x.package, 'keeps_word', x.name, x.why FROM public.core_breaks_word(steps) x
    UNION ALL SELECT x.package, 'not_its_own', x.name, x.why FROM public.core_opens_others(nodes, steps) x;
END$$;

-- ---- The versions

CREATE FUNCTION core_is_older(packs public.core_sent_package[], at_group uuid) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.name, NULL, CASE WHEN n.sent < n.was THEN format('the version %s is here already, and %s is older', p.before->>'version', p.version)
                            ELSE format('%s was here with other contents: they need a new version', p.version) END
    FROM unnest($1) p CROSS JOIN LATERAL (SELECT public.core_version_number(p.version) AS sent, public.core_version_number(p.before->>'version') AS was) n
   WHERE p.sent ? 'nodes' AND (n.sent < n.was OR public.core_kept_version(p.name, p.version, $2)->>'digest' <> public.core_version_digest(p.sent)) $$;

-- ---- What it needs

-- beside: what is in force at this Group (steps 0) and around it, and is not in the request.
CREATE FUNCTION core_is_missing(packs public.core_sent_package[], nodes public.core_sent_node[], at_group uuid)
RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH beside AS MATERIALIZED (SELECT i.body->>'name' AS name, i.body->>'version' AS version, coalesce(i.body->'uses', '{}') AS uses, i.steps FROM public.core_packages_around($3) i
                                WHERE NOT i.gone AND i.id <> ALL (ARRAY(SELECT p.setup FROM unnest($1) p))),
  coming AS (SELECT p.name, CASE WHEN p.sent ? 'nodes' THEN p.version END AS version, p.uses, p.sent ? 'nodes' AS stays FROM unnest($1) p)
  SELECT n.package, n.name, format('%s is not there', m) FROM unnest($2) n CROSS JOIN LATERAL unnest(n.missing) m
  UNION ALL
  SELECT c.name, NULL, format('it uses %s %s, and %s', u.key, u.value, coalesce('there is ' || h.version, 'there is none'))
    FROM coming c CROSS JOIN LATERAL jsonb_each_text(c.uses) u
         CROSS JOIN LATERAL (SELECT CASE WHEN EXISTS (SELECT 1 FROM coming o WHERE lower(o.name) = lower(u.key)) THEN (SELECT o.version FROM coming o WHERE lower(o.name) = lower(u.key))
                                         ELSE (SELECT b.version FROM beside b WHERE lower(b.name) = lower(u.key) ORDER BY b.steps LIMIT 1) END AS version) h
   WHERE c.stays AND NOT coalesce(public.core_version_in(h.version, u.value), false)
  UNION ALL          -- who is in force here and uses one of these goes on finding it. Of those at Groups inside it is only said how many (4-tell.sql)
  SELECT c.name, NULL, format('%s uses it %s: %s', b.name, u.value, CASE WHEN c.stays THEN 'bring a version of that one with it which knows this one' ELSE 'take both out together' END)
    FROM coming c JOIN beside b ON b.steps = 0 CROSS JOIN LATERAL jsonb_each_text(b.uses) u WHERE lower(u.key) = lower(c.name) AND NOT coalesce(public.core_version_in(c.version, u.value), false)
  UNION ALL
  SELECT n.package, n.name, format('its Nodes are turned by the Automation %s, and the Package brings none of that name', n.body#>>'{turn,by}') FROM unnest($2) n
   WHERE n.kind = 'Kind' AND n.body->'turn' ? 'by' AND NOT EXISTS (SELECT 1 FROM unnest($2) a WHERE a.package = n.package AND a.kind = 'Automation' AND a.body->>'name' = n.body#>>'{turn,by}') $$;

-- ---- What is somebody else's

-- Each name has one Package. A Package that stays may give a name up, and another one takes it in the same request or later; one that was taken away gives up
-- nothing, for it comes back, and neither does one of a Group around it.
CREATE FUNCTION core_is_taken(packs public.core_sent_package[], nodes public.core_sent_node[], at_group uuid) RETURNS TABLE (package text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH staying AS MATERIALIZED (SELECT p.setup FROM unnest($1) p WHERE p.sent ? 'nodes'),
  named AS MATERIALIZED (SELECT n.package, n.name, n.id, n.kind, n.body->>'name' AS called FROM unnest($2) n WHERE n.kind IN ('Kind', 'Tool', 'Connection', 'Automation')),
  installed AS MATERIALIZED (SELECT i.id, i.body, i.gone, w.steps FROM public.core_groups_around(ARRAY[$3]) w JOIN public.core_installed() i ON i.at_group = w."group"
                              WHERE i.id NOT IN (SELECT s.setup FROM staying s)),
  theirs AS MATERIALIZED (SELECT i.body->>'name' AS package, i.gone, i.steps, n.id, n.kind, n.ended IS NOT NULL AS ended, public.core_json(n.body) AS body
                            FROM installed i JOIN public.core_in_packages() f ON f.package = i.id JOIN public.node n ON n.id = f.node)
  SELECT m.package, m.name, format('the Kind %s is the Brain''s own', m.called) FROM named m WHERE m.kind = 'Kind' AND m.called = ANY (public.core_kinds_of_core())
  UNION ALL
  SELECT DISTINCT m.package, m.name, format('%s has the %s %s', t.package, m.kind, m.called) FROM named m JOIN theirs t ON t.kind = m.kind AND t.body->>'name' = m.called AND t.package <> m.package
   WHERE NOT (t.gone OR t.ended) OR (m.kind IN ('Kind', 'Tool') AND (t.gone OR t.steps > 0))
  UNION ALL
  SELECT DISTINCT m.package, m.name, format('%s brings the %s %s too', o.package, m.kind, m.called) FROM named m JOIN named o ON o.kind = m.kind AND o.called = m.called AND o.id <> m.id
  UNION ALL
  SELECT n.package, n.name, format('the link %s, %s, is another Package''s', l.code, l.name) FROM unnest($2) n CROSS JOIN LATERAL public.core_links_named(n.body) l
   WHERE EXISTS (SELECT 1 FROM theirs t CROSS JOIN LATERAL public.core_links_named(t.body) o WHERE NOT (t.gone OR t.ended) AND (o.code = l.code OR o.name = l.name))
      OR EXISTS (SELECT 1 FROM unnest($2) t CROSS JOIN LATERAL public.core_links_named(t.body) o WHERE (t.id, o.code, o.name) <> (n.id, l.code, l.name) AND (o.code = l.code OR o.name = l.name))
  UNION ALL
  SELECT n.package, n.name, format('%s is declared already', n.body->>'key') FROM unnest($2) n WHERE n.kind = 'GlobalDeclaration'
     AND (EXISTS (SELECT 1 FROM public.core_declared() d WHERE d.key = n.body->>'key' AND d.package NOT IN (SELECT s.setup FROM staying s))
          OR EXISTS (SELECT 1 FROM unnest($2) t WHERE t.id <> n.id AND t.kind = n.kind AND t.body->>'key' = n.body->>'key'))
  UNION ALL
  SELECT n.package, n.name, format('%s has it', i.body->>'name') FROM unnest($2) n JOIN installed i ON i.body->'owns' ? n.id::text
  UNION ALL
  SELECT n.package, n.name, format('%s brings it too', o.package) FROM unnest($2) n JOIN unnest($2) o ON o.id = n.id AND o.place <> n.place
  UNION ALL          -- one Account never serves two Packages
  SELECT DISTINCT n.package, n.name, format('the Account it acts by serves %s', o.package) FROM unnest($2) n
         JOIN (SELECT t.package, t.body FROM theirs t WHERE t.kind = 'Automation' AND NOT t.ended UNION ALL SELECT x.package, x.body FROM unnest($2) x WHERE x.kind = 'Automation') o
           ON o.package <> n.package AND o.body->>'run_as' = n.body->>'run_as' WHERE n.kind = 'Automation' $$;

-- ---- What says what it may not

CREATE FUNCTION core_is_miswritten(nodes public.core_sent_node[], at_group uuid) RETURNS TABLE (package text, name text, why text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN QUERY WITH n AS MATERIALIZED (SELECT x.* FROM unnest(nodes) x),
  wrong AS (
    SELECT n.package, n.name, public.core_kind_wrong(n.body) AS why FROM n WHERE n.kind = 'Kind'
    UNION ALL SELECT n.package, n.name, 'written_by is a list of Tools' FROM n WHERE n.kind = 'Kind' AND n.body ? 'written_by' AND (jsonb_typeof(n.body->'written_by') <> 'array' OR n.body->'written_by' = '[]')
    UNION ALL SELECT n.package, n.name, format('it is written by the Tool %s, and the Package brings none of that name', w) FROM n
        CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(n.body->'written_by') = 'array' THEN n.body->'written_by' END) w
      WHERE n.kind = 'Kind' AND NOT EXISTS (SELECT 1 FROM n t WHERE t.package = n.package AND t.kind = 'Tool' AND t.body->>'name' = w)
    UNION ALL SELECT n.package, n.name, format('a person confirms the Tool %s, so its Kind says written_by', t.body->>'name')
      FROM n JOIN n t ON t.package = n.package AND t.kind = 'Tool' AND t.body->'confirm' = 'true' WHERE n.kind = 'Kind' AND NOT n.body ? 'written_by' AND n.body->>'name' = ANY (public.core_kinds_written(t.body))
    UNION ALL SELECT n.package, n.name, public.core_link_wrong(n.body) FROM n WHERE n.kind = 'LinkKind'
    UNION ALL SELECT n.package, n.name, public.core_new_setting_wrong(n.body) FROM n WHERE n.kind = 'Setting'
    UNION ALL SELECT n.package, n.name, format('keep: %s is no Setting for that: a number of this Package with a least value from 1 up, that says a change of it deletes, and with no own_value', k.key)
      FROM n CROSS JOIN LATERAL public.core_term_settings(n.body->'keep') k WHERE n.kind = 'Kind' AND NOT EXISTS (
        SELECT 1 FROM n s WHERE s.package = n.package AND s.kind = 'Setting' AND lower(s.package) || '.' || (s.body->>'key') = k.key AND s.body->>'type' = 'number' AND s.body->>'risks' = 'deletes'
                            AND s.body->>'least' ~ '^[1-9]' AND NOT coalesce(s.body->'own_value' = 'true', false))
    UNION ALL SELECT n.package, n.name, format('turn: there is no link %s', l) FROM n CROSS JOIN LATERAL jsonb_object_keys(CASE WHEN jsonb_typeof(n.body#>'{turn,links}') = 'object' THEN n.body#>'{turn,links}' END) l
      WHERE n.kind = 'Kind' AND NOT EXISTS (SELECT 1 FROM n o WHERE o.kind = 'LinkKind' AND o.body->>'name' = l) AND NOT EXISTS (SELECT 1 FROM public.core_link_names() o WHERE o.name = l)
    UNION ALL SELECT n.package, n.name, format('the Setting %s is there twice', n.body->>'key') FROM n
      WHERE n.kind = 'Setting' AND EXISTS (SELECT 1 FROM n o WHERE o.package = n.package AND o.kind = 'Setting' AND o.id <> n.id AND o.body->>'key' = n.body->>'key')
    UNION ALL SELECT n.package, n.name, public.core_declaration_wrong(n.body->>'key', n.body->'value', ARRAY(SELECT m.id::text FROM n m WHERE m.package = n.package)) FROM n WHERE n.kind = 'GlobalDeclaration'
    UNION ALL SELECT n.package, n.name, public.core_work_wrong(n.body->'value', nodes, core_is_miswritten.at_group) FROM n WHERE n.kind = 'GlobalDeclaration' AND n.body->>'key' ~ '^(work|waiting):'
    UNION ALL SELECT n.package, n.name, 'it counts for everyone, so it is declared at "all" only' FROM n WHERE n.kind IN ('GlobalDeclaration', 'LinkKind') AND core_is_miswritten.at_group <> public.core_all_group()
    UNION ALL SELECT n.package, n.name, 'the Broker goes out only through what a Keeper of the Brain installed, so a Connection comes at "all" only' FROM n
      WHERE n.kind = 'Connection' AND core_is_miswritten.at_group <> public.core_all_group()
    UNION ALL SELECT n.package, n.name, 'a Group lies in nothing, not in @setup either' FROM n WHERE n.kind = 'Group' AND n.links @> '[{"kind": 5}]')
  SELECT w.package, w.name, w.why FROM wrong w WHERE w.why IS NOT NULL;
END$$;

-- A Setting that a Package brings. Its key is short: the Brain puts the name of the Package before it. Its values are plain ones: which models there are and where the
-- key of a program may go is the Brain's own.
CREATE FUNCTION core_new_setting_wrong(said jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN coalesce($1->>'key', '') !~ '^[a-z][a-z0-9_]{0,63}$' THEN 'its key is of small letters, digits and _, without the name of the Package'
    WHEN coalesce($1->>'says', '') = '' THEN 'it says what it means'
    WHEN coalesce($1->>'risks', '') NOT IN ('money', 'opens', 'wall', 'deletes', 'none') THEN 'it says what a change of it risks: money, opens, wall, deletes or none'     -- as in shared/contracts/package/package.schema.json#risks/enum
    WHEN coalesce($1->>'type', '') NOT IN ('yes-no', 'number', 'text', 'hosts', 'addresses') THEN 'its type is yes-no, number, text, hosts or addresses'
    WHEN $1 ? 'own_value' AND jsonb_typeof($1->'own_value') <> 'boolean' THEN 'own_value is yes or no'
    WHEN EXISTS (SELECT 1 FROM unnest(ARRAY[$1->'least', $1->'most']) b WHERE b IS NOT NULL AND (b #>> '{}' !~ '^[0-9]{1,15}$' OR $1->>'type' <> 'number')) THEN 'least and most are whole numbers, of a number'
    WHEN public.core_setting_fits(public.core_setting_said($1->>'key', $1), $1->'usual') IS NOT TRUE OR $1->'usual' = 'null' THEN 'its usual value is none that it may have' END $$;

-- All work of one Kind waits at the same stage, and what was asked for and what its person said stand for all of it in the same places: so each that comes is held against
-- every one there will be, of any Package. Else the jobs of one sort would be offered to nobody, or a yes be read where nobody said it.
CREATE FUNCTION core_works_disagree(packs public.core_sent_package[], nodes public.core_sent_node[]) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH sent AS MATERIALIZED (SELECT n.package, n.name, n.body->>'key' AS key, n.body->'value' AS says FROM unnest($2) n WHERE n.kind = 'GlobalDeclaration' AND n.body->>'key' LIKE 'work:%'),
  works AS MATERIALIZED (SELECT s.key, s.says FROM sent s
                         UNION ALL SELECT d.key, d.value FROM public.core_declared() d WHERE d.key LIKE 'work:%' AND d.package NOT IN (SELECT p.setup FROM unnest($1) p))
  SELECT DISTINCT s.package, s.name, format('%s waits or is asked for otherwise than %s, and both are of the Kind %s', s.key, e.key, s.says->>'kind') FROM sent s JOIN works e ON e.says->>'kind' = s.says->>'kind'
   WHERE (s.says#>>'{waits,field}', s.says#>>'{waits,value}') IS DISTINCT FROM (e.says#>>'{waits,field}', e.says#>>'{waits,value}')
      OR NOT (s.says#>'{waits,ends}' @> (e.says#>'{waits,ends}') AND e.says#>'{waits,ends}' @> (s.says#>'{waits,ends}'))
      OR (s.says->'asked', s.says->'said') IS DISTINCT FROM (e.says->'asked', e.says->'said') $$;

-- The form of a Kind as it will be once this is installed: among what is sent, else the nearest one there is. NULL: nobody describes it.
CREATE FUNCTION core_form_there(called text, nodes public.core_sent_node[], at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT k.body FROM unnest($2) k WHERE k.kind = 'Kind' AND k.body->>'name' = $1 LIMIT 1),
                  (SELECT d.form FROM public.core_kinds_declared() d JOIN public.core_groups_around(ARRAY[$3]) w ON w."group" = d.at_group WHERE d.name = $1 AND NOT d.read_only ORDER BY w.steps LIMIT 1)) $$;

-- What a list of what waits, or of work for an agent, names and nobody has: its Kinds, their fields, the stages of a job, its Tools. Of work also: what was asked for stays as it
-- was made, and what its person says of it is decided. NULL: nothing.
CREATE FUNCTION core_work_wrong(says jsonb, nodes public.core_sent_node[], at_group uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
DECLARE form constant jsonb := public.core_form_there(says->>'kind', nodes, at_group); stays constant text := says#>>'{asked,kind}'; decided constant text := says#>>'{said,kind}'; wrong text;
BEGIN
  IF form IS NULL THEN RETURN format('nobody describes the Kind %s', says->>'kind'); END IF;
  IF NOT says ? 'waits' THEN RETURN NULL; END IF;
  SELECT CASE WHEN k.form IS NULL THEN format('nobody describes the Kind %s', k.called) ELSE format('the Kind %s has no field %s', k.called, f) END INTO wrong
    FROM (SELECT x.called, public.core_form_there(x.called, nodes, at_group) AS form, x.fields
            FROM (VALUES (says->>'kind', ARRAY[says#>>'{waits,field}', says#>>'{asked,field}']),
                         (stays, ARRAY[says->>'title', CASE jsonb_typeof(says->'how') WHEN 'string' THEN says->>'how' END, says->>'most_cents', says->>'search', says->>'changes_it', says#>>'{said,needed}',
                                       says#>>'{model,name}', says#>>'{model,connection}', says#>>'{model,consent}', says#>>'{once,site}', says#>>'{once,questions}', says#>>'{listens,live}']),
                         (decided, ARRAY[says#>>'{said,asked}', says#>>'{said,allowed}', says#>>'{listens,live}'])) x(called, fields) WHERE x.called IS NOT NULL) k
         CROSS JOIN LATERAL unnest(array_remove(k.fields, NULL)) f
   WHERE k.form IS NULL OR f <> ALL (public.core_form_fields(k.form)) LIMIT 1;
  IF wrong IS NOT NULL THEN RETURN wrong; END IF;
  IF public.core_form_there(stays, nodes, at_group)->'stays' IS DISTINCT FROM 'true' THEN
    RETURN format('what was asked for could be changed after the yes: the Kind %s does not say stays', stays); END IF;
  IF decided IS NOT NULL AND NOT public.core_is_decided(decided) AND NOT EXISTS (SELECT 1 FROM unnest(nodes) n WHERE n.kind = 'GlobalDeclaration' AND n.body->>'key' = 'decided:' || decided) THEN
    RETURN format('an agent could say it for its person: nobody declares decided:%s', decided); END IF;
  SELECT format('the field %s of the Kind %s is never %s', says#>>'{waits,field}', says->>'kind', stage #>> '{}') INTO wrong
    FROM jsonb_array_elements(coalesce(says#>'{waits,ends}', '[]') || coalesce(says#>'{waits,value}', '[]')) stage
         CROSS JOIN LATERAL (SELECT form->'fields'->(says#>>'{waits,field}')->'values' AS known) k WHERE jsonb_typeof(k.known) = 'array' AND NOT k.known @> jsonb_build_array(stage) LIMIT 1;
  IF wrong IS NOT NULL THEN RETURN wrong; END IF;
  SELECT format('nobody brings the Tool %s', t.value) INTO wrong FROM jsonb_each_text(CASE WHEN jsonb_typeof(says->'tools') = 'object' THEN says->'tools' END) t
   WHERE NOT EXISTS (SELECT 1 FROM unnest(nodes) n WHERE n.kind = 'Tool' AND n.body->>'name' = t.value)
     AND NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[at_group]) w JOIN public.core_in_packages() p ON p.at_group = w."group" AND NOT p.gone
                       JOIN public.node n ON n.id = p.node AND n.kind = 'Tool' AND n.ended IS NULL WHERE public.core_json(n.body)->>'name' = t.value) LIMIT 1;
  RETURN wrong;
END$$;

-- The Kinds a Tool makes, changes or ends Nodes of. What it changes it was given: its `on` says of which Kind.
CREATE FUNCTION core_kinds_written(tool jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT CASE st->>'op' WHEN 'make' THEN st#>>'{body,kind}' ELSE $1->>'on' END FROM jsonb_path_query($1->'steps', 'strict $.** ? (@.type() == "object")', silent => true) st
                WHERE st->>'op' IN ('make', 'edit', 'end', 'bring_back')) $$;     -- as in core/api/language/step.py#WRITES_IT

-- ---- Automations

-- One that could never act: its Account is none that was made for it, its place is not there, or what sets it off never comes. That its Account has no Right yet where it
-- works is no such thing, for a Keeper gives it one afterwards: it is told (4-tell.sql).
CREATE FUNCTION core_never_runs(nodes public.core_sent_node[], at_group uuid) RETURNS TABLE (package text, name text, why text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE a record; heard text; its_connection uuid;
BEGIN
  FOR a IN SELECT n.package, n.name, n.id, n.body, public.core_id_of_text(n.body->>'run_as') AS who, public.core_id_of_text(n.body->>'scope') AS place FROM unnest(nodes) n WHERE n.kind = 'Automation' LOOP
    package := a.package; name := a.name; why := NULL;
    IF NOT EXISTS (SELECT 1 FROM unnest(nodes) i WHERE i.id = a.who AND i.kind = 'Identity' AND i.package = a.package) THEN
      why := 'it acts by an Account that this Package does not bring';
    ELSIF jsonb_typeof(a.body->'scope') = 'string' THEN                       -- else it works in what is each person's own
      IF NOT EXISTS (SELECT 1 FROM unnest(nodes) s WHERE s.id = a.place) AND NOT EXISTS (SELECT 1 FROM public.node s WHERE s.id = a.place AND s.ended IS NULL AND public.core_may_see(s.id)) THEN
        why := 'the place it works in is not there';
      ELSIF EXISTS (SELECT 1 FROM public.core_triggers(a.body) t WHERE t->>'on' = 'fact' AND t->>'kind' = 'Connection') THEN
        heard := public.core_heard_from(a.body->'when');
        its_connection := coalesce((SELECT c.id FROM unnest(nodes) c WHERE c.kind = 'Connection' AND c.body->>'name' = heard LIMIT 1), public.core_seen_at('connection:' || heard, at_group));
        why := CASE WHEN heard IS NULL THEN 'a Connection sets it off, and it names none, or several'
                    WHEN NOT EXISTS (SELECT 1 FROM unnest(nodes) c CROSS JOIN LATERAL jsonb_array_elements(c.links) l WHERE c.id = its_connection AND l->>'kind' = '5' AND l->>'to' = a.place::text)
                     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = its_connection AND l.dst = a.place AND l.kind = 5)
                      THEN format('the Connection %s does not lie in the place it works in, so what it tells is not heard there', heard) END;
      END IF;
    END IF;
    IF why IS NOT NULL THEN RETURN NEXT; END IF;
  END LOOP;
END$$;

-- The one Connection that a condition names: {"op": "eq", "args": [{"op": "get", "args": ["fact.connection"]}, <name>]}. NULL: none, or several.
CREATE FUNCTION core_heard_from(condition jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN count(DISTINCT q#>>'{args,1}') = 1 THEN min(q#>>'{args,1}') END FROM jsonb_path_query($1, 'strict $.** ? (@.type() == "object" && @.op == "eq")', silent => true) q
   WHERE q#>'{args,0}' = '{"op": "get", "args": ["fact.connection"]}' AND jsonb_typeof(q#>'{args,1}') = 'string' $$;

-- The Broker keeps one key of a person for each outside service, so two Connections never share one. Asked of the whole Brain: whose the other one is, is not said.
CREATE FUNCTION core_has_provider(packs public.core_sent_package[], nodes public.core_sent_node[]) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.package, n.name, format('there is a Connection for %s already', n.body#>>'{credential,provider}') FROM unnest($2) n
   WHERE n.kind = 'Connection' AND n.body#>>'{credential,provider}' IS NOT NULL
     AND (EXISTS (SELECT 1 FROM unnest($2) o WHERE o.kind = 'Connection' AND o.id <> n.id AND o.body#>'{credential,provider}' = n.body#>'{credential,provider}')
          OR EXISTS (SELECT 1 FROM public.node o JOIN public.core_in_packages() i ON i.node = o.id AND NOT i.gone
                      WHERE o.kind = 'Connection' AND o.ended IS NULL AND o.id <> n.id AND public.core_json(o.body)#>'{credential,provider}' = n.body#>'{credential,provider}'
                        AND i.package NOT IN (SELECT p.setup FROM unnest($1) p))) $$;

-- ---- Who gets in

-- A Package says who has a Right only in a Group that it brings, which is closed, and only an Identity of its own. In the Group where it is installed a Keeper gives that
-- Right by hand, for it would stay when the Package goes. And only what it brings lies in such a Group besides.
-- What it files goes into what comes with it, or where each Group has its own. Else the install would write for whoever asks where they may not.
CREATE FUNCTION core_opens_others(nodes public.core_sent_node[], steps public.core_install_step[]) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH own AS MATERIALIZED (SELECT n.package, n.kind, n.id FROM unnest($1) n WHERE n.kind IN ('Group', 'Identity'))
  SELECT DISTINCT n.package, n.name, 'a Right is given only in a Group that the Package brings, and only to an Identity that it brings' FROM unnest($1) n CROSS JOIN LATERAL jsonb_array_elements(n.rights) r
   WHERE n.kind <> 'Group' OR NOT EXISTS (SELECT 1 FROM own o WHERE o.kind = 'Identity' AND o.package = n.package AND o.id::text = r->>'who')
  UNION ALL SELECT DISTINCT n.package, n.name, 'it lies in one more Group only when the Package brings that one, and a Group lies in none' FROM unnest($1) n CROSS JOIN LATERAL jsonb_array_elements(n.links) l
   WHERE l->>'kind' = '7' AND (n.kind = 'Group' OR NOT EXISTS (SELECT 1 FROM own o WHERE o.kind = 'Group' AND o.package = n.package AND o.id::text = l->>'to'))
  UNION ALL SELECT s.package, s.name, 'it is filed where whoever installs may not write' FROM unnest($2) s CROSS JOIN LATERAL jsonb_array_elements(s.gets) l
   WHERE l->>'kind' = '5' AND (l->>'dst')::uuid NOT IN (SELECT o.id FROM unnest($2) o) AND NOT public.core_each_has_one((l->>'dst')::uuid) AND public.core_may('write', (l->>'dst')::uuid) <> 'yes' $$;

-- ---- What was said once

-- Whether each Group has a Collection of its own is settled once something lies in it: that would stay where it is, and be seen by others or by nobody.
CREATE FUNCTION core_is_settled(steps public.core_install_step[]) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.package, s.name, 'something lies in it: whether each Group has its own is settled. Another Collection takes another name' FROM unnest($1) s
   WHERE s.kind = 'Collection' AND s.before IS NOT NULL AND coalesce(s.body->'each' = 'true', false) <> coalesce(s.before->'each' = 'true', false)
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.dst = s.id AND l.kind = 5)
          OR EXISTS (SELECT 1 FROM public.fact b JOIN public.link l ON l.dst = b.node AND l.kind = 5 WHERE b.source = 'core' AND b.body ? 'key' AND b.body->>'key' = 'box:' || s.id)) $$;

-- Nodes that people wrote rely on what a Kind said: a field that goes keeps its name for good, or `turn` says what becomes of it; a relation keeps its way and its
-- end; and a Kind that refuses goes on refusing.
CREATE FUNCTION core_breaks_word(steps public.core_install_step[]) RETURNS TABLE (package text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH s AS MATERIALIZED (SELECT x.package, x.name, x.kind, x.body, x.before, coalesce(x.body#>'{base,reserved_fields}', '[]') AS kept, coalesce(x.before#>'{base,reserved_fields}', '[]') AS had
                            FROM unnest($1) x WHERE x.kind IN ('Kind', 'Type') AND x.act IN ('changed', 'back'))
  SELECT s.package, s.name, format('the field %s goes: name it among the retired ones, or say in turn what becomes of it', f) FROM s CROSS JOIN LATERAL unnest(public.core_form_fields(s.before)) f
   WHERE s.kind = 'Kind' AND f <> ALL (public.core_form_fields(s.body)) AND NOT s.kept ? f AND NOT coalesce(s.body->'turn' ? 'by' OR s.body#>'{turn,rename}' ? f OR s.body#>'{turn,drop}' ? f, false)
  UNION ALL SELECT s.package, s.name, format('the field %s was retired, and stays so', f) FROM s CROSS JOIN LATERAL jsonb_array_elements_text(s.had) f WHERE s.kind = 'Kind' AND NOT s.kept ? f
  UNION ALL SELECT s.package, s.name, format('the relation %s keeps its way and its end, under this name, or under another with this one retired', r.key) FROM s
         CROSS JOIN LATERAL jsonb_each(coalesce(s.before->'relations', '{}')) r CROSS JOIN LATERAL (SELECT coalesce(s.body->'relations', '{}') AS now) x
   WHERE s.kind = 'Type' AND (NOT EXISTS (SELECT 1 FROM jsonb_each(x.now) n WHERE n.value = r.value) OR NOT (x.now ? r.key OR coalesce(s.body->'retired_fields' ? r.key, false)))
  UNION ALL SELECT s.package, s.name, 'it refused what does not fit, and goes on doing so' FROM s WHERE s.kind = 'Kind' AND public.core_form_refuses(s.before) AND NOT public.core_form_refuses(s.body) $$;
