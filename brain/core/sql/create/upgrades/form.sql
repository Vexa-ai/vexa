-- Which form this database has. create loads this near the end; each step ends with the same words (new-step puts them there), so that the database says
-- itself where it stands. The four values come from outside: form and step from the ledger, files from `create --hash`.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_form() RETURNS TABLE (name text, step int, files text, oldest_api int)
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC SELECT :'form'::text, :step, :'files'::text, :oldest_api; END;
