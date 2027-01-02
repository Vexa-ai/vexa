-- THE SINGLE SOURCE OF TRUTH FOR ACCESS. Who may do what, and who sees what, is decided in this file alone, and every other way is forbidden: a rule, an act and a key stand here, and
-- where one is changed here the behaviour changes everywhere. Three rules say which Right somebody has:
--
--   given    «An Account or a Group has a Right in a Group.» «The Right of a Group is the Right of everybody in it.»
--   holds    «What is set in a Group holds for all that stands in it, and nowhere else.» «Of several Rights the highest counts, of several limits the lowest.»
--   closed   «Into a closed Group no Right comes from outside. A limit does.»
--
-- And five say what comes of it:
--
--   judged   «An act is judged when it is done, for every Node it reaches.» What guests see after it is shown by it.
--   gives    «Nobody gives more than they have, and not for longer. What was given stays when the giver goes.» To open a Group, or move an open one, gives all around what is open in it.
--   name     «What works in the name of somebody reaches what they may reach now, and no more»: a Site, a program, a key, an agent at a job.
--   told     «A Right and a limit are told to both their ends, and any other tie to whoever sees both.»
--   whole    «A Group is one thing for whoever keeps the one around it: they move it and delete it whole, and do not look inside.»
--
-- All of it rests on these lines:
--   node.stands   the one Group a Node stands in; for a Group, the one around it; for a person or an agent, their own closed one, and that of an agent stands in the one of its person
--   node.closed   a Group that is closed
--   link  2 see · 3 change · 4 keep             an Account or a Group has this Right in a Group. Whoever is in the whole Brain has such a line there too: a guest has none
--         7 lies in                             a Node lies in one more Group
--        11 nothing · 12 see · 13 change        in this Group somebody goes at most so far: an Account, a Package, or a Group that stands in there, and then everybody in that one
--       110 installed                           a Group has this Package
--   No Right comes of these: 5 is filed in a Collection or a Package · 6 belongs to a Node and ends with it · 10 is shown in a Site. The mark (node.inside_only) keeps a Node, and all that is
--   filed below it, out of every Site. The sweep (core_marked) is the Brain at work by itself on what it keeps in order: then nobody is asked for a Right.
-- A Right is a number here: 0 nothing, 1 see, 2 change, 3 keep. «See reads. Change writes. Keep decides who may do what. Each holds the one before it.»
--
-- It is long because every decision of access is here, those too that only one page asks: everybody else asks by a name and decides nothing (shared/checks/one-place-for-rights). Its parts:
--   which Right somebody has · which Right each act needs · by which key somebody comes, and in whose name · what the caller sees · what a guest gets by a Site · what the caller may do ·
--   what keeps the rules whole
-- A * before what is said of a function: other files call it too. Without one it is asked in this file alone.
-- A trap in PostgreSQL: least, max and bool_and pass over a NULL. Where a NULL means that somebody has nothing, it is made a 0 before.
SET ROLE core_owner;

-- * What a link of this kind sets; NULL: nothing. By these words everybody else speaks of them.
CREATE FUNCTION core_means(kind smallint) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN $1 BETWEEN 2 AND 4 THEN 'right' WHEN $1 = 7 THEN 'lies_in' WHEN $1 BETWEEN 11 AND 13 THEN 'limit' WHEN $1 = 110 THEN 'package' END $$;
-- The three Rights, by the words everybody else calls them. A Right is the place of its word here.
CREATE FUNCTION core_right_words() RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT '{see,change,keep}'::text[] $$;
-- * The Right that is called so; NULL: none is.
CREATE FUNCTION core_right_of(word text) RETURNS int LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT array_position(public.core_right_words(), $1) $$;
-- * Does what has this last day hold at that time. NULL: it has none, and holds for good.
CREATE FUNCTION core_still_holds(until timestamptz, at timestamptz) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT $1 IS NULL OR $1 > $2 $$;

-- ═══ Which Right somebody has: given, holds, closed ═══════════════════════════════════════════════════════════════════

