-- Where a Node is found: node.holders, the Groups it is in and every Collection it lies in, at any depth. A search starts from it, and so never goes
-- through what is not yours. A Group is found in itself too: whoever is in one sees it, and may see nothing around it. An Account is found in every Group in which it was given a Right, and for a while after
-- that ran out.
--
-- It never says who may see: that is asked of access each time. So a Right changes the Account that gets it or loses it, and no Node that is in the Group.
SET ROLE core_owner;

-- * What `holders` of each of these Nodes must be. They are asked for all at once: one by one, a Brain of 80,000 Nodes takes minutes.
CREATE FUNCTION core_holders_of(nodes uuid[]) RETURNS TABLE (node uuid, holders uuid[]) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN RETURN QUERY
  WITH found(node, held) AS (
      SELECT p.node, p."group" FROM public.core_places($1) p
      UNION SELECT s.node, s."group" FROM public.core_seen_from($1) s
      UNION SELECT i.node, i.within FROM public.inside i WHERE i.node = ANY ($1))
  SELECT asked.id, coalesce(array_agg(f.held ORDER BY f.held) FILTER (WHERE f.node IS NOT NULL), '{}') FROM unnest($1) asked(id) LEFT JOIN found f ON f.node = asked.id GROUP BY asked.id;
END$$;

-- A Node was made or moved, put into a Group or a Collection or out of it, or given a Right or not any more, also when that goes with a Node that is taken away: noted now, and written
-- once for each Node when the write ends. For a link and a row of `inside` the trigger names the column that says which Node.
CREATE FUNCTION core_update_holders() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_TABLE_NAME = 'node' THEN PERFORM public.core_mark('holders', NEW.id);               -- not by way of jsonb: its text may be long
  ELSE PERFORM public.core_mark('holders', (CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END ->> TG_ARGV[0])::uuid); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER d_holders AFTER INSERT OR UPDATE OF stands ON node FOR EACH ROW EXECUTE FUNCTION core_update_holders();
CREATE TRIGGER d_holders_link AFTER INSERT OR UPDATE OF until ON link FOR EACH ROW WHEN (core_means(NEW.kind) IN ('lies_in', 'right')) EXECUTE FUNCTION core_update_holders('src');
CREATE TRIGGER d_holders_link_gone AFTER DELETE ON link FOR EACH ROW WHEN (core_means(OLD.kind) IN ('lies_in', 'right')) EXECUTE FUNCTION core_update_holders('src');
CREATE TRIGGER d_holders_put_in AFTER INSERT ON inside FOR EACH ROW EXECUTE FUNCTION core_update_holders('node');
CREATE TRIGGER d_holders_taken_out AFTER DELETE ON inside FOR EACH ROW EXECUTE FUNCTION core_update_holders('node');

-- At the end of the write. The Nodes go by their ids, so that two writes never wait for each other in a circle. They are locked first and their links are read
-- by the next statement: of two writes that change one Node at once, the later one sees what the other did.
CREATE FUNCTION core_write_holders() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE them uuid[] := ARRAY(SELECT DISTINCT m.node FROM public.mark m WHERE m.tx = NEW.tx AND m.what = 'holders');
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = ANY (them) ORDER BY n.id FOR NO KEY UPDATE;
  UPDATE public.node n SET holders = must.holders FROM public.core_holders_of(them) must WHERE n.id = must.node AND n.holders IS DISTINCT FROM must.holders;
  PERFORM public.core_unmark('holders');            -- the first note does it for all of them; the triggers of the others then find none
  RETURN NULL;
END$$;
CREATE CONSTRAINT TRIGGER d_write_holders AFTER INSERT ON mark DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.what = 'holders') EXECUTE FUNCTION core_write_holders();
