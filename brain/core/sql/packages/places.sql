-- Places: where something is put in force, and what it then holds for.
--
-- A place is a group, and the topmost place is everyone ("all"). Groups stand inside groups to any depth (member links), so places do too. What is
-- put in force at a place holds there and at every place below it, and nowhere else. The core gives no place a name of its own and counts no
-- levels: whoever needs one level more makes a group.
--
-- Every place has a keeper: an identity that nobody signs in as and that no session can act as. What a release writes at a place is its
-- keeper's, at the keys of its keeper. The topmost place's keeper is the operator. So one way in serves every place (core_apply, release/release.sql),
-- and the ordinary laws (access/decision.sql) hold a release to what the keeper may do: it changes its own records, it sees what the
-- place sees, and it can give away nothing else.
--
-- One release at a time goes in at a place, and a second call there is told so. Calls at other places are not refused for it, but the last part of a
-- release, its members, filings and the setup itself, waits for the same locks as everybody's: what is written elsewhere meanwhile may wait until
-- it is done, for no longer than one request may take.
--
-- A place that leaves the one above has what it put in force itself, and no more of what held from above; its boxes wait for it, and are its own
-- again when it comes back. At a place that is ended nothing new is put in force. What was in force there goes on for whoever is still a member, as
-- with every group that is ended.
--
-- The automations that a release brings to a group run there, for that group only (core_group_automations, work/worker.sql). The person who made a
-- group is nobody the operator knows, so what such an automation may do is less than what the operator's may; the answer names those that will not run,
-- and why (do_not_run).
--
-- What people write stays where they wrote it. A collection that a release marks `each` holds nothing itself: every place that uses it has a box of its
-- own (core_box), which that place alone reads. Nothing goes up, down or sideways unless somebody shares it.
SET ROLE core_owner;

-- Every id here is a node's. No foreign key says so, since one would put its own triggers on node: core_nodes_stay holds the nodes while a row is
-- written, and core_place_gone takes the row away with any of them.
CREATE TABLE core_place (id uuid PRIMARY KEY, keeper uuid NOT NULL UNIQUE);
CREATE TABLE core_boxes (of uuid NOT NULL, place uuid NOT NULL, box uuid NOT NULL UNIQUE, PRIMARY KEY (of, place));
CREATE TABLE core_waits (node uuid PRIMARY KEY);     -- the new nodes that wait for their filing: a row lives inside one transaction (core_kind_node, core_kind_node_filed)
ALTER TABLE core_place ENABLE ROW LEVEL SECURITY;    -- and no policy: only the functions below read them
ALTER TABLE core_boxes ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_waits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON core_place, core_boxes, core_waits FROM PUBLIC, core_app;
CREATE INDEX core_boxes_place ON core_boxes (place);     -- a place's own boxes, and what goes with a place that is removed

-- The nodes that a row names, held until the transaction ends: none of them is removed meanwhile, and one that is gone already refuses.
CREATE FUNCTION core_nodes_stay(ids uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE there int;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = ANY (ids) ORDER BY n.id FOR KEY SHARE;
  GET DIAGNOSTICS there = ROW_COUNT;
  IF there <> cardinality(ids) THEN RAISE EXCEPTION 'a record that this names was removed meanwhile' USING ERRCODE = '23503'; END IF;
END$$;

-- A node that is removed takes its rows with it.
CREATE FUNCTION core_place_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.core_boxes b WHERE b.of IN (SELECT o.id FROM gone o) OR b.place IN (SELECT o.id FROM gone o) OR b.box IN (SELECT o.id FROM gone o);
  DELETE FROM public.core_place p WHERE p.id IN (SELECT o.id FROM gone o) OR p.keeper IN (SELECT o.id FROM gone o);
  RETURN NULL;
END$$;
CREATE TRIGGER place_gone AFTER DELETE ON node REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION core_place_gone();

-- ---- Which places there are, up and down
-- The place itself, then every place above it, the nearest first; everyone is last.
CREATE FUNCTION core_places_up(here uuid) RETURNS TABLE (place uuid, far bigint) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.id, row_number() OVER (ORDER BY x.o, (SELECT count(*) FROM public.closure c WHERE c.node = x.id AND c.kind = 1) DESC, x.id) - 1 FROM (
    SELECT here AS id, 0 AS o
    UNION ALL SELECT c.anc, 1 FROM public.closure c WHERE c.node = here AND c.kind = 1
    UNION ALL SELECT public.core_all(), 2 WHERE here <> '00000000-0000-0000-0000-000000000001') x $$;

-- a stands below b.
CREATE FUNCTION core_place_below(a uuid, b uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT a <> b AND CASE WHEN b = '00000000-0000-0000-0000-000000000001' THEN EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = a)
                         ELSE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = a AND c.anc = b AND c.kind = 1) END $$;

