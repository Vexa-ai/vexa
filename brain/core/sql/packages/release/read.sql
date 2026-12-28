-- A request to put releases in force, read once: each record with its id, its text as it will be written and its links, every name in them
-- replaced by the id of the record it stands for.
--
-- A name is a key where an id belongs, because whoever writes a release does not know the ids of a brain:
--   @seed:<key>  @seed{<key>}      the record at a key of the caller's
--   @space{<group key>|<key>}      the record at a key in a group's names
--   @identity:<key>                the identity that the automations at this key run as
--   @broker                        the identity of this brain's connections, as the access rules know it (core_rule_connections); as a holder only
SET ROLE core_owner;

CREATE TYPE core_release_record AS (
  rel    int,        -- which release of the request, from 1
  o      int,        -- its place in the release, from 1
  sent   text,       -- the key as it was sent
  key    text,       -- the key with its names replaced
  space  uuid,       -- the group in whose names the key stands; NULL: the caller's
  id     uuid,
  said   text,       -- the body, letter by letter as it is written
  body   jsonb,
  links  jsonb,      -- [{"kind": number, "dst": id}]
  grants jsonb,      -- [{"kind": 2 or 3, "holder": id}]
  names  jsonb,      -- {name: id, or null when this brain has no such thing} of every name it uses
  once   boolean,    -- written by the first install only: people edit it afterwards
  owns   text[],     -- with once: the fields a later release still moves
  closed jsonb       -- {holder id: [member ids]}: nobody else may read it
);

-- A request holds the texts of every package, megabytes: each release is taken out of it once, and the rest passes on as it is.
CREATE TYPE core_release_part AS (rel int, recs core_release_record[]);

-- ---- Names
CREATE FUNCTION core_release_pattern() RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT '(@space[{]([^|}]+)[|]([^}]+)[}]|@seed[{]([^}]+)[}]|@seed:([A-Za-z0-9_:/.-]+)|@identity:([A-Za-z0-9_:/.-]+))' $$;

-- The names in a text, the longest first: a name is replaced before a shorter one that it starts with. A text can be a whole file, and most hold
-- no name: the pattern is asked only where one can be.
CREATE FUNCTION core_release_names(t text) RETURNS SETOF text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT m FROM (SELECT DISTINCT m FROM regexp_matches(t, public.core_release_pattern(), 'g') m
                   WHERE position('@seed' IN t) > 0 OR position('@space{' IN t) > 0 OR position('@identity:' IN t) > 0) x ORDER BY length(m[1]) DESC, m[1]
$$;

-- A key as it stands inside JSON text, read as JSON reads it.
CREATE FUNCTION core_release_unquoted(t text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN position(chr(92) IN t) = 0 THEN t ELSE ('"' || t || '"')::jsonb #>> '{}' END $$;

-- The id a key names, in a group's names (its key, or its id) or the caller's own. A key may hold names itself.
-- mine: the keys the request itself writes. A name inside a key is looked for as core_release_name says.
CREATE FUNCTION core_release_at(me uuid, k text, grp text, mine text[] DEFAULT '{}') RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text := k; m text[];
BEGIN
  IF k IS NULL THEN RETURN NULL; END IF;
  IF grp IS NULL AND k = '@broker' THEN RETURN public.core_rule_connections(); END IF;
  IF grp IS NULL AND k LIKE '@identity:%' THEN
    RETURN public.core_apply_id(me, NULL, 'automation-identity:' || public.core_release_at(me, substr(k, 11), NULL, mine));
  END IF;
  FOR m IN SELECT * FROM public.core_release_names(t) LOOP t := replace(t, m[1], public.core_release_name(me, m, mine)::text); END LOOP;
  IF length(t) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters: %', left(t, 80) USING ERRCODE = '22023'; END IF;
  RETURN public.core_apply_id(me, CASE WHEN pg_input_is_valid(grp, 'uuid') THEN grp::uuid ELSE public.core_release_at(me, grp, NULL, mine) END, t);
END$$;

-- The record a key leads to: the one this request writes; else the one that stands at this place; else the one at the nearest place above; else, for
-- whoever says that nobody declares it, the id it would have here.
CREATE FUNCTION core_release_find(me uuid, k text, mine text[]) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE here uuid := public.core_release_at(me, k, NULL, mine); at uuid := public.core_place_now(); up uuid;
BEGIN
  IF k LIKE '@%' OR k = ANY (mine) OR at = '00000000-0000-0000-0000-000000000001' OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = here) THEN RETURN here; END IF;
  SELECT x.id INTO up FROM (SELECT u.far, public.core_release_at(public.core_keeper(u.place), k, NULL, mine) AS id FROM public.core_places_up(at) u
                             WHERE u.far > 0 AND public.core_keeper(u.place) IS NOT NULL) x
   WHERE EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id) AND public.core_ended_at(x.id) IS NULL AND public.core_may_see(x.id) ORDER BY x.far LIMIT 1;
  RETURN coalesce(up, here);
