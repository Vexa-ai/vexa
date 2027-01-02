-- The locks of a write, and the one list of all there are in the Brain.
--
-- Every lock that is taken by a number or a word, and what it guards. The numbered ones come in this order. For the others no order is kept: whoever takes
-- two of them in one write looks first who takes them the other way round. «try» waits for nobody.
--   1  7001                         who has which Right in which Group            core_lock_first, core_share_groups
--   2  7005, and with a Node        what lies in which Collection                 core_lock_first, core_lock_tie (nodes/inside.sql)
--   3  7110                         what is installed where                       core_lock_first
--      'core_guard_place'           two Groups moved into each other              access/guard-rights.sql
--      7010, with a Node            what stays inside (inside_only)               access/site.sql
--      'core_last_keeper'           a Group never loses its last Keeper: last, as the write ends      access/guard-rights.sql
--      'pass:…'                     one way in, its codes and its keys            access/passes.sql
--      'name:…'                     one name in one place                         nodes/names.sql
--      'core_claim_run', 'core_room_for', 'core_tell_trouble'     the next run; a place for a job; one word of a trouble        work/runs.sql, work/sessions.sql, health/report.sql
--      7120300                      what is still to be ended outside             core/api/connections/ending.py
--      try: 'core_install:…' (packages/install/0-install.sql), 'core_upkeep' (health/upkeep.sql), 'the numbers of changes' (reading/changes.sql), and for as long as a program runs
--           LEADER_LOCK (core/api/changes/leader.py), ONE_AT_A_TIME (create/to_this_version.py)
SET ROLE core_owner;

-- Whatever brings somebody or something into a Group, or takes a limit away, shares one lock. So a write that has it alone, as an erase, knows who has a Right and what is there
-- until it is over. Meanwhile no Node is made and no link is written.
CREATE FUNCTION core_share_groups() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(7001);
  RETURN NULL;
END$$;
CREATE TRIGGER a_share_groups BEFORE INSERT OR UPDATE OF stands, closed ON node FOR EACH STATEMENT EXECUTE FUNCTION core_share_groups();
CREATE TRIGGER a_share_groups BEFORE INSERT OR UPDATE OF until OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION core_share_groups();

-- * All the locks a write will need, at its start and always in one order, so that no two writes wait for each other in a circle: Groups (7001), lying in Collections (7005,
-- nodes/inside.sql), installs (7110).
--   ops     the links it will add or end: [{"kind", "src", "dst", "ends": true}]. What is not known yet is left out, and is locked when it comes
--   alone   nobody else shares them meanwhile: 7001 when one of the links is a Right or a limit, 7005 when one is a filing. 7005 is taken alone too when a filing is ended, when
--           what is filed has something under it, and for more than 256 of them: each would take a place of its own in the server's table of locks
CREATE FUNCTION core_lock_first(ops jsonb, alone boolean DEFAULT false) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE groups_alone boolean; files boolean; files_alone boolean; key record;
BEGIN
  SELECT coalesce(core_lock_first.alone AND bool_or(public.core_means(o.kind) IN ('right', 'limit')), false), coalesce(bool_or(o.kind = 5), false),
         coalesce(core_lock_first.alone OR count(*) FILTER (WHERE o.kind = 5) > 256
           OR bool_or(o.kind = 5 AND (o.ends OR EXISTS (SELECT 1 FROM public.inside i WHERE i.within = o.src))), false)
    INTO groups_alone, files, files_alone FROM public.core_ops(ops) o;

  IF groups_alone THEN PERFORM pg_advisory_xact_lock(7001); ELSE PERFORM pg_advisory_xact_lock_shared(7001); END IF;

  IF files_alone AND files THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF files THEN
    PERFORM pg_advisory_xact_lock_shared(7005);
    -- Each filing has a key more for each of its two Nodes: that of what is filed alone, that of the Collection shared.
    FOR key IN SELECT hashtext(e.id::text) AS of_node, bool_or(e.lower) AS lower
                 FROM public.core_ops(ops) o CROSS JOIN LATERAL (VALUES (o.src, true), (o.dst, false)) e(id, lower)
                WHERE o.kind = 5 AND o.src IS NOT NULL AND o.dst IS NOT NULL GROUP BY 1 ORDER BY 1 LOOP
      IF key.lower THEN PERFORM pg_advisory_xact_lock(7005, key.of_node); ELSE PERFORM pg_advisory_xact_lock_shared(7005, key.of_node); END IF;
    END LOOP;
  END IF;
  IF files THEN PERFORM set_config('core.filing', CASE WHEN files_alone THEN 'alone' ELSE 'shared' END, true); END IF;      -- core_lock_tie (nodes/inside.sql) reads that this write has it

  IF EXISTS (SELECT 1 FROM public.core_ops(ops) o WHERE public.core_means(o.kind) = 'package') THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;

-- What was sent, as rows.
CREATE FUNCTION core_ops(ops jsonb) RETURNS TABLE (src uuid, dst uuid, kind smallint, ends boolean) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.src, o.dst, o.kind, coalesce(o.ends, false) FROM jsonb_to_recordset($1) o(src uuid, dst uuid, kind smallint, ends boolean) $$;
