-- Opening Nodes: one or many at once, each with as much of it as was asked for; and an earlier text.
SET ROLE core_owner;

-- * A line for each of these that the caller sees. What stands in `wants`: README.md. With `bytes` it stops when so much is read: a line without a `rev` is one that is there and
-- was not read any more, and whoever asks goes on from it. The first is always read.
CREATE FUNCTION core_read_nodes(ids uuid[], wants jsonb)
RETURNS TABLE (id uuid, kind text, rev int, owner uuid, by uuid, at timestamptz, ended timestamptz, may_change boolean, may_share boolean, inside_only boolean, bytes int, by_keeper boolean, stands_in uuid, body text, facts jsonb, links jsonb, rights jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$     -- one plan for all: to make one takes longer than to open a Node
#variable_conflict use_column
DECLARE room bigint := (wants->>'bytes')::bigint; line record; begun boolean := false; words text; happened jsonb;
        recalled constant uuid[] := CASE WHEN wants ? 'facts' THEN ARRAY(SELECT public.core_recalls(ids)) END;
BEGIN
  FOR line IN
    WITH stood AS MATERIALIZED (SELECT i.id, public.core_stands_in(i.id) AS at FROM (SELECT DISTINCT u.id FROM unnest(ids) u(id) OFFSET 0) i),
         seen AS MATERIALIZED (SELECT * FROM public.core_access(ids || ARRAY(SELECT s.at FROM stood s WHERE s.at IS NOT NULL))),     -- and the Groups they stand in, in one question
         a AS MATERIALIZED (SELECT s.* FROM seen s WHERE s.id = ANY (ids)),
         heard AS MATERIALIZED (SELECT s.id AS at FROM seen s UNION SELECT public.core_all_group())      -- of a Group one is not in one hears nothing
    SELECT n.id, nullif(n.kind, '') AS kind, n.rev, n.owner, n.by, n.at, (SELECT f.at FROM public.fact f WHERE f.node = n.id AND f.id = n.ended) AS ended, a.may_change, a.may_share, n.inside_only,
           octet_length(n.body) AS bytes, n.id IN (SELECT k.node FROM public.core_seen_by_keeper(ARRAY(SELECT a.id FROM a), public.core_all_group()) k) AS by_keeper,
           (SELECT s.at FROM stood s JOIN heard h ON h.at = s.at WHERE s.id = n.id) AS stands_in,
           CASE WHEN wants ? 'body' THEN n.body END AS body, l.told AS links, r.told AS rights
      FROM a CROSS JOIN LATERAL (SELECT x.* FROM public.node x WHERE x.id = a.id OFFSET 0) n      -- one look for each: else PostgreSQL may go through every Node there is
           LEFT JOIN (SELECT t.* FROM (SELECT array_agg(a.id) AS ids, array_agg(a.may_change) AS mays FROM a) s, public.core_links_told(s.ids, s.mays, wants->'links') t) l ON l.node = n.id
           LEFT JOIN (SELECT t.* FROM (SELECT array_agg(a.id) AS ids FROM a) s, public.core_rights_told(s.ids, wants->'rights') t) r ON r.node = n.id
     ORDER BY array_position(ids, n.id)
  LOOP
    IF room <= 0 AND begun THEN
      RETURN QUERY SELECT line.id, NULL::text, NULL::int, NULL::uuid, NULL::uuid, NULL::timestamptz, NULL::timestamptz, NULL::boolean, NULL::boolean, NULL::boolean, NULL::int, NULL::boolean, NULL::uuid, NULL::text, NULL::jsonb, NULL::jsonb, NULL::jsonb;
      CONTINUE; END IF;
    begun := true;
    words := CASE WHEN wants ? 'body' THEN public.core_part_of(line.body, wants->'body') END;
    room := room - coalesce(octet_length(words), 0) - coalesce(pg_column_size(line.links), 0) - coalesce(pg_column_size(line.rights), 0);
    happened := CASE WHEN wants ? 'facts' THEN public.core_facts_told(line.id, line.id = ANY (recalled), wants->'facts', room) END;
    room := room - coalesce(pg_column_size(happened), 0);
    RETURN QUERY SELECT line.id, line.kind, line.rev, line.owner, line."by", line.at, line.ended, line.may_change, line.may_share, line.inside_only, line.bytes, line.by_keeper, line.stands_in, words, happened, line.links, line.rights;
  END LOOP;
END$$;

-- * The text of one version, who wrote it and when. An edit keeps the text before it, so version r stands with the edit that made r + 1.
CREATE FUNCTION core_text_at(node uuid, rev int) RETURNS TABLE (body text, by uuid, at timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE x constant uuid := core_text_at.node; r constant int := core_text_at.rev;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_recalls(ARRAY[x])) THEN RETURN; END IF;
  RETURN QUERY
    SELECT CASE WHEN r = n.rev THEN n.body
                ELSE (SELECT f.before FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.edit' AND (f.body->>'rev')::int = r + 1) END,
           made.by, made.at
      FROM public.node n LEFT JOIN LATERAL public.core_fact_of_version(x, r) made ON true
     WHERE n.id = x AND r BETWEEN 1 AND n.rev;
END$$;

-- A Fact as its reader gets it: an edit comes with the text before it for whoever may recall it (the act in access/rules.sql), and a name says whose it is to whoever knows that one.
CREATE FUNCTION core_fact_told(body jsonb, before text, source text, recalled boolean) RETURNS jsonb LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF source = 'core' AND body ? 'within' AND NOT public.core_sees_all(ARRAY[(body->>'within')::uuid]) THEN RETURN body - 'within'; END IF;
  RETURN CASE WHEN recalled AND before IS NOT NULL THEN body || jsonb_build_object('prev', before) ELSE body END;
END$$;

-- ---- What only this file uses

-- A list of names as an array; NULL when it was not given.
CREATE FUNCTION core_names_in(list jsonb) RETURNS text[] LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN CASE WHEN list IS NOT NULL THEN ARRAY(SELECT jsonb_array_elements_text(list)) END; END$$;

-- The whole text, or some fields of it.
CREATE FUNCTION core_part_of(body text, part jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN CASE WHEN part = 'true' THEN body
              ELSE (SELECT coalesce(jsonb_object_agg(f.key, f.value), '{}')::text FROM jsonb_each(public.core_json(body)) f WHERE (part->'fields') ? f.key) END;
END$$;

-- The Fact that made a version of the text: the first was made with the Node, every other by an edit.
CREATE FUNCTION core_fact_of_version(node uuid, rev int) RETURNS TABLE (by uuid, at timestamptz) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  (SELECT f.by, f.at FROM public.fact f                      -- two statements, so that each has its index
    WHERE core_fact_of_version.rev = 1 AND f.node = core_fact_of_version.node AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)
  UNION ALL
  (SELECT f.by, f.at FROM public.fact f
    WHERE core_fact_of_version.rev > 1 AND f.node = core_fact_of_version.node AND f.source = 'core' AND f.body->>'op' = 'node.edit'
      AND (f.body->>'rev')::int = core_fact_of_version.rev LIMIT 1) $$;

-- The newest Facts, those this caller may read. What the core wrote has no kind, so `kinds` names it by what was done, such as node.edit. The quiet ones are passed over by an
-- index of its own, whose words stand here again: on a Node that everybody ties to there may be a million. by_core: only what the core wrote, for anybody who may write a Fact may
-- give it a `kind` that is called the same.
-- `after`, and `place`: the number of the last one given. `room`: about how many bytes they may take, one of them always; NULL: as many as they are.
CREATE FUNCTION core_facts_told(node uuid, recalled boolean, asks jsonb, room bigint DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE x constant uuid := core_facts_told.node; size int := (asks->>'most')::int; kinds text[] := public.core_names_in(asks->'kinds'); by_core boolean := asks->'by_core' = 'true'; older_than bigint := (asks->>'after')::bigint;
BEGIN
  RETURN (
    SELECT jsonb_build_object(
             'lines', coalesce(jsonb_agg(jsonb_build_object('id', f.id, 'body', public.core_fact_told(f.body, f.before, f.source, core_facts_told.recalled), 'source', f.source, 'by', f.by, 'at', f.at)
                                         ORDER BY f.id DESC) FILTER (WHERE f.fits), '[]'),
             'place', CASE WHEN count(*) = size OR NOT bool_and(f.fits) THEN min(f.id) FILTER (WHERE f.fits) END)
      FROM (SELECT f.*, room IS NULL OR f.nth = 1 OR sum(f.takes) OVER (ORDER BY f.id DESC) <= room AS fits
              FROM (SELECT f.*, row_number() OVER (ORDER BY f.id DESC) AS nth,
                           pg_column_size(f.body) + CASE WHEN core_facts_told.recalled THEN coalesce(octet_length(f.before), 0) ELSE 0 END AS takes
                      FROM (SELECT f.* FROM public.fact f
                             WHERE f.node = x AND (f.source <> 'core' OR NOT f.body ? 'quiet') AND (older_than IS NULL OR f.id < older_than) AND (NOT coalesce(by_core, false) OR f.source = 'core') AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds) OR f.source = 'core' AND f.body->>'op' = ANY (kinds))
                               AND public.core_fact_seen(f.node, f.source, f.body, f.by, core_facts_told.recalled)
                             ORDER BY f.id DESC LIMIT size) f) f) f);
END$$;

-- A page of links of each of these Nodes: the lines of core_links_of. With `fields`, each line has these fields of its other end as `body`, when that one is read by the
-- caller. Nothing when no links were asked for.
CREATE FUNCTION core_links_told(nodes uuid[], may_change boolean[], asks jsonb) RETURNS TABLE (node uuid, told jsonb) LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE lines jsonb[]; ends uuid[];
BEGIN
  IF asks IS NULL OR nodes IS NULL THEN RETURN; END IF;
  lines := ARRAY(SELECT to_jsonb(l) FROM public.core_links_page(nodes, core_links_told.may_change, (asks->>'kind')::smallint, NULL, public.core_names_in(asks->'kinds'),
                                                                coalesce(asks->'ended' = 'true', false), asks->'after', (asks->>'most')::int) l);
  IF asks ? 'fields' THEN
    ends := ARRAY(SELECT DISTINCT (l->>'id')::uuid FROM unnest(lines) l WHERE l->'readable' = 'true');
  END IF;
  RETURN QUERY
    WITH far AS MATERIALIZED (SELECT n.id, public.core_part_of(n.body, asks)::jsonb AS body FROM public.node n WHERE n.id = ANY (ends))        -- each once, however many are tied to it
    SELECT (p.l->>'node')::uuid, jsonb_build_object(
             'lines', coalesce(jsonb_agg(jsonb_strip_nulls(p.l - ARRAY['node', 'looked', 'place']) || CASE WHEN far.id IS NULL THEN '{}' ELSE jsonb_build_object('body', far.body) END ORDER BY p.nth)
                                 FILTER (WHERE p.l->>'id' IS NOT NULL), '[]'),
             'place', (array_agg(nullif(p.l->'place', 'null')) FILTER (WHERE p.l->>'id' IS NULL))[1])
      FROM unnest(lines) WITH ORDINALITY p(l, nth) LEFT JOIN far ON far.id = (p.l->>'id')::uuid
     GROUP BY 1;
END$$;

-- A page of Rights of each of these Nodes: the lines of core_rights_page. Nothing when no Rights were asked for.
CREATE FUNCTION core_rights_told(nodes uuid[], asks jsonb) RETURNS TABLE (node uuid, told jsonb) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF asks IS NULL OR nodes IS NULL THEN RETURN; END IF;
  RETURN QUERY
    SELECT p.node, jsonb_build_object(
             'lines', coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('holder', p.holder, 'kind', p.kind, 'readable', p.readable,
                                    'name', (SELECT public.core_json(g.body)->>'name' FROM public.node g WHERE g.id = p.holder AND g.kind = 'Group' AND NOT p.readable))) ORDER BY p.nth) FILTER (WHERE p.kind IS NOT NULL), '[]'),
             'place', (array_agg(p.place) FILTER (WHERE p.kind IS NULL))[1])
      FROM public.core_rights_page(nodes, asks->'after', (asks->>'most')::int) WITH ORDINALITY p(node, holder, kind, readable, place, nth)
     GROUP BY p.node;
END$$;
