-- What         a node made, removed and made again in one transaction is taken; a place's boxes are found by the place
-- Access       nobody sees or changes anything they could not before
-- Way back     none is needed: the program of step 136 runs on this as it is. The index and the line in b2_node may stay
-- from_sql: 8f9c56cbb3cd5d32
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  IF TG_OP = 'INSERT' AND public.core_kind_waits(NEW.body) THEN INSERT INTO public.core_waits (node) VALUES (NEW.id) ON CONFLICT DO NOTHING; RETURN NULL; END IF;     -- b2_node_filed asks
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;

CREATE INDEX core_boxes_place ON public.core_boxes (place);
