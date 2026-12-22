-- Fixture · core-people. usage: psql -v N=10000 < gen.sql, in one session, after core/install.sh. The `people` shape (A1's), on the
-- promoted schema. Loaded by the owner role in bulk, with every trigger on: each actor's rows are written with that actor as the
-- caller, so the rules (06), the closure trigger (04) and the record (07) all run. Only the walls (08) are not in the path: the
-- owner bypasses them. core/tests/07_speed.py then proves the loaded data satisfies every rule.
\set ON_ERROR_STOP 1
-- Reproducible random numbers: seeded random() values are handed out in scan order, and the planner may pick a different scan
-- from one load to the next (depending on when automatic statistics run). So while the seeded statements run, only one plan is possible.
SET enable_indexscan = off; SET enable_bitmapscan = off; SET enable_indexonlyscan = off; SET max_parallel_workers_per_gather = 0; SET synchronize_seqscans = off;
SELECT setseed(0.42);
-- (load.sh sends fx.sql first: the fixture's own helpers, schema fx)
-- counters, as in `people`: person p = 1+p · team t = N+1+t · company c = cbase+c · own pages from p0 (50 a person) · team pages from q0 (500 a team)
CREATE TABLE fx.meta AS
  SELECT n, t AS teams, c AS companies, (n + t + 2)::bigint AS cbase, (n + t + c + 1000)::bigint AS p0, (n + t + c + 1000 + 50 * n)::bigint AS q0
  FROM (SELECT :N::int AS n, (:N / 400)::int AS t, greatest(1, (:N / 400 + 9) / 10)::int AS c) x;
-- word pools (the same construction as `people`): 100,000 bodies of about 30 words, 100,000 of about 8
CREATE TABLE fx.vocab AS SELECT row_number() OVER () - 1 AS i, a || b || c AS w
  FROM unnest(string_to_array('ka lo mi ne ru sa to vi ze pa qu di fo gu be xi', ' ')) a,
       unnest(string_to_array('ra mo li ten dor vex pin sul gar nok', ' ')) b,
       unnest(string_to_array('a is um on ex ia er o ix ant el us ide', ' ')) c;
CREATE UNIQUE INDEX ON fx.vocab(i);
CREATE TABLE fx.pool30 AS SELECT g AS i, (SELECT string_agg(w, ' ') FROM fx.vocab WHERE i IN (SELECT (random()*2079)::int FROM generate_series(1, 30 + g*0))) AS b FROM generate_series(0, 99999) g;
CREATE TABLE fx.pool8  AS SELECT g AS i, (SELECT string_agg(w, ' ') FROM fx.vocab WHERE i IN (SELECT (random()*2079)::int FROM generate_series(1, 8 + g*0))) AS b FROM generate_series(0, 99999) g;
CREATE UNIQUE INDEX ON fx.pool30(i); CREATE UNIQUE INDEX ON fx.pool8(i);
CREATE FUNCTION fx.words(k int, salt bigint) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN k = 30 THEN (SELECT b FROM fx.pool30 WHERE i = abs(hashint8(salt)) % 100000)
              ELSE (SELECT b FROM fx.pool8 WHERE i = abs(hashint8(salt)) % 100000) END $$;
GRANT SELECT ON ALL TABLES IN SCHEMA fx TO PUBLIC;

-- From here on every random() is drawn over generate_series inside the block below, in loop order: no table scan decides the order.
-- The plan settings go back to normal, because the rules' triggers need their index lookups to load at speed.
RESET enable_indexscan; RESET enable_bitmapscan; RESET enable_indexonlyscan; RESET max_parallel_workers_per_gather; RESET synchronize_seqscans;
SET ROLE core_owner;
DO $$
DECLARE
  n int; t int; c int; cbase bigint; p0 bigint; q0 bigint; al uuid := fx.all_id();
  p int; i int; boss uuid; me uuid; team uuid;
BEGIN
  SELECT m.n, m.teams, m.companies, m.cbase, m.p0, m.q0 INTO n, t, c, cbase, p0, q0 FROM fx.meta m;
  -- people create their own nodes; person 1 makes "all"
  FOR p IN 1..n LOOP
    PERFORM fx.as_(fx.id(1 + p)); INSERT INTO node (id, body) VALUES (fx.id(1 + p), 'person ' || p);
  END LOOP;
  PERFORM fx.as_(fx.id(2)); INSERT INTO node (id, body) VALUES (al, 'all');
  -- a company and its ten teams are made by the company's first person. A group sees itself and never holds change on itself.
  FOR i IN 1..c LOOP
    boss := fx.id(1 + (i - 1) * 200 + 1); PERFORM fx.as_(boss);
    INSERT INTO node (id, body) VALUES (fx.id(cbase + i), 'company ' || i);
    INSERT INTO link (src, dst, kind) VALUES (fx.id(cbase + i), fx.id(cbase + i), 2);
  END LOOP;
  FOR i IN 1..t LOOP
    boss := fx.id(1 + ((i - 1) / 10) * 200 + 1); team := fx.id(n + 1 + i); PERFORM fx.as_(boss);
    INSERT INTO node (id, body) VALUES (team, 'team ' || i);
    INSERT INTO link (src, dst, kind) VALUES (team, team, 2), (team, fx.id(cbase + (i - 1) / 10 + 1), 1);
  END LOOP;
  -- the first 20 * teams people are in a team (20 to a team); each lets the team see their person node
  FOR p IN 1..20 * t LOOP
    me := fx.id(1 + p); team := fx.id(n + 1 + (p - 1) / 20 + 1); boss := fx.id(1 + ((p - 1) / 200) * 200 + 1);
    PERFORM fx.join(boss, me, team);
    PERFORM fx.as_(me); INSERT INTO link (src, dst, kind) VALUES (team, me, 2);
  END LOOP;
  COMMIT;
  -- every person: 50 pages (the database adds each page's change link), 4 facts on each
  FOR p IN 1..n LOOP
    PERFORM fx.as_(fx.id(1 + p));
    INSERT INTO node (id, body) SELECT fx.id(p0 + (p - 1) * 50 + k), fx.words(30, p * 50 + k) FROM generate_series(0, 49) k;
    INSERT INTO fact (node, body, source)
      SELECT fx.id(p0 + (p - 1) * 50 + k), jsonb_build_object('text', fx.words(8, p * 200 + k * 4 + f)), 'gen' FROM generate_series(0, 49) k, generate_series(1, 4) f;
    IF p % 500 = 0 THEN COMMIT; END IF;
  END LOOP;
  COMMIT;
  -- every team: 500 pages, 25 made by each member, each then granted to the team with change
  FOR p IN 1..20 * t LOOP
    i := (p - 1) / 20 + 1; team := fx.id(n + 1 + i); PERFORM fx.as_(fx.id(1 + p));
    INSERT INTO node (id, body) SELECT fx.id(q0 + (i - 1) * 500 + j), fx.words(30, i * 500 + j) FROM generate_series(0, 499) j WHERE j % 20 = (p - 1) % 20;
    INSERT INTO link (src, dst, kind) SELECT team, fx.id(q0 + (i - 1) * 500 + j), 3 FROM generate_series(0, 499) j WHERE j % 20 = (p - 1) % 20;
  END LOOP;
  COMMIT;
  -- every person, on their own pages: 1% made public; 2% given 3 to 5 extra see grants (people, teams, companies);
  -- 60 plain links, 70% to an own page and 30% to any page.
  -- The 1% public pages are LEGACY DATA: grants from "all" made by their owners, legal before the publish step (core/sql/32-public.sql),
  -- which refuses new ones from anyone outside the operator group and leaves existing ones in place. Test data, not the design: the
  -- loader turns off that one refusing trigger for this loop only, so the rows, the record and the checksum stay those of version 1.
  -- Every other trigger stays on. core/tests/15_public.py proves the refusal itself.
  ALTER TABLE public.link DISABLE TRIGGER link_public;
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
  ALTER TABLE public.link ENABLE TRIGGER link_public;
END$$;
RESET ROLE;
DROP FUNCTION fx.words(int, bigint); DROP TABLE fx.pool30, fx.pool8, fx.vocab;
VACUUM ANALYZE;
