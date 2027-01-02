-- Which earlier versions are kept, so that one can go back?
--
-- Each version that goes in is kept as a Node of its own, under the name `release:<Package>@<version>` in the names of the Group, where it stands too: {"kind":
-- "PackageRelease", "package", "version", "digest", "uses", "rules", "source", "files", "nodes"}. Its Nodes stand there with their names and marks, as they were sent, and with
-- no id. A Setting says how many stay whole beside the one in force; of the older ones the head stays: kind, package, version, digest, "trimmed".
SET ROLE core_owner;

-- * A version as it was sent, for a Keeper of this Group, who also reads those in force from around it: whoever has a Package may read it. `version` NULL: the one in force, here or at the nearest Group around; when there is none, the last one that was here, with `gone`.
-- An earlier one by its number, of this very Group alone. NULL: there never was one. Of one that no install of this Brain put in, but the move of an older one
-- brought, there is only the head: name, version, group, gone.
CREATE FUNCTION core_version_of(package text, version text, at_group uuid) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p record; kept jsonb; said jsonb;
BEGIN
  PERFORM public.core_must_keep(at_group, looks => true);
  SELECT x.body->>'name' AS name, x.body->>'version' AS version, x.at_group, x.gone INTO p FROM public.core_packages_around(at_group) x
   WHERE lower(x.body->>'name') = lower(core_version_of.package) AND (core_version_of.version IS NULL OR x.steps = 0) ORDER BY x.gone, x.steps LIMIT 1;
  IF NOT FOUND THEN RETURN NULL; END IF;
  said := jsonb_build_object('name', p.name, 'version', p.version, 'group', CASE WHEN public.core_sees_all(ARRAY[p.at_group]) THEN p.at_group END, 'gone', p.gone);
  kept := public.core_kept_version(p.name, coalesce(core_version_of.version, p.version), p.at_group);
  IF kept IS NULL THEN RETURN CASE WHEN core_version_of.version IS NULL THEN said END; END IF;
  IF kept ? 'trimmed' THEN
    RAISE EXCEPTION 'of % % only the head is left', p.name, coalesce(core_version_of.version, p.version) USING ERRCODE = '23514', CONSTRAINT = 'not_kept'; END IF;
  RETURN said || jsonb_build_object('version', kept->'version', 'uses', coalesce(kept->'uses', '{}'), 'rules', coalesce(kept->'rules', '[]'), 'source', kept->'source',
                                    'files', kept->'files', 'nodes', kept->'nodes');
END$$;

-- * Keeps the version that goes in, whole; `sent`: the request's word for this Package. How many older ones now keep only their head.
-- Asked by an install alone, which writes by itself.
CREATE FUNCTION core_save_version(sent jsonb, at_group uuid) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE called text := sent->>'name'; whole text; made record; r record; n int := 0;
BEGIN
  whole := (jsonb_build_object('kind', 'PackageRelease', 'package', called, 'version', sent->'version', 'digest', public.core_version_digest(sent))
            || public.core_version_contents(sent))::text;
  SELECT * INTO made FROM public.core_make_in('release:' || called || '@' || (sent->>'version'), whole, at_group);
  IF NOT made.created THEN UPDATE public.node v SET body = whole, rev = v.rev + 1 WHERE v.id = made.id AND v.body <> whole; END IF;        -- it was here, and only its head was left
  FOR r IN SELECT v.id, v.rev, public.core_json(v.body) AS body FROM public.node v
            WHERE v.kind = 'PackageRelease' AND v.id <> made.id AND public.core_json(v.body)->>'package' = called
              AND v.id = public.core_id_of_key(at_group, 'release:' || called || '@' || (public.core_json(v.body)->>'version')) ORDER BY v.seq DESC
            OFFSET public.core_number('package_versions_kept')::int LOOP
    CONTINUE WHEN r.body ? 'trimmed';
    UPDATE public.node v SET body = ((SELECT jsonb_object_agg(k, r.body->k) FROM unnest('{kind,package,version,digest}'::text[]) k) || '{"trimmed": true}')::text, rev = r.rev + 1 WHERE v.id = r.id;
    UPDATE public.fact f SET before = NULL WHERE f.node = r.id AND f.before IS NOT NULL;      -- the guard of Facts lets it, for a version that keeps its head
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;

-- ---- What the install asks too

CREATE FUNCTION core_kept_version(package text, version text, at_group uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_json(n.body) FROM public.node n WHERE n.id = public.core_id_of_key($3, 'release:' || $1 || '@' || $2) AND n.kind = 'PackageRelease' $$;

-- What the request's word for a Package says beside which version it is.
CREATE FUNCTION core_version_contents(sent jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT sent - '{name,version,back_to}'::text[] $$;

-- The same version with other contents has another one. Where it came from does not count.
CREATE FUNCTION core_version_digest(sent jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT encode(sha256(convert_to((sent - '{source,back_to}'::text[])::text, 'UTF8')), 'hex') $$;

-- A version as numbers, so that 1.10 comes after 1.9, and 1.0 is 1.
CREATE FUNCTION core_version_number(version text) RETURNS numeric[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT string_to_array(regexp_replace($1, '([.]0+)+$', ''), '.')::numeric[] $$;

-- Whether it lies in a range: ^1.2 is 1.2 and later below 2, ^0.3.1 is 0.3.1 and later below 0.4; without the ^ that version only.
CREATE FUNCTION core_version_in(version text, range text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH n AS (SELECT public.core_version_number($1) AS v, public.core_version_number(ltrim($2, '^')) AS low, string_to_array(ltrim($2, '^'), '.')::numeric[] AS said),
       first AS (SELECT coalesce((SELECT min(i) FROM generate_subscripts(n.said, 1) i WHERE n.said[i] > 0), cardinality(n.said)) AS at FROM n)       -- the number that may not move
  SELECT coalesce(CASE WHEN left($2, 1) <> '^' THEN n.v = n.low
                       ELSE n.v >= n.low AND NOT EXISTS (SELECT 1 FROM generate_series(1, first.at) i WHERE coalesce(n.v[i], 0) <> coalesce(n.low[i], 0)) END, false) FROM n, first $$;
