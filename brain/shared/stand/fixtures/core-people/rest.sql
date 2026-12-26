-- Fixture · core-people, third part, in one session: the teams' pages, then grants and plain links. Its random numbers are its own.
\set ON_ERROR_STOP 1
SELECT setseed(0.43);
SET ROLE core_owner;
DO $$
DECLARE
  n int; t int; c int; cbase bigint; p0 bigint; q0 bigint; al uuid := fx.all_id();
  p int; i int; boss uuid; me uuid; team uuid;
BEGIN
  SELECT m.n, m.teams, m.companies, m.cbase, m.p0, m.q0 INTO n, t, c, cbase, p0, q0 FROM fx.meta m;
  -- every team: 500 pages, 25 made by each member, each then granted to the team with change
  FOR p IN 1..20 * t LOOP
    i := (p - 1) / 20 + 1; team := fx.id(n + 1 + i); PERFORM fx.as_(fx.id(1 + p));
    INSERT INTO node (id, body) SELECT fx.id(q0 + (i - 1) * 500 + j), fx.words(30, i * 500 + j) FROM generate_series(0, 499) j WHERE j % 20 = (p - 1) % 20;
    INSERT INTO link (src, dst, kind) SELECT team, fx.id(q0 + (i - 1) * 500 + j), 3 FROM generate_series(0, 499) j WHERE j % 20 = (p - 1) % 20;
  END LOOP;
  COMMIT;
  -- every person, on their own pages: 1% made public; 2% given 3 to 5 extra see grants (people, teams, companies);
  -- 60 plain links, 70% to an own page and 30% to any page.
  -- The 1% public pages stand for old data: only the operators' group may make a page public (core/sql/access/decision.sql). The loader turns
  -- the trigger that asks for the right (link_rights) off for this loop only, so that the rows and the checksum stay those of version 1;
  -- the loop's other links are ones their writers may add. Every other trigger stays on. core/tests/access/public.py proves the refusal.
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  FOR p IN 1..n LOOP
    PERFORM fx.as_(fx.id(1 + p));
    INSERT INTO link (src, dst, kind) SELECT al, fx.id(p0 + (p - 1) * 50 + k), 2 FROM generate_series(0, 49) k WHERE random() < 0.01;
    INSERT INTO link (src, dst, kind)
      SELECT DISTINCT fx.id(g), fx.id(pg), 2 FROM (
        SELECT pg, CASE WHEN r < 0.8 THEN 2 + floor(random() * n)::bigint
                        WHEN r < 0.95 THEN n + 2 + floor(random() * t)::bigint
                        ELSE cbase + 1 + floor(random() * c)::bigint END AS g
        FROM (SELECT p0 + (p - 1) * 50 + k AS pg, generate_series(1, 3 + floor(random() * 3)::int) AS x FROM generate_series(0, 49) k WHERE random() < 0.02) a,
             LATERAL (SELECT random() AS r WHERE a.x IS NOT NULL) rr) s
      ON CONFLICT DO NOTHING;
    INSERT INTO link (src, dst, kind)
      SELECT fx.id(p0 + (p - 1) * 50 + floor(random() * 50)::int),
             fx.id(CASE WHEN random() < 0.7 THEN p0 + (p - 1) * 50 + floor(random() * 50)::int ELSE p0 + floor(random() * (50 * n))::bigint END), 100
      FROM generate_series(1, 60) l
      ON CONFLICT DO NOTHING;
    IF p % 500 = 0 THEN COMMIT; END IF;
  END LOOP;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
END$$;
RESET ROLE;
DROP FUNCTION fx.words(int, bigint); DROP TABLE fx.pool30, fx.pool8, fx.vocab;
VACUUM ANALYZE;