-- ---- The keeper of a place
-- NULL while nothing was put in force there and nothing was kept. A person is their own.
CREATE FUNCTION core_keeper(here uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN public.core_operator()
              WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = here) THEN here
              ELSE (SELECT p.keeper FROM public.core_place p WHERE p.id = here) END $$;

-- The place in whose name the caller acts: a keeper's own; for anyone else, everyone.
CREATE FUNCTION core_place_now() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce((SELECT p.id FROM public.core_place p WHERE p.keeper = nullif(current_setting('core.caller', true), '')::uuid), '00000000-0000-0000-0000-000000000001');
END$$;

-- And its keeper: the caller itself, or the operator.
CREATE FUNCTION core_keeper_now() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce((SELECT p.keeper FROM public.core_place p WHERE p.keeper = nullif(current_setting('core.caller', true), '')::uuid), public.core_operator());
END$$;

-- The place whose keeper made n; everyone, when it was no keeper of a group.
CREATE FUNCTION core_place_made(n uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT p.id FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE c.node = n), '00000000-0000-0000-0000-000000000001') $$;

-- The place a scope belongs to: itself, when it is one; else that of whoever made it.
CREATE FUNCTION core_place_of(scope uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = scope) THEN scope ELSE public.core_place_made(scope) END $$;

-- h writes for the place the caller acts for: at the top an operator, below it the keeper alone.
CREATE FUNCTION core_place_hand(h uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce(CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN public.core_apply_operator(h) ELSE h = public.core_caller() END, false);
END$$;

-- The keeper, made when there is none yet. Its id follows from the place, so that a look and the write after it speak of the same records.
CREATE FUNCTION core_place_keeper(here uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid := public.core_keeper(here);
BEGIN
  IF k IS NOT NULL THEN RETURN k; END IF;
  PERFORM pg_advisory_xact_lock(20261226, hashtext(here::text));
  k := public.core_keeper(here);
  IF k IS NOT NULL THEN RETURN k; END IF;
  k := public.core_keeper_id(here);
  PERFORM set_config('core.caller', k::text, true);
  PERFORM public.core_node_self('{"kind": "Keeper"}');
  PERFORM set_config('core.caller', me::text, true);
  PERFORM public.core_nodes_stay(ARRAY[here, k]);
  INSERT INTO public.core_place (id, keeper) VALUES (here, k);
  RETURN k;
END$$;

-- ---- Putting something in force
-- Who may: at the top an operator; at a group the person who made it, while a member of it, acting for themselves and without a time bound. The right to change a group is
-- not enough: a member who may add people to it, or a record in it, does not decide what holds for everyone in it and below.
CREATE FUNCTION core_may_publish(here uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(public.core_caller())
    ELSE public.core_is_operator_scope(public.core_caller()) AND public.core_bounded_until() IS NULL AND NOT public.core_caller_ended()
     AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = public.core_caller()) AND public.core_may_change(here) AND public.core_ended_at(here) IS NULL
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = here AND c.holder = public.core_caller())
     AND EXISTS (SELECT 1 FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1 AND c.anc = here)
     AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = here AND public.b2_json(n.body)->>'kind' = 'Group')
     AND here IS DISTINCT FROM public.core_operator_group() AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = here AND c.kind = 1 AND c.anc = public.core_operator_group()) END $$;

