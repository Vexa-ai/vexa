-- What is in force for a Group? The one place that is asked.
--
-- A Package is installed at a Group, and what is filed in it holds there and in every Group inside, a closed one too, and nowhere else. A Group that goes out of the one
-- around it keeps what is installed at itself, and loses what held from there. Of a Package that was taken away the Node has ended; it stays, and comes back in it.
--
-- Whose a Node is, the Package says itself: "owns" lists what only an install changes.
SET ROLE core_owner;

-- ---- What others call

-- * The Packages of a Group: its own first, then those from around it, the nearest first. One that was taken away is told at this very Group alone.
-- Whoever is in the Group is told too, though few of them see the Group itself; and the Brain by itself, for what it does for whoever is not signed in. `at_group` is NULL
-- when a Package comes from a Group the caller is not in: they have the Package, and do not learn of the Group.
CREATE FUNCTION core_packages_at(here uuid) RETURNS TABLE (package uuid, name text, version text, at_group uuid, since bigint, gone boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_group_is_named(here) THEN RETURN; END IF;
  RETURN QUERY SELECT p.id, p.body->>'name', p.body->>'version', CASE WHEN public.core_group_is_named(p.at_group) THEN p.at_group END, p.since, p.gone
    FROM public.core_packages_around(here) p ORDER BY p.steps, p.body->>'name';
END$$;

-- * The Package installed at this very Group, one that was taken away too. NULL: never.
CREATE FUNCTION core_package_of(name text, at_group uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (SELECT p.id FROM public.core_installed() p WHERE p.at_group = core_package_of.at_group AND lower(p.body->>'name') = lower(core_package_of.name) ORDER BY p.gone, p.since LIMIT 1);
END$$;

-- * The Tools of every Package installed at a Group the caller is in, only those they see, and none of a Package that may do nothing where it is installed.
-- `package_by_keeper`: it is installed at «all», where only a Keeper of «all» installs. A Package that another Group installed is not trusted. `tool_by_keeper`: and the text
-- is the one that was installed.
-- Decides nothing: core_has and core_access say which, and core_install_counts whether it is the word of a Keeper.
CREATE FUNCTION core_tools_for(caller uuid)
RETURNS TABLE (tool uuid, rev int, body text, package uuid, package_name text, at_group uuid, since bigint, tool_by_keeper boolean, package_by_keeper boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  IF caller IS DISTINCT FROM public.core_caller() THEN PERFORM public.core_refuse(NULL); END IF;             -- each asks for their own
  RETURN QUERY
    WITH their AS MATERIALIZED (SELECT i.* FROM public.core_installed() i
                                 WHERE NOT i.gone AND i.at_group IN (SELECT g."group" FROM public.core_groups_of(public.core_person()) g) AND public.core_has(caller, 'see', i.at_group, package => i.id)),
      t AS MATERIALIZED (SELECT p.node AS id, p.package, i.at_group, i.since, i.body->>'name' AS package_name, i.body->'owns' ? p.node::text AS owned
                           FROM their i JOIN public.core_in_packages() p ON p.package = i.id
                          WHERE (p.node IN (SELECT n.id FROM public.node n WHERE n.kind = 'Tool' AND n.ended IS NULL)) IS TRUE),       -- IS TRUE: a hash of the Tools, never a join
      seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT t.id FROM t)) a)
    SELECT n.id, n.rev, n.body, t.package, t.package_name, t.at_group, t.since, t.owned AND public.core_install_counts(t.at_group), public.core_install_counts(t.at_group)
      FROM t JOIN public.node n ON n.id = t.id WHERE t.id IN (SELECT seen.id FROM seen) ORDER BY t.since, n.id;
END$$;

