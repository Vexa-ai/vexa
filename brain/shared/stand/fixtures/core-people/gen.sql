-- Fixture · core-people. The first of three parts, sent by load.sh after core/install.sh: gen.sql in one session, pages.sql in
-- several at once, a range of people each, then rest.sql in one. The `people` shape (A1's), on the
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
END$$;
RESET ROLE;