-- Whom the caller acts as to put something in force at a place: at the top itself, below it the keeper, which the caller lets change the place and which
-- joins it, to see what its members see.
CREATE FUNCTION core_place_enter(here uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k uuid;
BEGIN
  IF NOT public.core_may_publish(here) THEN
    RAISE EXCEPTION '%', CASE WHEN here = '00000000-0000-0000-0000-000000000001' THEN 'apply is the operator''s: a member of the operator''s group, acting for itself'
                              ELSE 'only the person who made a group, while a member of it, puts anything in force there' END USING ERRCODE = '42501';
  END IF;
  IF here = '00000000-0000-0000-0000-000000000001' THEN RETURN public.core_caller(); END IF;
  k := public.core_place_keeper(here);
  IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = k AND l.dst = here AND l.kind = 3 AND (l.until IS NULL OR l.until > now())) THEN
    INSERT INTO public.link (src, dst, kind) VALUES (k, here, 3);
  END IF;
  PERFORM set_config('core.caller', k::text, true);
  IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = k AND l.dst = here AND l.kind = 1 AND (l.until IS NULL OR l.until > now())) THEN
    INSERT INTO public.link (src, dst, kind) VALUES (k, here, 1);
  END IF;
  RETURN k;
END$$;

-- ---- What holds for a record
-- Everything whose rules reach n: the collections and groups it is filed in at any depth, the place whose keeper made it or one of those, every place above
-- them, and everyone.
CREATE FUNCTION core_scopes(n uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (WITH f AS (SELECT c.anc AS id FROM public.closure c WHERE c.node = n AND c.kind = 5),
  g AS (SELECT f.id FROM f UNION SELECT p.id FROM (SELECT n AS id UNION SELECT f.id FROM f) x JOIN public.core_creator c ON c.node = x.id JOIN public.core_place p ON p.keeper = c.holder)
  SELECT ARRAY(SELECT g.id FROM g UNION SELECT c.anc FROM g JOIN public.closure c ON c.node = g.id AND c.kind = 1 UNION SELECT public.core_all()));
END$$;

-- Where kind k is declared that holds for n, once it is filed in `going` too. Each collection or group n is in, the place whose keeper made n and its writer has one way
-- up: itself, the place whose keeper made it, the places above, and everyone last. On each way the nearest declaration holds; so what is filed
-- both in a department and in what the place above shares fits both. Everyone's holds where no place's does: in a collection of everyone's own, and in one
-- of somebody who wrote no part of n and is in none of the places whose declaration holds for it.
-- also: a place that is about to declare it.
CREATE FUNCTION core_kind_near(k text, n uuid, going uuid DEFAULT NULL, also uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE everyone CONSTANT uuid := public.core_all(); said uuid[];
BEGIN
  said := ARRAY(SELECT lk.scope FROM public.landed_kind lk WHERE lk.kname = k UNION SELECT also WHERE also IS NOT NULL);
  IF said = '{}' OR said = ARRAY[everyone] THEN RETURN said; END IF;
  RETURN (WITH i AS (SELECT n AS id UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5
                     UNION SELECT going WHERE going IS NOT NULL UNION SELECT c.anc FROM public.closure c WHERE c.node = going AND c.kind = 5),
    own AS (SELECT i.id AS way, i.id FROM i WHERE i.id <> n
            UNION SELECT i.id, p.id FROM i JOIN public.core_creator c ON c.node = i.id JOIN public.core_place p ON p.keeper = c.holder
            UNION SELECT n, c.holder FROM public.core_creator c WHERE c.node = n),   -- its writer: the groups it works in
    up AS (SELECT own.way, own.id FROM own UNION SELECT own.way, c.anc FROM own JOIN public.closure c ON c.node = own.id AND c.kind = 1 UNION SELECT i.id, everyone FROM i),
    near AS (SELECT u.way, u.id FROM up u WHERE u.id = ANY (said)
              AND NOT EXISTS (SELECT 1 FROM up x WHERE x.way = u.way AND x.id = ANY (said) AND public.core_place_below(x.id, u.id)))
    SELECT ARRAY(SELECT near.id FROM near WHERE near.id <> everyone
                 UNION SELECT everyone FROM near WHERE near.id = everyone
                    AND ((near.way <> n AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = near.way AND (c.holder = public.core_operator()
                              OR (NOT EXISTS (SELECT 1 FROM public.core_creator o WHERE o.node = n AND o.holder = c.holder)
                                  AND NOT EXISTS (SELECT 1 FROM near x JOIN public.closure m ON m.anc = x.id AND m.kind = 1 AND m.node = c.holder WHERE x.id <> everyone)))))
                         OR NOT EXISTS (SELECT 1 FROM near x JOIN public.core_place p ON p.id = x.id))));
END$$;

-- Those declarations.
CREATE FUNCTION core_kind_rules(k text, n uuid, going uuid DEFAULT NULL) RETURNS SETOF public.landed_kind LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT lk.* FROM public.landed_kind lk WHERE lk.kname = k AND lk.scope = ANY (public.core_kind_near(k, n, going)); END$$;

-- Whether a declaration of kind k at this place would be one that holds for n.
CREATE FUNCTION core_kind_reaches(here uuid, k text, n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN here = ANY (public.core_kind_near(k, n, NULL, here)); END$$;

-- Whether a new record with this body waits for its filing before it is met with its kind: some place declares that kind. Whoever writes it may be in none:
-- somebody from outside who was let into a collection of a group files what holds there.
CREATE FUNCTION core_kind_waits(b text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_place) THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.landed_kind lk JOIN public.core_place p ON p.id = lk.scope WHERE lk.kname = public.b2_json(b)->>'kind');
END$$;
CREATE CONSTRAINT TRIGGER core_kind_node_filed AFTER INSERT ON core_waits DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION core_kind_node_filed();

-- Whether going into these scopes may bring everyone's kinds to a record they did not hold for: some place declares kinds of its own, and one of
-- the scopes is a collection of everyone's own.
CREATE FUNCTION core_kind_of_all(scopes uuid[]) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.landed_kind lk JOIN public.core_place p ON p.id = lk.scope)
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = ANY (scopes) AND c.holder = public.core_operator());
END$$;

