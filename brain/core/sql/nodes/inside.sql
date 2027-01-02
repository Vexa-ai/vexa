-- What lies in which Collection, at any depth: the table `inside` is kept exactly, and nothing else writes it. A Collection only gathers: who sees what lies in it, and who is in a
-- Group, access/rules.sql says.
SET ROLE core_owner;

-- Was this Node made by this very write? Then nobody else can see it, tie it or put anything into it. Its Facts tell: nothing is said of a Node before the write
-- that makes it, so the first few are enough, however many it has. Number and time together are one write alone: after a move to another server the numbers begin
-- anew, and an old Fact may have the number of this write. xmin is not asked: in a part of a write that can be taken back by itself, a row has another number there.
CREATE FUNCTION core_made_here(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE now_writing xid8 := pg_current_xact_id_if_assigned();
BEGIN
  RETURN EXISTS (SELECT 1 FROM (SELECT f.tx, f.at FROM public.fact f WHERE f.node = core_made_here.node ORDER BY f.id LIMIT 1) earliest
                  WHERE earliest.tx = now_writing AND earliest.at = now())
     AND EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_made_here.node AND f.source = 'core' AND f.body->>'op' = 'node.create');
END$$;

-- ---- The table is kept true at every link

-- A link is made: everything under its lower end is now under its upper end too, and under all that this one is in. `paths` counts in how
-- many ways, so that a link taken away takes only its own ways, and a row with no way left goes.
-- Planned anew for each call: a plan for any Node would read the whole table where one Collection holds most of it.
CREATE FUNCTION core_update_inside() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE low uuid; high uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN
    low := NEW.src; high := NEW.dst;
    PERFORM public.core_refuse_ring(low, high);
    IF NOT EXISTS (SELECT 1 FROM public.inside i WHERE i.within = low) THEN                  -- nothing is under it: a Node that is filed
      INSERT INTO public.inside AS i (node, within, paths)
        SELECT low, high, 1 UNION ALL SELECT low, up.within, up.paths FROM public.inside up WHERE up.node = high
      ON CONFLICT (node, within) DO UPDATE SET paths = i.paths + EXCLUDED.paths;
    ELSE
      INSERT INTO public.inside AS i (node, within, paths)
        SELECT p.node, p.within, p.paths FROM public.core_pairs(low, high) p
      ON CONFLICT (node, within) DO UPDATE SET paths = i.paths + EXCLUDED.paths;
    END IF;
  ELSE
    WITH fewer AS (SELECT p.* FROM public.core_pairs(OLD.src, OLD.dst) p),
         gone AS (DELETE FROM public.inside i USING fewer f WHERE i.node = f.node AND i.within = f.within AND i.paths = f.paths)
      UPDATE public.inside i SET paths = i.paths - f.paths FROM fewer f WHERE i.node = f.node AND i.within = f.within AND i.paths > f.paths;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER b_inside_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION core_update_inside();
CREATE TRIGGER b_inside_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind = 5) EXECUTE FUNCTION core_update_inside();

-- What one link ties: each Node at or under its lower end, with each at or above its upper end, and in how many ways through this link. No SET, so that
-- it is planned as a part of whoever asks.
CREATE FUNCTION core_pairs(low uuid, high uuid) RETURNS TABLE (node uuid, within uuid, paths bigint) LANGUAGE sql STABLE AS $$
  SELECT d.node, u.within, sum(d.paths * u.paths)::bigint
    FROM (SELECT low AS node, 1::bigint AS paths UNION ALL SELECT i.node, i.paths FROM public.inside i WHERE i.within = low) d,
         (SELECT high AS within, 1::bigint AS paths UNION ALL SELECT i.within, i.paths FROM public.inside i WHERE i.node = high) u
   GROUP BY 1, 2 $$;

-- A Collection never ends up inside itself. And «all» is no Collection.
CREATE FUNCTION core_refuse_ring(low uuid, high uuid) RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF high = public.core_all_group() THEN RAISE EXCEPTION 'nothing is filed in «all»' USING ERRCODE = '23514'; END IF;
  IF low = high OR EXISTS (SELECT 1 FROM public.inside i WHERE i.node = high AND i.within = low) THEN
    RAISE EXCEPTION 'it would be inside itself' USING ERRCODE = '23514', CONSTRAINT = 'ring';
  END IF;
END$$;

