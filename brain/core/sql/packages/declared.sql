-- What does a Package tell the core?
--
-- A declaration is a Node {"kind": "GlobalDeclaration", "key", "value"} filed in a Package that is installed at "all". Nothing is copied: the Node is what holds, and it
-- ends and comes back with its Package. One key has one Package. The core names no Package and reads no Node that a Package wrote at a fixed name; it reads these.
-- What each value must look like stands here too, and an install asks it (install/3-check-package.sql).
SET ROLE core_owner;

-- A plain name of a host: small letters, at least two parts, and no scheme, port or path.
CREATE FUNCTION core_is_host(name text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce($1 ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length($1) <= 253, false) $$;

-- Whether the Brain reads this key. An install refuses any other.
CREATE FUNCTION core_declared_key(key text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN key IN ('web.shell', 'account.first_grant', 'meeting.hosts') THEN true
    WHEN key LIKE 'web.host:%' THEN public.core_is_host(substr(key, 10))
    WHEN key ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN key ~ '^account[.]grant:[a-z0-9][a-z0-9_.-]{0,63}$' THEN true            -- a name as a Connection has one
    WHEN key ~ '^(waiting|work):[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN key IN ('erase.keep:Grant', 'erase.keep:Connection', 'erase.keep:Credential') THEN false       -- those are the person's, and go with them
    WHEN key ~ '^(decided|erase[.]keep):' THEN public.core_is_kind_name(split_part(key, ':', 2)) AND key NOT LIKE '%:%:%'
    ELSE false END $$;

-- Those in force. No SET: so it becomes part of the question that asks, and one key is found by its index.
CREATE FUNCTION core_declared() RETURNS TABLE (key text, package uuid, name text, value jsonb) LANGUAGE sql STABLE AS $$
  SELECT public.core_json(n.body)->>'key', p.package, p.said->>'name', public.core_json(n.body)->'value' FROM public.node n JOIN public.core_in_packages() p ON p.node = n.id
   WHERE n.kind = 'GlobalDeclaration' AND n.ended IS NULL AND NOT p.gone AND p.at_group = public.core_all_group() AND public.core_declared_key(public.core_json(n.body)->>'key') $$;

-- * Every declaration in force, by key. Nothing in it is private.
CREATE FUNCTION core_declarations() RETURNS TABLE (key text, package uuid, name text, value jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, d.package, d.name, d.value FROM public.core_declared() d ORDER BY d.key $$;

-- * The text of a file that a Package at «all» brings for everybody, who are not signed in too: what `web.shell` names, and `web.host` for a name of its own. It is a part of
-- the Package, so no Right is asked; and only while it is the text that was installed. NULL: every other Node, whatever it is.
CREATE FUNCTION core_page_file(node uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.body FROM public.node n JOIN public.core_in_packages() p ON p.node = n.id AND p.owned AND NOT p.gone AND p.at_group = public.core_all_group()
   WHERE n.id = $1 AND n.kind = 'File' AND n.ended IS NULL AND EXISTS (
     SELECT 1 FROM public.core_declared() d CROSS JOIN LATERAL jsonb_each_text(CASE WHEN d.key = 'web.shell' THEN d.value WHEN d.key LIKE 'web.host:%' THEN d.value->'paths' END) a
      WHERE d.package = p.package AND a.value = $1::text) $$;

-- What is wrong with a declaration. Only its form, and that every Node it names is its own Package's: whoever reads it checks each field again.
CREATE FUNCTION core_declaration_wrong(called text, says jsonb, own text[]) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sort text := split_part(called, ':', 1); form text; ok boolean; named text[];
BEGIN
  IF called IS NULL OR public.core_declared_key(called) IS NOT TRUE THEN RETURN format('%s is no key that the Brain reads', coalesce(called, 'nothing')); END IF;
  CASE sort                             -- how the value looks, whether it does, and which Nodes it names
    WHEN 'web.shell' THEN form := '{address: Node}'; ok := public.core_is_addresses(says);
      IF ok THEN named := ARRAY(SELECT e.value FROM jsonb_each_text(says) e); END IF;
    WHEN 'web.host' THEN form := '{paths: {address: Node}}'; ok := jsonb_typeof(says) = 'object' AND public.core_is_addresses(says->'paths') AND says - 'paths' = '{}';
      IF ok THEN named := ARRAY(SELECT e.value FROM jsonb_each_text(says->'paths') e); END IF;
      IF EXISTS (SELECT 1 FROM jsonb_array_elements_text(public.core_setting('own_hosts')) o WHERE split_part(called, ':', 2) = o OR split_part(called, ':', 2) LIKE '%.' || o) THEN
        RETURN format('the Brain itself answers at %s', split_part(called, ':', 2)); END IF;
    WHEN 'account.new' THEN form := '{body, in: [Collection]}, and in may be left out';
      ok := jsonb_typeof(says->'body') = 'object' AND says - '{body,in}'::text[] = '{}' AND jsonb_typeof(coalesce(says->'in', '[]')) = 'array';
      IF ok THEN named := ARRAY(SELECT jsonb_array_elements_text(coalesce(says->'in', '[]'))); END IF;
    WHEN 'account.first_grant', 'account.grant' THEN form := 'as api/connections says'; ok := jsonb_typeof(says) = 'object';
      named := ARRAY[says->>'automation', CASE WHEN sort = 'account.first_grant' THEN says->>'writers' END];
    WHEN 'meeting.hosts' THEN form := 'a list of names of hosts, such as meet.example, with nothing before or after';
      ok := jsonb_typeof(says) = 'array' AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(says) = 'array' THEN says END) h
                                                          WHERE jsonb_typeof(h.value) <> 'string' OR NOT public.core_is_host(h.value #>> '{}'));
    WHEN 'erase.keep', 'decided' THEN form := 'true'; ok := says = 'true';
    WHEN 'waiting' THEN form := '{kind, where, title, show, most}';
      ok := jsonb_typeof(says->'kind') = 'string' AND jsonb_typeof(says->'where') = 'object' AND says - '{title,kind,where,show,most}'::text[] = '{}';
    WHEN 'work' THEN form := 'as shared/contracts/jobs says';           -- and no model without a limit of money
      ok := jsonb_typeof(says->'kind') = 'string' AND says ?& '{kind,waits,asked,title,how,about,tools}' AND says->'waits' ?& '{field,value,ends}'
            AND says->'asked' ?& '{field,kind}' AND (NOT says ? 'said' OR says->'said' ?& '{kind,asked,allowed}') AND (says ? 'most_cents' OR NOT says ? 'model');
  END CASE;
  IF ok IS NOT TRUE THEN RETURN format('the value of %s is %s', called, form); END IF;
  IF NOT coalesce(array_remove(named, NULL), '{}') <@ own THEN RETURN format('%s names something the Package does not bring', called); END IF;
  RETURN NULL;
END$$;

-- {address: Node}, each address from "/" on.
CREATE FUNCTION core_is_addresses(value jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_typeof($1) = 'object' AND NOT EXISTS (SELECT 1 FROM jsonb_each(CASE WHEN jsonb_typeof($1) = 'object' THEN $1 END) e
                                                               WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/' OR length(e.key) > 256), false) $$;

-- ---- The names of links

-- The code and the name that a Node gives a link: {"kind": "LinkKind", "code", "name"}. Any other Node: none.
CREATE FUNCTION core_links_named(body jsonb) RETURNS TABLE (code text, name text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT $1->>'code', $1->>'name' WHERE $1->>'kind' = 'LinkKind' $$;

-- * The names of links in force for "all". Of two for one code the Package that was first holds. None for a link of the core.
CREATE FUNCTION core_link_names() RETURNS TABLE (code int, name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (x.code) x.code, x.name FROM (
    SELECT CASE WHEN public.core_is_package_link(l.code) THEN l.code::int END AS code, l.name, p.since, n.id
      FROM public.node n JOIN public.core_in_packages() p ON p.node = n.id CROSS JOIN LATERAL public.core_links_named(public.core_json(n.body)) l
     WHERE n.kind = 'LinkKind' AND n.ended IS NULL AND NOT p.gone AND p.at_group = public.core_all_group()) x
   WHERE x.code IS NOT NULL AND x.name ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$' ORDER BY x.code, x.since, x.id $$;

-- What is wrong with such a Node; NULL: nothing. One called as a link of the core would stand for it in this very install: what the Package files by `in` would lie
-- nowhere. The names of the core's own: `link_kind` of shared/contracts/package.
CREATE FUNCTION core_link_wrong(link jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN NOT public.core_is_package_link($1->>'code') OR coalesce($1->>'name', '') !~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'
                THEN format('a link has a number from 100 to 999, but 110, and a name of letters: %s, %s', $1->>'code', $1->>'name')
              WHEN $1->>'name' = ANY ('{see,change,keep,in,lies_in,owned_by,shown_in,installed,at_most_nothing,at_most_see,at_most_change}') THEN format('the link %s is the Brain''s own', $1->>'name') END $$;     -- as in core/api/language/links.py#OF_THE_BRAIN

-- Is this a link that another Package has than the one that brought the Kind. Such a link tells of the Node what its own Package knows, as which job wrote it or what it is about,
-- and changes nothing of it: so the Tools of the Kind do not stand before it. One of the core, or of nobody, is none.
CREATE FUNCTION core_link_of_another(code smallint, package uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_is_package_link($1::text) AND EXISTS (
    SELECT 1 FROM public.core_in_packages() p JOIN public.node n ON n.id = p.node AND n.kind = 'LinkKind' AND n.ended IS NULL
     WHERE p.at_group = public.core_all_group() AND p.package <> $2 AND public.core_json(n.body)->>'code' = $1::text) $$;
