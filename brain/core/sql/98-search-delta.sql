-- Compute both term differences once per edit. An unchanged term requires
-- neither an index probe per reader nor a scan of the opposite array.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
        removed text[]; added text[];
BEGIN
  removed := ARRAY(SELECT unnest(o) EXCEPT SELECT unnest(n));
  IF cardinality(removed) > 0 THEN
    DELETE FROM public.search_idx WHERE node = NEW.id AND key = ANY (ks) AND term = ANY (removed);
  END IF;
  added := ARRAY(SELECT unnest(n) EXCEPT SELECT unnest(o));
  IF cardinality(added) = 0 THEN RETURN NULL; END IF;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT k, NEW.id FROM unnest(ks) k ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(added) t
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
