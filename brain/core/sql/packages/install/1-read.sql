-- What came?
--
-- The request says names, and the core works out the ids: a version never says an id, so it can be put in at another Group, and again. How a request looks:
-- shared/contracts/package. Here is asked what the database itself goes by, for the API is not the only one that may send.
SET ROLE core_owner;

-- ---- The Packages

CREATE FUNCTION core_sent_packages(packages jsonb, at_group uuid) RETURNS SETOF public.core_sent_package LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; p public.core_sent_package; earlier jsonb; wrong text := public.core_request_wrong(packages);
BEGIN
  IF wrong IS NOT NULL THEN RAISE EXCEPTION '%', wrong USING ERRCODE = '22023'; END IF;
  FOR r IN SELECT x.place, x.sent, public.core_package_of(x.sent->>'name', at_group) AS setup FROM jsonb_array_elements(packages) WITH ORDINALITY x(sent, place) LOOP
    p := ROW(r.place, r.sent->>'name', r.sent->>'version', NULL, r.sent, r.setup, (SELECT public.core_json(n.body) FROM public.node n WHERE n.id = r.setup),
             EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.setup AND n.ended IS NOT NULL));
    IF p.setup IS NULL AND NOT p.sent ? 'nodes' THEN
      RAISE EXCEPTION '% was never installed at this Group', p.name USING ERRCODE = '23514', CONSTRAINT = 'not_there'; END IF;
    IF NOT p.sent ? 'nodes' THEN p.name := p.before->>'name'; END IF;       -- mill for Mill: from here on it is called as it calls itself
    IF p.sent ? 'back_to' THEN                                             -- the earlier version under a new number
      earlier := public.core_version_of(p.name, p.sent->>'back_to', at_group);
      IF earlier IS NULL THEN RAISE EXCEPTION '% never had the version %', p.name, p.sent->>'back_to' USING ERRCODE = '23514', CONSTRAINT = 'not_there'; END IF;
      p.sent := earlier - '{group,gone}'::text[] || p.sent;
    END IF;
    p.uses := coalesce(p.sent->'uses', '{}');
    p.setup := coalesce(p.setup, public.core_id_of_key(at_group, 'setup:' || lower(p.name)));
    RETURN NEXT p;
  END LOOP;
END$$;

-- The version of each that is in force, or was the last one, as it came: what it linked and gave is known by it.
CREATE FUNCTION core_sent_before(packs public.core_sent_package[], at_group uuid) RETURNS SETOF public.core_sent_package LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE p public.core_sent_package;
BEGIN
  FOR p IN SELECT x.* FROM unnest(packs) x WHERE x.before IS NOT NULL LOOP
    p.sent := public.core_kept_version(p.before->>'name', p.before->>'version', at_group);
    IF p.sent ? 'nodes' THEN RETURN NEXT p; END IF;
  END LOOP;
END$$;

-- What is wrong with the request itself; NULL: nothing.
CREATE FUNCTION core_request_wrong(packages jsonb) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p jsonb; wrong text; version CONSTANT text := '^[0-9]+([.][0-9]+)*$'; most_nodes int := public.core_number('install_nodes_most')::int;
        most_links int := public.core_number('install_links_most')::int;