-- * The way from each of these Groups outwards: itself, the one around it, and so on. open: nothing closed lies between, so a Right from there comes in; and none from anywhere while
-- this Group is deleted, or one around it. ever: as if none had been; back: as if these had not. CYCLE: a fault in `stands` must not hang every question here.
CREATE FUNCTION core_groups_around(groups uuid[], ever boolean DEFAULT false, back uuid[] DEFAULT '{}') RETURNS TABLE (start uuid, "group" uuid, steps int, open boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH RECURSIVE way AS (
    SELECT g.id AS start, g.id AS "group", 0 AS steps, true AS open, g.ended IS NULL OR coalesce(g.id = ANY ($3), false) AS lives, g.stands, g.closed FROM public.node g WHERE g.id = ANY ($1) AND g.kind = 'Group'
    UNION ALL
    SELECT w.start, g.id, w.steps + 1, w.open AND NOT w.closed, g.ended IS NULL OR coalesce(g.id = ANY ($3), false), g.stands, g.closed FROM way w JOIN public.node g ON g.id = w.stands
  ) CYCLE "group" SET ring USING passed
  SELECT w.start, w."group", w.steps, w.open AND ($2 OR bool_and(w.lives) OVER (PARTITION BY w.start)) FROM way w WHERE NOT w.ring; END$$;

-- * How far these go at most in each Group: the lowest limit on the way outwards, for them or for a Group on that way. In one that was deleted, nowhere; back: as if these had not been.
-- freed: a limit set in one of these does not count, NULL: none does. alone: only what holds them alone counts: no limit for a Group, and no deletion.
CREATE FUNCTION core_at_most(who uuid[], groups uuid[], back uuid[] DEFAULT '{}', freed uuid[] DEFAULT '{}', alone boolean DEFAULT false) RETURNS TABLE ("group" uuid, at_most int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH way AS MATERIALIZED (SELECT * FROM public.core_groups_around($2, ever => $5, back => $3))
  SELECT w.start, CASE WHEN bool_or(w.open) THEN coalesce(min(l.kind) FILTER (WHERE (l.src = ANY ($1) OR n.start IS NOT NULL AND NOT $5) AND w."group" <> ALL ($4)) - 11, 3) ELSE 0 END
    FROM way w LEFT JOIN LATERAL (SELECT x.src, x.kind FROM public.link_other x WHERE x.dst = w."group" AND x.kind BETWEEN 11 AND 13 OFFSET 0) l ON true      -- only the lines of these Groups are read
               LEFT JOIN way n ON n.start = w.start AND n."group" = l.src
   GROUP BY w.start; END$$;

-- * An Account or a Group, and with an agent its person: «An agent has at most what its person has.» NULL: one of them is not there or has ended, and it has nothing anywhere.
CREATE FUNCTION core_with_its_person(account uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (
  SELECT CASE WHEN n.kind <> 'Program' THEN ARRAY[n.id] WHEN p.id IS NOT NULL THEN ARRAY[n.id, p.id] END
    FROM public.node n LEFT JOIN public.node p ON p.id = n.owner AND public.core_kind_of_person(p.kind) AND p.ended IS NULL
   WHERE n.id = $1 AND n.ended IS NULL AND (n.kind = 'Group' OR public.core_kind_of_account(n.kind))); END$$;

-- * In which Groups it was given a Right: itself, or by a Group it is in, to any depth, and no further than it goes in that one. What follows for the Groups inside is not in it. lasts: only
-- what lasts longer than until then counts. freed: as in core_at_most. alone: what was given, however far it goes in that one. All at once, never one by one: somebody may be in thousands.
CREATE FUNCTION core_is_in(who uuid, lasts timestamptz DEFAULT now(), back uuid[] DEFAULT '{}', freed uuid[] DEFAULT '{}', alone boolean DEFAULT false) RETURNS TABLE ("group" uuid, "right" int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE bound constant uuid[] := public.core_with_its_person($1);
BEGIN IF bound IS NULL THEN RETURN; END IF;
  RETURN QUERY
    WITH RECURSIVE
      found AS (SELECT $1 AS id UNION SELECT r.dst FROM found f JOIN public.link_right r ON r.src = f.id WHERE public.core_still_holds(r.until, $2)),
      most  AS MATERIALIZED (SELECT * FROM public.core_at_most(bound, ARRAY(SELECT f.id FROM found f), $3, $4)),
      is_in AS (SELECT $1 AS id, 3 AS "right", coalesce((SELECT m.at_most FROM most m WHERE m."group" = $1), 3) AS at_most, NULL::int AS given      -- a Group that is in one of its own leads back to itself
                UNION
                SELECT r.dst, least(r.kind - 1, i.at_most, m.at_most), m.at_most, least(r.kind - 1, i.at_most) FROM is_in i JOIN public.link_right r ON r.src = i.id AND public.core_still_holds(r.until, $2)
                  JOIN most m ON m."group" = r.dst WHERE i."right" > 0 AND i.at_most > 0)
    SELECT i.id, max(CASE WHEN $5 THEN i.given ELSE i."right" END) FROM is_in i WHERE i.given IS NOT NULL AND ($5 OR i."right" > 0) GROUP BY i.id; END$$;

-- * THE RIGHT of an Account in each of these Groups: the highest it was given there or around, as far as it is open, and under the lowest limit. Of a Group: what everybody in it has.
-- package: one that works for it. «Where it is put on it works for somebody, and never keeps.» back: as if these Groups had not been deleted, and no other:
-- one that was gives nobody anything. at_least: only where it is so much. freed: as in core_at_most. alone: as in core_at_most, for these Groups and not for how they come there.
CREATE FUNCTION core_rights(account uuid, groups uuid[], package uuid DEFAULT NULL, lasts timestamptz DEFAULT now(), back uuid[] DEFAULT '{}', at_least int DEFAULT 0, freed uuid[] DEFAULT '{}', alone boolean DEFAULT false)
RETURNS TABLE ("group" uuid, "right" int, at_most int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE bound constant uuid[] := public.core_with_its_person($1); package_most constant int := (SELECT k.at_most FROM public.core_keys() k WHERE k.key = 'automation');
BEGIN IF bound IS NULL OR $2 = '{}' THEN RETURN; END IF;
  RETURN QUERY
    WITH way   AS MATERIALIZED (SELECT * FROM public.core_groups_around($2, ever => $8, back => $5)),
         given AS MATERIALIZED (SELECT b.id, i."group", i."right" FROM unnest(bound) b(id) CROSS JOIN LATERAL public.core_is_in(b.id, $4, $5, $7, $8) i),
         each  AS (SELECT w.start, b.id, coalesce(max(g."right") FILTER (WHERE w.open), 0) AS "right"
                     FROM way w CROSS JOIN unnest(bound) b(id) LEFT JOIN given g ON g.id = b.id AND g."group" = w."group" GROUP BY w.start, b.id),
         on_it AS (SELECT w.start FROM way w JOIN public.link_other i ON i.src = w."group" AND i.dst = $3 AND i.kind = 110 JOIN public.node p ON p.id = i.dst AND p.ended IS NULL)
    SELECT * FROM (SELECT e.start, least(min(e."right"), m.at_most, CASE WHEN $3 IS NOT NULL THEN CASE WHEN e.start IN (SELECT o.start FROM on_it o) THEN package_most ELSE 0 END END) AS "right", m.at_most
      FROM each e JOIN public.core_at_most(bound || $3, $2, $5, $7, $8) m ON m."group" = e.start GROUP BY e.start, m.at_most) has WHERE has."right" >= $6; END$$;

-- * Where each of these is found, and how far a Right there goes on it: a Node where it stands and where it lies; a Group in itself, and seen around it unless it is closed; an Account in
-- its own Group, and seen where it was given a Right, but not in the whole Brain. home: that is where it stands.
CREATE FUNCTION core_seen_from(nodes uuid[]) RETURNS TABLE (node uuid, "group" uuid, most int, home boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  SELECT p.node, p."group", CASE WHEN n.kind = 'Group' AND p.stands THEN 1 ELSE 3 END, p.stands FROM public.core_places($1) p
         CROSS JOIN LATERAL (SELECT x.kind, x.closed FROM public.node x WHERE x.id = p.node OFFSET 0) n WHERE NOT (n.kind = 'Group' AND n.closed AND p.stands)
  UNION ALL SELECT n.id, n.id, 3, false FROM public.node n WHERE n.id = ANY ($1) AND n.kind = 'Group'
  UNION ALL SELECT DISTINCT r.src, r.dst, 1, false FROM public.link_right r CROSS JOIN LATERAL (SELECT x.kind FROM public.node x WHERE x.id = r.src OFFSET 0) n
             WHERE n.kind <> 'Group' AND r.src = ANY ($1) AND r.dst <> public.core_all_group() AND public.core_still_holds(r.until, now()); END$$;

-- * THE RIGHT of an Account on each of these Nodes: the highest where it is found, for a Node under the limit where it stands. What a Group or an Account is called only its Keeper
-- changes. Whoever was in a Group that was deleted sees that it was, and no more. home: the Right where it stands, for a closed Group too. Where it has nothing, no line; and nobody, and
-- what is no Account, has nothing.
CREATE FUNCTION core_rights_on(account uuid, nodes uuid[], package uuid DEFAULT NULL) RETURNS TABLE (node uuid, "right" int, home int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN IF NOT public.core_is_account($1) THEN RETURN; END IF;
  RETURN QUERY
  WITH place AS MATERIALIZED (SELECT * FROM public.core_seen_from($2)
                               UNION ALL SELECT n.id, n.stands, 0, true FROM public.node n WHERE n.id = ANY ($2) AND n.kind = 'Group' AND n.closed AND n.stands IS NOT NULL),
       has   AS MATERIALIZED (SELECT * FROM public.core_rights($1, ARRAY(SELECT DISTINCT p."group" FROM place p), $3)),
       found AS (SELECT p.node, max(least(h."right", p.most)) AS "right", min(h.at_most) FILTER (WHERE p.home) AS at_most, max(h."right") FILTER (WHERE p.home) AS home
                   FROM place p JOIN has h ON h."group" = p."group" GROUP BY p.node),
       was   AS MATERIALIZED (SELECT r.* FROM public.node n CROSS JOIN LATERAL public.core_rights($1, ARRAY[n.id], $3, back => ARRAY[n.id]) r WHERE n.id = ANY ($2) AND n.kind = 'Group' AND n.ended IS NOT NULL)
  SELECT * FROM (
    SELECT n.id, CASE WHEN n.kind <> 'Group' AND NOT public.core_kind_of_account(n.kind) THEN least(f."right", f.at_most)
                      WHEN f."right" = 3 THEN 3 ELSE least(greatest(f."right", w."right", 0), 1) END AS "right", coalesce(f.home, 0)
      FROM public.node n LEFT JOIN found f ON f.node = n.id LEFT JOIN was w ON w."group" = n.id WHERE n.id = ANY ($2)) it WHERE it."right" > 0; END$$;
-- * Has this Account at least this Right in this Group.
CREATE FUNCTION core_has_right(account uuid, "group" uuid, "right" int) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_rights($1, ARRAY[$2], at_least => $3)); END$$;

-- ═══ Which Right each act needs: judged, whole ════════════════════════════════════════════════════════════════════════

-- Every act there is, the Right it needs, and where. here: on the Node or the Group itself. home: in the Group it stands in. there: in the Group it goes to, where one is named. over: in
-- the Group that is given or taken, or where the Node or the Account stands that is. both: what the Group and who comes in have said yes to. either: one of its lines is enough.
CREATE FUNCTION core_acts() RETURNS TABLE (act text, "right" int, place text, either boolean) LANGUAGE sql IMMUTABLE AS $$ VALUES
    ('see',    1, 'here',  false),   -- See a Node, read what a service holds for it, go out where each signs in for themselves
    ('write',  2, 'here',  false),   -- Write, tie, file or delete a Node
    ('recall', 2, 'here',  false),   -- Read what a Node was before, and its history
    ('use',    2, 'here',  false),   -- Go out with the key somebody gave a Connection. Who works by itself: what everybody may use who works there
    ('show',   3, 'home',  false),   -- Let a Node out: show it in a Site, put it or bring it back into what one shows, take its mark away
    ('hear',   3, 'home',  false),   -- Hear the recording of a Node
    ('share',  3, 'home',  false),   -- Let a Node lie in one more Group
    ('share',  2, 'there', false),
    ('make',   2, 'there', false),   -- Make a Node or a Group
    ('give',   3, 'here',  false),   -- Give a Right to somebody one sees, who says yes
    ('join',   1, 'both',  false),   -- Come into a Group, with the lower of the two Rights that both have said yes to
    ('take',   3, 'here',  true),    -- Take back a Right, or a Node that lies there. Their own one everybody may give up
    ('take',   3, 'over',  true),
    ('decide', 3, 'here',  false),   -- Name a Group, set a limit, a Setting, a Package or how jobs are done in it, open or close it
    ('move',   3, 'home',  false),   -- Move a Group
    ('move',   3, 'there', false),
    ('delete', 3, 'here',  true),    -- Delete a Group
    ('delete', 3, 'home',  true) $$;

-- Which act it is to make a link, and to end it, and on which of its two Nodes; to: the other one, where the act goes to it. NULL as the act: the one by which a Node of that Kind is changed.
-- either: of these lines one is enough. All the others are asked, and the first no is told. comes_along: beside the others, where something goes out with it into a Site, or may after.
CREATE FUNCTION core_link_acts() RETURNS TABLE (link text, ends boolean, act text, which text, "to" text, either boolean) LANGUAGE sql IMMUTABLE AS $$ VALUES
    ('comes_along', false, 'show',   'src', 'dst', false),
    ('comes_along', true,  'show',   'src', NULL,  false),
    ('right',       false, 'give',   'dst', 'src', false),
    ('right',       true,  'take',   'dst', 'src', false),
    ('lies_in',     false, 'share',  'src', 'dst', false),
    ('lies_in',     true,  'take',   'dst', 'src', false),
    ('limit',       false, 'decide', 'dst', 'src', false),
    ('limit',       true,  'decide', 'dst', NULL,  false),
    ('package',     NULL,  'decide', 'src', NULL,  false),
    ('in',          false, 'see',    'src', NULL,  false),   -- 5: in a Collection, or what a Package brought
    ('in',          false, 'write',  'dst', NULL,  false),
    ('in',          true,  'write',  'dst', NULL,  true),    -- whoever may change a Node takes it out, and unties it
    ('in',          true,  'write',  'src', NULL,  true),
    ('shown_in',    false, 'show',   'src', 'dst', false),   -- 10: in a Site. Whoever did either half ends it
    ('shown_in',    false, 'write',  'dst', NULL,  false),
    ('shown_in',    true,  'write',  'dst', NULL,  true),
    ('shown_in',    true,  'show',   'src', 'dst', true),
    ('other',       false, 'see',    'dst', NULL,  false),   -- owned by, and every one that a Package named
    ('other',       false, NULL,     'src', NULL,  false),
    ('other',       true,  NULL,     'src', NULL,  true),
    ('other',       true,  'write',  'dst', NULL,  true) $$;

-- The Right an act needs on the Node itself, and in the Group it stands in; 0: none there. For whoever asks it of many at once, of an act whose every line counts.
CREATE FUNCTION core_needs(act text) RETURNS TABLE (here int, home int) LANGUAGE sql IMMUTABLE ROWS 1 SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(max(a."right") FILTER (WHERE a.place = 'here'), 0), coalesce(max(a."right") FILTER (WHERE a.place = 'home'), 0) FROM public.core_acts() a WHERE a.act = $1 $$;
-- Are these two Rights enough for that.
CREATE FUNCTION core_enough("right" int, home int, needs_here int, needs_home int) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT $1 >= $3 AND $2 >= $4 $$;

-- * By which act a Node of this Kind is made or changed: most are written. What sets something for others is decided: a Group, an Account, a Grant, by which somebody acts for a person, and
-- what a Package calls so, as a page that says how jobs are done. ends: by which one it ends or comes back. A Group is deleted whole. goes_out: it comes back into what a Site shows.
CREATE FUNCTION core_act_for(kind text, ends boolean DEFAULT false, goes_out boolean DEFAULT false) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN $2 AND $1 = 'Group' THEN 'delete' WHEN $3 THEN 'show'
                  WHEN $1 IN ('Group', 'Grant') OR public.core_kind_of_account($1) OR public.core_is_decided($1) THEN 'decide' ELSE 'write' END; END$$;

-- ═══ By which key somebody comes, and in whose name: name ═════════════════════════════════════════════════════════════

-- * Every key there is, and how far one goes with it at most. «The key somebody comes by is a limit too.»
CREATE FUNCTION core_keys() RETURNS TABLE (key text, at_most int) LANGUAGE sql IMMUTABLE AS $$ VALUES
    ('browser',    3),               -- a person, signed in on a page
    ('confirm',    3),               -- the same, on the confirm page
    ('machine',    2),               -- a person, by a key that lies on their machine
    ('program',    2),               -- an agent its person let in
    ('job',        2),               -- an agent at a job
    ('automation', 2),               -- a Package that works by itself
    ('connection', 1),               -- what a service sent
    ('site',       1),               -- a guest of a Site
    ('installer',  1),               -- a look before an install
    ('tries',      3),               -- the Brain, to try what a person would install; nothing of it is kept
    ('erase',      3),               -- the Brain, on the day a person is erased
    ('worker',     3),               -- the Brain itself, for a person who signed it
    ('asks',       0),               -- the Brain, to ask a person for an agent
    ('agent',      0),               -- the agent of the Brain, before it has a job
    ('signin',     0),               -- whoever signs in, before it is known who
    ('nobody',     0)                -- nobody
$$;

-- Who comes, and by which key. Where the Brain writes in the name of another for a while (core_write_as): that one, by the Brain's own key, and nothing else that was said holds.
CREATE FUNCTION core_who_comes() RETURNS public.core_acting LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting();
BEGIN RETURN CASE WHEN me.account IS DISTINCT FROM (public.core_said()).account THEN jsonb_populate_record(NULL::public.core_acting, jsonb_build_object('account', me.account, 'through', 'worker')) ELSE me END; END$$;

-- To which Groups it leads to keep these, so that one comes to keep them too: the open ones inside, and every one in which one of all these has the Right to keep, to any depth. It asks what
-- they could come to, not what they have: so no limit counts, and no last day. One that only sees may keep the next. Of these, what was deleted counts as it is when it is back, with the
-- closed Groups inside: whoever is in there keeps again what those keep. Nothing is asked beyond «all».
CREATE FUNCTION core_keeping_leads_to(groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH RECURSIVE way AS (SELECT g.id, 3 AS "right", g.ended IS NOT NULL AS gone FROM public.node g WHERE g.id = ANY ($1)
    UNION SELECT x.id, x."right", x.gone FROM way w CROSS JOIN LATERAL (SELECT r.dst, r.kind - 1, false FROM public.link_right r WHERE r.src = w.id
            UNION ALL SELECT n.id, w."right", w.gone OR n.ended IS NOT NULL FROM public.node n WHERE n.stands = w.id AND n.kind = 'Group' AND (w.gone OR NOT n.closed)) x(id, "right", gone)
     WHERE w.id <> public.core_all_group())
  SELECT DISTINCT w.id FROM way w WHERE w."right" = 3; END$$;

-- How far the caller goes by the key they came by, and why no further. In a session an agent works, whatever key it came by. groups: where the act needs keep; a login can be stolen, so
-- there they sign in again first: always for «all», for nobody is above it to put right what a stolen login did; where a Group asks for it, and in all that stands in it; and in what a
-- Package brought for the whole Brain, for whoever comes in there gets what its Automations may see of everybody. And so in every Group by which one comes to keep one of these.
CREATE FUNCTION core_by_key(groups uuid[] DEFAULT '{}') RETURNS TABLE (at_most int, no text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_who_comes();
BEGIN RETURN QUERY
  SELECT l.at_most, l.no FROM public.core_keys() k CROSS JOIN LATERAL (VALUES
    (1, CASE WHEN me.by_grant IS NOT NULL AND NOT public.core_grant_lives(me.by_grant) THEN 0 END,                      'the Grant this is done by is over'),
    (2, CASE WHEN me.only_look OR me.through = 'job' AND NOT public.core_job_is_taken(me.session)
            OR public.core_by_itself() AND public.core_works_in() IS NULL THEN 1 END,                                            'by this key one only looks'),
    (3, CASE WHEN me.session IS NOT NULL THEN (SELECT p.at_most FROM public.core_keys() p WHERE p.key = 'program') END,  'an agent asks, and its person says yes'),
    (4, CASE WHEN NOT me.fresh AND me.through IN ('browser', 'confirm') AND EXISTS (
        SELECT 1 FROM public.core_groups_around(ARRAY(SELECT public.core_keeping_leads_to($1))) w WHERE w.start = public.core_all_group() OR public.core_setting('keepers_sign_in_again', w."group") = 'true'
            OR EXISTS (SELECT 1 FROM public.core_installed() i WHERE i.at_group = public.core_all_group() AND i.id = (SELECT public.core_package_holding(w."group")))) THEN 2 END,  public.core_signed_in_now()),
    (5, k.at_most,                                                                                                   'only a person does this, by their own hand on a page')) l(nth, at_most, no)
   WHERE k.key = me.through AND l.at_most IS NOT NULL ORDER BY l.at_most, l.nth LIMIT 1; END$$;

-- Does the caller work by itself, with nobody at the press: an agent at a job, or an Automation.
CREATE FUNCTION core_by_itself() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_who_comes();
BEGIN RETURN me.through IN ('job', 'automation') OR public.core_job_is_taken(me.session); END$$;

-- * Does the caller come by one of these keys: 'yes', or why not. For what no Right decides, such as what the Worker does, or where a yes is said.
CREATE FUNCTION core_comes_by(VARIADIC keys text[]) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN IF EXISTS (SELECT unnest($1) EXCEPT SELECT k.key FROM public.core_keys() k) THEN RAISE EXCEPTION 'there is no such key: %', $1 USING ERRCODE = '22023'; END IF;
  RETURN CASE WHEN (public.core_acting()).through = ANY ($1) THEN 'yes' ELSE 'by the key they came by nobody does this' END; END$$;

-- Lists that the Brain gives out by itself, and who may ask for one: by which keys one may for anybody, each for themselves, and whether an agent of theirs may too; keeper: whoever keeps it.
CREATE FUNCTION core_lists() RETURNS TABLE (list text, keys text[], agents boolean, keeper boolean) LANGUAGE sql IMMUTABLE AS $$ VALUES
    ('grants',      '{worker,agent,signin}'::text[],     false, false),      -- The Grants that somebody gave
    ('grant_to_me', '{worker,agent,signin,automation}',  false, false),      -- Whether one person lets this Automation act at one Connection
    ('settings',    '{worker,signin}',                   true,  true)        -- The Settings as they hold at a Group or an Account. None holds a secret
$$;
-- * May the caller ask for this list of this Account or Group: 'yes', or why not.
CREATE FUNCTION core_may_ask(list text, "of" uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting(); asks record;
BEGIN SELECT * INTO STRICT asks FROM public.core_lists() l WHERE l.list = $1;
  RETURN CASE WHEN public.core_comes_by(VARIADIC asks.keys) = 'yes' OR $2 = public.core_for_myself() OR asks.agents AND $2 IN (me.account, public.core_person()) THEN 'yes'
              WHEN asks.keeper THEN public.core_may_look($2) ELSE public.core_comes_by(VARIADIC asks.keys) END; END$$;

-- * May the caller look at this Group as its Keeper, whatever key they came by: 'yes', or why not. For whoever only looks. They see it, and each in whose name it is asked keeps it: an agent
-- and its person both. A guest looks with its maker's eyes, and who works by itself with those of its one Group: these keep nothing. A program was let see or change, never keep: so what
-- only a Keeper sees was not given to it, whoever let it in. why: false where many are asked and only the yes counts; then a no is NULL, and quick.
CREATE FUNCTION core_may_look("group" uuid, why boolean DEFAULT true) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE
  WHEN public.core_works_in() IS NULL AND (public.core_acting()).through <> 'site' AND public.core_may_see($1)
       AND (SELECT bool_and(public.core_has(a.account, 'decide', $1, package => a.package)) FROM public.core_askers() a) THEN 'yes'
  WHEN NOT $2 THEN NULL
  WHEN (public.core_acting()).through = 'program' AND EXISTS (SELECT 1 FROM public.node g WHERE g.id = $1 AND g.kind = 'Group') THEN
    format('only a person who keeps %s sees this: open it yourself', coalesce((SELECT public.core_json(g.body)->>'name' FROM public.node g WHERE g.id = $1), 'this Group'))
  ELSE public.core_may('decide', $1) END; END$$;

-- * Does a text of theirs count in this Group as that of a Keeper: a person who keeps it, or «all».
CREATE FUNCTION core_word_counts(who uuid, "group" uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_is_person($1) AND (public.core_has($1, 'decide', $2) OR public.core_has($1, 'decide', public.core_all_group())); END$$;
-- * Does what this Group installed count for everybody as the word of a Keeper: only at «all», where nobody but its Keeper installs.
CREATE FUNCTION core_install_counts("group" uuid) RETURNS boolean LANGUAGE sql STABLE AS $$ SELECT $1 = public.core_all_group() $$;

-- * Is this a guest: a person with no Right in the whole Brain. Whoever is unknown counts as one, and so does what is no Account: a stranger does not learn from the answer that some
-- Node is there.
CREATE FUNCTION core_is_guest(account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN coalesce((SELECT public.core_kind_of_person(n.kind) AND NOT public.core_has(n.id, 'see', public.core_all_group()) FROM public.node n WHERE n.id = $1 AND public.core_kind_of_account(n.kind)), true); END$$;

-- * Does a person do this by their own hand: signed in on a page, and in no session; with_key: by the key of their own machine too.
CREATE FUNCTION core_in_person(with_key boolean DEFAULT false) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting();
BEGIN RETURN me.session IS NULL AND me.through IN ('browser', 'confirm', CASE WHEN with_key THEN 'machine' END) IS TRUE; END$$;
-- * Is this they themselves, by their own hand and not by a Tool: 'yes', or why not.
CREATE FUNCTION core_themselves(account uuid, with_key boolean DEFAULT false) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN public.core_in_person($2) AND $1 = (public.core_acting()).account AND (public.core_acting()).tool IS NULL AND public.core_is_person($1) THEN 'yes' ELSE 'only they themselves, by their own hand' END; END$$;
-- * Have they signed in just now: 'yes', or why not. For what a stolen login could do for good.
CREATE FUNCTION core_signed_in_now() RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN (public.core_acting()).fresh THEN 'yes' ELSE 'sign_in_again: sign in again, and then do it' END; END$$;

-- * «Who works by itself works in one Group: it sees what stands where everybody in it has a Right, and writes what nobody else sees.» Which one: for an agent at a job the one where the Node of that job
-- stands; for an Automation the one that was named, else the own one of whom it works for. NULL: a person does it, or their agent before their eyes; or it has none, and only looks.
CREATE FUNCTION core_works_in() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting();
BEGIN RETURN CASE
    WHEN NOT public.core_by_itself()           THEN NULL
    WHEN public.core_job_is_taken(me.session)  THEN (SELECT n.stands FROM public.session s JOIN public.node n ON n.id = s.job WHERE s.id = me.session)
    ELSE coalesce(CASE me.through WHEN 'automation' THEN me.at_group END, public.core_group_of_their_own(public.core_done_for())) END; END$$;

-- * «Only its owner»: is this Node theirs, whatever Right anybody has on it. So it is with a program, a Grant, a Connection of one's own, and what waits for a yes.
CREATE FUNCTION core_is_theirs(node uuid, who uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$ SELECT EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND n.owner = $2) $$;
-- * The person behind the caller: what a program makes and gives, it makes and gives for them. For anybody else the caller itself; NULL when nobody signed in.
CREATE FUNCTION core_person() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT CASE WHEN me.through = 'program' AND me.account = (public.core_said()).account THEN me.acts_for ELSE me.account END FROM public.core_acting() me); END$$;
-- * For whom this is done: by a Grant an Automation works for the one who gave it, and what it makes stands with them. Else for core_person.
CREATE FUNCTION core_done_for() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me public.core_acting := public.core_acting();
BEGIN RETURN CASE WHEN me.through = 'automation' AND me.by_grant IS NOT NULL AND me.account = (public.core_said()).account THEN me.acts_for ELSE public.core_person() END; END$$;

-- * Who acts for themselves reads all that is theirs. A program, the job it took and a call from outside read only what both see: not whom their person knows.
-- A guest of a Site has nothing there that is theirs, and an agent at a job tells what it reads to all in its one Group.
CREATE FUNCTION core_for_myself() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT public.core_person() WHERE (SELECT count(*) FROM public.core_askers()) = 1 AND (public.core_acting()).through <> 'site' AND NOT public.core_job_is_taken((public.core_acting()).session)); END$$;

-- * May this be done for its person by their yes: they can act, the Grant it was given by lives, the program that does it is theirs, and each Node it follows is there for them, whoever
-- made it. job: before it is taken, they may write it too.
CREATE FUNCTION core_job_goes_on(person uuid, "grant" uuid, program uuid, follows uuid[], job uuid DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_is_person($1) AND ($5 IS NULL OR public.core_has($1, 'write', $5)) AND ($2 IS NULL OR public.core_grant_lives($2))
  AND ($3 IS NULL OR EXISTS (SELECT 1 FROM public.node p WHERE p.id = $3 AND p.kind = 'Program' AND p.owner = $1 AND p.ended IS NULL))
  AND NOT EXISTS (SELECT 1 FROM unnest($4) f WHERE NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = f AND n.ended IS NULL AND public.core_has($1, 'see', f))); END$$;

-- * May a job be done that asks for the word of its person: never once they said no, and where it needs their word first, only once they said yes. said: what they said last; NULL: nothing.
CREATE FUNCTION core_person_allows(said text, needs text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce($1 = 'true', coalesce($2, '') = '') $$;
-- * Is this the yes that this key was given for: this person said it, in this very Fact, and by the same Grant. asked: as it stands with the job; terms: as it was taken.
CREATE FUNCTION core_asked_for_it(asked jsonb, person uuid, terms jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT $1->'fact' = $3->'asked' AND $1->>'for' = $2::text AND $1->>'grant' IS NOT DISTINCT FROM $3->>'grant' $$;

-- * In whose name it is asked; each of them must be allowed it. An agent and its person; for a guest of a Site its maker; for an Automation whoever gave it a Grant; and with it the
-- Package that works. An Account of NULL is a line that may nothing.
CREATE FUNCTION core_askers() RETURNS TABLE (account uuid, package uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_who_comes(); works constant uuid := coalesce(me.tool, CASE WHEN me.through = 'automation' THEN me.account END); pack constant uuid := public.core_package_holding(works);
BEGIN RETURN QUERY
    SELECT CASE WHEN works IS NOT NULL AND pack IS NULL THEN NULL
                WHEN me.through = 'site' THEN public.core_site_maker(me.site, me.account)
                WHEN me.through = 'automation' AND me.by_grant IS NOT NULL THEN (SELECT g.owner FROM public.node g WHERE g.id = me.by_grant AND public.core_json(g.body)->>'automation' = me.account::text)
                ELSE me.account END, pack
    UNION ALL SELECT who, NULL FROM unnest(ARRAY[me.program, CASE WHEN me.through <> 'automation' THEN me.acts_for END]) who WHERE who IS NOT NULL; END$$;

-- ═══ What the caller sees: name, told ═════════════════════════════════════════════════════════════════════════════════

-- * Who is counted where it is asked what everybody in a Group may. Not an agent, for its person is, nor a Package: they show what they see to nobody.
CREATE FUNCTION core_is_counted(kind text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT $1 IN ('User', 'Account') $$;

-- * WHAT THE CALLER SEES of these, with the lowest Right of all in whose name it is asked, and no more than their key. The key `asks` sees what waits for its person's yes, a guest what is
-- in the Site. Whoever works in one Group sees what is found where everybody in that one has a Right, and where nobody of them is limited to nothing in the Group it stands in.
CREATE FUNCTION core_sees(ids uuid[]) RETURNS TABLE (id uuid, "right" int, home int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me constant public.core_acting := public.core_acting(); one constant uuid := public.core_works_in(); most constant int := (SELECT k.at_most FROM public.core_by_key() k); asked uuid[] := CASE
    WHEN me.through = 'asks' THEN ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY ($1) AND n.kind = 'Waiting' AND n.owner = me.account)
    WHEN most > 0 THEN CASE me.through WHEN 'site' THEN public.core_in_site($1, me.site) ELSE $1 END END;
BEGIN
  IF one IS NOT NULL THEN
    asked := ARRAY(
      WITH place AS MATERIALIZED (SELECT * FROM public.core_seen_from(asked)),
           open  AS MATERIALIZED (SELECT a.also AS "group" FROM public.core_all_of(ARRAY[one], ARRAY(SELECT DISTINCT p."group" FROM place p)) a),
           shut  AS MATERIALIZED (SELECT w.start AS "group", l.src AS who FROM public.core_groups_around(ARRAY(SELECT p."group" FROM place p WHERE p.home)) w
                                    JOIN public.link_other l ON l.dst = w."group" AND l.kind = 11 JOIN public.node n ON n.id = l.src AND public.core_is_counted(n.kind)),
           kept  AS MATERIALIZED (SELECT s."group" FROM shut s WHERE s.who IN (SELECT d.who FROM (SELECT DISTINCT s.who FROM shut s) d CROSS JOIN LATERAL public.core_rights(d.who, ARRAY[one]) has WHERE has."right" > 0))
      SELECT p.node FROM place p CROSS JOIN LATERAL (SELECT x.kind FROM public.node x WHERE x.id = p.node OFFSET 0) n GROUP BY p.node, n.kind HAVING bool_or(p."group" IN (SELECT o."group" FROM open o))
         AND (n.kind = 'Group' OR public.core_kind_of_account(n.kind) OR NOT coalesce(bool_or(p."group" IN (SELECT k."group" FROM kept k)) FILTER (WHERE p.home), false)));
  END IF;
  RETURN QUERY
    WITH asker AS MATERIALIZED (SELECT * FROM public.core_askers())
    SELECT r.node, least(min(r."right"), most), least(min(r.home), most) FROM asker a CROSS JOIN LATERAL public.core_rights_on(a.account, asked, a.package) r GROUP BY r.node HAVING count(*) = (SELECT count(*) FROM asker);
END$$;
-- * Does the caller see all of these, so that they may hear why not. «all» is known to everybody.
CREATE FUNCTION core_sees_all(nodes uuid[]) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN a.others = '{}' THEN true ELSE NOT EXISTS (SELECT unnest(a.others) EXCEPT SELECT s.id FROM public.core_sees(a.others) s) END FROM (SELECT array_remove(array_remove($1, NULL), public.core_all_group()) AS others) a $$;

-- * Of what the caller sees, what they may change, and what they may let lie in one more Group: as core_may says, for many at once.
CREATE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, may_change boolean, may_share boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH sees AS MATERIALIZED (SELECT s.*, n.kind FROM public.core_sees($1) s CROSS JOIN LATERAL (SELECT x.kind FROM public.node x WHERE x.id = s.id OFFSET 0) n),
       acts AS MATERIALIZED (SELECT k.kind, n.* FROM (SELECT DISTINCT s.kind FROM sees s) k CROSS JOIN LATERAL public.core_needs(public.core_act_for(k.kind)) n),
       out  AS MATERIALIZED (SELECT k AS id FROM public.core_keeps_out(ARRAY(SELECT s.id FROM sees s WHERE greatest(s."right", s.home) > 1)) k)
  SELECT s.id, public.core_enough(s."right", s.home, a.here, a.home) AND s.id NOT IN (SELECT o.id FROM out o),
                    public.core_enough(s."right", s.home, share.here, share.home) AND s.id NOT IN (SELECT o.id FROM out o)
    FROM sees s JOIN acts a ON a.kind = s.kind CROSS JOIN public.core_needs('share') share; END$$;

-- * Which of these the caller may recall: what the Brain noted of them, and what stood in them before; or use. Neither writes into it, so others may see it too. Who works by itself
-- recalls what everybody in its one Group may, and uses what everybody may who works there.
CREATE FUNCTION core_recalls(ids uuid[], act text DEFAULT 'recall') RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE may constant uuid[] := ARRAY(SELECT s.id FROM public.core_sees($1) s CROSS JOIN public.core_needs($2) n WHERE public.core_enough(s."right", s.home, n.here, n.home));
BEGIN RETURN QUERY
  SELECT unnest(may) EXCEPT SELECT l.node FROM public.core_who_is_in(ARRAY[public.core_works_in()], CASE $2 WHEN 'use' THEN 2 ELSE 1 END) i
         JOIN public.node n ON n.id = i.account AND public.core_is_counted(n.kind) CROSS JOIN LATERAL (SELECT unnest(may) EXCEPT SELECT m FROM public.core_has_all(i.account, $2, may) m) l(node); END$$;

-- The sources the Brain reads as its own state, and who reads such a Fact beside whoever may recall the Node. No statement of the API writes one of them, nor a look-alike (guard-facts.sql).
CREATE FUNCTION core_reserved_source() RETURNS TABLE (source text, readers text) LANGUAGE sql IMMUTABLE AS $$ VALUES
    ('signin',       'themselves'),      -- whose Account the Node is: their own logins
    ('consent',      'writer'),          -- the yes they said themselves
    ('confirm',      'asks'),            -- their answer to what waited for it, by the key that asked
    ('core',         'holder'),          -- that a Right of theirs is over, and nothing else of it
    ('consent-used', 'nobody'), ('consent_used', 'nobody'), ('sign', 'nobody'), ('setting', 'nobody'), ('erase', 'nobody'), ('worker', 'nobody'), ('turn', 'nobody'), ('switch', 'nobody'),
    ('queue', 'nobody'), ('brain-api:loop-cap', 'nobody')      -- of an older Brain; nobody writes them
$$;

-- * May whoever sees the Node read this Fact of it. What people and Packages wrote, yes. What is quiet is told to nobody: that a stranger tied something of theirs to the Node
-- (guard-facts.sql). What an outside service sent stands on a Connection that everybody may see, and speaks of anybody's mail and meetings: it is told to the Broker, which brought it, to
-- the Worker, and to an Automation with a Right in a Group the Connection is in, «all» left out. It is asked for every Fact of a history, so who asks is worked out only where it counts.
CREATE FUNCTION core_fact_seen(node uuid, source text, body jsonb, by uuid, recalled boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN IF source = 'core' AND body ? 'quiet' THEN RETURN false; END IF;
  IF recalled AND NOT public.core_outside_event($2, $3) THEN RETURN true; END IF;
  RETURN coalesce(CASE coalesce((SELECT r.readers FROM public.core_reserved_source() r WHERE r.source = $2), CASE WHEN public.core_outside_event($2, $3) THEN 'let in' WHEN $2 LIKE 'core:%' THEN 'nobody' ELSE 'all' END)
    WHEN 'all'        THEN true
    WHEN 'themselves' THEN $1 = public.core_for_myself()
    WHEN 'writer'     THEN $4 = public.core_for_myself()
    WHEN 'asks'       THEN public.core_comes_by('asks') = 'yes' AND $4 = public.core_for_myself()
    WHEN 'holder'     THEN $3->'lapsed' = 'true' AND public.core_for_myself() IS NOT NULL AND public.core_end_of_mine($1, $3)
    WHEN 'let in'     THEN public.core_comes_by('worker', 'connection') = 'yes' OR public.core_comes_by('automation') = 'yes' AND EXISTS (
      SELECT 1 FROM public.core_rights((public.core_acting()).account, ARRAY(SELECT p."group" FROM public.core_places(ARRAY[$1]) p WHERE p."group" <> public.core_all_group())) h WHERE h."right" > 0)
    ELSE false END, false); END$$;
-- Does this Fact say that a Right of the caller, or of a Group they are in, has run out. It is written in two halves with one number (lid), one on the holder and one on the Group the Right
-- was in, and neither names the other. So the half on that Group is known as mine by the half of its holder.
CREATE FUNCTION core_end_of_mine(node uuid, said jsonb) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_person(); mine uuid[] := me || ARRAY(SELECT g."group" FROM public.core_groups_of(me) g WHERE g."group" <> public.core_all_group());
BEGIN RETURN $2->>'op' = 'link.until' AND $2->'lapsed' = 'true' AND CASE $2->>'side'
    WHEN 'src' THEN $1 = ANY (mine)
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.fact h WHERE h.node = ANY (mine) AND h.source = 'core' AND h.body->'lapsed' = 'true' AND h.body->>'side' = 'src'
                                                          AND h.body->>'lid' = $2->>'lid')
    ELSE false END; END$$;

-- * «A Right and a limit are told to both their ends, and any other tie to whoever sees both.» Is this link read: both its Nodes are seen, or it says who may do what in a Group one keeps.
CREATE FUNCTION core_link_seen(src uuid, dst uuid, kind smallint) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE means constant text := public.core_means(kind);
BEGIN RETURN coalesce((SELECT count(*) FROM public.core_sees(ARRAY[src, dst])) = CASE WHEN src = dst THEN 1 ELSE 2 END
    OR means IS NOT NULL AND public.core_has(public.core_for_myself(), 'decide', CASE means WHEN 'package' THEN src ELSE dst END), false); END$$;

-- * Is this Group named to the caller where it is asked what is installed: to whoever sees it, and to the Brain by itself, for what it does for whoever is not signed in.
CREATE FUNCTION core_group_is_named("group" uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_comes_by('worker') = 'yes' OR public.core_sees_all(ARRAY[$1]); END$$;

-- * Of which ends of a Right of their own the caller hears when they ask for this Node, so that they are told that and not only «no». No line: they may change it, or somebody else is asked with
-- them. Of one they still see: that a Right ran out, or was taken or given up (taken), wherever from it reaches the Node. Of one they see no more: only that it ran out, in the very Group
-- where the Node stands, and when the Node was there by then (after). Of one that came later they never had a Right, and would learn here that it is there.
CREATE FUNCTION core_hears_of_ends(node uuid) RETURNS TABLE (who uuid, groups uuid[], kinds text[], taken boolean, after timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN who := public.core_for_myself();
  IF who IS NULL OR public.core_may_change($1) THEN RETURN; END IF;
  taken := public.core_may_see($1);
  -- For a Group itself, for another those it is in, and from there outwards while they are open
  groups := ARRAY(SELECT w."group" FROM public.core_groups_around(ARRAY[$1]) w WHERE w.open AND (taken OR w.steps = 0));
  IF groups = '{}' THEN
    groups := ARRAY(SELECT w."group" FROM public.core_places(ARRAY[$1]) p CROSS JOIN LATERAL public.core_groups_around(ARRAY[p."group"]) w WHERE w.open AND (taken OR w.steps = 0 AND p.stands)); END IF;
  kinds := CASE WHEN taken THEN '{3,4}' ELSE '{2,3,4}' END;
  after := CASE WHEN NOT taken THEN (SELECT min(f.at) FROM public.fact f WHERE f.node = $1) END;
  RETURN NEXT; END$$;

-- * Is this giver no stranger to the person, so that all they ask is told: the person sees them, or the giver keeps the Brain. Else what the person answered them last. Else whether the
-- person once asked them in somewhere, or has them in a record of a Group of theirs.
CREATE FUNCTION core_is_known_to(person uuid, giver uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_rights_on($1, ARRAY[$2])) OR public.core_has($2, 'decide', public.core_all_group())
  OR coalesce((SELECT NOT a.no FROM public.core_answers($1, $2) a ORDER BY a.id DESC LIMIT 1), public.core_asked_or_noted($1, $2)); END$$;
-- * How much somebody asks of one who does not know them: 'yes', or why not. nth: which of their asks to this one it is, with those that were answered with no.
CREATE FUNCTION core_may_ask_one(known boolean, nth bigint) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE most constant bigint := public.core_number('asks_of_a_stranger');
BEGIN RETURN CASE WHEN $1 OR coalesce($2 <= most, true) THEN 'yes' WHEN most = 0 THEN 'Who keeps this Brain lets guests ask nobody in' ELSE 'Who keeps this Brain lets a guest ask one and the same into no more Groups' END; END$$;
-- * May the caller ask this one into this Group: 'yes', or why not. hash: of the address they typed. A guest is a stranger to everybody they ask, and what they asked counts whatever was
-- answered: else they would hear here who knows them, who said no, and whose that address is.
CREATE FUNCTION core_may_invite(who uuid, "group" uuid, hash text) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := (public.core_acting()).account;
BEGIN RETURN public.core_may_ask_one(NOT public.core_is_guest(me), 1 + (SELECT count(DISTINCT f.body->>'group') FROM public.fact f WHERE f.node = $1 AND f.by = me AND f.source = 'consent'
  AND f.body->>'consent' = 'member' AND f.at > public.core_kept_since('invitation_days') AND f.body->>'group' <> $2::text AND f.body->>'by_address' IS NOT DISTINCT FROM $3)); END$$;

-- * Is the half of this link quiet that stands on this Node: kept, so that the links can be made again from it, but told to nobody. So is what somebody ties to a Node they may not change
-- where people see it who do not know them; and that they filed it (5), which is theirs alone, from everybody.
CREATE FUNCTION core_is_quiet(node uuid, kind smallint) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN ($2 IN (5, 6) OR public.core_is_package_link($2::text))
  AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND n.at = now() AND n.owner = (public.core_acting()).account)      -- made in this very write, by whoever writes: they may
  AND NOT public.core_may_change($1) AND ($2 = 5 OR EXISTS (SELECT 1 FROM public.core_with_strangers(ARRAY[$1], ARRAY(SELECT g."group" FROM public.core_groups_of(public.core_person()) g)))); END$$;

-- ═══ What a guest gets by a Site: name, judged ════════════════════════════════════════════════════════════════════════

-- * The maker of this Site, with whose eyes this guest sees what is in it. NULL: there is no such Site, it has ended, or it is not for them. It is for whoever has a Right to see it, and for
-- whoever has a link to it: that one is not signed in, has no Right, and sees what this Site shows and nothing else.
-- A page is a script of somebody else. So but for its maker nobody gets one while the Setting scripts_for_others is off, and no guest while scripts_for_guests is.
-- by = owner: what somebody else wrote into it, or whose maker was erased, its maker must first say yes to by writing it anew: from then on it shows what they see.
-- While what it is owned by has ended it shows nothing to anybody, and all of it again once that is back.
CREATE FUNCTION core_site_maker(site uuid, guest uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (
    SELECT s.owner FROM public.node s
     WHERE s.id = $1 AND s.kind = 'Site' AND s.ended IS NULL AND s.by = s.owner AND public.core_ended_above(s.id) IS NULL
       AND ($2 = s.owner OR public.core_switched_on('scripts_for_others'))
       AND (public.core_switched_on('scripts_for_guests') OR public.core_has($2, 'see', public.core_all_group()))
       AND CASE WHEN public.core_is_account($2) THEN EXISTS (SELECT 1 FROM public.core_rights_on($2, ARRAY[s.id]))
                ELSE public.core_is_site_link($2, s) AND public.core_switched_on('share_outside') END); END$$;
-- * Is this Node the link to this Site, and stands for whoever has it: it lives, and the maker tied it there as owned by the Site. Another Site tied so is to take its place (reading/site.sql).
CREATE FUNCTION core_is_site_link(node uuid, site public.node) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.link l JOIN public.node n ON n.id = l.src AND n.ended IS NULL AND n.kind NOT IN ('Group', 'Site')
                  WHERE l.src = $1 AND l.dst = ($2).id AND l.kind = 6 AND l.by = ($2).owner) AND NOT public.core_is_account($1); END$$;

-- * Which of these a guest of this Site may get, if its maker sees them. The Site itself is in it. To show is to let out: so of all that comes with what was put in, a Node goes out only while
-- whoever put that there may show the Node itself. In a Collection there may lie what somebody else put there, and what its maker only sees.
CREATE FUNCTION core_in_site(ids uuid[], site uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN RETURN (
    WITH up AS MATERIALIZED (SELECT * FROM public.core_above($1)),
         put AS MATERIALIZED (SELECT l.src, l.by FROM public.link l WHERE l.dst = $2 AND l.kind = 10 AND l.src IN (SELECT up.above FROM up WHERE up.whole)),
         may AS MATERIALIZED (SELECT who.by, f.node FROM (SELECT DISTINCT put.by FROM put) who CROSS JOIN LATERAL public.core_has_all(who.by, 'show', $1 || ARRAY(SELECT put.src FROM put)) f(node))
    SELECT ARRAY(SELECT up.id FROM up GROUP BY up.id
                 HAVING NOT bool_or(up.marked) AND bool_or(up.whole AND (up.above = $2 AND up.id = $2 OR EXISTS (
                   SELECT 1 FROM put JOIN may top ON top.by = put.by AND top.node = put.src JOIN may it ON it.by = put.by AND it.node = up.id WHERE put.src = up.above))))); END$$;

-- * Which of these a mark above them reaches, so that they stay inside: those that whoever files them, or puts it on, may change. When the Brain judges all anew, all of them.
CREATE FUNCTION core_mark_reaches(nodes uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN IF public.core_marked('sweep') THEN RETURN QUERY SELECT unnest($1); ELSE RETURN QUERY SELECT public.core_has_all((public.core_acting()).account, 'write', $1); END IF; END$$;

-- * Is the caller the maker of this Site, who alone is told who opened it. by_hand: in a browser, where nothing acts but they, and while it shows something: then they get the key of its link.
CREATE FUNCTION core_makes_site(site uuid, by_hand boolean DEFAULT false) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT CASE WHEN $2 THEN me.through = 'browser' AND public.core_site_maker($1, me.account) = me.account ELSE me.through <> 'site' AND s.owner = me.account END
  FROM public.core_acting() me JOIN public.node s ON s.id = $1 AND s.kind = 'Site'); END$$;

-- * Does the caller get what a service says as it comes, line by line. Nothing cuts these lines to what a Site shows, so a guest of one gets none of them.
CREATE FUNCTION core_gets_live() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (public.core_acting()).through IS DISTINCT FROM 'site'; END$$;

-- ═══ What the caller may do: judged, gives ════════════════════════════════════════════════════════════════════════════

-- * Into which of these nobody writes who comes so, whatever Right they have: who works by itself not into what somebody sees who is not in its one Group, and «Into what it shows only a
-- person writes, by their own hand.» to: the Group it goes to. "group": another one than the caller works in, for who would work there by itself. A deleted Group keeps nothing out.
CREATE FUNCTION core_keeps_out(ids uuid[], "to" uuid DEFAULT NULL, "group" uuid DEFAULT public.core_works_in()) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE asked constant uuid[] := array_remove($1, NULL);
BEGIN
  IF $3 IS NULL THEN RETURN QUERY SELECT s FROM public.core_in_sites(asked) s WHERE (SELECT k.at_most FROM public.core_by_key() k) < 3;
  ELSE RETURN QUERY
    WITH seen  AS MATERIALIZED (SELECT s.node, s."group" FROM public.core_seen_from(asked) s),
         place AS MATERIALIZED (SELECT s.* FROM seen s WHERE s."group" IN (SELECT public.core_living(ARRAY(SELECT DISTINCT o."group" FROM seen o)))
                                UNION ALL SELECT g.id, g.id FROM public.node g WHERE g.id = $2 AND g.kind = 'Group'),
         among AS MATERIALIZED (SELECT a."group" FROM public.core_all_of(ARRAY(SELECT DISTINCT p."group" FROM place p), ARRAY[$3]) a)
    SELECT unnest(asked) UNION SELECT p.node FROM place p EXCEPT SELECT p.node FROM place p GROUP BY p.node HAVING bool_and(p."group" IN (SELECT a."group" FROM among a))
    UNION SELECT s FROM public.core_in_sites(asked) s; END IF; END$$;

-- * HAS THIS ACCOUNT the Rights for this act. what: the Node or the Group it is done to. to: the Group it goes to, whoever gets the Right, or what is taken out. To bring a Group back is
-- the act that deleted it, so that one is asked as if this Group were there still, and no other that was deleted.
CREATE FUNCTION core_has(account uuid, act text, what uuid, "to" uuid DEFAULT NULL, package uuid DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE home constant uuid := (SELECT n.stands FROM public.node n WHERE n.id = $3); over constant uuid := (SELECT CASE n.kind WHEN 'Group' THEN n.id ELSE n.stands END FROM public.node n WHERE n.id = $4);
BEGIN IF NOT public.core_is_account($1) THEN RETURN false; END IF;
  RETURN (
  WITH place AS (SELECT p.place, r."right" FROM (VALUES ('home', home), ('there', $4), ('over', over)) p(place, "group") JOIN public.core_rights($1, ARRAY[home, $4, over], $5) r ON r."group" = p."group"
                 UNION ALL SELECT 'here', r."right" FROM public.core_rights_on($1, ARRAY[$3], $5) r
                 UNION ALL SELECT 'both', c."right" FROM public.core_both_said_yes($1, $3) c WHERE $2 = 'join'
                 UNION ALL SELECT 'here', w."right" FROM public.core_rights_on($1, ARRAY[$3], $5) r JOIN public.core_rights($1, ARRAY[$3], $5, back => ARRAY[$3]) w ON w."group" = r.node WHERE $2 = 'delete')
  SELECT coalesce(CASE WHEN bool_or(a.either) THEN bool_or(coalesce(p."right", 0) >= a."right") ELSE bool_and(coalesce(p."right", 0) >= a."right") END, false)
    FROM public.core_acts() a LEFT JOIN place p ON p.place = a.place WHERE a.act = $2 AND (a.place <> 'there' OR $4 IS NOT NULL)); END$$;
-- * The same of many, for an act that asks nothing but of the Node itself and the Group it stands in: those of these for which this Account has the Rights.
CREATE FUNCTION core_has_all(account uuid, act text, nodes uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT r.node FROM public.core_rights_on($1, $3) r CROSS JOIN public.core_needs($2) n WHERE public.core_enough(r."right", r.home, n.here, n.home); END$$;

-- * In which of these Groups this Account works: where it may make something. For a person none that a Package brought: there its Automations stand, and Rights are given by it.
CREATE FUNCTION core_works_there(account uuid, groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT r."group" FROM public.core_rights($1, $2) r WHERE public.core_has($1, 'make', NULL, r."group") AND NOT (public.core_is_person($1) AND public.core_package_holding(r."group") IS NOT NULL); END$$;

-- * MAY THE CALLER do this: 'yes', or why not. Everybody else asks this, before a write and in it. To write and to go out with a key reads too: so who works by itself does it with what it
-- sees. To let a Node out may let out what comes along with it, to any depth, in the name of whoever shows what stands above: so that is asked too. "right": which one is given.
CREATE FUNCTION core_may(act text, what uuid, "to" uuid DEFAULT NULL, "right" int DEFAULT 1) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE needs int; told text; keeps uuid[]; by_key record; me constant uuid := (public.core_acting()).account; tool constant uuid := (public.core_acting()).tool;
BEGIN
  SELECT max(a."right"), 'it needs ' || string_agg((public.core_right_words())[a."right"] || ' ' || a.place, CASE WHEN a.either THEN ' or ' ELSE ' and ' END),
         array_agg(CASE WHEN a.place = 'here' AND n.kind = 'Group' THEN n.id WHEN a.place IN ('here', 'home') THEN n.stands
                        WHEN a.place = 'over' AND o.kind <> 'Group' AND NOT public.core_kind_of_account(o.kind) THEN o.stands ELSE $3 END)      -- what is taken out: an Account has no such Group
           FILTER (WHERE a."right" = 3 AND NOT (a.either AND a.place <> 'here' AND public.core_has_right(me, $2, 3))) INTO needs, told, keeps
    FROM public.core_acts() a LEFT JOIN public.node n ON n.id = $2 LEFT JOIN public.node o ON o.id = $3 WHERE a.act = $1;
  IF needs IS NULL THEN RAISE EXCEPTION 'there is no such act: %', $1 USING ERRCODE = '22023'; END IF;
  keeps := ARRAY(SELECT r."group" FROM public.core_rights(me, keeps, back => ARRAY[$2]) r WHERE r."right" = 3);      -- whoever keeps none of them may not do it then either
  -- where it goes, or when it is back, others come to keep what it keeps
  SELECT * INTO by_key FROM public.core_by_key(keeps || ARRAY(SELECT n.id FROM public.node n WHERE keeps <> '{}' AND n.id = $2 AND n.kind = 'Group'));
  RETURN CASE
    WHEN $1 = 'take' AND $3 = me AND tool IS NULL AND (by_key.at_most >= needs OR by_key.at_most > 1 AND public.core_themselves(me, with_key => true) = 'yes')  THEN 'yes'
    WHEN coalesce(by_key.at_most, 0) < needs                                                              THEN coalesce(by_key.no, told)
    WHEN $1 = 'give' AND $3 IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.core_rights_on(me, ARRAY[$3]))  THEN 'nobody gives a Right to what they do not see'
    WHEN $1 = 'decide' AND $3 IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.core_rights_on(me, ARRAY[$3]) UNION ALL SELECT 1 FROM public.core_rights($3, ARRAY[$2], at_least => 1)
           UNION ALL SELECT 1 FROM public.core_groups_around(ARRAY[$3]) w WHERE w."group" = $2)           THEN 'nobody limits what they do not see, and what is not in there'
    WHEN $1 = 'give' AND NOT public.core_agrees_to_right($3, $2, $4) OR $1 = 'join' AND NOT public.core_has(me, $1, $2)  THEN 'one comes into a Group when both they and the Group have said yes'
    WHEN $1 = 'join'                                                                                      THEN (
      SELECT CASE WHEN y.says = 'yes' THEN public.core_gives(c."by", $2, c."right") ELSE y.says END
        FROM public.core_both_said_yes(me, $2) c CROSS JOIN LATERAL public.core_may_say_yes(c."right") y(says))
    WHEN $1 IN ('see', 'write') AND NOT public.core_may_see($2)                                           THEN told
    WHEN $1 IN ('recall', 'use')                                                                          THEN CASE WHEN EXISTS (SELECT 1 FROM public.core_recalls(ARRAY[$2], $1)) THEN 'yes' ELSE told END
    WHEN $1 <> 'see' AND EXISTS (SELECT 1 FROM public.core_keeps_out(ARRAY[$2], $3))                      THEN public.core_kept_out($2, $3)
    WHEN $1 = 'show' AND EXISTS (SELECT 1 FROM public.core_not_to_show($2, $3))                           THEN 'something that comes along with it is not theirs to show'
    WHEN (SELECT bool_and(public.core_has(a.account, $1, $2, $3, a.package)) FROM public.core_askers() a)  THEN 'yes'
    ELSE told END; END$$;

-- * May the caller make this link, or end it, as each of its lines in core_link_acts says: 'yes', or why not. To make it last longer is to make it, to make it last less is to end it.
CREATE FUNCTION core_may_link(l public.link, ends boolean) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE called constant text := coalesce(public.core_means(l.kind), CASE l.kind WHEN 5 THEN 'in' WHEN 10 THEN 'shown_in' ELSE 'other' END); along constant boolean := public.core_lets_out(l, $2);
BEGIN RETURN (
  SELECT CASE WHEN bool_and(m.says IS NOT DISTINCT FROM 'yes') FILTER (WHERE NOT m.either) IS NOT FALSE AND bool_or(m.says IS NOT DISTINCT FROM 'yes') FILTER (WHERE m.either) IS NOT FALSE
              THEN CASE WHEN called = 'right' AND NOT $2 THEN public.core_gives((public.core_acting()).account, l.dst, l.kind - 1, l.until) ELSE 'yes' END
              ELSE (array_agg(m.says ORDER BY m.nth) FILTER (WHERE m.says IS DISTINCT FROM 'yes'))[1] END
    FROM (SELECT a.nth, a.either, public.core_may(coalesce(a.act, public.core_act_for((SELECT n.kind FROM public.node n WHERE n.id = l.src))), CASE a.which WHEN 'src' THEN l.src ELSE l.dst END,
                                                  CASE a."to" WHEN 'src' THEN l.src WHEN 'dst' THEN l.dst END, l.kind - 1) AS says
            FROM public.core_link_acts() WITH ORDINALITY a(link, ends, act, which, "to", either, nth)
           WHERE coalesce(a.ends, $2) = $2 AND (a.link = called OR a.link = 'comes_along' AND along)) m); END$$;

-- * «Nobody gives more than they have, and not for longer»: 'yes', or why not. Whoever comes into a Group gets all it leads to: what stands open in it, and what it has a Right in itself
-- (onward: not when one is opened). The giver has as much in each, on every day that is given. «What may be gone tomorrow makes no gift smaller, and gives the giver nothing today»: what is
-- given counts without any limit or deletion, what the giver has with all but those that hold everybody there alike. Whoever is in it themselves, limited nowhere on that way, goes it too.
CREATE FUNCTION core_gives(giver uuid, "group" uuid, "right" int, until timestamptz DEFAULT NULL, onward boolean DEFAULT true) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE last constant timestamptz := greatest(coalesce($4, 'infinity') - interval '1 microsecond', now());
BEGIN RETURN (
  WITH RECURSIVE
       leads AS (SELECT $2 AS "group", $3 AS "right" UNION SELECT r.dst, r.kind - 1 FROM leads l JOIN public.link_right r ON r.src = l."group" AND public.core_still_holds(r.until, now()) WHERE $5),
       inner_ AS (SELECT w.start, l."right" FROM public.core_groups_around(ARRAY(SELECT public.core_where_limited($1)), ever => true) w JOIN leads l ON l."group" = w."group" WHERE w.open),      -- only there can the giver have less
       gets  AS MATERIALIZED (SELECT g."group", max(g."right") AS "right" FROM (SELECT * FROM leads UNION ALL SELECT * FROM inner_) g GROUP BY g."group"),
       less  AS MATERIALIZED (SELECT g."group" FROM gets g LEFT JOIN public.core_rights($1, ARRAY(SELECT x."group" FROM gets x), lasts => last, alone => true) h ON h."group" = g."group" WHERE g."right" > coalesce(h."right", 0))
  SELECT CASE WHEN EXISTS (SELECT 1 FROM less l WHERE l."group" = $2) OR EXISTS (SELECT 1 FROM less) AND NOT ((SELECT bool_and(EXISTS (SELECT 1 FROM public.core_is_in(b.id, last) i WHERE i."group" = $2)) FROM unnest(public.core_with_its_person($1)) b(id))
                AND NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY(SELECT x."group" FROM gets x)) w WHERE w."group" IN (SELECT public.core_where_limited($1))))
    THEN 'nobody gives more than they have, or for longer, there and wherever that one leads: get that Right first, or take from this Group its Right where you have less' ELSE 'yes' END); END$$;

-- Does whoever gets this Right agree: they said yes to so much, or are in there already; or whoever gives it keeps them, or the Group; or it is a service outside. Nobody named: that is asked later.
CREATE FUNCTION core_agrees_to_right(who uuid, "group" uuid, "right" int) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN coalesce((
  SELECT n.kind IN ('Identity', 'Account')
      OR n.kind <> 'Group' AND (EXISTS (SELECT 1 FROM public.core_yeses(n.id, $2) y WHERE NOT y.by_group AND y."right" >= $3) OR public.core_has_right(n.id, $2, 1))
      OR public.core_has_right((public.core_acting()).account, CASE n.kind WHEN 'Group' THEN n.id ELSE n.stands END, 3)
    FROM public.node n WHERE n.id = $1), true); END$$;

-- * The yeses that count, of this Account, about one Group or, NULL, about any: a Fact on its Node (joining.sql), by themselves their own, by anybody else the Group's. Each counts once and
-- until its day, and that of the Group while whoever said it keeps the Group. None counts from before a Right of theirs there ended, whichever side said it: nobody who was taken out, or
-- left, comes back by it. "to": to whom they would go, when another one proves the address.
CREATE FUNCTION core_yeses(who uuid, "group" uuid DEFAULT NULL, "to" uuid DEFAULT NULL) RETURNS TABLE (id bigint, at_group uuid, by_group boolean, "right" int, until timestamptz, "by" uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE one constant uuid := coalesce($3, $1);
BEGIN RETURN QUERY
  SELECT f.id, s.at_group, f.by <> one, s."right", s.until, f.by
    FROM public.fact f CROSS JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(f.body->>'group', 'uuid') THEN (f.body->>'group')::uuid END AS at_group,
                                                  CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz END AS until,
                                                  public.core_right_of(f.body->>'right') AS "right") s
   WHERE f.node = $1 AND f.source = 'consent' AND f.body->>'consent' = 'member' AND s.until > now() AND s."right" IS NOT NULL AND s.at_group = coalesce($2, s.at_group)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.source = 'core' AND u.node = f.node AND u.body->>'op' IN ('consent.used', 'consent.refused') AND u.body->>'consent' = f.id::text)
     AND (f.by = one OR public.core_has(f.by, 'decide', s.at_group)) AND NOT public.core_went_since(one, s.at_group, f.seq)
     AND NOT EXISTS (SELECT 1 FROM public.link_right r WHERE r.src = one AND r.dst = s.at_group AND r.until BETWEEN f.at AND now()); END$$;      -- it ran out, and nobody has written it down yet
-- * What comes of it when both have said yes: the lower of the two Rights, and by whose word it is given. That the caller comes in now is their own yes. No line: one of the two is missing.
CREATE FUNCTION core_both_said_yes(who uuid, "group" uuid) RETURNS TABLE ("right" int, "by" uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE own constant int := CASE WHEN $1 = (public.core_acting()).account THEN 3 ELSE (SELECT max(y."right") FROM public.core_yeses($1, $2) y WHERE NOT y.by_group) END;
BEGIN RETURN QUERY SELECT least(y."right", own), y."by" FROM public.core_yeses($1, $2) y WHERE y.by_group AND own IS NOT NULL ORDER BY y."right" DESC, y.id LIMIT 1; END$$;
-- * May the caller say yes to this Right for themselves, by the key they came by: 'yes', or why not.
CREATE FUNCTION core_may_say_yes("right" int) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT CASE WHEN $1 > k.at_most THEN k.no ELSE 'yes' END FROM public.core_by_key() k); END$$;

-- * May the caller make a Node of this Kind in this Group: 'yes', or why not. One that sets something for others its Keeper makes; but a Group whoever changes there makes, and keeps it.
CREATE FUNCTION core_may_make(kind text, "group" uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN $1 <> 'Group' AND public.core_act_for($1) = 'decide' THEN public.core_may('decide', $2) ELSE public.core_may('make', NULL, $2) END; END$$;

-- * Which of these the caller may end, or bring back where it has ended: as core_may says of the act by which each ends, for many at once.
CREATE FUNCTION core_may_end_of(nodes uuid[]) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(
    SELECT a.id FROM public.core_access(ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY ($1) AND n.kind <> 'Group')) a WHERE a.may_change
    UNION SELECT n.id FROM public.node n WHERE n.id = ANY ($1) AND n.kind = 'Group' AND public.core_may(public.core_act_for(n.kind, ends => true), n.id) = 'yes'
    EXCEPT SELECT s FROM public.core_in_sites(ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY ($1) AND n.ended IS NOT NULL)) s
     WHERE public.core_may(public.core_act_for(NULL, ends => true, goes_out => true), s) <> 'yes') $$;

-- * May the caller install at this Group: 'yes', or why not. Its Keeper does; while the Setting keepers_install is off, only one who keeps «all» too.
CREATE FUNCTION core_may_install("group" uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE here constant text := public.core_may('decide', $1);
BEGIN RETURN CASE WHEN here <> 'yes' OR public.core_switched_on('keepers_install') THEN here ELSE public.core_may('decide', public.core_all_group()) END; END$$;

-- * Is a Kind that only these Tools of this Package write written by one of them now, or by a person, by their own hand.
CREATE FUNCTION core_writes_kind(writers jsonb, package uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_in_person() OR EXISTS (SELECT 1 FROM public.node t WHERE t.id = (public.core_acting()).tool AND t.kind = 'Tool' AND $1 ? (public.core_json(t.body)->>'name')
  AND public.core_package_holding(t.id) = $2); END$$;

-- * Do others get this Tool on nobody's word but its writer's: then it gives no Right, for whoever calls it would give away what is theirs. When the caller does not see it, it cannot be told,
-- and counts as yes. To what «all» installed a Keeper said yes. Any other reaches others when a Package brought it, or when somebody beside its owner sees it.
CREATE FUNCTION core_reaches_others(tool uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE
  WHEN NOT public.core_may_see($1)                                                     THEN true
  WHEN EXISTS (SELECT 1 FROM public.core_by_keeper(ARRAY[$1], public.core_all_group()))  THEN false
  ELSE public.core_package_holding($1) IS NOT NULL OR EXISTS (SELECT 1 FROM public.core_who_sees(ARRAY[$1]) s JOIN public.node n ON n.id = s.node WHERE s.account <> n.owner) END; END$$;

-- ═══ What keeps the rules whole ═══════════════════════════════════════════════════════════════════════════════════════

-- * Which of these Groups no person keeps for good; without: which of those that somebody keeps would have nobody if these went. «One person always keeps it.» What was deleted may come back:
-- it counts as if it had not been. And a limit only takes away, and whoever keeps the Group it is set in can lift it: so it stops counting, for a person and for a whole Group, once somebody
-- is found who does; emptied: in these it goes as well, for nobody will be there (core_limits_go). What a Package brought nobody keeps, and one emptied by an erase needs nobody.
CREATE FUNCTION core_left_without_keeper(groups uuid[], without uuid[] DEFAULT '{}', emptied uuid[] DEFAULT '{}') RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE asked constant uuid[] := ARRAY(SELECT w.start FROM public.core_groups_around($1) w WHERE w.steps = 0 AND public.core_package_holding(w.start) IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = w.start AND f.source = 'core' AND f.body->>'op' = 'erase.emptied'));
        lone uuid[];
BEGIN
  lone := ARRAY(SELECT unnest(asked) EXCEPT SELECT unnest(public.core_keeps_for_good(asked, emptied, $2)));
  IF $2 <> '{}' AND lone <> '{}' THEN          -- one that nobody kept before stops nobody
    lone := ARRAY(SELECT unnest(lone) INTERSECT SELECT unnest(public.core_keeps_for_good(lone, '{}', '{}'))); END IF;
  RETURN QUERY SELECT unnest(lone); END$$;

-- * «Whoever makes it keeps it»: for an agent its person does, for an Automation whoever gave it the Grant. NULL: what the Brain makes for itself nobody keeps yet, and what a Package brings
-- nobody at all.
CREATE FUNCTION core_keeper_of_new(made public.node) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT k FROM (SELECT CASE WHEN made.owner = (public.core_acting()).account THEN public.core_done_for() ELSE made.owner END) o(k) WHERE public.core_is_person(k) AND public.core_package_holding(made.id) IS NULL); END$$;

-- * What can never be, whoever writes it, the Brain too: NULL, or why not. Here of a link.
CREATE FUNCTION core_never(l public.link) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE means constant text := public.core_means(l.kind); src constant text := (SELECT n.kind FROM public.node n WHERE n.id = l.src); dst constant text := (SELECT n.kind FROM public.node n WHERE n.id = l.dst);
BEGIN RETURN CASE
    WHEN means IS NULL AND l.kind < 100 AND l.kind NOT IN (5, 6, 10)                                       THEN 'there is no such kind of link'
    WHEN means IN ('right', 'limit', 'lies_in') AND dst <> 'Group' OR means = 'package' AND src <> 'Group'  THEN 'this is set in a Group, and on nothing else'
    WHEN means = 'right' AND src <> 'Group' AND NOT public.core_kind_of_account(src)                       THEN 'an Account or a Group has a Right, and nothing else'
    WHEN means = 'limit' AND src NOT IN ('Group', 'Package') AND NOT public.core_kind_of_account(src)      THEN 'a limit is for an Account, a Group or a Package'
    -- A Package files all it brings, and what its Automations act as with it
    WHEN (means = 'lies_in' OR l.kind = 5) AND (src = 'Group' OR src <> 'Identity' AND public.core_kind_of_account(src))  THEN 'an Account or a Group stands where it stands, and is gathered nowhere'
    WHEN means = 'lies_in' AND src = 'Automation' AND EXISTS (SELECT 1 FROM public.link o WHERE o.src = l.src AND o.dst <> l.dst AND public.core_means(o.kind) = 'lies_in')
                                                                                                           THEN 'an Automation lies in one Group at most beside the one where it stands'
    WHEN means = 'limit' AND src = 'Group' AND NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[l.src], ever => true) w WHERE w.steps > 0 AND w."group" = l.dst)
                                                                                                           THEN 'a limit for a Group is set around it: here, give it less'
    WHEN l.kind = 10 AND EXISTS (SELECT 1 FROM public.core_above(ARRAY[l.src]) a WHERE a.marked)           THEN 'it is marked to stay inside, and so is in no Site'
    WHEN l.kind = 6 AND public.core_kind_of_account(src) AND NOT public.core_marked('sweep')               THEN 'an Account does not end with something else' END; END$$;
-- * And of where a Node stands; stood: where it stood before. deep: nobody works deeper, and what one person may build costs all others time. What stands deeper already stays.
CREATE FUNCTION core_never_there(made public.node, stood uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE deep constant int := 20;
BEGIN RETURN CASE
    WHEN made.stands IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[made.stands]))          THEN 'a Node stands in a Group'
    WHEN EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[made.stands], ever => true) w WHERE w."group" = made.id)  THEN 'a Group never stands in itself'
    WHEN public.core_deepest(made, stood) > deep                                                                      THEN format('Groups can stand at most %s deep in each other.', deep)
    WHEN NOT made.closed AND public.core_whose_group(made.id) IS NOT NULL                                             THEN 'the own Group of a person stays closed' END; END$$;

-- * In which name nobody writes a Fact but the Brain: one of its own, and what looks like one.
CREATE FUNCTION core_is_brains_source(source text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_fold($1) LIKE ANY ('{core:%,install:%}') OR public.core_fold($1) IN (SELECT public.core_fold(r.source) FROM public.core_reserved_source() r); END$$;

-- * By which act somebody adds a Fact to a Node: to add one is to write. The Broker adds its own where it sees, for it changes nothing.
CREATE FUNCTION core_act_to_say() RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE (public.core_acting()).through WHEN 'connection' THEN 'see' ELSE 'write' END; END$$;

-- * What nobody may say of a Node, though they may write there: NULL, or why not. Nobody passes for the Brain, for an Automation or for the Broker. The Broker says three things: under the
-- name of the Connection, what a service sent and how the Grant stands by which it acts; and under `held:`, how the login stands that it keeps under this Grant, for the Connection this
-- Grant is for. What a service sent means which Nodes, a run works out: people get Rights by it, so nobody else says it.
CREATE FUNCTION core_never_said(node uuid, source text, body jsonb) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting(); folded constant text := public.core_fold($2); called constant text := coalesce($3->>'kind', ''); stands constant boolean := called = 'grant' AND $3 ? 'state';
BEGIN RETURN CASE
    WHEN me.through = 'connection' THEN CASE WHEN (called = 'hook' OR stands AND $1 = me.by_grant) AND public.core_is_about($1, $2)
      OR called = 'held_state' AND $1 = me.by_grant AND $2 IN ('held:/held/state', 'held:/held/redeem') AND public.core_is_about($1, 'broker:' || ($3->>'connection')) THEN NULL
      ELSE 'the Broker says what a service sent and how a Grant stands, and nothing else' END
    WHEN public.core_is_brains_source($2)                                                                     THEN 'this source is written by the Brain alone'
    WHEN folded LIKE 'automation:%' AND me.through <> 'automation'                                          THEN 'only an Automation says that it did something'
    WHEN folded LIKE 'held:%' OR folded LIKE 'broker:%' AND NOT (me.through = 'automation' AND called = 'mapped')  THEN 'only the Broker says what a service sent, and only a run what it means'
    WHEN stands                                                                                             THEN 'how a Grant stands is said by the Broker, and by whoever ends it' END; END$$;

-- * Has one more by a line of their own in this Group, which still holds, than this line gives. What the Brain gives by itself takes nothing away then.
CREATE FUNCTION core_has_higher_right(l public.link) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.link_right r WHERE r.src = l.src AND r.dst = l.dst AND r.kind > l.kind AND public.core_still_holds(r.until, now())); END$$;
