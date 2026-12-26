-- usage: psql -v N=1000 -f gen.sql   (fresh database after schema.sql). Same shape as the first spike's gen.sql.
\set ON_ERROR_STOP 1
SET maintenance_work_mem = '1GB';
-- Version 2: the seeded random() numbers are handed out in the order rows are scanned. Version 1 left that order to the
-- planner, which chose a sequential or an index scan depending on when automatic statistics ran: at 10,000 people two
-- loads gave the same counts and 44,830 different links. Pinning the scan to the table's own order makes every load
-- identical. At 1,000 people the data is unchanged (it was always a sequential scan).
SET max_parallel_workers_per_gather = 0; SET synchronize_seqscans = off;
SELECT setseed(0.42);
SELECT :N AS n, (:N/400) AS t \gset
SELECT greatest(1, (:t+9)/10) AS c, :N + :t + 2 AS cbase, :N + :t + (greatest(1,(:t+9)/10)) + 1000 AS p0 \gset
SELECT :p0 + 50 * :N AS q0 \gset
-- word pools built in SQL (the first spike read them from files): 100k 30-word bodies, 100k 8-word fact bodies
CREATE TEMP TABLE vocab AS SELECT row_number() OVER () - 1 AS i, a || b || c AS w
  FROM unnest(string_to_array('ka lo mi ne ru sa to vi ze pa qu di fo gu be xi', ' ')) a,
       unnest(string_to_array('ra mo li ten dor vex pin sul gar nok', ' ')) b,
       unnest(string_to_array('a is um on ex ia er o ix ant el us ide', ' ')) c;
CREATE UNIQUE INDEX ON vocab(i);
CREATE TEMP TABLE pool30 AS SELECT g AS i, (SELECT string_agg(w, ' ') FROM vocab WHERE i IN (SELECT (random()*2079)::int FROM generate_series(1, 30 + g*0))) AS b FROM generate_series(0, 99999) g;
CREATE TEMP TABLE pool8  AS SELECT g AS i, (SELECT string_agg(w, ' ') FROM vocab WHERE i IN (SELECT (random()*2079)::int FROM generate_series(1, 8 + g*0))) AS b FROM generate_series(0, 99999) g;
CREATE UNIQUE INDEX ON pool30(i); CREATE UNIQUE INDEX ON pool8(i);
CREATE FUNCTION pg_temp.words(k int, salt bigint) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN k = 30 THEN (SELECT b FROM pool30 WHERE i = abs(hashint8(salt)) % 100000)
              ELSE (SELECT b FROM pool8 WHERE i = abs(hashint8(salt)) % 100000) END $$;

-- nodes: all (1), people (1+p), teams (N+1+t), companies (cbase+c)
INSERT INTO node (id, body, by) VALUES (1, 'all', 1);
INSERT INTO node (id, body, by) SELECT 1+p, 'person '||p, 1+p FROM generate_series(1, :N) p;
INSERT INTO node (id, body, by) SELECT :N+1+t, 'team '||t, 1+(t-1)*20+1 FROM generate_series(1, :t) t;
INSERT INTO node (id, body, by) SELECT :cbase+c, 'company '||c, 1+(c-1)*200+1 FROM generate_series(1, :c) c;
-- membership: in links; closure is built by the trigger
INSERT INTO link (src, dst, kind, by) SELECT 1+p, :N+1+((p-1)/20+1), 1, 1 FROM generate_series(1, 20 * :t) p;
INSERT INTO link (src, dst, kind, by) SELECT :N+1+t, :cbase+((t-1)/10+1), 1, 1 FROM generate_series(1, :t) t;
-- every person and group node is changed by itself (a group's members may change the group)
INSERT INTO link (src, dst, kind, by) SELECT id, id, 3, 1 FROM node WHERE id > 1;
-- pages: 50 per person, 500 per team
INSERT INTO node (id, body, by)
  SELECT :p0 + (p-1)*50 + k, pg_temp.words(30, p*50+k), 1+p FROM generate_series(1, :N) p, generate_series(0, 49) k;
INSERT INTO node (id, body, by)
  SELECT :q0 + (t-1)*500 + j, pg_temp.words(30, t*500+j), 1+(t-1)*20 + 1 + (j % 20) FROM generate_series(1, :t) t, generate_series(0, 499) j;
INSERT INTO link (src, dst, kind, by) SELECT 1+((id - :p0)/50+1), id, 3, 1 FROM node WHERE id >= :p0 AND id < :q0;
INSERT INTO link (src, dst, kind, by) SELECT :N+1+((id - :q0)/500+1), id, 3, 1 FROM node WHERE id >= :q0;
-- Every link choice below is a hash of the row's own keys, never random(): random() hands out numbers in whatever order
-- the plan visits rows, and two loads at 10,000 people gave different links (version 2). pg_temp.r(salt, a, b) is a
-- number in [0, 1) fixed by its three arguments.
CREATE FUNCTION pg_temp.r(salt int, a bigint, b bigint) RETURNS float8 LANGUAGE sql IMMUTABLE AS
  $$ SELECT (abs(hashint8(a * 1000003 + b * 7919 + salt * 104729)) % 1000000) / 1000000.0 $$;
-- 1% public: a see link from "all"
INSERT INTO link (src, dst, kind, by) SELECT 1, id, 2, 1 FROM node WHERE id >= :p0 AND pg_temp.r(1, id, 0) < 0.01;
-- 2% of pages get 3-5 extra see grants (people, teams, companies)
INSERT INTO link (src, dst, kind, by)
  SELECT DISTINCT g, id, 2, 1 FROM (
    SELECT id, CASE WHEN pg_temp.r(3, id, x) < 0.8 THEN 2 + floor(pg_temp.r(4, id, x) * :N)::bigint
                    WHEN pg_temp.r(3, id, x) < 0.95 THEN :N + 2 + floor(pg_temp.r(5, id, x) * :t)::bigint
                    ELSE :cbase + 1 + floor(pg_temp.r(6, id, x) * :c)::bigint END AS g
    FROM node, generate_series(1, 3 + floor(pg_temp.r(7, id, 0) * 3)::int) x
    WHERE id >= :p0 AND pg_temp.r(2, id, 0) < 0.02) s
  ON CONFLICT DO NOTHING;
-- facts: 200 per person (4 per own page)
INSERT INTO fact (node, body, source, by)
  SELECT :p0 + (p-1)*50 + k, jsonb_build_object('text', pg_temp.words(8, p*200+k*4+f)), 'gen', 1+p
  FROM generate_series(1, :N) p, generate_series(0, 49) k, generate_series(1, 4) f;
-- plain links (kind 100): 60 per person; src an own page; dst 70% own page, 30% any page
INSERT INTO link (src, dst, kind, by)
  SELECT :p0 + (p-1)*50 + floor(pg_temp.r(8, p, l) * 50)::int,
         CASE WHEN pg_temp.r(9, p, l) < 0.7 THEN :p0 + (p-1)*50 + floor(pg_temp.r(10, p, l) * 50)::int
              ELSE :p0 + floor(pg_temp.r(11, p, l) * (50 * :N))::bigint END, 100, 1+p
  FROM generate_series(1, :N) p, generate_series(1, 60) l
  ON CONFLICT DO NOTHING;
SELECT setval('node_id_seq', (SELECT max(id) FROM node) + 1);
VACUUM ANALYZE;
CREATE TABLE meta AS SELECT :N AS n, :t AS teams, :c AS companies, :p0::bigint AS p0, :q0::bigint AS q0, :cbase::bigint AS cbase;
GRANT SELECT ON meta TO core_app;
