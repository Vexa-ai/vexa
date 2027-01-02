-- What happens in an install, from the question to the answer?
--
-- One road for a new Package, the next version, an earlier one and taking one out: read what came (1), compare it once with what stands (2), see what is in the way (3),
-- tell it (4), write it (5). All is told before anything is written. So a look tells the same as the write, and what is in the way does not hide the rest.
-- A look comes as `tries`. It writes too, for only so it meets what the laws refuse; the database itself never keeps what is tried (nodes/marks.sql).
SET ROLE core_owner;

-- ---- What is handed on from file to file

-- One Package of the request.
CREATE TYPE core_sent_package AS (
  place   int,        -- in the request
  name    text,
  version text,       -- none when it is taken out
  uses    jsonb,
  sent    jsonb,      -- its words; for one that goes back those of the earlier version. No "nodes" in it: it is taken out
  setup   uuid,       -- its Node at this Group. One that is not there yet has its id already
  before  jsonb,      -- the text of that Node now; none: it was never here
  gone    boolean     -- it was taken away
);

-- One Node that a Package brings, with an id in place of every name.
CREATE TYPE core_sent_node AS (
  place   int,
  package text,
  name    text,
  id      uuid,
  kind    text,
  body    jsonb,
  links   jsonb,      -- [{"kind": number, "to": id}]
  rights  jsonb,      -- of a Group it brings: [{"kind": 2 | 3, "who": id}]
  missing text[]      -- names nobody answers to
);

-- What happens to one Node. There is one for each Node that came, that goes, and for each Package itself (kind Setup).
CREATE TYPE core_install_step AS (
  package text,
  place   int,
  id      uuid,
  name    text,
  kind    text,
  act     text,       -- new, changed, back, gone, or kept: its text stays as it is
  body    jsonb,      -- the text it gets
  before  jsonb,      -- and the one it has
  rev     int,
  gets    jsonb,      -- links that begin: [{"src", "dst", "kind"}]
  loses   jsonb       -- links that end
);

-- ---- The door

-- * Installs, or only looks (`try_only`). The answer is the difference (4-tell.sql). It is written when it is the one that was `seen`, or holds `only_these` sorts of change.
CREATE FUNCTION core_install(packages json, at_group uuid, seen text DEFAULT NULL, only_these text[] DEFAULT NULL, decided jsonb DEFAULT NULL,
                             try_only boolean DEFAULT false) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE who uuid := public.core_who_installs(at_group, try_only); packs public.core_sent_package[]; nodes public.core_sent_node[]; steps public.core_install_step[];
        request jsonb; answer jsonb; why text;
BEGIN
  IF coalesce(try_only, false)::int + (seen IS NOT NULL)::int + (only_these IS NOT NULL)::int <> 1 OR NOT coalesce(only_these, '{}') <@ '{new,changed,gone,back,gains,loses,misfits}'
     OR coalesce(jsonb_typeof(decided), 'object') <> 'object' THEN
    RAISE EXCEPTION 'say one of three: try_only, seen, or only_these with the sorts of change' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_only_one_installs(who, at_group);

  packs := ARRAY(SELECT p FROM public.core_sent_packages(packages::jsonb, at_group) p);
  nodes := ARRAY(SELECT n FROM public.core_sent_nodes(packs, at_group) n);
  steps := ARRAY(SELECT s FROM public.core_compare(packs, nodes, at_group) s);
  answer := public.core_tell(packs, nodes, steps, at_group, who, coalesce(decided, '{}'));
  request := jsonb_build_object('packages', packages::jsonb, 'group', at_group, 'decided', decided, 'who', who);
  answer := answer || jsonb_build_object('seen', public.core_number_of(request, answer));

  why := CASE WHEN try_only THEN NULL
              WHEN seen <> answer->>'seen' THEN 'changed_since'
              WHEN answer->'in_the_way' <> '[]' THEN 'in_the_way'
              WHEN only_these IS NOT NULL AND public.core_more_than(only_these, answer) THEN 'not_only_these' END;
  IF why IS NOT NULL THEN
    RAISE EXCEPTION '%', CASE why WHEN 'changed_since' THEN 'it is another difference by now than the one that was seen' WHEN 'in_the_way' THEN 'something is in the way'
                                  ELSE 'more would happen than was named' END USING ERRCODE = '23514', CONSTRAINT = why, DETAIL = answer::text; END IF;
  IF answer->'in_the_way' = '[]' THEN PERFORM public.core_put_in(packs, steps, answer, at_group, who); END IF;
  IF NOT coalesce(try_only, false) THEN PERFORM public.core_count_anew(); END IF;      -- for whoever reads next
  RETURN answer;
