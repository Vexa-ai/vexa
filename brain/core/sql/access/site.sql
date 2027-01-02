-- What goes out by a Site, and by whose eyes. A Site is a Node {"kind": "Site"}: pages somebody made for others, with the questions that stand on them (core/api/guests).
--
-- Whoever comes by the way called site gets a Node when two things are true of it, asked anew in every statement by the one rule of who sees (core_sees in rules.sql):
--   its maker sees it now      core_site_maker (rules.sql) gives that one, and only for somebody the Site is for
--   it is in the Site          core_in_site (rules.sql): it, or something above it, was shown there by a link of kind 10, nothing above it is marked inside_only,
--                              and whoever showed it there may change it
-- Above a Node stands what it lies in, a Collection or what a Package calls so ("brings": true on its LinkKind), at any depth. The no is asked of all that stands
-- there, the yes only of what lives.
-- The link gives no Right, and a guest gets only what a question of the Site names.
SET ROLE core_owner;

-- ---- Who may look, and with whose eyes

-- * What a Site is owned by, and has ended: for its maker, who asks why it is dark. NULL: nothing.
CREATE FUNCTION core_ended_above(site uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT o.id FROM public.link l JOIN public.node o ON o.id = l.dst AND o.ended IS NOT NULL WHERE l.src = $1 AND l.kind = 6 ORDER BY l.seq LIMIT 1); END$$;

-- * May the caller have the key of this link: the maker of the Site alone, by their own hand in a browser, where nothing acts but they.
CREATE FUNCTION core_is_my_link(site uuid, link uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.core_makes_site($1, by_hand => true) AND (SELECT public.core_is_site_link($2, s) FROM public.node s WHERE s.id = $1), false) $$;

-- ---- What is in it

