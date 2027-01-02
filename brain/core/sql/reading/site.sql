-- What is read of a Site: found among what is in it, watched for a change, the bare names one link further, what its maker is told before they share it, and who opened it.
-- Who gets what: access/site.sql. Here too each Node is asked of core_access.
SET ROLE core_owner;

-- ---- For a guest

-- The same page as core_find gives, from the Nodes that are in this Site. All of them are gone through: there are never more than may be sorted.
-- With words: of a few the text itself is asked, of many the index, for to make the words of one text takes a quarter of a millisecond.
CREATE FUNCTION core_find_in_site(must bigint[], anyof bigint[], kind text, cond jsonb, within uuid, after jsonb, turned boolean, most int, by_what text)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE in_it uuid[] := public.core_comes_into((public.core_acting()).site); past bigint := (after->>'seq')::bigint; found uuid[]; places jsonb[];
BEGIN
  IF cardinality(in_it) > 500 AND (must IS NOT NULL OR anyof IS NOT NULL) THEN
    in_it := ARRAY(SELECT x.id FROM unnest(in_it) x(id) JOIN public.core_having_words(must, anyof) w ON w.id = x.id); must := NULL; anyof := NULL; END IF;
  SELECT array_agg(n.id ORDER BY CASE WHEN turned THEN n.seq ELSE -n.seq END), array_agg(jsonb_build_object('seq', n.seq) ORDER BY CASE WHEN turned THEN n.seq ELSE -n.seq END)
    INTO found, places FROM public.node n
   WHERE n.id = ANY (in_it) AND (kind IS NULL OR n.kind = kind)
     AND (must IS NULL OR public.core_words_of(n.body) @> must) AND (anyof IS NULL OR public.core_words_of(n.body) && anyof)
     AND (by_what <> 'new' OR past IS NULL OR CASE WHEN turned THEN n.seq > past ELSE n.seq < past END);
  IF by_what <> 'new' THEN SELECT o.ids, o.places INTO found, places FROM public.core_put_in_order(found, nullif(substr(by_what, 8), ''), after, turned) o; END IF;
  RETURN QUERY SELECT j.id, j.place FROM public.core_judge_sorted(found, places, kind, cond, within, NULL, false, most, public.core_first_block(most)) j;
END$$;

-- All that have these words, whoever sees them. What nobody may find is in no index, and in no Site.
CREATE FUNCTION core_having_words(must bigint[], anyof bigint[]) RETURNS TABLE (id uuid) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan SET enable_seqscan = off AS $$
BEGIN
  IF must IS NULL THEN RETURN QUERY SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND public.core_words_of(n.body) && anyof;
  ELSIF anyof IS NULL THEN RETURN QUERY SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND public.core_words_of(n.body) @> must;
  ELSE RETURN QUERY SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND public.core_words_of(n.body) @> must AND public.core_words_of(n.body) && anyof; END IF;
END$$;

