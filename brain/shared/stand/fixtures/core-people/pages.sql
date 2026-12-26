-- Fixture · core-people, second part: the pages of the people :FIRST to :LAST. Nothing here is drawn at random and nobody writes at
-- another's records, so load.sh runs several ranges at once; only the numbers of the facts differ from run to run.
\set ON_ERROR_STOP 1
SELECT set_config('fx.first', :'FIRST', false), set_config('fx.last', :'LAST', false);
SET ROLE core_owner;
DO $$
DECLARE n int; t int; c int; cbase bigint; p0 bigint; q0 bigint; p int;
BEGIN
  SELECT m.n, m.teams, m.companies, m.cbase, m.p0, m.q0 INTO n, t, c, cbase, p0, q0 FROM fx.meta m;
  -- every person: 50 pages (the database adds each page's change link), 4 facts on each
  FOR p IN current_setting('fx.first')::int .. current_setting('fx.last')::int LOOP
    PERFORM fx.as_(fx.id(1 + p));
    INSERT INTO node (id, body) SELECT fx.id(p0 + (p - 1) * 50 + k), fx.words(30, p * 50 + k) FROM generate_series(0, 49) k;
    INSERT INTO fact (node, body, source)
      SELECT fx.id(p0 + (p - 1) * 50 + k), jsonb_build_object('text', fx.words(8, p * 200 + k * 4 + f)), 'gen' FROM generate_series(0, 49) k, generate_series(1, 4) f;
    IF p % 500 = 0 THEN COMMIT; END IF;
  END LOOP;
  COMMIT;
END$$;