-- A Node that goes: its links go first, one by one, while `inside` still says what lay under what. PostgreSQL fires the triggers of a table by name, and capital
-- letters come first: by the time its foreign keys look, nothing is left for them.
-- That does for a Node with few links. One that lay in another in three ways is counted down twice when it is gone, and PostgreSQL refuses that (inside_node_fkey): so whoever
-- takes Nodes away for good takes their links away before, as core_take_away (life/ends.sql) and the erase do.
-- Its row is held by then, and its links still take their locks, below. So whoever deletes a Node takes those locks alone before: core_lock_first(…, true).
CREATE FUNCTION core_links_go() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.link l WHERE l.src = OLD.id OR l.dst = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER "A_links_go" AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION core_links_go();

-- ---- Who waits for whom, when two write such links at once

-- The locks come before any other trigger of the link takes a row: two links between the same two Nodes then wait here, in one order, and the later one sees what
-- the earlier one did. They come after a_ (packages/own-collection.sql), which may put the Node into the Group's own Collection instead: then that one is locked.
CREATE FUNCTION core_lock_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN PERFORM public.core_lock_tie(NEW.src, NEW.dst, true); RETURN NEW; END IF;
  PERFORM public.core_lock_tie(OLD.src, OLD.dst, false); RETURN OLD;
END$$;
CREATE TRIGGER b_lock_i BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION core_lock_link();
CREATE TRIGGER b_lock_d BEFORE DELETE ON link FOR EACH ROW WHEN (OLD.kind = 5) EXECUTE FUNCTION core_lock_link();

-- One lock for all that lies in Collections: 7005.
--   shared   a link whose lower end has nothing under it, a Node that is filed: it only adds rows of that lower end. It takes two keys more
--            under the same number: its lower end's alone, its upper end's shared. So two Nodes are filed in two Collections beside each other, and a link under a Node that is
--            itself being filed at this moment waits for it. A Node made in this same write needs no key: nobody else can see it.
--   alone    every other: its lower end has something under it, or it is taken away.
-- A write takes at most 256 such keys, so that one statement that files many does not fill the lock table of the server; from the next on, alone.
-- A write that shares the lock and then needs it alone takes it when nobody else shares it within about 50 ms. Otherwise 40001: start again. Waiting would have
-- two such writes wait for each other. core_lock_first (access/locks.sql) can take it alone from the start.
-- The order holds inside one link. Two writes of several links each, without core_lock_first, may still wait for each other: PostgreSQL then ends one, 40P01.
-- core.filing says what this write holds: '', 'shared' or 'alone'. Anybody may set it, so it is tried against the lock itself, which costs little.
CREATE FUNCTION core_lock_tie(low uuid, high uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  lock constant int := 7005;
  holds text    := coalesce(current_setting('core.filing', true), '');
  keys  int     := coalesce(nullif(current_setting('core.filing_keys', true), ''), '0')::int;
  mine  boolean := adds AND public.core_made_here(low);
BEGIN
  IF holds = 'alone' THEN
    IF pg_try_advisory_xact_lock(lock) THEN RETURN; END IF;
    holds := '';
  END IF;

  IF adds AND (mine OR keys BETWEEN 0 AND 255) THEN
    PERFORM pg_advisory_xact_lock_shared(lock);
    IF holds = '' THEN holds := 'shared'; PERFORM set_config('core.filing', holds, true); END IF;
    IF mine THEN PERFORM pg_advisory_xact_lock_shared(lock, hashtext(high::text)); RETURN; END IF;
    -- the two keys always in one order, so that two links of the same two Nodes the other way round wait for each other and never both at once
    IF hashtext(low::text) <= hashtext(high::text) THEN
      PERFORM pg_advisory_xact_lock(lock, hashtext(low::text)); PERFORM pg_advisory_xact_lock_shared(lock, hashtext(high::text));
    ELSE
      PERFORM pg_advisory_xact_lock_shared(lock, hashtext(high::text)); PERFORM pg_advisory_xact_lock(lock, hashtext(low::text));
    END IF;
    PERFORM set_config('core.filing_keys', (keys + 1)::text, true);
    IF NOT EXISTS (SELECT 1 FROM public.inside i WHERE i.within = low) THEN RETURN; END IF;   -- asked only now that nobody can add to it
  END IF;

  IF holds = '' THEN PERFORM pg_advisory_xact_lock(lock);
  ELSE
    FOR i IN 1..5 LOOP   -- a write that has just ended may still be letting go: a few short tries
      EXIT WHEN pg_try_advisory_xact_lock(lock);
      IF i = 5 THEN RAISE EXCEPTION 'another write shares the lock this one needs alone: start again' USING ERRCODE = '40001'; END IF;
      PERFORM pg_sleep(0.01);
    END LOOP;
  END IF;
  PERFORM set_config('core.filing', 'alone', true);
END$$;