END$$;

-- The id one name of core_release_names stands for.
CREATE FUNCTION core_release_name(me uuid, m text[], mine text[] DEFAULT '{}') RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN m[2] IS NOT NULL THEN public.core_release_at(me, public.core_release_unquoted(m[3]), public.core_release_unquoted(m[2]), mine)
              WHEN m[6] IS NOT NULL THEN public.core_release_at(me, '@identity:' || m[6], NULL, mine)
              ELSE public.core_release_find(me, coalesce(public.core_release_unquoted(m[4]), m[5]), mine) END
$$;

-- A text with an id wherever a name stood; its names, the longest first; ids: {name: id}.
CREATE FUNCTION core_release_put(t text, names text[], ids jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
DECLARE m text;
BEGIN
  FOREACH m IN ARRAY names LOOP t := replace(t, m, ids->>m); END LOOP;
  RETURN t;
END$$;

-- ---- One end of a link
CREATE FUNCTION core_release_kind(k text, held boolean) RETURNS smallint LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int := CASE k WHEN 'member' THEN 1 WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'same-as' THEN 4 WHEN 'in' THEN 5 WHEN 'owned_by' THEN 6
                        WHEN 'keeps' THEN 7 ELSE CASE WHEN k ~ '^[0-9]{1,5}$' THEN k::int END END;
BEGIN
  IF n IS NULL THEN SELECT l.code INTO n FROM public.core_link_names() l WHERE l.name = k; END IF;
  IF n IS NULL OR NOT (n BETWEEN 1 AND 7 OR n BETWEEN 100 AND 32767) THEN RAISE EXCEPTION 'no link is called %', coalesce(k, 'nothing') USING ERRCODE = '22023'; END IF;
  IF held AND n NOT IN (2, 3) THEN RAISE EXCEPTION 'a grant is see or change' USING ERRCODE = '22023'; END IF;
  IF NOT held AND n IN (2, 3) THEN RAISE EXCEPTION 'see and change go in grants, by their holder' USING ERRCODE = '22023'; END IF;
  IF n = 110 THEN RAISE EXCEPTION 'what is in force is not a link of a release' USING ERRCODE = '22023'; END IF;
  RETURN n;
END$$;

-- The links or the grants of one record: [{"kind", "at": id, "name"}]; fld is dst or holder. A right for the operators is, at a group, its keeper's:
-- the operators of the brain get nothing at a place that is not theirs.
CREATE FUNCTION core_release_ends(me uuid, list json, fld text, mine text[] DEFAULT '{}') RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE x jsonb; out jsonb := '[]'; at uuid; nm text;
BEGIN
  IF list IS NULL OR json_typeof(list) = 'null' THEN RETURN out; END IF;
  IF json_typeof(list) <> 'array' OR json_array_length(list) > 200 THEN
    RAISE EXCEPTION 'links and grants are lists of at most 200' USING ERRCODE = '22023';
  END IF;
  FOR x IN SELECT e::jsonb FROM json_array_elements(list) e LOOP
    IF jsonb_typeof(x) <> 'object' OR (x->>fld IS NULL) = (x->>(fld || '_key') IS NULL) OR (x->>fld IS NOT NULL AND x->>(fld || '_space') IS NOT NULL)
       OR (x->>fld IS NOT NULL AND NOT pg_input_is_valid(x->>fld, 'uuid')) THEN
      RAISE EXCEPTION 'a link names its other end by %, an id, or by %_key and %_space', fld, fld, fld USING ERRCODE = '22023';
    END IF;
    nm := coalesce(x->>fld, x->>(fld || '_key'));
    at := CASE WHEN x->>fld IS NOT NULL THEN (x->>fld)::uuid
               WHEN fld = 'holder' AND nm = 'operator:group' AND x->>'holder_space' IS NULL AND public.core_place_now() <> '00000000-0000-0000-0000-000000000001' THEN me
               WHEN x->>(fld || '_space') IS NULL THEN public.core_release_find(me, nm, mine)
               ELSE public.core_release_at(me, nm, x->>(fld || '_space'), mine) END;
    IF fld = 'holder' AND at = '00000000-0000-0000-0000-000000000001' THEN at := public.core_place_now(); END IF;   -- everyone, where the release is put in force
    out := out || jsonb_build_object('kind', public.core_release_kind(x->>'kind', fld = 'holder'), 'at', at, 'name', nm);
  END LOOP;
  RETURN out;
END$$;

-- ---- The whole request
-- The list of releases, or why it is not one.
CREATE FUNCTION core_release_shape(releases json) RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE r json; x json; bad text;
BEGIN
  IF json_typeof(releases) IS DISTINCT FROM 'array' OR json_array_length(releases) < 1 THEN
    RAISE EXCEPTION 'releases is a list of at least one' USING ERRCODE = '22023';
  END IF;
  FOR r IN SELECT json_array_elements(releases) LOOP
    IF json_typeof(r) <> 'object' OR json_typeof(r->'records') IS DISTINCT FROM 'array' THEN
      RAISE EXCEPTION 'a release is {package, scope, version, records}' USING ERRCODE = '22023';
    END IF;
    bad := CASE
      WHEN coalesce(length(r->>'package'), 0) NOT BETWEEN 1 AND 200 THEN 'a package is a name of 1 to 200 characters'
      WHEN coalesce(r->>'version', '') !~ '^[0-9]{1,9}([.][0-9]{1,9}){2}$' THEN 'a version is three numbers joined by dots'
      WHEN coalesce(r->>'scope', 'all') NOT IN ('all', '00000000-0000-0000-0000-000000000001') THEN 'a release says scope all: everyone at the place it is put in force at, which the call names'
      WHEN json_array_length(r->'records') > 5000 THEN 'a release has at most 5000 records'
      WHEN r->'uses' IS NOT NULL AND json_typeof(r->'uses') <> 'object' THEN 'uses names packages and their versions' END;
    IF bad IS NOT NULL THEN RAISE EXCEPTION '%: %', coalesce(left(r->>'package', 80), 'a release'), bad USING ERRCODE = '22023'; END IF;
    SELECT u.value INTO bad FROM json_each_text(coalesce(r->'uses', '{}')) u WHERE u.value !~ '^[[.circumflex.]]?[0-9]{1,9}([.][0-9]{1,9}){0,2}$' LIMIT 1;
    IF FOUND THEN RAISE EXCEPTION '%: % is no range of versions', r->>'package', left(bad, 40) USING ERRCODE = '22023'; END IF;
    FOR x IN SELECT json_array_elements(r->'records') LOOP
      IF json_typeof(x) <> 'object' OR json_typeof(x->'key') IS DISTINCT FROM 'string' OR length(x->>'key') NOT BETWEEN 1 AND 512
         OR coalesce(json_typeof(x->'body'), '') NOT IN ('object', 'string') THEN
        RAISE EXCEPTION '%: a record is {key, body, links, grants}, and its body an object or the text of one', r->>'package' USING ERRCODE = '22023';
      END IF;
    END LOOP;
  END LOOP;
  IF (SELECT count(DISTINCT e->>'package') < count(*) FROM json_array_elements(releases) e) THEN
    RAISE EXCEPTION 'a package is named once in a request' USING ERRCODE = '22023';
  END IF;
END$$;

-- Every record of every release. Each name is looked up once, however many records use it.
CREATE FUNCTION core_release_read(me uuid, releases json) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE out public.core_release_record[]; bad text; mine text[] := ARRAY(SELECT x->>'key' FROM json_array_elements(releases) r, json_array_elements(r->'records') x WHERE x->>'space' IS NULL);
BEGIN
  WITH raw AS MATERIALIZED (
    SELECT z.*, ARRAY(SELECT m[1] FROM public.core_release_names(CASE WHEN NOT z.lit THEN z.t END) m) AS names, ARRAY(SELECT m[1] FROM public.core_release_names(z.c) m) AS shut FROM (
      SELECT r.o AS rel, x.o, x.e, coalesce((x.e->>'literal')::boolean, false) AS lit, CASE WHEN json_typeof(x.e->'closed') = 'object' THEN (x.e->'closed')::text END AS c,
             CASE json_typeof(x.e->'body') WHEN 'string' THEN x.e->>'body' ELSE (x.e->'body')::text END AS t
        FROM json_array_elements(releases) WITH ORDINALITY r(e, o), json_array_elements(r.e->'records') WITH ORDINALITY x(e, o) OFFSET 0) z),
  found AS MATERIALIZED (SELECT coalesce(jsonb_object_agg(n.name, public.core_release_name(me, m, mine)), '{}') AS ids
                           FROM (SELECT DISTINCT unnest(raw.names || raw.shut) AS name FROM raw) n CROSS JOIN LATERAL public.core_release_names(n.name) m),
  put AS MATERIALIZED (
    SELECT raw.*, found.ids, public.core_release_put(raw.t, raw.names, found.ids) AS said,
           CASE WHEN raw.e->>'space' IS NULL THEN NULL WHEN pg_input_is_valid(raw.e->>'space', 'uuid') THEN (raw.e->>'space')::uuid
                ELSE public.core_release_at(me, raw.e->>'space', NULL, mine) END AS sp,
           public.core_release_ends(me, raw.e->'links', 'dst', mine) AS ls, public.core_release_ends(me, raw.e->'grants', 'holder', mine) AS gs FROM raw CROSS JOIN found),
  k AS MATERIALIZED (SELECT put.*, (SELECT public.core_release_put(put.e->>'key', coalesce(array_agg(m[1]), '{}'), coalesce(jsonb_object_agg(m[1], public.core_release_name(me, m, mine)), '{}'))
                                             FROM public.core_release_names(put.e->>'key') m) AS key FROM put)
  SELECT array_agg(ROW(k.rel, k.o, k.e->>'key', k.key, k.sp, public.core_apply_id(me, k.sp, k.key), k.said, public.b2_json(k.said),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', l->'kind', 'dst', l->'at')), '[]') FROM jsonb_array_elements(k.ls) l WHERE l->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('kind', g->'kind', 'holder', g->'at')), '[]') FROM jsonb_array_elements(k.gs) g WHERE g->>'at' IS NOT NULL),
      (SELECT coalesce(jsonb_object_agg(u.n, u.i), '{}') FROM (
         SELECT m AS n, k.ids->m AS i FROM unnest(k.names) m
         UNION ALL SELECT z->>'name', z->'at' FROM jsonb_array_elements(k.ls || k.gs) z) u),
      coalesce((k.e->>'once')::boolean, false),
      ARRAY(SELECT json_array_elements_text(CASE WHEN json_typeof(k.e->'owns') = 'array' THEN k.e->'owns' ELSE '[]' END)),
      public.core_release_put(k.c, k.shut, k.ids)::jsonb)::public.core_release_record ORDER BY k.rel, k.o)
    INTO out FROM k;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE jsonb_typeof(r.body) IS DISTINCT FROM 'object' OR length(r.key) > 200 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record %: its key is at most 200 characters and its body a JSON object', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT min(r.sent) INTO bad FROM unnest(out) r GROUP BY r.rel, r.id HAVING count(*) > 1 LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'two records of a release are one: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  SELECT r.sent INTO bad FROM unnest(out) r WHERE r.body->>'kind' = 'Setup' AND (r.space IS NOT NULL OR EXISTS (
     SELECT 1 FROM unnest(out) q WHERE q.rel = r.rel AND q.o <> r.o AND q.body->>'kind' = 'Setup')) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a release has one setup, at a key of the caller''s own: %', left(bad, 80) USING ERRCODE = '22023'; END IF;
  RETURN coalesce(out, '{}');
END$$;

-- ---- Texts of a body, changed without touching the rest of it
CREATE FUNCTION core_release_without(said text, field text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{' || coalesce(string_agg(to_json(e.key)::text || ':' || e.value::text, ',' ORDER BY e.o), '') || '}'
    FROM json_each(said::json) WITH ORDINALITY e(key, value, o) WHERE e.key <> field $$;

CREATE FUNCTION core_release_with(said text, moved jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '{' || coalesce(string_agg(to_json(x.key)::text || ':' || x.value, ',' ORDER BY x.o), '') || '}' FROM (
    SELECT e.key, coalesce((moved->e.key)::text, e.value::text) AS value, e.o FROM json_each(said::json) WITH ORDINALITY e(key, value, o)
    UNION ALL SELECT m.key, m.value::text, 1000000 + m.o FROM jsonb_each(moved) WITH ORDINALITY m(key, value, o) WHERE NOT said::jsonb ? m.key) x $$;

-- ---- Versions
CREATE FUNCTION core_release_version(v text) RETURNS numeric[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN v ~ '^[0-9]+([.][0-9]+)*$' THEN string_to_array(v, '.')::numeric[] END $$;

-- A version inside a range: ^1.2 is 1.2 and later below 2, ^0.3.1 is 0.3.1 and later below 0.4; without the ^, that version only.
CREATE FUNCTION core_release_satisfies(v text, range text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH p AS (SELECT public.core_release_version(v) AS h, public.core_release_version(ltrim(range, '^')) AS l),
  w AS (SELECT h, l, greatest(cardinality(h), cardinality(l)) AS n FROM p),
  z AS (SELECT n, ARRAY(SELECT coalesce(h[i], 0) FROM generate_series(1, n) i ORDER BY i) AS h, ARRAY(SELECT coalesce(l[i], 0) FROM generate_series(1, n) i ORDER BY i) AS l FROM w)
  SELECT coalesce(CASE WHEN left(range, 1) <> '^' THEN h = l
    ELSE h >= l AND (h[1:x.at] = l[1:x.at]) END, false)
    FROM z, LATERAL (SELECT coalesce((SELECT min(i) FROM generate_series(1, n) i WHERE l[i] > 0), n) AS at) x $$;
