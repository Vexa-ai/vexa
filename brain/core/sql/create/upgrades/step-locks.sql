-- Takes every lock a step names, or none: the start of the image puts this before the step, in the same transaction, with the words of its head as the
-- psql variables alone and shared: names of tables with a space between.
-- A try waits 200 ms, less than PostgreSQL's own look for deadlocks (1 s), and lets go of everything before the next: so nobody who reads or writes
-- meanwhile is ended. After 100 tries, about 30 s, it stops and nothing has changed.
SELECT set_config('core.alone', :'alone', true), set_config('core.shared', :'shared', true) \g /dev/null
SET ROLE core_owner;
DO $$
DECLARE tries int := 0; before text := current_setting('lock_timeout'); name text;
BEGIN
  PERFORM set_config('lock_timeout', '200ms', true);
  LOOP
    BEGIN
      FOREACH name IN ARRAY string_to_array(current_setting('core.alone'), ' ') LOOP
        EXECUTE format('LOCK TABLE public.%I IN ACCESS EXCLUSIVE MODE', name);
      END LOOP;
      FOREACH name IN ARRAY string_to_array(current_setting('core.shared'), ' ') LOOP
        EXECUTE format('LOCK TABLE public.%I IN SHARE MODE', name);
      END LOOP;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries = 100 THEN RAISE; END IF;
      PERFORM pg_sleep(0.05 + random() * 0.1);
    END;
  END LOOP;
  PERFORM set_config('lock_timeout', before, true);
END $$;
RESET ROLE;
