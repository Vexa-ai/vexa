-- Which trigger costs the time of a write. Off unless core.timing is 'on' in the transaction: the API sets it for a request that asks for
-- its timing, and answers the names and times in Server-Timing. Names and times only, never a value.
-- PostgreSQL fires the triggers of one event in name order, so a probe named after a trigger runs right after it and measures it; a_timing_…
-- runs first. The probes are made once every file is loaded (create-database.sh), and again after every step (migrate).
SET ROLE core_owner;

-- The accumulator, one entry per name: "name:ms:calls;" in the transaction-local setting core.timing_acc. Adds only while
-- core.timing is 'on' in this transaction, else returns at once. A name is 1 to 64 of [A-Za-z0-9_.-]; anything else is dropped.
-- The setting stays below 8000 characters (a guard on one oversized value, not a limit): a new name past that is dropped.
CREATE FUNCTION core_timing_add(name text, ms numeric) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE acc text; p int; q int; e text[];
BEGIN
  IF current_setting('core.timing', true) IS DISTINCT FROM 'on' THEN RETURN; END IF;
  IF name IS NULL OR name !~ '^[A-Za-z0-9_.-]{1,64}$' OR ms IS NULL THEN RETURN; END IF;
  ms := round(greatest(ms, 0), 3);
  acc := coalesce(current_setting('core.timing_acc', true), '');
  p := strpos(';' || acc, ';' || name || ':');
  IF p = 0 THEN
    IF length(acc) > 8000 THEN RETURN; END IF;
    acc := acc || name || ':' || ms || ':1;';
  ELSE
    q := p + strpos(substr(acc, p), ';') - 1;                    -- the entry's closing ';'
    e := string_to_array(substr(acc, p, q - p), ':');
    acc := left(acc, p - 1) || name || ':' || (e[2]::numeric + ms) || ':' || (e[3]::bigint + 1) || ';' || substr(acc, q + 1);
  END IF;
  PERFORM set_config('core.timing_acc', acc, true);
END$$;

-- A probe: the time since the previous probe at the same trigger depth (core.timing_t<depth>, transaction-local) is added under
-- TG_ARGV[0], the name of what ran between the two ('' = a run starts here, nothing added). Then it stamps the clock again, so its
-- own work is not counted. A BEFORE ROW probe returns NEW unchanged; the others return NULL (ignored).
CREATE FUNCTION core_timing_probe() RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := 'core.timing_t' || pg_trigger_depth(); t numeric := extract(epoch FROM clock_timestamp()); prev text;
BEGIN
  IF TG_ARGV[0] <> '' THEN
    prev := current_setting(k, true);
    IF prev IS NOT NULL AND prev <> '' THEN PERFORM public.core_timing_add(TG_ARGV[0], (t - prev::numeric) * 1000); END IF;
  END IF;
  PERFORM set_config(k, extract(epoch FROM clock_timestamp())::text, true);
  IF TG_LEVEL = 'ROW' AND TG_WHEN = 'BEFORE' THEN RETURN NEW; END IF;
  RETURN NULL;
