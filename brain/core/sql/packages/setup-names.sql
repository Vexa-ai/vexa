-- What every Setup lists, kept by name in setup_name, for the release checks (packages/release/checks.sql) that ask who ever listed a
-- name, an identity or a group.
SET ROLE core_owner;

-- The kinds and tools a setup names, in every shape a setup may have.
CREATE FUNCTION core_release_setup_names(b jsonb) RETURNS TABLE (sort text, name text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.sort, z.v FROM (VALUES ('Kind', b->'kinds'), ('Kind', b#>'{declares,kinds}'), ('tool', b->'tools'), ('tool', b#>'{declares,tools}')) s(sort, v)
    CROSS JOIN LATERAL (
      SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(s.v) = 'object' THEN s.v ELSE '{}' END)
      UNION SELECT CASE jsonb_typeof(e) WHEN 'string' THEN e #>> '{}' WHEN 'object' THEN coalesce(e->>'kind', e->>'name') END
              FROM jsonb_array_elements(CASE WHEN jsonb_typeof(s.v) = 'array' THEN s.v ELSE '[]' END) e) z(v)
   WHERE z.v IS NOT NULL $$;

-- ---- What every Setup lists, kept by name
-- Two checks below ask who ever listed a name, an identity or a group: among all Setups there are, ended ones and those never landed too. A
-- brain keeps every one, so the answer is looked up by the name and no Setup's text is opened. A row stands as long as its Setup's text says
-- it: written, changed and removed with the Setup's head (node_now, records/life.sql), which knows a Setup however its text is written. Each Setup
-- also has one row of sort 'setup', with no name: its names are here.
CREATE TABLE setup_name (
  setup   uuid NOT NULL,
  package text,                         -- the name the Setup gives itself
  sort    text NOT NULL CHECK (sort IN ('setup', 'Kind', 'tool', 'owns', 'holds')),
  name    text NOT NULL,
  mark    uuid NOT NULL GENERATED ALWAYS AS (md5(name)::uuid) STORED,   -- the index holds this: a name may be longer than an index takes
  PRIMARY KEY (setup, sort, mark)
);
CREATE INDEX setup_name_at ON setup_name (sort, mark);
REVOKE ALL ON setup_name FROM PUBLIC;
ALTER TABLE setup_name ENABLE ROW LEVEL SECURITY;      -- no policy: only the owner's functions read it

-- The rows the text of a Setup says. owns and holds are asked for with ?|: the strings of a list, the keys of an object, or a string alone.
CREATE FUNCTION core_setup_name_rows(b jsonb) RETURNS TABLE (package text, sort text, name text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT b->>'name', x.sort, x.name FROM (
    SELECT 'setup' AS sort, '' AS name
    UNION SELECT s.sort, s.name FROM public.core_release_setup_names(b) s
    UNION SELECT s.sort, z.v FROM (VALUES ('owns', b->'owns'), ('holds', b->'holds')) s(sort, v) CROSS JOIN LATERAL (
      SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(s.v) = 'object' THEN s.v ELSE '{}' END)
      UNION SELECT e #>> '{}' FROM jsonb_array_elements(CASE jsonb_typeof(s.v) WHEN 'array' THEN s.v WHEN 'string' THEN jsonb_build_array(s.v) ELSE '[]' END) e
             WHERE jsonb_typeof(e) = 'string') z(v)) x $$;

CREATE FUNCTION setup_name_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN DELETE FROM public.setup_name s WHERE s.setup = OLD.node; END IF;
  IF TG_OP <> 'DELETE' THEN
    INSERT INTO public.setup_name (setup, package, sort, name)
      SELECT n.id, r.* FROM public.node n, public.core_setup_name_rows(public.b2_json(n.body)) r WHERE n.id = NEW.node AND NEW.kind = 'Setup'
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER setup_name_made AFTER INSERT ON node_now FOR EACH ROW WHEN (NEW.kind = 'Setup') EXECUTE FUNCTION setup_name_keep();
-- only when the body was written again (its edit count or time) or the kind changed; a day of use or a pin leaves the names as they are
CREATE TRIGGER setup_name_moved AFTER UPDATE ON node_now FOR EACH ROW
  WHEN ((NEW.kind = 'Setup' OR OLD.kind = 'Setup')
        AND (OLD.kind IS DISTINCT FROM NEW.kind OR OLD.edits IS DISTINCT FROM NEW.edits OR OLD.at IS DISTINCT FROM NEW.at))
  EXECUTE FUNCTION setup_name_keep();
CREATE TRIGGER setup_name_gone AFTER DELETE ON node_now FOR EACH ROW WHEN (OLD.kind = 'Setup') EXECUTE FUNCTION setup_name_keep();

-- ---- Made again from the truth (operating/made.sql): the rows every Setup's text says.
CREATE FUNCTION core_setup_name_rebuilt() RETURNS TABLE (setup uuid, package text, sort text, name text) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, r.* FROM public.node_now h JOIN public.node n ON n.id = h.node, public.core_setup_name_rows(public.b2_json(n.body)) r
   WHERE h.kind = 'Setup' $$;
-- How many rows differ: missing, of no Setup, or naming another package.
CREATE FUNCTION core_setup_name_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_setup_name_rebuilt() r
    FULL JOIN public.setup_name s ON (s.setup, s.sort, s.name) = (r.setup, r.sort, r.name)
   WHERE s.setup IS NULL OR r.setup IS NULL OR s.package IS DISTINCT FROM r.package $$;
-- Made again from the Setups, 500 at a time by their ids to bound memory. It runs only from core_made_rebuild with the door shut, so it
-- takes no lock. Rows of what is no Setup any more go last.
CREATE FUNCTION core_setup_name_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint := 0; n bigint; after uuid := '00000000-0000-0000-0000-000000000000'; ids uuid[];
BEGIN
  LOOP
    ids := ARRAY(SELECT h.node FROM public.node_now h WHERE h.kind = 'Setup' AND h.node > after ORDER BY h.node LIMIT 500);
    EXIT WHEN cardinality(ids) = 0;
    DELETE FROM public.setup_name s WHERE s.setup = ANY (ids);
    INSERT INTO public.setup_name (setup, package, sort, name)
      SELECT DISTINCT x.id, r.* FROM public.node x, public.core_setup_name_rows(public.b2_json(x.body)) r WHERE x.id = ANY (ids);
    GET DIAGNOSTICS n = ROW_COUNT;
    c := c + n; after := ids[cardinality(ids)];
  END LOOP;
  DELETE FROM public.setup_name s WHERE NOT EXISTS (SELECT 1 FROM public.node_now h WHERE h.node = s.setup AND h.kind = 'Setup');
  RETURN c;
END$$;
