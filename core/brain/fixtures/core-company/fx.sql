-- The fixture's own helpers, in schema fx. Test data only: nothing here is part of the core.
CREATE SCHEMA fx;
-- fx.id(n): the deterministic id of counter n. The uuidv7 layout with a fixed base time, so the same seed gives the same ids:
--   48 bits = 1,700,000,000,000 ms + n · version 7 · 12 bits of md5(n) · variant bits · 60 more bits of md5(n).
-- Ids therefore sort by counter, as time-ordered ids sort by creation time.
CREATE FUNCTION fx.id(n bigint) RETURNS uuid LANGUAGE sql IMMUTABLE AS
  $$ SELECT (lpad(to_hex(1700000000000 + n), 12, '0') || '7' || substr(md5(n::text), 14, 3) || '8' || substr(md5(n::text), 18))::uuid $$;
CREATE FUNCTION fx.all_id() RETURNS uuid LANGUAGE sql IMMUTABLE AS $$ SELECT '00000000-0000-0000-0000-000000000001'::uuid $$;
-- fx.as_(id): act as this caller for the rest of the transaction (what the API does after it has checked who is calling)
CREATE FUNCTION fx.as_(caller uuid) RETURNS void LANGUAGE sql AS $$ SELECT set_config('core.caller', caller::text, true) $$;
-- fx.join(owner, person, grp): TEST-DATA STAND-IN, not the design (A16 finding 1). A member link needs change on both ends and
-- nobody holds both on a person and a group; the two-press join is built later. Here the group's owner lends the person
-- `change` on the group for an hour, the person adds the link, the owner takes the loan back. All three go through the rules.
CREATE FUNCTION fx.join(owner uuid, person uuid, grp uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF owner = person THEN          -- the group's own maker may change both ends already: no loan needed
    PERFORM fx.as_(owner); INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1); RETURN;
  END IF;
  PERFORM fx.as_(owner);  INSERT INTO public.link (src, dst, kind, until) VALUES (person, grp, 3, now() + interval '1 hour');
  PERFORM fx.as_(person); INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  PERFORM fx.as_(owner);  DELETE FROM public.link WHERE src = person AND dst = grp AND kind = 3;
END$$;
GRANT USAGE ON SCHEMA fx TO PUBLIC;

-- step 12: core_app may not name a node's id (core/sql/23-own-ids.sql). The fixture's ids are fixed by design (fx.id), so its node
-- rows go through this view, owned by the loader (not core_app): the insert runs with the owner's column right, the caller stays
-- the one fx.as_ set, and every rule trigger, the record and the closure still run. Links and facts are still written as core_app.
CREATE VIEW fx.node_in AS SELECT id, body FROM public.node;
GRANT INSERT ON fx.node_in TO core_app;