-- By which kinds of links something comes with what it leads to: lying in a Collection, and those that a Package installed for «all» declares so. lives: nobody took it out. By one
-- that is gone nothing comes along any more, and what it kept inside stays there.
CREATE FUNCTION core_bringing() RETURNS TABLE (kind smallint, lives boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$      -- plpgsql: its plan is kept
BEGIN RETURN QUERY
  SELECT 5::smallint, true
  UNION ALL
  (WITH said AS MATERIALIZED (      -- first, by its index, as in core_is_decided: an install asks this for each link it writes, and what PostgreSQL has counted by then is wrong
      SELECT n.id, n.ended, public.core_json(n.body) AS body FROM public.node n WHERE n.kind = 'LinkKind')
  SELECT (said.body->>'code')::smallint, bool_or(NOT i.gone AND said.ended IS NULL)
    FROM said CROSS JOIN LATERAL public.core_brought_for_all(said.id) i
   WHERE said.body->'brings' = 'true' AND public.core_is_package_link(said.body->>'code') GROUP BY 1); END$$;

-- * All that stands above each of these, itself included. whole: nothing on that way has ended or is gone. marked: it says that it stays inside, and that reaches the one below. A circle
-- ends, for each line comes once.
CREATE FUNCTION core_above(ids uuid[]) RETURNS TABLE (id uuid, above uuid, whole boolean, marked boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan AS $$           -- of a few it goes step by step, of many through the whole table
#variable_conflict use_column
DECLARE kinds smallint[]; living smallint[];
BEGIN
  SELECT array_agg(b.kind), array_agg(b.kind) FILTER (WHERE b.lives) INTO kinds, living FROM public.core_bringing() b;
  RETURN QUERY
    WITH RECURSIVE up(id, above, whole) AS (
      SELECT n.id, n.id, n.ended IS NULL FROM public.node n WHERE n.id = ANY (core_above.ids)
      UNION
      SELECT up.id, n.id, up.whole AND n.ended IS NULL AND l.kind = ANY (living) FROM up JOIN public.link l ON l.src = up.above AND l.kind = ANY (kinds) JOIN public.node n ON n.id = l.dst),
    inside AS MATERIALIZED (SELECT m.id FROM public.node m WHERE m.inside_only AND m.id = ANY (ARRAY(SELECT DISTINCT up.above FROM up)))
    SELECT up.id, up.above, up.whole, up.above IN (SELECT i.id FROM inside i) AND NOT (up.above <> up.id AND public.core_mark_passes(up.id, up.above)) FROM up;
END$$;

-- Does this mark not reach this Node. Whom it reaches is judged when something is filed below it, and when the mark is put on: every Node below that whoever does it may change. What is not
-- theirs to change a quiet Fact says it passes by, and so it stays, whatever becomes of them, until it is judged anew. Without a word it holds.
CREATE FUNCTION core_mark_passes(node uuid, mark uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN coalesce((SELECT f.body->>'op' = 'mark.passes' FROM public.fact f WHERE f.node = $1 AND f.body->>'kind' = 'mark' AND f.source = 'core' AND f.body->>'mark' = $2::text ORDER BY f.at DESC, f.id DESC LIMIT 1), false); END$$;

-- Each mark on this Node or above it, and whether it reaches this one.
CREATE FUNCTION core_marks_above(node uuid) RETURNS TABLE (mark uuid, holds boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT a.above, bool_or(a.marked) FROM public.core_above(ARRAY[$1]) a JOIN public.node m ON m.id = a.above AND m.inside_only GROUP BY a.above; END$$;

CREATE FUNCTION core_judge_mark() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE below uuid[]; marks uuid[]; reach uuid[]; kinds constant smallint[] := ARRAY(SELECT b.kind FROM public.core_bringing() b);
BEGIN
  IF public.core_marked('erase') THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME = 'node' THEN marks := ARRAY[NEW.id]; reach := marks; below := array_remove(public.core_comes_with(ARRAY[NEW.id]), NEW.id);
  ELSIF NEW.kind = ANY (kinds) THEN
    SELECT array_agg(a.mark), array_agg(a.mark) FILTER (WHERE a.holds) INTO marks, reach FROM public.core_marks_above(NEW.dst) a;
    IF marks IS NOT NULL THEN below := public.core_comes_with(ARRAY[NEW.src]); END IF; END IF;
  PERFORM public.core_add_fact(j.node, CASE WHEN j.reached THEN 'mark.reaches' ELSE 'mark.passes' END, jsonb_build_object('kind', 'mark', 'mark', j.mark, 'quiet', true))
     FROM (SELECT b.node, m.mark, coalesce(m.mark = ANY (reach), false) AND b.node IN (SELECT public.core_mark_reaches(below)) AS reached,
                  public.core_mark_passes(b.node, m.mark) AS passed
             FROM unnest(below) b(node) CROSS JOIN unnest(marks) m(mark) WHERE b.node <> m.mark) j
    WHERE CASE WHEN j.reached THEN j.passed ELSE NOT j.passed AND (TG_TABLE_NAME = 'node' OR NOT EXISTS (SELECT 1 FROM public.core_above(ARRAY[j.node]) a WHERE a.above = j.mark)) END;      -- another way may keep it already
  RETURN NEW;
END$$;
CREATE TRIGGER d_mark BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5 OR NEW.kind >= 100) EXECUTE FUNCTION core_judge_mark();
CREATE TRIGGER d_mark AFTER UPDATE OF inside_only ON node FOR EACH ROW WHEN (NEW.inside_only AND NOT OLD.inside_only) EXECUTE FUNCTION core_judge_mark();

-- * How many Nodes below this one its mark does not reach, for whoever may change it. Only the number: they may not see them.
CREATE FUNCTION core_mark_misses(node uuid) RETURNS bigint LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT count(*) FROM public.node n CROSS JOIN LATERAL unnest(public.core_comes_with(ARRAY[n.id])) b(id) WHERE n.id = $1 AND n.inside_only AND public.core_may_change(n.id) AND public.core_mark_passes(b.id, n.id)); END$$;

-- * What would go out along with this in the name of somebody who shows what stands above, and is not the caller's to show. to: what it is put into; NULL: it gets out of its mark, or lives
-- again where it is. In the caller's own name nothing goes out that is not theirs, so what others tied to it stays in and stops nobody. core_may asks it before anything is let out.
-- Decides nothing: it gathers what goes out along, and core_has_all answers.
CREATE FUNCTION core_not_to_show(node uuid, "to" uuid DEFAULT NULL) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE along constant uuid[] := public.core_below(ARRAY(SELECT l.src FROM public.link l JOIN public.core_bringing() b ON b.kind = l.kind AND b.lives WHERE l.dst = $1),
                                                   ARRAY(SELECT DISTINCT s.by FROM public.core_above(ARRAY[coalesce($2, $1)]) a JOIN public.link s ON s.src = a.above AND s.kind = 10));
BEGIN RETURN QUERY SELECT unnest(along) EXCEPT SELECT s FROM public.core_has_all((public.core_acting()).account, 'show', along) s; END$$;

-- * Does something go out by it: to make this link puts something into what a Site shows; to end it takes the last mark from what it starts from, or from what lies below. What is above only
-- by way of this same Node keeps nothing: it would go with the link.
-- The lock: two at once, each ending one of two such links, would each still find the other.
CREATE FUNCTION core_lets_out(l public.link, ends boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kinds constant smallint[] := ARRAY(SELECT b.kind FROM public.core_bringing() b); keeps uuid[];
BEGIN
  IF l.kind <> ALL (kinds) THEN RETURN false; END IF;
  IF NOT ends THEN RETURN EXISTS (SELECT 1 FROM public.core_in_sites(ARRAY[l.dst])); END IF;
  PERFORM pg_advisory_xact_lock(7010, hashtext(l.src::text));
  keeps := ARRAY(SELECT DISTINCT a.above FROM public.core_above(ARRAY[l.src]) a WHERE a.marked);
  RETURN EXISTS (SELECT 1 FROM public.core_marks_above(l.dst) d
                  WHERE d.mark = ANY (keeps) OR EXISTS (SELECT 1 FROM public.core_above(public.core_comes_with(ARRAY[l.src])) a WHERE a.marked AND a.above = d.mark))
     AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.src AND n.inside_only)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.src = l.src AND o.kind = ANY (kinds) AND (o.dst, o.kind) <> (l.dst, l.kind)
                       AND (SELECT bool_or(a.above = ANY (keeps)) AND NOT bool_or(a.above = l.src) FROM public.core_above(ARRAY[o.dst]) a));
END$$;

-- All that comes with these, themselves included, as far as it lives. It asks nobody what they see and passes over no mark: whoever uses it does.
CREATE FUNCTION core_comes_with(tops uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE kinds smallint[] := ARRAY(SELECT b.kind FROM public.core_bringing() b WHERE b.lives);
BEGIN
  RETURN ARRAY(
    WITH RECURSIVE down(id) AS (
      SELECT n.id FROM public.node n WHERE n.id = ANY (tops) AND n.ended IS NULL
      UNION
      SELECT n.id FROM down JOIN public.link l ON l.dst = down.id AND l.kind = ANY (kinds) JOIN public.node n ON n.id = l.src AND n.ended IS NULL)
    SELECT down.id FROM down);
END$$;

-- Of that what one of those who show it may show: nothing else is in a Site. More than the Setting find_sort_most is refused, and never cut short in silence.
CREATE FUNCTION core_below(tops uuid[], showers uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE along constant uuid[] := CASE WHEN showers <> '{}' THEN public.core_comes_with(tops) END; most int := public.core_number('find_sort_most')::int; found uuid[];
BEGIN
  found := ARRAY(SELECT DISTINCT f.node FROM unnest(showers) s(id) CROSS JOIN LATERAL public.core_has_all(s.id, 'show', along) f(node));
  IF cardinality(found) > most THEN RAISE EXCEPTION 'more than % Nodes are in this Site', most USING ERRCODE = '54000'; END IF;
  RETURN found;
END$$;

-- * All that comes into this Site, or with one thing that was put there.
CREATE FUNCTION core_comes_into(site uuid, top uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tops uuid[]; showers uuid[];
BEGIN
  SELECT array_agg(l.src), array_agg(DISTINCT l.by) INTO tops, showers FROM public.link l WHERE l.dst = $1 AND l.kind = 10 AND l.src = coalesce($2, l.src);
  RETURN public.core_below(tops, showers);
END$$;

-- * What was put into a Site.
CREATE FUNCTION core_shown_in(site uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN ARRAY(SELECT l.src FROM public.link l JOIN public.node n ON n.id = l.src AND n.ended IS NULL WHERE l.dst = $1 AND l.kind = 10 ORDER BY l.seq); END$$;

-- * Those of these that go out by any Site: one is shown there, or something it comes along with, or it is a Site itself.
CREATE FUNCTION core_in_sites(nodes uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  SELECT n.id FROM public.node n WHERE n.id = ANY ($1) AND n.kind = 'Site'
  UNION SELECT a.id FROM public.core_above($1) a GROUP BY a.id HAVING NOT bool_or(a.marked) AND bool_or(EXISTS (SELECT 1 FROM public.link s WHERE s.src = a.above AND s.kind = 10 OFFSET 0)); END$$;
