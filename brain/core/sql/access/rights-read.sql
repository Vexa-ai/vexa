-- What others read of the lines the rules rest on, so that none of them reads them for itself; and the rules turned round: who has a Right here, and where somebody has one. It decides
-- nothing: which Right somebody has, rules.sql says, and it is asked for each of them.
SET ROLE core_owner;

-- * The kind of the link that gives this Right.
CREATE FUNCTION core_link_of("right" int) RETURNS smallint LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT ($1 + 1)::smallint $$;

-- * Those of these Groups that live, with all around them. «A Group that was deleted gives nothing, and keeps nothing out.»
CREATE FUNCTION core_living(groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT w.start FROM public.core_groups_around($1) w WHERE w.steps = 0 AND w.open; END$$;

-- * The one Group this Node stands in. NULL: none, or there is no such Node.
CREATE FUNCTION core_stands_in(node uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT n.stands FROM public.node n WHERE n.id = $1); END$$;

-- * In which Groups each of these Nodes is: the one it stands in, and those it lies in. A Group is a Node too, and stands in the one around it.
CREATE FUNCTION core_places(nodes uuid[]) RETURNS TABLE (node uuid, "group" uuid, stands boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  SELECT n.id, n.stands, true FROM public.node n WHERE n.id = ANY ($1) AND n.stands IS NOT NULL
  UNION ALL
  SELECT l.src, l.dst, false FROM public.link_other l WHERE l.src = ANY ($1) AND l.kind = 7; END$$;

-- * Those of these Groups that are closed: no Right comes into them from the Group around. Of one the caller does not see, nothing is told.
CREATE FUNCTION core_closed_groups(groups uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN ARRAY(SELECT n.id FROM public.core_sees($1) s JOIN public.node n ON n.id = s.id WHERE n.closed); END$$;

-- * Those of these Groups in which something lies and nothing stands: each was made to share that, and nobody works there.
CREATE FUNCTION core_only_to_share(groups uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN ARRAY(SELECT g FROM unnest($1) g WHERE EXISTS (SELECT 1 FROM public.link_other l WHERE l.dst = g AND l.kind = 7)
                                           AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.stands = g)); END$$;

-- * The Group a new Node is to stand in, as the statement that makes it says. NULL: it says none.
CREATE FUNCTION core_to_stand_in(made public.node) RETURNS uuid LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT $1.stands $$;

-- * These Groups and every one that stands in them, at any depth.
CREATE FUNCTION core_groups_inside(groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH RECURSIVE inside AS (
    SELECT g.id FROM public.node g WHERE g.id = ANY ($1) AND g.kind = 'Group'
    UNION
    SELECT n.id FROM inside i JOIN public.node n ON n.stands = i.id AND n.kind = 'Group')
  SELECT i.id FROM inside i; END$$;

-- * How deep the innermost Group stands once this one stands where it is put, «all» not counted. 0: it goes no deeper than it stood. What was deleted counts too, for it may come back.
CREATE FUNCTION core_deepest(made public.node, stood uuid) RETURNS int LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE place int;
BEGIN
  IF made.kind <> 'Group' THEN RETURN 0; END IF;
  place := (SELECT count(*) FROM public.core_groups_around(ARRAY[made.stands], ever => true) w WHERE w."group" <> public.core_all_group());
  IF place <= (SELECT count(*) FROM public.core_groups_around(ARRAY[stood], ever => true) w WHERE w."group" <> public.core_all_group()) THEN RETURN 0; END IF;
  RETURN place + 1 + (SELECT coalesce(max(w.steps), 0) FROM public.core_groups_around(ARRAY(SELECT public.core_groups_inside(ARRAY[made.id])), ever => true) w WHERE w."group" = made.id); END$$;

-- * Every Package at every Group. In SQL and with no SET, unlike the others: so it becomes part of the question that asks.
CREATE FUNCTION core_installed() RETURNS TABLE (id uuid, body jsonb, at_group uuid, since bigint, gone boolean) LANGUAGE sql STABLE AS $$
  SELECT p.id, public.core_json(p.body), i.src, i.seq, p.ended IS NOT NULL FROM public.link i JOIN public.node p ON p.id = i.dst WHERE i.kind = 110 $$;

-- The Package at «all» that brought this Node, and whether it was taken out. None: another Group's brought it, or a person made it.
CREATE FUNCTION core_brought_for_all(node uuid) RETURNS TABLE (gone boolean) LANGUAGE sql STABLE AS $$
  SELECT i.gone FROM public.link f JOIN public.core_installed() i ON i.id = f.dst WHERE f.src = $1 AND f.kind = 5 AND i.at_group = public.core_all_group() $$;

-- * Is this the kind of a link that a Package brings: from 100 to 999, but for what the Brain itself has there.
CREATE FUNCTION core_is_package_link(kind text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN $1 ~ '^[1-9][0-9]{2}$' THEN public.core_means($1::smallint) IS NULL ELSE false END $$;

-- * Is a Node of this Kind decided and not written: a Package at «all» says so of one that sets something for all in its Group, as a page that says how jobs are done.
CREATE FUNCTION core_is_decided(kind text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$      -- plpgsql: its plan is kept
BEGIN RETURN (
  WITH said AS MATERIALIZED (      -- first, by its index: hardly any Kind is, and in the install that brings everything PostgreSQL knows nothing yet of how much there is
      SELECT n.id FROM public.node n WHERE n.kind = 'GlobalDeclaration' AND n.ended IS NULL AND public.core_json(n.body)->>'key' = 'decided:' || $1 AND public.core_json(n.body)->'value' = 'true')
  SELECT EXISTS (SELECT 1 FROM said CROSS JOIN LATERAL public.core_brought_for_all(said.id) i WHERE NOT i.gone)); END$$;

-- * Each Group that was let into one of these Groups and is in there still, and with which Right.
CREATE FUNCTION core_groups_let_in(groups uuid[]) RETURNS TABLE ("group" uuid, holder uuid, "right" int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.dst, r.src, r.kind - 1 FROM public.link_right r JOIN public.node g ON g.id = r.src AND g.kind = 'Group' WHERE r.dst = ANY ($1) AND public.core_still_holds(r.until, now()) $$;

-- * The Rights that these gave to others and that still hold, line by line as they were written, the newest first. before: the seq of the last line of the page before.
CREATE FUNCTION core_rights_written(givers uuid[], before bigint, most int)
RETURNS TABLE (who uuid, "group" uuid, "right" int, until timestamptz, by uuid, at timestamptz, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  SELECT r.src, r.dst, r.kind - 1, r.until, r."by", r.at, r.seq FROM public.link_right r
   WHERE r."by" = ANY ($1) AND r.src <> ALL ($1) AND ($2 IS NULL OR r.seq < $2) AND public.core_still_holds(r.until, now())
   ORDER BY r.seq DESC LIMIT $3; END$$;

-- * The Rights with a last day of which no Fact says yet that it is over, the soonest first.
CREATE FUNCTION core_rights_that_end(most int) RETURNS TABLE (src uuid, dst uuid, kind smallint, until timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY SELECT r.src, r.dst, r.kind, r.until FROM public.link_right r WHERE r.until IS NOT NULL AND NOT r.told ORDER BY r.until LIMIT $1; END$$;

-- ═══ The rules turned round ═════════════════════════════════════════════════════════════════════════════════════════════

-- * Every Group in which this Account has a Right.
CREATE FUNCTION core_groups_of(account uuid) RETURNS TABLE ("group" uuid, "right" int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH RECURSIVE inwards AS (
    SELECT i."group" FROM public.core_is_in($1) i
    UNION SELECT n.id FROM inwards i JOIN public.node n ON n.stands = i."group" AND n.kind = 'Group' AND NOT n.closed)
  SELECT r."group", r."right" FROM public.core_rights($1, ARRAY(SELECT i."group" FROM inwards i), at_least => 1) r; END$$;

-- * Who could have at least this Right in each of these Groups, as if there were no limits, and nothing deleted. Never one too few.
CREATE FUNCTION core_could_be_in(groups uuid[], at_least int DEFAULT 1) RETURNS TABLE ("group" uuid, account uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH RECURSIVE could AS (
    SELECT w.start, r.src AS id FROM public.core_groups_around($1, ever => true) w JOIN public.link_right r ON r.dst = w."group" AND r.kind >= public.core_link_of($2) WHERE w.open AND public.core_still_holds(r.until, now())
    UNION SELECT c.start, r.src FROM could c JOIN public.link_right r ON r.dst = c.id WHERE public.core_still_holds(r.until, now()))
  SELECT c.start, c.id FROM could c CROSS JOIN LATERAL (SELECT x.kind FROM public.node x WHERE x.id = c.id OFFSET 0) n WHERE n.kind <> 'Group'; END$$;

-- * In which Groups a limit stands for this Account, or for its person.
CREATE FUNCTION core_where_limited(account uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT l.dst FROM public.link_other l WHERE l.src = ANY (public.core_with_its_person($1)) AND l.kind BETWEEN 11 AND 13; END$$;
-- * In which Groups a limit stands that can hold back whoever would keep one of these: around it, or around a Group that has a Right there, to any depth.
CREATE FUNCTION core_limited_near(groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH RECURSIVE way AS (SELECT unnest($1) AS id UNION SELECT x.id FROM way w CROSS JOIN LATERAL (SELECT n.stands FROM public.node n WHERE n.id = w.id AND n.stands IS NOT NULL
         UNION ALL SELECT r.src FROM public.link_right r JOIN public.node g ON g.id = r.src AND g.kind = 'Group' WHERE r.dst = w.id) x(id))
  SELECT w.id FROM way w WHERE EXISTS (SELECT 1 FROM public.link_other l WHERE l.dst = w.id AND l.kind BETWEEN 11 AND 13); END$$;

-- * Everybody who has a Right in one of these Groups, and which; and everybody who has one on one of these Nodes. at_least: only who has so much. lasts: as in core_is_in.
-- deleted: who would be in it if nothing were deleted; but nobody keeps a living Group by way of a deleted one. Else nobody is in one that was deleted, or stands in such. freed: as in core_at_most.
CREATE FUNCTION core_who_is_in(groups uuid[], at_least int DEFAULT 1, lasts timestamptz DEFAULT now(), deleted boolean DEFAULT false, freed uuid[] DEFAULT '{}') RETURNS TABLE ("group" uuid, account uuid, "right" int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE lives constant uuid[] := CASE WHEN $4 THEN ARRAY(SELECT public.core_living($1)) END; gone uuid[] := '{}';
BEGIN
  IF $2 < 3 AND $4 OR EXISTS (SELECT 1 FROM unnest($1) g WHERE g <> ALL (lives)) THEN gone := ARRAY(SELECT n.id FROM public.node n WHERE n.kind = 'Group' AND n.ended IS NOT NULL); END IF;
  RETURN QUERY
  SELECT r."group", c.account, r."right" FROM (SELECT c.account, c."group" = ANY (lives) AS lives, array_agg(c."group") AS groups FROM public.core_could_be_in($1, $2) c GROUP BY 1, 2) c
         CROSS JOIN LATERAL public.core_rights(c.account, c.groups, lasts => $3, back => CASE WHEN c.lives AND $2 = 3 THEN '{}' ELSE gone END, at_least => $2, freed => $5) r; END$$;
-- * Which of these Groups some person keeps for good, if nothing were deleted and these had gone (without). freed: as in core_at_most, so here no limit counts unless it is said which do not.
CREATE FUNCTION core_would_keep(groups uuid[], freed uuid[] DEFAULT NULL, without uuid[] DEFAULT '{}') RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  SELECT DISTINCT i."group" FROM public.core_who_is_in($1, at_least => 3, lasts => 'infinity', deleted => true, freed => $2) i WHERE i.account <> ALL ($3) AND public.core_is_person(i.account); END$$;
-- * The people who keep this Group, if nothing were deleted and no limit counted.
CREATE FUNCTION core_keepers_of("group" uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT i.account FROM public.core_who_is_in(ARRAY[$1], at_least => 3, lasts => 'infinity', deleted => true, freed => NULL) i WHERE public.core_is_person(i.account); END$$;
-- * What is at stake when somebody keeps these Groups no more: they, and each open one inside in which a limit stands, for whoever else keeps the outer one may be held back there. Every act
-- that takes a Keeper away asks of them all.
CREATE FUNCTION core_at_stake(groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH RECURSIVE inwards AS (SELECT unnest($1) AS id UNION SELECT n.id FROM inwards i JOIN public.node n ON n.stands = i.id AND n.kind = 'Group' AND NOT n.closed)
  SELECT i.id FROM inwards i WHERE i.id = ANY ($1) OR EXISTS (SELECT 1 FROM public.link_other l WHERE l.dst = i.id AND l.kind BETWEEN 11 AND 13); END$$;
-- * Those of these Accounts for whom a limit stands in one of these Groups.
CREATE FUNCTION core_limited_there(who uuid[], groups uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT DISTINCT l.src FROM public.link_other l WHERE l.src = ANY ($1) AND l.dst = ANY ($2) AND l.kind BETWEEN 11 AND 13; END$$;
-- * Which of these Groups keep a Keeper for good. One that nobody would keep if there were no limits has none, and that is asked first. For the others each round counts away the limits that a
-- Keeper found before can lift. There are a few rounds: for a Group behind more limits than that none counts any more, or whoever builds them could hold fast everybody who keeps it with them.
-- So one may be kept there by somebody who is held back in it until a limit is lifted.
CREATE FUNCTION core_keeps_for_good(asked uuid[], emptied uuid[], without uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kept uuid[] := ARRAY(SELECT public.core_would_keep(asked, emptied, without)); could uuid[]; near uuid[]; before int;
BEGIN
  IF asked <@ kept THEN RETURN kept; END IF;
  could := ARRAY(SELECT public.core_would_keep(ARRAY(SELECT unnest(asked) EXCEPT SELECT unnest(kept)), NULL, without));
  IF could = '{}' THEN RETURN kept; END IF;
  near := ARRAY(SELECT unnest(could) UNION SELECT public.core_limited_near(could));
  FOR round IN 0..3 LOOP
    before := cardinality(kept);
    kept := kept || ARRAY(SELECT public.core_would_keep(ARRAY(SELECT unnest(near) EXCEPT SELECT unnest(kept)), kept || emptied, without));
    IF could <@ kept OR cardinality(kept) = before THEN RETURN kept; END IF; END LOOP;
  RETURN kept || ARRAY(SELECT g FROM unnest(could) g WHERE ARRAY(SELECT public.core_limited_near(ARRAY[g])) && kept[before + 1:]); END$$;
CREATE FUNCTION core_who_sees(nodes uuid[]) RETURNS TABLE (node uuid, account uuid, "right" int) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH place AS MATERIALIZED (SELECT * FROM public.core_seen_from($1))
  SELECT r.node, c.account, r."right" FROM (SELECT c.account, array_agg(DISTINCT p.node) AS nodes FROM public.core_could_be_in(ARRAY(SELECT DISTINCT p."group" FROM place p)) c
                                              JOIN place p ON p."group" = c."group" GROUP BY c.account) c
         CROSS JOIN LATERAL public.core_rights_on(c.account, c.nodes) r; END$$;

-- * Of these Groups the pairs where everybody in the first has a Right in the second too, by Groups and not person by person: each Group by which somebody is in the first leads into the second.
-- The lines are asked and not the people, so it is quick for a large Group. held: of those who could be in the first, whoever is limited to nothing somewhere, for a line
-- may not lead them on.
CREATE FUNCTION core_all_of(groups uuid[], others uuid[]) RETURNS TABLE ("group" uuid, also uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH RECURSIVE way AS MATERIALIZED (SELECT w.start, array_agg(w."group") FILTER (WHERE w.open) AS open FROM public.core_groups_around($1 || $2) w GROUP BY w.start),
       leads AS (SELECT l.src AS who, l.src AS id FROM public.link_other l JOIN public.node n ON n.id = l.src AND public.core_is_counted(n.kind) WHERE l.kind = 11
                 UNION SELECT f.who, r.dst FROM leads f JOIN public.link_right r ON r.src = f.id),
       most AS MATERIALIZED (SELECT * FROM public.core_at_most('{}', $2)),
       held AS MATERIALIZED (SELECT l.who, h."group" FROM (SELECT DISTINCT f.who FROM leads f JOIN way a ON a.start = ANY ($1) AND f.id = ANY (a.open)) l
                               CROSS JOIN LATERAL public.core_rights(l.who, $1 || $2, at_least => 1) h),
       stands AS MATERIALIZED (SELECT a.start, r.src, r.dst FROM way a CROSS JOIN LATERAL unnest(a.open) o(id)
                                 CROSS JOIN LATERAL (SELECT x.src, x.dst FROM public.link_right x WHERE x.dst = o.id AND public.core_still_holds(x.until, now()) OFFSET 0) r       -- only the lines of these Groups are read
                                 CROSS JOIN LATERAL (SELECT x.kind, x.ended FROM public.node x WHERE x.id = r.src OFFSET 0) n
                                WHERE a.start = ANY ($1) AND n.ended IS NULL AND (n.kind = 'Group' OR public.core_is_counted(n.kind))),
       has AS MATERIALIZED (SELECT s.src, h."group" FROM (SELECT DISTINCT s.src FROM stands s JOIN way b ON b.start = ANY ($2) AND s.dst <> ALL (b.open) AND s.src <> ALL (b.open)) s      -- each is asked once, for all Groups
                              CROSS JOIN LATERAL public.core_rights(s.src, $1 || $2, at_least => 1) h)
  SELECT a.start, b.start FROM way a CROSS JOIN way b JOIN most m ON m."group" = b.start AND m.at_most > 0
   WHERE a.start = ANY ($1) AND b.start = ANY ($2) AND a.open IS NOT NULL AND b.open IS NOT NULL
     AND NOT EXISTS (SELECT h.who FROM held h WHERE h."group" = a.start EXCEPT SELECT h.who FROM held h WHERE h."group" = b.start)
     AND NOT EXISTS (SELECT 1 FROM stands s WHERE s.start = a.start AND s.dst <> ALL (b.open) AND s.src <> ALL (b.open)
                        AND NOT EXISTS (SELECT 1 FROM has h WHERE h.src = s.src AND h."group" = b.start) AND EXISTS (SELECT 1 FROM has h WHERE h.src = s.src AND h."group" = a.start)); END$$;

-- * In which Groups this one was given the Right to keep, itself or by a Group it is in, whatever the limits say. Asked of an Account that has ended too, and by a Group that was deleted as
-- well: it may come back. Whether somebody else keeps them, core_left_without_keeper says.
CREATE FUNCTION core_could_keep(who uuid) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH RECURSIVE is_in AS (
    SELECT $1 AS id
    UNION SELECT r.dst FROM is_in i JOIN public.link_right r ON r.src = i.id WHERE public.core_still_holds(r.until, now()))
  SELECT DISTINCT r.dst FROM is_in i JOIN public.link_right r ON r.src = i.id AND r.kind = 4 WHERE public.core_still_holds(r.until, now()); END$$;

-- * Of two Groups the narrower: the one that stands in the other, at any depth. NULL: neither does. For the Brain's own work alone, for it tells which Group lies in which.
CREATE FUNCTION core_narrower(one uuid, other uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN CASE WHEN EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[one]) w WHERE w."group" = other) THEN one
              WHEN EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[other]) w WHERE w."group" = one) THEN other END; END$$;