END$$;

-- PostgreSQL plans by what it counted last, and it counts at any moment: after a look that was taken back it finds large tables with next to nothing in them. So a write counts
-- what it has written itself. Until it is done nobody else counts these tables; one who is at it just now is waited for, and PostgreSQL's own count gives way to it.
-- The columns are named, so that the words and names of the indexes are not worked out for it.
CREATE FUNCTION core_count_anew() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN ANALYZE public.node (id, kind, owner, by, seq, at, ended, holders, stands), public.link, public.inside; END$$;

-- ---- Who, when, and what was seen

-- A Keeper of this Group, by their own hand, who signed in just before. Gives the caller.
CREATE FUNCTION core_who_installs(at_group uuid, looks boolean) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.node g WHERE g.id = at_group AND g.kind = 'Group' AND g.ended IS NULL) OR NOT public.core_sees_all(ARRAY[at_group]) THEN
    PERFORM public.core_refuse(NULL); END IF;
  IF looks AND public.core_comes_by('tries') <> 'yes' THEN RAISE EXCEPTION 'a look is asked as `tries`: it writes, and nothing of it is kept' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_must_keep(at_group, looks => coalesce(looks, false));
  PERFORM public.core_refuse(public.core_may_install(at_group), public.core_all_group());
  RETURN public.core_caller();
END$$;

-- One install at a Group, and one of a person. A Group and one inside it do not install at once either, for a name of the one is taken for the other. Nobody waits.
CREATE FUNCTION core_only_one_installs(who uuid, at_group uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE free boolean := pg_try_advisory_xact_lock(hashtextextended('core_install:' || who, 0)); u record;
BEGIN
  FOR u IN SELECT w."group", w.steps FROM public.core_groups_around(ARRAY[at_group]) w ORDER BY w.steps LOOP
    free := free AND CASE WHEN u.steps = 0 THEN pg_try_advisory_xact_lock(hashtextextended('core_install:' || u."group", 0))
                          ELSE pg_try_advisory_xact_lock_shared(hashtextextended('core_install:' || u."group", 0)) END;
  END LOOP;
  IF NOT free THEN RAISE EXCEPTION 'somebody is installing right now' USING ERRCODE = '55P03', CONSTRAINT = 'another_runs'; END IF;
END$$;

-- The number of all of it: the whole request, `decided` with it, the Group, who asks, and the answer, whatever order its lines came in.
CREATE FUNCTION core_number_of(request jsonb, answer jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT encode(sha256(convert_to($1::text || coalesce((SELECT string_agg(l.key || x.said::text, E'\n' ORDER BY l.key, x.said::text COLLATE "C")
                                                          FROM jsonb_each($2 - 'by') l CROSS JOIN LATERAL jsonb_array_elements(l.value) x(said)), ''), 'UTF8')), 'hex') $$;

-- Whether more happens than the sorts that may go in without a look: to the Nodes, to who may see them, or to what a Package tells agents and stands on. Many Nodes
-- that do not fit need one all the same.
CREATE FUNCTION core_more_than(only_these text[], answer jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM jsonb_array_elements(($2->'changes') || ($2->'says')) c WHERE c->>'change' <> ALL ($1))
      OR EXISTS (SELECT 1 FROM jsonb_array_elements($2->'access') a WHERE a->>'moves' <> ALL ($1))
      OR ('gone' <> ALL ($1) AND ($2->'goes' <> '[]' OR EXISTS (SELECT 1 FROM jsonb_array_elements($2->'left') l WHERE l->>'do' = 'go')))
      OR EXISTS (SELECT 1 FROM jsonb_array_elements($2->'fit') f WHERE (f->>'misfits')::bigint > 0
                    AND ('misfits' <> ALL ($1) OR (f->>'misfits')::numeric * 100 > (f->>'nodes')::numeric * public.core_number('install_misfits_percent')::numeric)) $$;