BEGIN
  IF jsonb_typeof(packages) IS DISTINCT FROM 'array' OR packages = '[]' THEN RETURN 'packages is a list, and not an empty one'; END IF;
  FOR p IN SELECT x FROM jsonb_array_elements(packages) x LOOP
    IF coalesce(p->>'name', '') !~ '^[A-Z][A-Za-z0-9]{0,39}$' THEN RETURN 'a Package has a name of letters and digits'; END IF;
    IF (SELECT count(*) FROM jsonb_array_elements(packages) x WHERE lower(x->>'name') = lower(p->>'name')) > 1 THEN RETURN format('%s stands in the request twice', p->>'name'); END IF;
    CONTINUE WHEN p - 'name' = '{}';                                       -- taken out
    IF coalesce(p->>'version', '') !~ version THEN RETURN format('%s says no version', p->>'name'); END IF;
    IF p ? 'back_to' THEN
      IF public.core_version_contents(p) <> '{}' OR coalesce(p->>'back_to', '') !~ version THEN RETURN format('%s goes back to a version, and says nothing else', p->>'name'); END IF;
      CONTINUE;
    END IF;
    IF (jsonb_typeof(p->'nodes') = 'array' AND jsonb_typeof(p->'uses') = 'object' AND jsonb_typeof(p->'files') = 'object' AND jsonb_typeof(p->'source') = 'object'
        AND jsonb_typeof(p->'rules') = 'array') IS NOT TRUE THEN RETURN format('%s has nodes, uses, files, source and rules', p->>'name'); END IF;
    IF EXISTS (SELECT 1 FROM jsonb_each(p->'uses') u WHERE jsonb_typeof(u.value) <> 'string' OR u.value #>> '{}' !~ '^\^?[0-9]+([.][0-9]+)*$') THEN
      RETURN format('%s: a range is a version, with ^ before it or not', p->>'name'); END IF;
    IF jsonb_array_length(p->'nodes') > most_nodes THEN RETURN format('%s brings more than %s Nodes', p->>'name', most_nodes); END IF;
    SELECT format('%s, %s: %s', p->>'name', n->>'name', w.why) INTO wrong
      FROM jsonb_array_elements(p->'nodes') n CROSS JOIN LATERAL public.core_sent_node_wrong(n, most_links) w(why) WHERE w.why IS NOT NULL LIMIT 1;
    IF FOUND THEN RETURN wrong; END IF;
    SELECT format('%s brings %s twice', p->>'name', n->>'name') INTO wrong FROM jsonb_array_elements(p->'nodes') n GROUP BY n->>'name' HAVING count(*) > 1 LIMIT 1;
    IF FOUND THEN RETURN wrong; END IF;
  END LOOP;
  RETURN NULL;
END$$;

-- The same for one Node. What the core writes about an install itself, and who may come in, no Package brings; nor a Site, for a person says yes to each thing that goes out.
CREATE FUNCTION core_sent_node_wrong(n jsonb, most_links int) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN coalesce(n->>'name', '') !~ '^[a-z][a-z0-9-]*:[^\s|{}]+$' OR length(n->>'name') > 200 THEN 'a name is <sort>:<name>'
    WHEN public.core_is_brains_name(n->>'name') THEN 'such a name is the Brain''s own'
    WHEN jsonb_typeof(n->'body') IS DISTINCT FROM 'object' OR NOT public.core_is_kind_name(n#>>'{body,kind}') THEN 'a body says its Kind'
    WHEN n#>>'{body,kind}' = ANY ('{Setup,Installed,PackageRelease,User,Program,Account,Erased,Grant,Waiting}') THEN 'the Brain writes such a Node itself'
    WHEN n#>>'{body,kind}' = 'Site' THEN 'a person makes a Site, for it shows things to people outside'
    WHEN coalesce(jsonb_typeof(n->'links'), 'array') <> 'array' OR coalesce(jsonb_typeof(n->'rights'), 'array') <> 'array' THEN 'links and rights are lists'
    WHEN jsonb_array_length(coalesce(n->'links', '[]')) > most_links OR jsonb_array_length(coalesce(n->'rights', '[]')) > most_links THEN format('more than %s links or Rights', most_links)
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(n->'links', '[]')) l WHERE coalesce(l->>'to', '') !~ '^@' OR l->>'kind' IS NULL OR (l->>'to' = '@setup' AND l->>'kind' <> 'in'))
      THEN 'a link is {kind, to}, and only `in` leads to @setup'
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(n->'rights', '[]')) r WHERE coalesce(r->>'who', '') !~ '^@(seed|identity):.+$' OR coalesce(r->>'right', '') NOT IN ('see', 'change'))
      THEN 'a Right is {right: see or change, who}, and who is an Identity of the Package'
    WHEN n - '{name,body,links,rights,literal}'::text[] <> '{}' THEN format('a Node says name, body, links, rights and literal, and not %s', (SELECT min(w) FROM jsonb_object_keys(n - '{name,body,links,rights,literal}'::text[]) w)) END $$;