-- * What to watch, and where it stands now: the highest number of a change on the Site, on what is in it, and on all that stands above that. Another number than before:
-- something was put in or taken out, was changed, or was marked. No line for whoever may not see the Site.
CREATE FUNCTION core_site_news() RETURNS TABLE (nodes uuid[], number bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off
SET enable_seqscan = off AS $$
#variable_conflict use_column
DECLARE me public.core_acting := public.core_acting(); watched uuid[];
BEGIN
  IF me.site IS NULL OR NOT public.core_may_see(me.site) THEN RETURN; END IF;
  watched := ARRAY(SELECT DISTINCT a.above FROM public.core_above(ARRAY[me.site, me.account] || public.core_comes_into(me.site)) a);
  RETURN QUERY SELECT watched, coalesce((SELECT max(newest.number) FROM unnest(watched) w(node)
    CROSS JOIN LATERAL (SELECT c.number FROM public.change c WHERE c.node = w.node AND c.number IS NOT NULL ORDER BY c.number DESC LIMIT 1) newest), 0);
END$$;

-- * The bare names at the other end of a link, for a question of a Site that says "names": who was in a meeting. That Node need not be in the Site, but its maker may show it, it
-- lives, and nothing says that it stays inside. No id is told. Only a link that a Package named: who has a Right is told by nobody. At most so many for each Node, by name.
CREATE FUNCTION core_names_linked(nodes uuid[], kind smallint, way text, of_kind text, most int) RETURNS TABLE (node uuid, name text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan AS $$
#variable_conflict use_column
DECLARE me public.core_acting := public.core_acting(); here uuid[] := ARRAY(SELECT a.id FROM public.core_access(core_names_linked.nodes) a); size int := core_names_linked.most;
BEGIN
  IF core_names_linked.kind IS NULL OR core_names_linked.kind < 100 OR public.core_means(core_names_linked.kind) IS NOT NULL THEN RAISE EXCEPTION 'no Package named this link' USING ERRCODE = '22023'; END IF;
  IF core_names_linked.way IS NULL OR core_names_linked.way NOT IN ('out', 'in') THEN RAISE EXCEPTION 'a way is out or in' USING ERRCODE = '22023'; END IF;
  IF me.site IS NULL THEN RETURN; END IF;
  RETURN QUERY
    WITH ends AS MATERIALIZED (
           SELECT l.node, l.other AS id FROM public.core_own_links(here, core_names_linked.kind, core_names_linked.way = 'out', public.core_search_keys(NULL, NULL)) l),
         seen AS MATERIALIZED (SELECT r AS id FROM public.core_has_all(public.core_site_maker(me.site, me.account), 'show', ARRAY(SELECT DISTINCT ends.id FROM ends)) r),
         kept AS MATERIALIZED (SELECT a.id FROM public.core_above(ARRAY(SELECT seen.id FROM seen)) a WHERE a.marked)
    SELECT t.node, t.name FROM (
      SELECT ends.node, public.core_json(n.body)->>'name' AS name, row_number() OVER (PARTITION BY ends.node ORDER BY public.core_json(n.body)->>'name', n.id) AS nth
        FROM ends JOIN public.node n ON n.id = ends.id AND n.ended IS NULL AND n.kind = core_names_linked.of_kind
       WHERE n.id IN (SELECT seen.id FROM seen) AND n.id NOT IN (SELECT kept.id FROM kept) AND jsonb_typeof(public.core_json(n.body)->'name') = 'string') t
     WHERE t.nth <= size ORDER BY t.node, t.nth;
END$$;

-- ---- For its maker, before they share it

-- * The Site that is to take the place of this one, for its maker alone: another Site of theirs, tied to this one as owned by it (6). No line: there is none, or it is somebody
-- else who looks. Both ends and the link are the maker's own, for what they look at next is asked with their eyes.
CREATE FUNCTION core_site_next() RETURNS TABLE (id uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.id FROM public.core_acting() me JOIN public.node s ON s.id = me.site AND s.kind = 'Site' AND s.ended IS NULL AND public.core_is_theirs(s.id, me.account)
         JOIN public.link l ON l.dst = s.id AND l.kind = 6 AND l.by = me.account
         JOIN public.node d ON d.id = l.src AND d.kind = 'Site' AND d.ended IS NULL AND public.core_is_theirs(d.id, me.account) AND d.by = me.account
   ORDER BY d.seq DESC LIMIT 1 $$;

-- * Each thing put into a Site that the caller may change, and how much comes with it: `goes`, how many of that a guest gets, `stays`, how many are kept inside. The thing
-- itself is not counted, nor what is only a part of another Node (owned by it, 6), and only what the caller sees.
-- Decides nothing: it counts what core_in_site and core_access answer.
CREATE FUNCTION core_site_brings(site uuid) RETURNS TABLE (id uuid, goes bigint, stays bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
BEGIN
  IF NOT public.core_is_site_of_mine(core_site_brings.site) THEN RETURN; END IF;
  RETURN QUERY
    SELECT p.id, count(*) FILTER (WHERE b.id = ANY (out_of_it.ids)), count(*) FILTER (WHERE b.id = ANY (kept.ids))
      FROM (SELECT a.id FROM public.core_access(public.core_shown_in(core_site_brings.site)) a) p
           CROSS JOIN LATERAL (SELECT ARRAY(SELECT a.id FROM public.core_access(public.core_comes_into(core_site_brings.site, p.id)) a
                                             WHERE a.id <> p.id AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.src = a.id AND o.kind = 6)) AS ids) below
           CROSS JOIN LATERAL (SELECT public.core_in_site(below.ids, core_site_brings.site) AS ids) out_of_it
           CROSS JOIN LATERAL (SELECT ARRAY(SELECT DISTINCT a.id FROM public.core_above(below.ids) a WHERE a.marked) AS ids) kept
           LEFT JOIN LATERAL unnest(below.ids) b(id) ON true
     GROUP BY p.id;
END$$;

-- * Which of these a guest of the Site does not get, of those that the caller sees. kept: it stays inside; by: the name of what says so, NULL where the caller does not see
-- that. Not kept: it was not put in, or comes along with something that was, and whoever put that in may not change this one. While the Site is dark, all of them, and by: what has ended.
-- Decides nothing: it says why core_in_site leaves one out, by a name that core_may_see lets be told.
CREATE FUNCTION core_site_lacks(site uuid, ids uuid[]) RETURNS TABLE (id uuid, kept boolean, by text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE dark constant uuid := public.core_ended_above(core_site_lacks.site); in_it constant uuid[] := CASE WHEN dark IS NULL THEN public.core_in_site(core_site_lacks.ids, core_site_lacks.site) ELSE '{}' END;
BEGIN
  IF NOT public.core_is_site_of_mine(core_site_lacks.site) THEN RETURN; END IF;
  RETURN QUERY
    SELECT a.id, why.kept, why.by
      FROM public.core_access(core_site_lacks.ids) a
           CROSS JOIN LATERAL (SELECT count(*) > 0 AS kept, min(public.core_json(m.body)->>'name') FILTER (WHERE public.core_may_see(m.id)) AS by
                                 FROM public.node m WHERE m.id = dark OR dark IS NULL AND m.id IN (SELECT up.above FROM public.core_above(ARRAY[a.id]) up WHERE up.marked)) why
     WHERE a.id <> ALL (in_it);
END$$;

-- Is this a Site that the caller may change. What comes with it is told to nobody else.
CREATE FUNCTION core_is_site_of_mine(site uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node s WHERE s.id = $1 AND s.kind = 'Site' AND s.ended IS NULL) AND public.core_may_change($1) $$;

-- ---- Who opened it

-- * Notes that this guest was there now, over the time before: how often, nobody is told. true: it is noted, and only then the guest reads that the maker is told. Not for the
-- maker, who may look by a link as well: signed_in is who is signed in at that browser. The way called site writes nothing, so the API does it in its own name.
-- Decides nothing: it keeps the time of a visit that core_site_maker let in.
CREATE FUNCTION core_note_opened(site uuid, guest uuid, signed_in uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  IF public.core_site_maker(core_note_opened.site, guest) IS NULL
     OR (SELECT s.owner FROM public.node s WHERE s.id = core_note_opened.site) IN (guest, coalesce(signed_in, guest)) THEN RETURN false; END IF;
  INSERT INTO public.cursor (reader, what, node) VALUES (guest, 'opened', core_note_opened.site) ON CONFLICT (reader, what, source, node) DO UPDATE SET at = now();
  RETURN true;
END$$;

-- * Who was there, for its maker alone, the newest first: an Account, or the Node of a link, and when they were there last. Without `who`: somebody they do not see.
CREATE FUNCTION core_site_opened(site uuid, most int) RETURNS TABLE (who uuid, at timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_sees_all(ARRAY[c.reader]) THEN c.reader END, c.at
    FROM public.cursor c WHERE c.node = $1 AND c.what = 'opened' AND public.core_makes_site($1)
   ORDER BY c.at DESC, c.reader LIMIT $2 $$;
