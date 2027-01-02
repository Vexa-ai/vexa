-- What was made from the truth can be made again. The truth is node, link and fact: what people wrote, and what happened to it. From it are made
--   ended     node.ended         whether a Node has ended, from the Facts of its ends
--   inside    the table inside   what lies in which Collection at any depth, from the links
--   holders   node.holders       in which Groups and Collections a Node is found, from where it stands, the links and inside
-- The database keeps them true at every write. A difference is a fault of ours, or a change made past the guards. Both doors read the whole Brain.
SET ROLE core_owner;

-- * How many differ from what they are made from, a line each; and `links`, the links against the Facts about them. Nought is well.
CREATE FUNCTION core_check_made() RETURNS TABLE (name text, differs bigint) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'ended', count(*) FROM public.node n LEFT JOIN public.core_ends_from_facts() e ON e.node = n.id WHERE n.ended IS DISTINCT FROM e.ended
  UNION ALL
  SELECT 'inside', count(*) FROM public.inside i FULL JOIN public.core_inside_one_step() s ON s.node = i.node AND s.within = i.within
   WHERE i.paths IS DISTINCT FROM s.paths
  UNION ALL
  SELECT 'holders', count(*) FROM public.node n JOIN public.core_holders_of(ARRAY(SELECT id FROM public.node)) must ON must.node = n.id WHERE n.holders IS DISTINCT FROM must.holders
  UNION ALL
  SELECT 'links', count(*) FROM public.link l FULL JOIN public.core_links_from_facts() f ON f.src = l.src AND f.dst = l.dst AND f.kind = l.kind
   WHERE (l.until, l.by, l.at) IS DISTINCT FROM (f.until, f.by, f.at) $$;

-- * Makes the three again, only what differs: how many it changed, and how long it took. Each stands after those it is made from. Not the links: when they and
-- their Facts disagree, the database does not know which of the two is right.
CREATE FUNCTION core_make_again() RETURNS TABLE (name text, changed bigint, seconds int) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE began timestamptz;
BEGIN
  -- by who they are: to core_owner PostgreSQL does not tell what others are doing
  IF EXISTS (SELECT 1 FROM pg_stat_activity a WHERE a.datname = current_database() AND a.pid <> pg_backend_pid() AND a.usesysid IS NOT NULL) THEN
    RAISE EXCEPTION 'this is made again only when nobody else is connected' USING ERRCODE = '55006';
  END IF;
  -- No Fact is written of this, no guard is asked, and none of the three sets off another. It also keeps out whoever connects from now on and would write.
  ALTER TABLE public.node DISABLE TRIGGER USER;
  ALTER TABLE public.link DISABLE TRIGGER USER;
  ALTER TABLE public.inside DISABLE TRIGGER USER;

  FOREACH name IN ARRAY ARRAY['ended', 'inside', 'holders'] LOOP
    began := clock_timestamp();
    changed := CASE name WHEN 'ended'   THEN public.core_make_ended()
                         WHEN 'inside'  THEN public.core_make_inside()
                         WHEN 'holders' THEN public.core_make_holders() END;
    seconds := extract(epoch FROM clock_timestamp() - began)::int;
    RETURN NEXT;
  END LOOP;

  ALTER TABLE public.node ENABLE TRIGGER USER;
  ALTER TABLE public.link ENABLE TRIGGER USER;
  ALTER TABLE public.inside ENABLE TRIGGER USER;
  ANALYZE public.node, public.link, public.inside;      -- whoever reads next plans with what they hold now
END$$;

-- ---- ended