-- ---- The Nodes, and an id for every name

-- First the Nodes of the request get theirs: its own names come before all others. Then the marks of others are looked for at this Group and around it.
CREATE FUNCTION core_sent_nodes(packs public.core_sent_package[], at_group uuid) RETURNS SETOF public.core_sent_node LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE ids jsonb; codes jsonb;
BEGIN
  ids := jsonb_build_object('@broker', public.core_broker_account()) || coalesce((
    SELECT jsonb_object_agg('@seed:' || (r.node->>'name'), coalesce(public.core_brought_at(n.name, at_group), public.core_id_of_key(at_group, n.name)))
      FROM public.core_sent_raw(packs) r CROSS JOIN LATERAL (SELECT public.core_name_with_id(r.node->>'name', at_group) AS name) n), '{}');
  ids := ids || coalesce((SELECT jsonb_object_agg(m.mark, public.core_id_of_mark(m.mark, ids, at_group)) FROM (
      SELECT DISTINCT x.mark FROM public.core_sent_raw(packs) r CROSS JOIN LATERAL public.core_marks_in((r.node - 'name')::text) x(mark)) m WHERE NOT ids ? m.mark), '{}');
  codes := '{"in": 5, "lies_in": 7}' || coalesce((SELECT jsonb_object_agg(l.name, l.code) FROM public.core_link_names() l), '{}')
           || coalesce((SELECT jsonb_object_agg(l.name, l.code::int) FROM public.core_sent_raw(packs) r CROSS JOIN LATERAL public.core_links_named(r.node->'body') l WHERE l.code ~ '^[1-9][0-9]{2}$'), '{}');
  RETURN QUERY
    SELECT r.place, r.package, n.name, (ids->>('@seed:' || (r.node->>'name')))::uuid, r.node#>>'{body,kind}',
           CASE WHEN r.node ? 'literal' THEN r.node->'body' ELSE public.core_with_ids((r.node->'body')::text, ids)::jsonb END,
           (SELECT coalesce(jsonb_agg(jsonb_build_object('kind', codes->(l->>'kind'), 'to', CASE l->>'to' WHEN '@setup' THEN to_jsonb(r.setup) ELSE ids->(l->>'to') END)), '[]')
              FROM jsonb_array_elements(coalesce(r.node->'links', '[]')) l WHERE codes ? (l->>'kind') AND coalesce(ids->>(l->>'to'), CASE l->>'to' WHEN '@setup' THEN '' END) IS NOT NULL),
           (SELECT coalesce(jsonb_agg(jsonb_build_object('kind', public.core_link_of(public.core_right_of(x->>'right')), 'who', ids->(x->>'who'))), '[]')
              FROM jsonb_array_elements(coalesce(r.node->'rights', '[]')) x WHERE ids->>(x->>'who') IS NOT NULL),
           ARRAY(SELECT m.mark FROM public.core_marks_in((CASE WHEN r.node ? 'literal' THEN r.node - '{name,body}'::text[] ELSE r.node - 'name' END)::text) m(mark) WHERE ids->>m.mark IS NULL
                 UNION SELECT 'the link ' || (l->>'kind') FROM jsonb_array_elements(coalesce(r.node->'links', '[]')) l WHERE NOT codes ? (l->>'kind') ORDER BY 1)
      FROM public.core_sent_raw(packs) r CROSS JOIN LATERAL (SELECT public.core_name_with_id(r.node->>'name', at_group) AS name) n
     ORDER BY 1;