-- ---- Each place keeps its own
-- The place a caller works in: the one it names (core.at, a group it is in); else the one group it joined itself that stands lowest; else, in no group,
-- itself. Several such groups: VX006, and the caller says which. above: only places where what stands at `above` holds.
CREATE FUNCTION core_place_mine(above uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); said uuid := nullif(current_setting('core.at', true), '')::uuid; g uuid[]; everyone CONSTANT uuid := public.core_all();
BEGIN
  IF said IS NOT NULL THEN
    IF NOT (said = me OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.kind = 1 AND c.anc = said))
       OR NOT (above = everyone OR above = said OR public.core_place_below(said, above)) THEN
      RAISE EXCEPTION 'not a place you work in, or not one where this holds' USING ERRCODE = '42501';
    END IF;
    RETURN said;
  END IF;
  g := ARRAY[public.core_place_made(me)];                                -- an identity that a package brought to a group works in that group
  IF g[1] <> everyone AND me <> public.core_keeper(g[1]) AND (above = everyone OR above = g[1] OR public.core_place_below(g[1], above)) THEN RETURN g[1]; END IF;
  g := ARRAY(SELECT l.dst FROM public.link l WHERE l.src = me AND l.kind = 1 AND (above = everyone OR above = l.dst OR public.core_place_below(l.dst, above)));
  g := ARRAY(SELECT x FROM unnest(g) x WHERE NOT EXISTS (SELECT 1 FROM unnest(g) y JOIN public.closure c ON c.node = y AND c.kind = 1 AND c.anc = x));
  IF cardinality(g) > 1 THEN RAISE EXCEPTION 'you work in several places where this holds: say which' USING ERRCODE = 'VX006', DETAIL = to_jsonb(g)::text; END IF;
  RETURN coalesce(g[1], CASE WHEN above = everyone THEN me END);
END$$;

-- A collection of a release that every place keeps for itself.
CREATE FUNCTION core_kept_apart(c uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node n JOIN public.core_creator o ON o.node = n.id WHERE n.id = c AND public.b2_json(n.body)->>'kind' = 'Collection'
                    AND public.b2_json(n.body)->'each' = 'true' AND (public.core_apply_operator(o.holder) OR EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = o.holder)));
END$$;

