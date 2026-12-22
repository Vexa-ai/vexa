-- usage: psql -v N=1000 -f gen.sql   (fresh database after schema.sql). Same shape as the first spike's gen.sql.
\set ON_ERROR_STOP 1
SET maintenance_work_mem = '1GB';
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
-- 1% public: a see link from "all"
INSERT INTO link (src, dst, kind, by) SELECT 1, id, 2, 1 FROM node WHERE id >= :p0 AND random() < 0.01;
-- 2% of pages get 3-5 extra see grants (random people, teams, companies)
INSERT INTO link (src, dst, kind, by)
  SELECT DISTINCT g, id, 2, 1 FROM (
    SELECT id, CASE WHEN r < 0.8 THEN 2 + floor(random() * :N)::bigint
                    WHEN r < 0.95 THEN :N + 2 + floor(random() * :t)::bigint
                    ELSE :cbase + 1 + floor(random() * :c)::bigint END AS g
    FROM (SELECT id, generate_series(1, 3 + floor(random()*3)::int) AS x FROM node WHERE id >= :p0 AND random() < 0.02) a,
         LATERAL (SELECT random() AS r WHERE a.x IS NOT NULL) rr) s
  ON CONFLICT DO NOTHING;
-- facts: 200 per person (4 per own page)
INSERT INTO fact (node, body, source, by)
  SELECT :p0 + (p-1)*50 + k, jsonb_build_object('text', pg_temp.words(8, p*200+k*4+f)), 'gen', 1+p
  FROM generate_series(1, :N) p, generate_series(0, 49) k, generate_series(1, 4) f;
-- plain links (kind 100): 60 per person; src an own page; dst 70% own page, 30% any page
INSERT INTO link (src, dst, kind, by)
  SELECT :p0 + (p-1)*50 + floor(random()*50)::int,
         CASE WHEN random() < 0.7 THEN :p0 + (p-1)*50 + floor(random()*50)::int
              ELSE :p0 + floor(random()*(50 * :N))::bigint END, 100, 1+p
  FROM generate_series(1, :N) p, generate_series(1, 60) l
  ON CONFLICT DO NOTHING;
-- ===== A3 extension: cohorts of :COH people in exactly 3, 10, 50 and 200 groups; every group owns :GP pages =====
-- A cohort-K person joins norg leaf groups, each inside a different org (2 groups each, one by nesting), and nflat flat groups: 2*norg + nflat = K.
-- Each cohort has its own pool, twice as large as one person joins, so callers of one cohort overlap but differ.
SELECT (SELECT max(id) FROM node) + 1000 AS gbase, :N / 2 AS half \gset
CREATE TABLE a3_coh (k int PRIMARY KEY, ci int, norg int, nflat int);
INSERT INTO a3_coh VALUES (3,0,1,1), (10,1,3,4), (50,2,16,18), (200,3,66,68);
CREATE TABLE a3_grp AS
  SELECT :gbase + row_number() OVER (ORDER BY k, typ, i, j) AS id, (row_number() OVER (ORDER BY k, typ, i, j) - 1)::int AS gi, k, typ, i, j FROM (
    SELECT k, 'org' AS typ, i, 0 AS j FROM a3_coh, generate_series(0, 2*norg - 1) i
    UNION ALL SELECT k, 'leaf', i, j FROM a3_coh, generate_series(0, 2*norg - 1) i, generate_series(0, 1) j
    UNION ALL SELECT k, 'flat', i, 0 FROM a3_coh, generate_series(0, 2*nflat - 1) i) s;
CREATE TABLE a3_person AS SELECT c.k, (1 + :half + c.ci * :COH + m)::bigint AS id FROM a3_coh c, generate_series(1, :COH) m;
INSERT INTO node (id, body, by) SELECT id, 'group ' || k || ' ' || typ || ' ' || i || '.' || j, 2 FROM a3_grp;
INSERT INTO link (src, dst, kind, by) SELECT id, id, 3, 1 FROM a3_grp;
-- nesting: each leaf is in its org
INSERT INTO link (src, dst, kind, by)
  SELECT l.id, o.id, 1, 1 FROM a3_grp l JOIN a3_grp o ON o.k = l.k AND o.typ = 'org' AND o.i = l.i WHERE l.typ = 'leaf';
-- membership: norg leaves in distinct orgs, nflat flat groups
INSERT INTO link (src, dst, kind, by)
  SELECT s.pid, l.id, 1, 1 FROM (
    SELECT pe.k, pe.id AS pid, o.i, c.norg, row_number() OVER (PARTITION BY pe.id ORDER BY random()) AS rn, (random() < 0.5)::int AS j
    FROM a3_person pe JOIN a3_coh c USING (k), LATERAL generate_series(0, 2*c.norg - 1) o(i)) s
  JOIN a3_grp l ON l.k = s.k AND l.typ = 'leaf' AND l.i = s.i AND l.j = s.j
  WHERE s.rn <= s.norg;
INSERT INTO link (src, dst, kind, by)
  SELECT s.pid, l.id, 1, 1 FROM (
    SELECT pe.k, pe.id AS pid, o.i, c.nflat, row_number() OVER (PARTITION BY pe.id ORDER BY random()) AS rn
    FROM a3_person pe JOIN a3_coh c USING (k), LATERAL generate_series(0, 2*c.nflat - 1) o(i)) s
  JOIN a3_grp l ON l.k = s.k AND l.typ = 'flat' AND l.i = s.i
  WHERE s.rn <= s.nflat;
-- group pages: :GP per group, ids interleaved round-robin over all groups so "newest" is spread across groups
SELECT (SELECT max(id) FROM node) + 1000 AS pbase, (SELECT count(*) FROM a3_grp) AS ng \gset
INSERT INTO node (id, body, by)
  SELECT :pbase + r * :ng + g.gi, pg_temp.words(30, 7000000 + r * :ng + g.gi), 2 FROM a3_grp g, generate_series(0, :GP - 1) r;
INSERT INTO link (src, dst, kind, by) SELECT g.id, :pbase + r * :ng + g.gi, 3, 1 FROM a3_grp g, generate_series(0, :GP - 1) r;
INSERT INTO fact (node, body, source, by)
  SELECT :pbase + x, jsonb_build_object('text', pg_temp.words(8, 9000000 + x*2 + f)), 'gen', 2
  FROM generate_series(0, :ng * :GP - 1) x, generate_series(1, 2) f;
-- plain links: each group page links one page of its own group and one random group page (so READ has link visibility to check)
INSERT INTO link (src, dst, kind, by)
  SELECT :pbase + x, :pbase + floor(random() * :GP)::bigint * :ng + (x % :ng), 100, 2 FROM generate_series(0, :ng * :GP - 1) x
  ON CONFLICT DO NOTHING;
INSERT INTO link (src, dst, kind, by)
  SELECT :pbase + x, :pbase + floor(random() * :ng * :GP)::bigint, 100, 2 FROM generate_series(0, :ng * :GP - 1) x
  ON CONFLICT DO NOTHING;
SELECT setval('node_id_seq', (SELECT max(id) FROM node) + 1);
VACUUM ANALYZE;
CREATE TABLE meta AS SELECT :N AS n, :t AS teams, :c AS companies, :p0::bigint AS p0, :q0::bigint AS q0, :cbase::bigint AS cbase,
  :gbase::bigint AS gbase, :pbase::bigint AS pbase, :ng::int AS ng, :GP::int AS gp, :COH::int AS coh;
GRANT SELECT ON meta, a3_coh, a3_grp, a3_person TO core_app;
