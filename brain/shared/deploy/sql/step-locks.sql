-- Take all locks a step names (its header's locks_alone and locks_shared, as psql variables alone and shared: table names with a space
-- between), or none. Each try waits 200 ms, less than PostgreSQL's deadlock check (1 s), and lets go of everything before the next, so that nobody
-- who reads or writes meanwhile is ended. After 100 tries, about 30 s, it stops with nothing changed. Runs inside the step's transaction.
SELECT set_config('brain.locks_alone', :'alone', true), set_config('brain.locks_shared', :'shared', true) \g /dev/null
SET ROLE core_owner;
DO $locks$ DECLARE n int := 0; was text := current_setting('lock_timeout'); m text; t text;
BEGIN
  PERFORM set_config('lock_timeout', '200ms', true);
  LOOP
    n := n + 1;
    BEGIN
      FOREACH m IN ARRAY ARRAY['alone', 'shared'] LOOP
        FOREACH t IN ARRAY string_to_array(current_setting('brain.locks_' || m), ' ') LOOP
          EXECUTE format('LOCK TABLE public.%I IN %s MODE', t, CASE m WHEN 'alone' THEN 'ACCESS EXCLUSIVE' ELSE 'SHARE' END);
        END LOOP;
      END LOOP;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      IF n >= 100 THEN RAISE; END IF;
      PERFORM pg_sleep(0.05 + random() * 0.1);
    END;
  END LOOP;
  PERFORM set_config('lock_timeout', was, true);
END $locks$;
RESET ROLE;