END$$;

-- Every Node of the request as it was sent, in its place.
CREATE FUNCTION core_sent_raw(packs public.core_sent_package[]) RETURNS TABLE (place int, package text, setup uuid, node jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (row_number() OVER (ORDER BY p.place, n.at))::int, p.name, p.setup, n.node
    FROM unnest($1) p CROSS JOIN LATERAL jsonb_array_elements(coalesce(p.sent->'nodes', '[]')) WITH ORDINALITY n(node, at) $$;

-- The marks in a text. One ends where a quote, a bracket or a space begins, and a dot or a colon behind it is the sentence's.
CREATE FUNCTION core_marks_in(said text) RETURNS SETOF text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT CASE WHEN m[1] LIKE '@seed:%' THEN rtrim(m[1], '.:') ELSE m[1] END
    FROM regexp_matches($1, '(@seed:[a-z][a-z0-9-]*:[^][\s|{}"''\\<>(),;?#&]+|@identity:automations:[a-z0-9]+|(?<![\w.-])@broker(?![\w.-]))', 'g') m $$;

-- A text with ids in place of its marks. The longest first: one name may begin like another.
CREATE FUNCTION core_with_ids(said text, ids jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE m text;
BEGIN
  FOR m IN SELECT x FROM public.core_marks_in(said) x WHERE ids->>x IS NOT NULL ORDER BY length(x) DESC, x LOOP said := replace(said, m, ids->>m); END LOOP;
  RETURN said;
END$$;

-- The Identity that a Package's Automations act by stands under a name that holds an id: that of `automations:<package>`, which is a name of the Group and no Node.
CREATE FUNCTION core_name_with_id(name text, at_group uuid) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN $1 LIKE '%@seed:automations:%' THEN split_part($1, '@seed:', 1) || public.core_id_of_key($2, split_part($1, '@seed:', 2)) ELSE $1 END $$;

-- Whom a mark means that the request does not bring: the living Node of that name that a Package brought to this Group, else to the nearest one around it, where the caller has
-- to see it. One that somebody made there themselves is not meant. NULL: nobody.
CREATE FUNCTION core_id_of_mark(mark text, ids jsonb, at_group uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE called text := CASE WHEN mark LIKE '@identity:%' THEN 'automation-identity:@seed:' || substr(mark, 11) ELSE substr(mark, 7) END; u record; found_ uuid;
BEGIN
  FOR u IN SELECT w."group" AS id, w.steps FROM public.core_groups_around(ARRAY[at_group]) w ORDER BY w.steps LOOP
    IF u.steps = 0 AND called LIKE 'automations:%' THEN RETURN public.core_id_of_key(u.id, called); END IF;
    IF u.steps = 0 AND ids ? ('@seed:' || called) THEN RETURN (ids->>('@seed:' || called))::uuid; END IF;       -- the Identity that the request brings
    found_ := public.core_brought_at(public.core_name_with_id(called, u.id), u.id);
    IF EXISTS (SELECT 1 FROM public.node n WHERE n.id = found_ AND n.ended IS NULL) AND (u.steps = 0 OR public.core_may_see(found_)) THEN RETURN found_; END IF;
  END LOOP;
  RETURN NULL;
END$$;

-- The Node of this name that a Package brought to this Group, one that was taken away too. Not one that somebody made there by hand under the same name. NULL: none.
CREATE FUNCTION core_brought_at(name text, at_group uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.node FROM (SELECT f.node, f.id FROM public.fact f WHERE f.source = 'core' AND f.body ? 'key' AND f.body->>'key' = $1 AND coalesce(f.body->>'within', f.by::text) = $2::text
                      UNION ALL SELECT public.core_id_of_key($2, $1), NULL) x
   WHERE public.core_package_holding(x.node) IS NOT NULL ORDER BY x.id NULLS LAST LIMIT 1 $$;