END$$;
-- The probes are made from the catalogue, never written by hand, so a trigger added to node, link or fact is timed without a line here.
-- Triggers of one timing and level fire in name order (byte order): each probe is named to sort right after the trigger it closes
-- (<trigger>__t for INSERT, <trigger>__u for UPDATE: '_' sorts before any letter), and each run opens with a probe that sorts before all
-- others of it. Every probe fires only WHEN core.timing is 'on': off, a probe costs that one check.
--   BEFORE STATEMENT  a_timing_bs                     (stamps the start)
--   BEFORE ROW        a_timing_br, a_timing_bu        (the time since the previous probe: the statement's start, or the previous write)
--   (RLS WITH CHECK, constraints, heap and index writes: <table>.row_write, closed by "A_timing_ar" / "A_timing_au")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_* (the foreign keys) | a_timing_ri, a_timing_riu (<table>.fk_checks)
--   AFTER STATEMENT   a_timing_as
-- An entry is trg_<trigger>, with .u for an UPDATE; link's own row write and keys are trg_row_write and trg_fk_checks, node's and fact's
-- trg_node.* and trg_fact.*. A trigger that does not fire shows as about 0 ms. A statement a trigger runs is timed at the next depth by
-- its own table's probes, and its time also counts in the trigger that ran it.
CREATE FUNCTION core_timing_probes_make() RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  w constant text := $w$ WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION public.core_timing_probe(%L)$w$;
  t record; g record; made int := 0; frame text; ev text; sfx text; tail text;
BEGIN
  FOR g IN SELECT x.tgname, x.tgrelid::regclass AS rel FROM pg_trigger x
            WHERE x.tgrelid IN ('public.node'::regclass, 'public.link'::regclass, 'public.fact'::regclass) AND NOT x.tgisinternal
              AND pg_get_triggerdef(x.oid) LIKE '%core_timing_probe(%' LOOP
    EXECUTE format('DROP TRIGGER %I ON %s', g.tgname, g.rel);
  END LOOP;
  FOR t IN SELECT * FROM (VALUES ('link', 'INSERT'), ('node', 'INSERT'), ('node', 'UPDATE'), ('fact', 'INSERT')) v(tab, ev) LOOP
    frame := CASE WHEN t.tab = 'link' THEN 'trg_' ELSE 'trg_' || t.tab || '.' END;
    sfx := CASE WHEN t.ev = 'UPDATE' THEN '.u' ELSE '' END;
    tail := CASE WHEN t.ev = 'UPDATE' THEN 'u' ELSE '' END;
    FOR g IN SELECT * FROM (VALUES
        ('a_timing_b' || CASE WHEN t.ev = 'UPDATE' THEN 'u' ELSE 'r' END, 'BEFORE', 'ROW', frame || 'row_write' || sfx),
        ('A_timing_a' || CASE WHEN t.ev = 'UPDATE' THEN 'u' ELSE 'r' END, 'AFTER', 'ROW', frame || 'row_write' || sfx),
        ('a_timing_ri' || tail, 'AFTER', 'ROW', frame || 'fk_checks' || sfx)) f(name, at, lvl, entry) LOOP
      EXECUTE format('CREATE TRIGGER %I %s %s ON public.%I FOR EACH %s' || w, g.name, g.at, t.ev, t.tab, g.lvl, g.entry);
      made := made + 1;
    END LOOP;
    -- the statement's two ends, once a table for all its events
    IF t.ev = 'INSERT' THEN
      ev := CASE WHEN t.tab = 'node' THEN 'INSERT OR UPDATE' ELSE 'INSERT' END;
      EXECUTE format('CREATE TRIGGER a_timing_bs BEFORE %s ON public.%I FOR EACH STATEMENT' || w, ev, t.tab, '');
      EXECUTE format('CREATE TRIGGER a_timing_as AFTER %s ON public.%I FOR EACH STATEMENT' || w, ev, t.tab, '');
      made := made + 2;
    END IF;
    -- a probe after each trigger of this event
    FOR g IN SELECT x.tgname,
                    CASE WHEN x.tgtype & 2 = 2 THEN 'BEFORE' ELSE 'AFTER' END AS at,
                    CASE WHEN x.tgtype & 1 = 1 THEN 'ROW' ELSE 'STATEMENT' END AS lvl
               FROM pg_trigger x
              WHERE x.tgrelid = ('public.' || t.tab)::regclass AND NOT x.tgisinternal AND x.tgparentid = 0
                AND x.tgtype & CASE WHEN t.ev = 'UPDATE' THEN 16 ELSE 4 END <> 0
                AND pg_get_triggerdef(x.oid) NOT LIKE '%core_timing_probe(%' LOOP
      EXECUTE format('CREATE TRIGGER %I %s %s ON public.%I FOR EACH %s' || w,
                     g.tgname || CASE WHEN t.ev = 'UPDATE' THEN '__u' ELSE '__t' END, g.at, t.ev, t.tab, g.lvl, 'trg_' || g.tgname || sfx);
      made := made + 1;
    END LOOP;
  END LOOP;
  RETURN made;
END$$;
REVOKE ALL ON FUNCTION core_timing_probes_make() FROM PUBLIC;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_timing_add(text, numeric) TO core_app, core_rec;

-- What PostgreSQL knows of the size of each table decides how it reads it. It looks again by itself, about a minute after a large write; until
-- then a brain that was empty a moment ago is read as an empty one, and a search takes seconds.
SET ROLE core_owner;

-- Looks again at every table that more than doubled since the last look. Called at the end of what writes much at once: a release put in
-- force (packages/release/release.sql). A table that somebody else is looking at is left to them.
CREATE FUNCTION core_statistics() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.oid::regclass::text FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relowner = 'core_owner'::regrole
              AND pg_relation_size(c.oid) > 2 * 8192::bigint * greatest(c.relpages, 25) ORDER BY 1 LOOP
    EXECUTE format('ANALYZE (SKIP_LOCKED) %s', t);
  END LOOP;
END$$;
