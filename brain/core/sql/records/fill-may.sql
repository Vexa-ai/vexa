-- Every fill of older records asks core_fill_may() first, and a call that hears false does nothing: the next call goes on. It is the
-- one place that says whether a fill may run beside an erase. While an erase locks the whole tables it changes, a fill never meets
-- one half done, so the answer is always yes.
SET ROLE core_owner;

CREATE FUNCTION core_fill_may() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT true $$;