-- The caller's box of collection c, or c itself when it is no such collection. NULL: there is none yet.
CREATE FUNCTION core_box_read(c uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c IS NULL OR NOT public.core_may_see(c) OR NOT public.core_kept_apart(c) THEN c        -- one that is hidden is answered as one that is not there
              ELSE (SELECT b.box FROM public.core_boxes b WHERE b.of = c AND b.place = public.core_place_mine(public.core_place_made(c))) END $$;

-- The same, made when there is none: the place's keeper makes it, and the place's members, at any depth, read and fill it.
CREATE FUNCTION core_box(c uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); here uuid; k uuid; b uuid; said text;
BEGIN
  IF NOT public.core_may_see(c) OR NOT public.core_kept_apart(c) THEN RETURN c; END IF;     -- the laws answer for it
  here := public.core_place_mine(public.core_place_made(c));
  IF here IS NULL THEN RAISE EXCEPTION 'this is kept by places you work in none of' USING ERRCODE = '42501'; END IF;
  k := public.core_place_keeper(here);
  SELECT x.box INTO b FROM public.core_boxes x WHERE x.of = c AND x.place = here;
  IF FOUND THEN RETURN b; END IF;
  SELECT (public.b2_json(n.body) - 'each')::text INTO said FROM public.node n WHERE n.id = c;
  PERFORM set_config('core.caller', k::text, true);
  SELECT n.id INTO b FROM public.core_node_key('box:' || c, said) n;
  IF here <> k AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = here AND l.dst = b AND l.kind = 3) THEN INSERT INTO public.link (src, dst, kind) VALUES (here, b, 3); END IF;
  IF here = public.core_place_made(c) THEN                               -- whom the release let into the collection, its automation too, it lets into the box beside it
    INSERT INTO public.link (src, dst, kind) SELECT l.src, b, l.kind FROM public.link l WHERE l.dst = c AND l.kind IN (2, 3) AND l.until IS NULL
      AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = l.src AND x.dst = b AND x.kind = l.kind);
  END IF;
  PERFORM set_config('core.caller', me::text, true);
  PERFORM public.core_nodes_stay(ARRAY[c, here, b]);
  INSERT INTO public.core_boxes (of, place, box) VALUES (c, here, b) ON CONFLICT DO NOTHING;
  RETURN b;
END$$;

-- Who may read and change the collections of place `here` that it keeps a box beside: read before a release and given to core_boxes_follow after it.
CREATE FUNCTION core_boxes_let(here uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_array(l.src, b.box, l.kind)), '[]') FROM public.core_boxes b JOIN public.link l ON l.dst = b.of AND l.kind IN (2, 3) AND l.until IS NULL
   WHERE b.place = here AND public.core_place_made(b.of) = here $$;

-- What a later release of the place gave or took on a collection is given or taken on its box too. What somebody gave or took on the box itself stays so:
-- only a link the release's writer (the keeper, as core_place_enter set the caller) wrote is taken.
CREATE FUNCTION core_boxes_follow(here uuid, was jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE now_ jsonb := public.core_boxes_let(here);
BEGIN
  DELETE FROM public.link l USING jsonb_array_elements(was) w WHERE NOT now_ @> jsonb_build_array(w) AND l.src = (w->>0)::uuid AND l.dst = (w->>1)::uuid AND l.kind = (w->>2)::int AND l.src <> here
     AND l.by = public.core_caller();
  INSERT INTO public.link (src, dst, kind) SELECT (w->>0)::uuid, (w->>1)::uuid, (w->>2)::int FROM jsonb_array_elements(now_) w
   WHERE NOT was @> jsonb_build_array(w) AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = (w->>0)::uuid AND x.dst = (w->>1)::uuid AND x.kind = (w->>2)::int);
END$$;

-- Whatever files a record in such a collection, a session, a tool or an automation, files it in the box. The API has the box made in a statement of
-- its own before (op_link): a wall does not see a record that the same statement made. Named to fire before the laws are asked.
CREATE FUNCTION core_box_first() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  NEW.dst := public.core_box_read(NEW.dst);
  IF NEW.dst IS NULL THEN RAISE EXCEPTION 'every place keeps its own of this collection, and yours is not made yet (core_box)' USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER a_box_first BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION core_box_first();

-- Whom the API judges a release as, in the transaction that put it in force at a group: its keeper, for whoever may do so there. NULL: the caller.
CREATE FUNCTION core_place_reader(here uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN here <> '00000000-0000-0000-0000-000000000001' AND public.core_may_publish(here) THEN public.core_keeper(here) END $$;

GRANT EXECUTE ON FUNCTION core_place_reader(uuid), core_box(uuid), core_box_read(uuid), core_may_publish(uuid), core_kind_waits(text) TO core_app;
