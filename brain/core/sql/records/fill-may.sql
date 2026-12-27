-- Every fill of older records asks core_fill_may() first, and a call that hears false does nothing and marks nothing: the next call
-- goes on. It is the one place that says whether a fill may run.
-- The fills of the new tables are held by one switch, the setting fills_on, off as shipped; a fill that was in the core before them
-- asks with held => false and is not held by it, and so does the lists' fill, whose own stop is lists_fill_on: until it ends a list
-- by a listed field of many records is refused.
-- An erase locks only the rows it erases and marks itself in core_erasing first; a fill takes that table in share mode for the rest
-- of its transaction, so it never runs beside an erase and never puts back a row the erase took. It waits 200 ms at most: an erase at
-- work makes the call answer false, so the drain never stands behind an erase, and an erase that starts waits for the transaction of
-- a fill at work, no longer.
SET ROLE core_owner;

CREATE FUNCTION core_fills_on() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- a value set wins over the default (operating/settings.sql, made after this file)
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'fills_on'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'fills_on')) = 'true'::jsonb;
END$$;
CREATE FUNCTION core_lists_fill_on() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- the lists' own stop: fills_on does not hold their fill
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'lists_fill_on'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'lists_fill_on')) = 'true'::jsonb;
END$$;
CREATE FUNCTION core_fill_may(held boolean DEFAULT true) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE was text := current_setting('lock_timeout');
BEGIN
  IF held AND NOT public.core_fills_on() THEN RETURN false; END IF;
  PERFORM set_config('lock_timeout', '200ms', true);
  LOCK TABLE public.core_erasing IN SHARE MODE;
  PERFORM set_config('lock_timeout', was, true);
  RETURN true;
EXCEPTION WHEN lock_not_available THEN   -- the block's own setting goes back with it
  RETURN false;
END$$;
REVOKE ALL ON FUNCTION core_fill_may(boolean) FROM PUBLIC;
