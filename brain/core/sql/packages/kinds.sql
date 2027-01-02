-- What must a Node of this Kind look like? Asked at every write.
--
-- A Package describes a Kind in a Node {"kind": "Kind", "name": K}, filed in the Package. The description holds while the Package is installed at a Group, for all
-- that stands in this Group or in one inside it, and for what was shared into one of them. Nothing is copied: that Node is the rule, and only an install changes it.
-- When the Kind or its Package has ended its Nodes there are only read, until it is installed again.
--
--   {"shape": "Kind/2", "mode": "refuse", "fields": {F: {"type", "max", "values", "time", "required", "html"}},
--             "moves": {"field": F, "start": [V], "to": {V: [from V]}}, "written_by": [Tool],
--             "stays": true, "keep", "turn", "takes", "leave", "base": {"reserved_fields": [F], "flow"}}      keep: terms.sql, the next three: new-form.sql and left-behind.sql
--   "mode": "refuse"   what does not fit is not written. Without it all is written, and what does not fit is only counted before an install (install/3-check-nodes.sql)
--   "stays": true      what such a Node says is never changed after it was made, by nobody, as what was asked for with a job: who wants it otherwise makes another
--
-- The triggers that ask stand at the end, in this same file: what a Kind asks for, and when, is read together.
SET ROLE core_owner;

-- ---- What others call