-- The newest of a Node's ends and returns says it. No number: it came back.
CREATE FUNCTION core_ends_from_facts() RETURNS TABLE (node uuid, ended bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, CASE WHEN f.body->>'op' = 'node.end' THEN f.id END FROM public.fact f
   WHERE f.source = 'core' AND f.body->>'op' IN ('node.end', 'node.unend') ORDER BY f.node, f.id DESC $$;

CREATE FUNCTION core_make_ended() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH changed AS (
    UPDATE public.node n SET ended = e.ended FROM public.node same LEFT JOIN public.core_ends_from_facts() e ON e.node = same.id
     WHERE same.id = n.id AND n.ended IS DISTINCT FROM e.ended RETURNING 1)
  SELECT count(*) FROM changed $$;

-- ---- inside

-- What each row must be if the rows one step further are right: the ways from a Node to a place are the link itself, if there is one, and the ways there from
-- everything it is linked to. As no link leads in a ring, only the right table answers this for every row. So the question is cheap, however many
-- ways there are; but it says that something is wrong and not where, for one wrong row makes others wrong.
CREATE FUNCTION core_inside_one_step() RETURNS TABLE (node uuid, within uuid, paths bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, w.within, sum(w.ways)::bigint FROM (
      SELECT l.src AS node, l.dst AS within, 1::bigint AS ways FROM public.link l WHERE l.kind = 5
      UNION ALL
      SELECT l.src, i.within, i.paths FROM public.link l JOIN public.inside i ON i.node = l.dst WHERE l.kind = 5) w
   GROUP BY 1, 2 $$;

-- The same from the links alone: every way is gone to its end and counted. A way that comes back to where it was stops, so that this ends even if there is a ring.
CREATE FUNCTION core_inside_from_links() RETURNS TABLE (node uuid, within uuid, paths bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE way(node, within) AS (
      SELECT l.src, l.dst FROM public.link l WHERE l.kind = 5
      UNION ALL
      SELECT way.node, l.dst FROM way JOIN public.link l ON l.kind = 5 AND l.src = way.within)
    CYCLE within SET in_a_ring USING gone_through
  SELECT way.node, way.within, count(*) FROM way WHERE NOT way.in_a_ring GROUP BY 1, 2 $$;

CREATE FUNCTION core_make_inside() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH made AS MATERIALIZED (SELECT * FROM public.core_inside_from_links()),
       gone AS (DELETE FROM public.inside i WHERE NOT EXISTS (SELECT 1 FROM made m WHERE m.node = i.node AND m.within = i.within) RETURNING 1),
       put  AS (INSERT INTO public.inside AS i (node, within, paths) SELECT m.node, m.within, m.paths FROM made m
                  ON CONFLICT (node, within) DO UPDATE SET paths = EXCLUDED.paths WHERE i.paths <> EXCLUDED.paths RETURNING 1)
  SELECT (SELECT count(*) FROM gone) + (SELECT count(*) FROM put) $$;

-- ---- holders

CREATE FUNCTION core_make_holders() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  WITH changed AS (
    UPDATE public.node n SET holders = must.holders FROM public.core_holders_of(ARRAY(SELECT id FROM public.node)) must
     WHERE must.node = n.id AND n.holders IS DISTINCT FROM must.holders RETURNING 1)
  SELECT count(*) FROM changed $$;

-- ---- links

-- The links as their Facts tell them. Each act left two Facts with one number, one on each Node (nodes/facts.sql): the last act says whether the link is there and
-- until when, the last time it was made says by whom and since when. When a Node is gone, its half and the link are gone with it.
CREATE FUNCTION core_links_from_facts() RETURNS TABLE (src uuid, dst uuid, kind smallint, until timestamptz, by uuid, at timestamptz)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH act AS (
      SELECT (f.body->>'lid')::bigint AS number, min(f.body->>'op') AS op, min((f.body->>'kind')::smallint) AS kind, min((f.body->>'until')::timestamptz) AS until,
             (array_agg(f.node) FILTER (WHERE f.body->>'side' = 'src'))[1] AS src, (array_agg(f.node) FILTER (WHERE f.body->>'side' = 'dst'))[1] AS dst,
             (array_agg(f.by))[1] AS by, min(f.at) AS at
        FROM public.fact f WHERE f.source = 'core' AND f.body ? 'lid' GROUP BY 1),
    last AS (SELECT DISTINCT ON (a.src, a.kind, a.dst) a.* FROM act a WHERE a.src IS NOT NULL AND a.dst IS NOT NULL ORDER BY a.src, a.kind, a.dst, a.number DESC),
    made AS (SELECT DISTINCT ON (a.src, a.kind, a.dst) a.* FROM act a WHERE a.op = 'link.add' ORDER BY a.src, a.kind, a.dst, a.number DESC)
  SELECT l.src, l.dst, l.kind, l.until, m.by, m.at FROM last l JOIN made m ON m.src = l.src AND m.kind = l.kind AND m.dst = l.dst WHERE l.op <> 'link.remove' $$;
