-- For first_fact.py: at every link that is written or taken away, was the record made by this write? Asked by its creation wherever it stands
-- among the facts, against core_made_here and the lock that search_grant really took. A difference refuses the write.
SET ROLE core_owner;
CREATE TABLE asked (tx xid8 DEFAULT pg_current_xact_id(), op text, kind smallint, here boolean, locks boolean, slot int);
CREATE FUNCTION by_creation(n uuid) RETURNS xid8 LANGUAGE plpgsql VOLATILE SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN (SELECT f.tx FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1); END$$;
CREATE FUNCTION first_fact_check() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record; me xid8 := pg_current_xact_id(); made xid8; here boolean; wants boolean; has boolean; place int; e uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN l := NEW; ELSE l := OLD; END IF;
  FOREACH e IN ARRAY ARRAY[l.src, l.dst] LOOP
    here := coalesce(public.by_creation(e) = me, false);
    IF public.core_made_here(e) IS DISTINCT FROM here THEN RAISE EXCEPTION 'first_fact: core_made_here(%) is not %', e, here; END IF;
  END LOOP;
  IF l.kind IN (2, 3) THEN
    made := public.by_creation(l.dst); place := hashtext(l.src::text || ':' || l.dst::text) & 255;
    wants := TG_OP = 'DELETE' OR coalesce(made <> me, false) OR (made IS NULL AND EXISTS (SELECT 1 FROM public.fact f WHERE f.node = l.dst AND f.tx <> me));
    has := EXISTS (SELECT 1 FROM pg_catalog.pg_locks k WHERE k.locktype = 'advisory' AND k.pid = pg_backend_pid() AND k.classid = 20261122 AND k.objid::int = place);
    IF wants <> has AND NOT (has AND EXISTS (SELECT 1 FROM public.asked a WHERE a.tx = me AND a.locks AND a.slot = place)) THEN
      RAISE EXCEPTION 'first_fact: the lock on % is %, by its creation %', l.dst, has, wants; END IF;
  END IF;
  INSERT INTO public.asked (op, kind, here, locks, slot) VALUES (TG_OP, l.kind, here, wants, place);
  RETURN NULL;
END$$;
CREATE TRIGGER zz_first_fact AFTER INSERT OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION first_fact_check();
RESET ROLE;
