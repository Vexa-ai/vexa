-- Who has a Right on a Node, and what somebody gave to others.
--
-- Who has one, and which, access/rules.sql says: each Account by itself, whether the Right came to it or to a Group it is in. Of these the caller is told of themselves, if they ask
-- for themselves, of whomever they see, and, where they keep a Group the Node is in, of everybody who has a Right in that Group: only so can they take it back. Who keeps a Group
-- is told with its people each Group that was given a Right in it, one they do not see by its name and id alone: what came by it ends only there.
-- That there are others is not said.
-- A Right on a Node that the caller does not see is never told.
SET ROLE core_owner;

-- * All that the caller and their programs gave to others and that has not ended, the newest first, in the Groups they see, so that they can look it over and take it back.
-- `program`: the name of the one that gave it. A program that asks is told what it gave itself, and of a holder only when it sees them or may change the Group. Whoever was asked in by
-- an address and did not come yet is told by that address, and not whose it is (access/joining.sql). Such a line has no holder and the state `sent`.
CREATE FUNCTION core_rights_given(after jsonb, most int)
RETURNS TABLE (holder uuid, address text, node uuid, kind smallint, state text, until timestamptz, by uuid, program text, at timestamptz, place jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := (public.core_acting()).account; theirs uuid[] := me || ARRAY(SELECT p.id FROM public.node p WHERE p.owner = me AND p.kind = 'Program');
        alone boolean := public.core_for_myself() IS NOT NULL; line record; looked int := 0; last bigint := (after->>'seq')::bigint;
BEGIN
  FOR line IN
    WITH given AS MATERIALIZED (
      SELECT g.* FROM (
        (SELECT w.who, NULL::text AS address, w."group", public.core_link_of(w."right") AS kind, w.until, w.by, w.at, w.seq FROM public.core_rights_written(theirs, last, most) w)
        UNION ALL
        SELECT NULL, s.address, s.at_node, s.gives, s.until, s.by, s.at, s.seq FROM public.core_sent(last, most) s) g
       ORDER BY g.seq DESC LIMIT most),
    seen AS MATERIALIZED (SELECT a.id, a.may_change FROM public.core_access(ARRAY(SELECT g."group" FROM given g UNION SELECT g.who FROM given g WHERE g.who IS NOT NULL)) a)
    SELECT g.*,
           (SELECT public.core_json(p.body)->>'name' FROM public.node p WHERE p.id = g.by AND p.kind = 'Program') AS program,
           n.id IS NOT NULL AND (alone OR n.may_change OR EXISTS (SELECT 1 FROM seen h WHERE h.id = g.who)) AS told
      FROM given g LEFT JOIN seen n ON n.id = g."group"
     ORDER BY g.seq DESC
  LOOP
    looked := looked + 1; last := line.seq;
    CONTINUE WHEN NOT line.told;
    RETURN QUERY SELECT line.who, line.address,
                        line."group", line.kind, CASE WHEN line.who IS NULL THEN 'sent' ELSE 'now' END, line.until, line."by", line.program, line.at, NULL::jsonb;
  END LOOP;
  RETURN QUERY SELECT NULL::uuid, NULL::text, NULL::uuid, NULL::smallint, NULL::text, NULL::timestamptz, NULL::uuid, NULL::text, NULL::timestamptz,
                      CASE WHEN looked = most THEN jsonb_build_object('seq', last) END;
END$$;

-- Who has a Right on each of these Nodes, and which; for a Group, who has one in it. `kind`: 2 see, 3 change, 4 keep. A page for each, all known to be seen by the caller, and a last
-- line of each: where its next page begins. So everybody who has a Right there is worked out for every page.
CREATE FUNCTION core_rights_page(nodes uuid[], after jsonb, most int) RETURNS TABLE (node uuid, holder uuid, kind smallint, readable boolean, place jsonb)
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := public.core_for_myself(); past uuid := (after->>'holder')::uuid;
        kept uuid[] := ARRAY(SELECT g.id FROM (SELECT DISTINCT b."group" AS id FROM public.core_rights_lie_in(nodes) b) g WHERE public.core_may_look(g.id, why => false) = 'yes');
BEGIN
  RETURN QUERY
    WITH has AS MATERIALIZED (SELECT * FROM public.core_who_sees(ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (nodes) AND n.kind <> 'Group'))
                              UNION ALL SELECT * FROM public.core_who_is_in(nodes)                                     -- what is no Group, nobody is in
                              UNION ALL SELECT * FROM public.core_groups_let_in(ARRAY(SELECT unnest(nodes) INTERSECT SELECT unnest(kept)))),
         seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT DISTINCT h.account FROM has h)) a),
         to_keep AS MATERIALIZED (SELECT DISTINCT p.node, w.account FROM public.core_who_is_in(kept) w JOIN public.core_rights_lie_in(nodes) p ON p."group" = w."group"
                                  UNION SELECT h.node, h.account FROM has h JOIN public.node g ON g.id = h.account AND g.kind = 'Group'),
         told AS MATERIALIZED (SELECT h.*, s.id IS NOT NULL AS sees FROM has h LEFT JOIN seen s ON s.id = h.account LEFT JOIN to_keep k ON k.node = h.node AND k.account = h.account
                                WHERE s.id IS NOT NULL OR h.account = me OR k.account IS NOT NULL),
         page AS MATERIALIZED (SELECT t.*, row_number() OVER (PARTITION BY t.node ORDER BY t.account) AS nth FROM told t WHERE past IS NULL OR t.account > past),
         line AS MATERIALIZED (SELECT p.* FROM page p WHERE p.nth <= most)
    SELECT o.node, o.holder, o.kind, o.readable, o.place FROM (
      SELECT l.node, l.account AS holder, public.core_link_of(l."right") AS kind, l.sees AS readable, NULL::jsonb AS place, l.nth
        FROM line l
      UNION ALL
      SELECT u.id, NULL, NULL, NULL,
             (SELECT jsonb_build_object('holder', l.account) FROM line l WHERE l.node = u.id AND l.nth = most), NULL
        FROM unnest(nodes) u(id)) o
     ORDER BY o.node, o.nth NULLS LAST;
END$$;

-- The Groups whose Rights count for each of these: those a Node is in; for a Group, itself.
CREATE FUNCTION core_rights_lie_in(nodes uuid[]) RETURNS TABLE (node uuid, "group" uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, CASE WHEN n.kind = 'Group' THEN n.id ELSE p."group" END FROM public.node n LEFT JOIN public.core_places(ARRAY[n.id]) p ON n.kind <> 'Group'
   WHERE n.id = ANY ($1) AND (n.kind = 'Group' OR p."group" IS NOT NULL) $$;