-- * The Connections that the Packages installed at «all» bring, only those the caller sees. The Broker goes out through no other: it is not told of one that somebody merely
-- let it see.
CREATE FUNCTION core_connections() RETURNS TABLE (connection uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT seen.id FROM public.core_access(ARRAY(
      SELECT p.node FROM public.core_in_packages() p JOIN public.node n ON n.id = p.node AND n.kind = 'Connection' AND n.ended IS NULL
       WHERE p.owned AND NOT p.gone AND public.core_install_counts(p.at_group))) seen ORDER BY 1 $$;

-- * Those of these Nodes that a Package brought and still holds. The caller need not see the Package.
CREATE FUNCTION core_brought(nodes uuid[]) RETURNS TABLE (node uuid, package uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN QUERY SELECT x.id, p.id FROM (SELECT DISTINCT unnest(nodes) AS id) x CROSS JOIN LATERAL (SELECT public.core_package_holding(x.id) AS id) h
    JOIN public.node p ON p.id = h.id AND p.ended IS NULL;
END$$;

-- * Whether a change in this stretch, `after` not in it, may have moved which Tools, Automations or Kinds are in force, or who gets them. An end that is not known:
-- true, look again.
CREATE FUNCTION core_moved(after bigint, upto bigint) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE kinds CONSTANT text[] := '{Tool,Setup,Collection,Group,Kind,Automation,Identity,GlobalDeclaration,LinkKind}';
BEGIN
  PERFORM public.core_must_be('worker');
  IF after IS NULL OR upto IS NULL THEN RETURN true; END IF;
  RETURN (
  WITH f AS MATERIALIZED (
    SELECT f.node, f.source, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side, public.core_json(f.before)->>'kind' AS was
      FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.fact WHERE c.number > after AND c.number <= upto AND f.source IN ('core', 'setting', 'switch'))
  SELECT EXISTS (SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
                  WHERE f.source <> 'core' OR CASE WHEN f.side IS NOT NULL THEN public.core_means(f.k::smallint) IS NOT NULL ELSE false END      -- a Right, a limit, where a Node lies, an install
                     OR (f.op IN ('node.edit', 'node.end', 'node.unend') AND (n.kind = ANY (kinds) OR f.was = ANY (kinds)))
                     OR (f.k = '5' AND f.side = 'src' AND n.kind = ANY (kinds))));                                     -- filed in a Package
END$$;

-- ---- What holds, and what is filed in a Package

-- The Packages that hold in this Group, with the way to each: `steps` 0 is the Group itself. Of those that were taken away only its own.
CREATE FUNCTION core_packages_around(here uuid) RETURNS TABLE (id uuid, body jsonb, at_group uuid, since bigint, gone boolean, steps int) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.*, w.steps FROM public.core_groups_around(ARRAY[$1]) w JOIN public.core_installed() p ON p.at_group = w."group" WHERE NOT p.gone OR w.steps = 0 $$;

-- Every Node that is filed in a Package, and the Package as it says itself. `owned`: only an install changes its text. In SQL and with no SET, as core_installed is: so it
-- becomes part of the question that asks.
CREATE FUNCTION core_in_packages() RETURNS TABLE (node uuid, package uuid, said jsonb, at_group uuid, since bigint, gone boolean, owned boolean) LANGUAGE sql STABLE AS $$
  SELECT f.src, p.id, p.body, p.at_group, p.since, p.gone, p.body->'owns' ? f.src::text FROM public.core_installed() p JOIN public.link f ON f.dst = p.id AND f.kind = 5 $$;

-- The Brain's own Kinds, the list of shared/contracts/api/kinds.json. By some of them it is decided what runs and who gets in. They need no Package to
-- describe them, and an install refuses one that tries (install/3-check-package.sql).
CREATE FUNCTION core_kinds_of_core() RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{Kind,Type,Contribution,File,Setup,Installed,PackageRelease,GlobalDeclaration,LinkKind,NodeFact,Setting,Tool,Automation,Mapping,Connection,Grant,Waiting,Collection,Group,Account,User,Identity,Program,Erased,Site}'::text[] $$;