-- * The descriptions that hold for a Node, or for one the caller is about to make in `within`, a Group or a Collection: from each Group it is in, the nearest one outwards.
-- `name`: the Kind it is about to have.
CREATE FUNCTION core_kind_for(node uuid, name text DEFAULT NULL, within uuid DEFAULT NULL)
RETURNS TABLE (kind uuid, at_group uuid, package uuid, refuses boolean, read_only boolean, fields text[], html text[], written_by text[], form jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE asked uuid[] := array_remove(ARRAY[node, within], NULL); k text := name;
BEGIN
  IF node IS NULL AND name IS NULL THEN RAISE EXCEPTION 'say a Node, or the name of a Kind' USING ERRCODE = '22023'; END IF;
  IF (SELECT count(*) FROM public.core_access(asked)) < cardinality(asked) THEN RETURN; END IF;       -- not seen: as if it were not there
  IF k IS NULL THEN SELECT nullif(n.kind, '') INTO k FROM public.node n WHERE n.id = core_kind_for.node; END IF;
  RETURN QUERY SELECT * FROM public.core_kinds_told(k, public.core_kind_groups(k, node, within));
END$$;

-- * The same for a Kind asked by its name: for everyone, and at the Groups the caller sees.
CREATE FUNCTION core_kind_named(name text)
RETURNS TABLE (kind uuid, at_group uuid, package uuid, refuses boolean, read_only boolean, fields text[], html text[], written_by text[], form jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE at uuid[] := ARRAY(SELECT d.at_group FROM public.core_kinds_declared() d WHERE d.name = core_kind_named.name);
BEGIN
  RETURN QUERY SELECT * FROM public.core_kinds_told(name, ARRAY(SELECT a.id FROM public.core_access(at) a UNION SELECT public.core_all_group()));
END$$;

-- ---- Which Kinds are described, and where

-- The fields that a form names.
CREATE FUNCTION core_form_fields(form jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE jsonb_typeof(form->'fields') WHEN 'object' THEN ARRAY(SELECT jsonb_object_keys(form->'fields') ORDER BY 1) ELSE '{}' END $$;

CREATE FUNCTION core_form_refuses(form jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(form->>'mode' = 'refuse', false) $$;

-- Every Kind, once for each Group that has it. One in force stands before one that is only read. No SET: so it becomes part of the question that asks, and one name is
-- found by its index.
CREATE FUNCTION core_kinds_declared() RETURNS TABLE (at_group uuid, name text, kind uuid, package uuid, form jsonb, read_only boolean) LANGUAGE sql STABLE AS $$
  SELECT x.at_group, x.name, x.kind, x.package, public.core_json(x.body), x.read_only FROM (
    SELECT DISTINCT ON (p.at_group, public.core_json(n.body)->>'name') p.at_group, public.core_json(n.body)->>'name' AS name, n.id AS kind, p.package, n.body,
           n.ended IS NOT NULL OR p.gone AS read_only
      FROM public.node n JOIN public.core_in_packages() p ON p.node = n.id
     WHERE n.kind = 'Kind'
     ORDER BY p.at_group, public.core_json(n.body)->>'name', n.ended IS NOT NULL OR p.gone, n.seq DESC) x $$;

-- The Groups whose word reaches a Node: the one it stands in, each one it was shared into, all Groups around these, and «all».
CREATE FUNCTION core_groups_over(node uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT w."group" FROM public.core_groups_around(ARRAY(SELECT p."group" FROM public.core_places(ARRAY[$1]) p)) w UNION SELECT public.core_all_group()) $$;

-- At which Groups the descriptions of a Kind stand that hold for a Node; `within`: once it is in that Group, or where that Collection stands, too; `also`: a Group that is
-- about to have the Kind. From each Group it is in there is one way outwards, «all» last, and on each way the nearest one holds: what stands in one Group and was shared into
-- another fits both. A Node that is in none yet will stand in its writer's own Group.
CREATE FUNCTION core_kind_groups(called text, node uuid, within uuid DEFAULT NULL, also uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE everyone CONSTANT uuid := public.core_all_group(); said uuid[]; starts uuid[];
BEGIN
  said := ARRAY(SELECT d.at_group FROM public.core_kinds_declared() d WHERE d.name = called UNION SELECT also WHERE also IS NOT NULL);
  IF said = '{}' OR said = ARRAY[everyone] THEN RETURN said; END IF;                          -- the usual case: one look in an index
  starts := ARRAY(SELECT p."group" FROM public.core_places(ARRAY[core_kind_groups.node]) p
                  UNION SELECT coalesce((SELECT c.id FROM public.node c WHERE c.id = core_kind_groups.within AND c.kind = 'Group'), public.core_stands_in(core_kind_groups.within)));
  starts := array_remove(starts, NULL);
  IF starts = '{}' THEN starts := ARRAY[coalesce(public.core_group_of_their_own(public.core_person()), everyone)]; END IF;
  RETURN ARRAY(SELECT DISTINCT coalesce(near.id, everyone) FROM unnest(starts) s(id)
                 LEFT JOIN LATERAL (SELECT w."group" AS id FROM public.core_groups_around(ARRAY[s.id]) w WHERE w."group" = ANY (said) ORDER BY w.steps LIMIT 1) near ON true
                WHERE near.id IS NOT NULL OR everyone = ANY (said));
END$$;

-- Those descriptions, as the triggers read them.
CREATE FUNCTION core_kinds_holding(called text, node uuid, within uuid DEFAULT NULL) RETURNS TABLE (at_group uuid, name text, kind uuid, package uuid, form jsonb, read_only boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE at uuid[] := public.core_kind_groups(called, node, within);
BEGIN
  IF at = '{}' THEN RETURN; END IF;
  RETURN QUERY SELECT * FROM public.core_kinds_declared() d WHERE d.name = called AND d.at_group = ANY (at);
END$$;

-- And as others are told of them. `at_group` is NULL when one comes from a Group the caller is not in.
CREATE FUNCTION core_kinds_told(called text, at uuid[])
RETURNS TABLE (kind uuid, at_group uuid, package uuid, refuses boolean, read_only boolean, fields text[], html text[], written_by text[], form jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
    SELECT d.kind, CASE WHEN public.core_sees_all(ARRAY[d.at_group]) THEN d.at_group END, d.package, public.core_form_refuses(d.form), d.read_only, public.core_form_fields(d.form),
           ARRAY(SELECT f.key FROM jsonb_each(CASE WHEN jsonb_typeof(d.form->'fields') = 'object' THEN d.form->'fields' END) f WHERE f.value->'html' = 'true' ORDER BY 1),
           CASE jsonb_typeof(d.form->'written_by') WHEN 'array' THEN ARRAY(SELECT jsonb_array_elements_text(d.form->'written_by')) END,
           d.form
      FROM public.core_kinds_declared() d WHERE d.name = $1 AND d.at_group = ANY ($2) ORDER BY d.at_group;
END$$;

-- ---- Does a text fit

-- What a text misses. `before`: the text before an edit, in the form of today; none: the Node is new.
CREATE FUNCTION core_text_misses(body jsonb, form jsonb, before jsonb) RETURNS text[] LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (
    WITH spec AS (SELECT s.key AS f, s.value AS says, body->s.key AS v, coalesce(jsonb_typeof(body->s.key), 'null') AS sort
                    FROM jsonb_each(CASE WHEN jsonb_typeof(form->'fields') = 'object' THEN form->'fields' END) s),
         reserved AS (SELECT CASE WHEN jsonb_typeof(form#>'{base,reserved_fields}') = 'array' THEN form#>'{base,reserved_fields}' ELSE '[]' END AS list),
         moved AS (SELECT m.f, body->m.f AS v, before->m.f AS was, form->'moves' AS says FROM (SELECT form#>>'{moves,field}' AS f) m WHERE coalesce(jsonb_typeof(body->m.f), 'null') <> 'null')
    SELECT coalesce(array_agg(x.word ORDER BY x.word), '{}') FROM (
      SELECT 'field:' || k FROM jsonb_object_keys(body) k, reserved WHERE k NOT IN ('kind', 'shape') AND k <> ALL (public.core_form_fields(form)) AND NOT reserved.list ? k
      UNION ALL SELECT 'reserved:' || k FROM jsonb_object_keys(body) k, reserved WHERE reserved.list ? k AND body->k IS DISTINCT FROM before->k     -- one that stood there already may stay
      UNION ALL SELECT 'type:' || f FROM spec WHERE sort <> 'null' AND coalesce(says->>'type', 'any') NOT IN ('any', sort)
      UNION ALL SELECT 'max:' || f FROM spec WHERE sort = 'string' AND jsonb_typeof(says->'max') = 'number' AND length(v #>> '{}') > (says->>'max')::numeric
      UNION ALL SELECT 'value:' || f FROM spec WHERE sort <> 'null' AND jsonb_typeof(says->'values') = 'array' AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(says->'values') e WHERE e = v)
      UNION ALL SELECT 'time:' || f FROM spec WHERE sort = 'string' AND says ? 'time' AND v #>> '{}' !~ public.core_time_form(says->>'time')
      UNION ALL SELECT 'required:' || f FROM spec WHERE sort = 'null' AND says->'required' = 'true'
      UNION ALL SELECT 'move:' || f FROM moved WHERE NOT CASE
          WHEN coalesce(jsonb_typeof(was), 'null') = 'null' THEN NOT says ? 'start' OR says->'start' @> jsonb_build_array(v)       -- set for the first time
          WHEN was = v THEN true
          ELSE coalesce(says->'to'->(v #>> '{}') @> jsonb_build_array(was), false) END
    ) x(word));
END$$;

-- How a time is written in a field: a `day`, a `moment`, or `any` of the two. Always in UTC, so that times in one order are texts in the same order. An empty text is no time yet.
-- The installer tells it to who calls a Tool in the same words (installer/to_nodes/field.py).
CREATE FUNCTION core_time_form(time_ text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT '^(' || CASE $1 WHEN 'day' THEN d WHEN 'moment' THEN d || t WHEN 'any' THEN d || '(' || t || ')?' END || ')?$'
    FROM (VALUES ('[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])', 'T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]([.][0-9]{1,6})?Z')) f(d, t) $$;

-- Refuses a Node that may not be so. A field that was retired comes back in no Kind. `before`: the text before; the same text when the Node only comes into `within` too.
CREATE FUNCTION core_must_fit(node uuid, body jsonb, before jsonb DEFAULT NULL, within uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE called text := nullif(body->>'kind', ''); d record; was jsonb; wrong text[]; described boolean := false; held uuid[];
BEGIN
  IF called IS NULL THEN RETURN; END IF;
  IF within IS NOT NULL THEN held := public.core_kind_groups(called, node); END IF;
  FOR d IN SELECT * FROM public.core_kinds_holding(called, node, within) LOOP
    described := true;
    IF d.read_only THEN RAISE EXCEPTION 'the Package of the Kind % was taken away or dropped it: its Nodes are read, and not written', called USING ERRCODE = '23514'; END IF;
    was := public.core_in_new_form(before, d.form);
    wrong := public.core_text_misses(body, d.form, CASE WHEN within IS NULL OR d.at_group = ANY (held) OR d.at_group = public.core_all_group() THEN was
                                                         ELSE was - ARRAY(SELECT jsonb_array_elements_text(coalesce(d.form#>'{base,reserved_fields}', '[]'))) END);   -- new to this Group
    IF NOT public.core_form_refuses(d.form) THEN wrong := ARRAY(SELECT w FROM unnest(wrong) w WHERE w LIKE 'reserved:%'); END IF;
    IF wrong <> '{}' THEN RAISE EXCEPTION 'this does not fit the Kind %: %', called, array_to_string(wrong, ', ') USING ERRCODE = '23514'; END IF;
  END LOOP;
  IF NOT described AND within IS NULL AND (public.core_acting()).automation IS NOT NULL AND called <> ALL (public.core_kinds_of_core()) THEN
    RAISE EXCEPTION 'nobody describes the Kind %: an Automation writes only Nodes of a Kind that a Package brings', called USING ERRCODE = '23514'; END IF;
END$$;

-- * Does what this Node says stay as it was made: so says the Kind in any Group around it, and a nearer one of the same name says nothing else. An erase and a new form of its Kind, which the Brain writes by itself, are no change of it.
CREATE FUNCTION core_kind_stays(called text, node uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_kinds_declared() d
                  WHERE d.name = $1 AND d.form->'stays' = 'true' AND d.at_group = ANY (public.core_groups_over($2))) $$;

-- ---- When it is asked

-- After the row, for its Facts say its names. To leave a Kind that is only read is a change of its Node too, and refused, unless the new Kind takes the old one over.
CREATE FUNCTION core_node_fits() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE now_ jsonb := public.core_json(NEW.body); was jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN PERFORM public.core_must_fit(NEW.id, now_); RETURN NULL; END IF;
  was := coalesce(public.core_json(OLD.body), '{}');
  IF OLD.kind <> NEW.kind AND EXISTS (SELECT 1 FROM public.core_kinds_holding(OLD.kind, OLD.id) d WHERE d.read_only)
     AND NOT EXISTS (SELECT 1 FROM public.core_kinds_holding(NEW.kind, NEW.id) d WHERE NOT d.read_only AND d.form->'takes' ? OLD.kind) THEN
    RAISE EXCEPTION 'the Kind % is only read here, and % does not take its Nodes over', OLD.kind, NEW.kind USING ERRCODE = '23514'; END IF;
  IF now_ IS DISTINCT FROM was AND public.core_kind_stays(OLD.kind, OLD.id) AND NOT public.core_writes_by_itself() THEN
    RAISE EXCEPTION 'a % stays as it was made: who wants it otherwise makes another', OLD.kind USING ERRCODE = '23514'; END IF;
  PERFORM public.core_must_fit(NEW.id, now_, was);
  RETURN NULL;
END$$;
CREATE TRIGGER d_fits_kind AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION core_node_fits();

-- Before a Node is filed, or shared into one more Group: where it is in only by then, its text has to fit too.
CREATE FUNCTION core_link_fits() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE body constant jsonb := (SELECT public.core_json(x.body) FROM public.node x WHERE x.id = NEW.src);
BEGIN
  PERFORM public.core_must_fit(NEW.src, body, body, CASE WHEN public.core_means(NEW.kind) = 'lies_in' THEN NEW.dst ELSE public.core_stands_in(NEW.src) END);
  RETURN NEW;
END$$;
CREATE TRIGGER d_fits_kind BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5 OR core_means(NEW.kind) = 'lies_in') EXECUTE FUNCTION core_link_fits();

-- ---- Is a Kind itself described as it may be

-- What is wrong with the text of a Kind; NULL: nothing. An install asks it.
CREATE FUNCTION core_kind_wrong(kind jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH f AS (SELECT public.core_form_fields($1) AS names, CASE WHEN jsonb_typeof($1->'turn') = 'object' THEN $1->'turn' ELSE '{}' END AS turn)
  SELECT CASE
    WHEN NOT public.core_is_kind_name($1->>'name') THEN 'a Kind has a name of letters'
    WHEN $1->>'shape' IS DISTINCT FROM 'Kind/2' THEN 'its shape is Kind/2'
    WHEN jsonb_typeof($1->'fields') IS DISTINCT FROM 'object' THEN 'fields says of each field what it may hold'
    WHEN public.core_kind_unknown($1) IS NOT NULL THEN public.core_kind_unknown($1)
    WHEN EXISTS (SELECT 1 FROM jsonb_each($1->'fields') e WHERE jsonb_typeof(e.value) <> 'object' OR coalesce(e.value->>'type', 'any') NOT IN ('any', 'string', 'number', 'boolean', 'object', 'array')
                   OR (e.value ? 'max' AND jsonb_typeof(e.value->'max') <> 'number') OR (e.value ? 'values' AND (jsonb_typeof(e.value->'values') <> 'array' OR e.value->'values' = '[]'))
                   OR (e.value ? 'time' AND (e.value->>'type' IS DISTINCT FROM 'string' OR public.core_time_form(e.value->>'time') IS NULL))
                   OR jsonb_typeof(e.value->'required') <> 'boolean' OR jsonb_typeof(e.value->'html') <> 'boolean')
      THEN 'the type of a field is any, string, number, boolean, object or array, its max a number, values a list, time of a string day, moment or any, required and html yes or no'
    WHEN $1 ? 'mode' AND $1->>'mode' IS DISTINCT FROM 'refuse' THEN 'mode is refuse, or it is not said'
    WHEN $1 ? 'stays' AND $1->'stays' <> 'true' THEN 'stays is true, or it is not said'
    WHEN $1 ? 'moves' AND coalesce($1#>>'{moves,field}' <> ALL (f.names), true) THEN 'moves names a field it has'
    WHEN $1 ? 'keep' AND public.core_term_wrong($1->'keep') IS NOT NULL THEN public.core_term_wrong($1->'keep')
    WHEN $1#>>'{keep,rests,field}' <> ALL (f.names) THEN 'keep.rests names a field it has'
    WHEN $1 ? 'takes' AND (jsonb_typeof($1->'takes') <> 'array' OR $1->'takes' ? ($1->>'name')) THEN 'takes is a list of other Kinds'
    WHEN $1 ? 'leave' AND coalesce($1->>'leave', '') NOT IN ('stay', 'go') THEN 'leave is stay or go'
    WHEN $1 ? 'turn' AND (f.turn = '{}' OR f.turn - '{rename,set,drop,links}'::text[] <> '{}') AND NOT (f.turn - 'by' = '{}' AND coalesce(jsonb_typeof(f.turn->'by') = 'string', false)) THEN 'turn is {rename, set, drop, links}, or {by}'
    WHEN jsonb_typeof(coalesce(f.turn->'rename', '{}')) <> 'object' OR jsonb_typeof(coalesce(f.turn->'set', '{}')) <> 'object' OR jsonb_typeof(coalesce(f.turn->'drop', '[]')) <> 'array'
      THEN 'rename and set go by field, and drop is a list'
    WHEN EXISTS (SELECT 1 FROM jsonb_each_text(coalesce(f.turn->'rename', '{}')) r WHERE r.key = ANY (f.names) OR r.value <> ALL (f.names))
      OR (SELECT count(*) <> count(DISTINCT r.value) FROM jsonb_each_text(coalesce(f.turn->'rename', '{}')) r) THEN 'rename leads from a field that is gone to one it has, each to its own'
    WHEN EXISTS (SELECT 1 FROM jsonb_object_keys(coalesce(f.turn->'set', '{}')) s WHERE s <> ALL (f.names)) THEN 'set names fields it has'
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements_text(coalesce(f.turn->'drop', '[]')) d WHERE d = ANY (f.names)) THEN 'drop names fields it no longer has'
    WHEN jsonb_typeof(coalesce(f.turn->'links', '{}')) <> 'object' OR EXISTS (SELECT 1 FROM jsonb_each(CASE WHEN jsonb_typeof(f.turn->'links') = 'object' THEN f.turn->'links' END) l
         WHERE CASE WHEN jsonb_typeof(l.value) <> 'object' THEN true WHEN l.value - 'to' - 'from' <> '{}' OR (l.value ? 'to') = (l.value ? 'from') THEN true
                    WHEN jsonb_typeof(coalesce(l.value->'to', l.value->'from')) <> 'array' THEN true ELSE coalesce(l.value->'to', l.value->'from') = '[]' OR coalesce(l.value->'to', l.value->'from') ? ($1->>'name') END)
      THEN 'links says of each link {to: [Kind]} or {from: [Kind]}, of other Kinds than itself' END FROM f $$;

-- The first word in a Kind that nobody reads, and where it stands. Passed over in silence it would hold nothing: a field with "shape" for "type" takes whatever comes.
CREATE FUNCTION core_kind_unknown(kind jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT format('%s says %s, and may say only %s', p.place, w, array_to_string(p.words, ', '))
    FROM (SELECT 'the Kind' AS place, $1 AS says, '{kind,name,shape,mode,fields,moves,written_by,stays,keep,turn,takes,leave,base}'::text[] AS words
          UNION ALL SELECT 'moves', $1->'moves', '{field,start,to}'
          UNION ALL SELECT 'base', $1->'base', '{reserved_fields,flow}'
          UNION ALL SELECT 'the field ' || f.key, f.value, '{type,max,values,time,required,html}' FROM jsonb_each(CASE WHEN jsonb_typeof($1->'fields') = 'object' THEN $1->'fields' END) f) p
         CROSS JOIN LATERAL jsonb_object_keys(CASE WHEN jsonb_typeof(p.says) = 'object' THEN p.says END) w
   WHERE w <> ALL (p.words) ORDER BY p.place, w LIMIT 1 $$;

-- ---- What its own Tools alone write

-- Refuses a write of a Node whose Kind says "written_by", unless one of its Tools does it, brought by the same Package. A person's own hand is free.
-- What the Brain does by itself passes: an install, an erase, a new form, what was left behind, a term, what an outside service said.
-- within: the Group a Node comes into. tie: the number of the link that is written, when it is one.
CREATE FUNCTION core_must_be_written_so(node uuid, called text, within uuid DEFAULT NULL, tie smallint DEFAULT NULL) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record;
BEGIN
  IF called = '' OR NOT EXISTS (SELECT 1 FROM public.core_kinds_declared() k WHERE k.name = called AND k.form ? 'written_by') THEN RETURN; END IF;
  IF public.core_writes_by_itself() THEN RETURN; END IF;
  FOR d IN SELECT * FROM public.core_kinds_holding(called, node, within) k WHERE k.form ? 'written_by' AND NOT k.read_only LOOP
    CONTINUE WHEN public.core_link_of_another(tie, d.package);
    PERFORM public.core_must_be_written_by(called, d.form->'written_by', d.package); END LOOP;
END$$;

-- Refuses, unless one of these Tools of this Package writes now, or a person by their own hand. called: the Kind.
CREATE FUNCTION core_must_be_written_by(called text, writers jsonb, package uuid) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_writes_kind(writers, package) THEN RETURN; END IF;
  RAISE EXCEPTION '% is written only by the Tools %', called, (SELECT string_agg(w, ', ') FROM jsonb_array_elements_text(writers) w) USING ERRCODE = '23514';
END$$;

-- No Tool writes now, no agent and no person: an erase, an install, the Worker, the Broker.
CREATE FUNCTION core_writes_by_itself() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_marked('erase') OR public.core_marked('sweep') OR public.core_comes_by('worker', 'connection') = 'yes' $$;

-- The making, the text and the end of a Node; the links out of it, but for those of another Package; what is filed in it; the Facts about it, but for those the database writes
-- for these.
CREATE FUNCTION core_node_written_so() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.kind <> '' THEN PERFORM public.core_must_be_written_so(OLD.id, OLD.kind); END IF;
  PERFORM public.core_must_be_written_so(NEW.id, NEW.kind);
  RETURN NULL;
END$$;
CREATE TRIGGER d_written_by AFTER INSERT OR UPDATE OF body, ended ON node FOR EACH ROW EXECUTE FUNCTION core_node_written_so();

CREATE FUNCTION core_link_written_so() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record;
BEGIN
  IF TG_OP = 'DELETE' THEN l := OLD; ELSE l := NEW; END IF;
  IF TG_OP = 'UPDATE' AND NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;   -- told is the Brain's own note
  IF public.core_marked('erase') THEN RETURN l; END IF;                                       -- core_must_be_written_so lets an erase through as well, but asks for each link what its Kind says
  PERFORM public.core_must_be_written_so(x.id, x.kind, CASE WHEN public.core_means(l.kind) = 'lies_in' THEN l.dst END, l.kind) FROM public.node x WHERE x.id = l.src OR (x.id = l.dst AND l.kind = 5);
  RETURN l;
END$$;
CREATE TRIGGER d_written_by BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION core_link_written_so();

CREATE FUNCTION core_fact_written_so() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be_written_so(x.id, x.kind) FROM public.node x WHERE x.id = NEW.node;
  RETURN NEW;
END$$;
CREATE TRIGGER d_written_by BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source <> 'core') EXECUTE FUNCTION core_fact_written_so();
