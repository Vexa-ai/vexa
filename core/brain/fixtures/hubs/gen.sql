-- A12 data. usage: psql -v BIG=100000 < gen.sql (fresh database after schema.sql)
-- ids: 1 all · 2 caller A · 3 caller S (few grants) · 4 B (someone else) · 10 team T (A in T) · 11 company Co (T in Co)
--      20 collection Kv (T sees it) · 21 Kv2 (in Kv) · 22 Kx (only B) · 30..38 hubs (3 sizes x 3 shares) · 39 a hub A may not see
--      40 big collection (100 sub-collections 200..299, BIG members) · 41 small collection (1,000 members)
--      targets 1000 + hub*100000 + i · second step 1,000,000.. · third step 2,000,000.. · collection members 3,000,000..
\set ON_ERROR_STOP 1
-- The seeded random() numbers are handed out in the order rows are scanned (see fixtures/people, version 2). Here every random() is drawn over
-- generate_series or over a temporary table that has no index and is never analysed, so the scan order cannot change; workers and synchronised
-- scans are switched off as well. Index scans are NOT switched off for the session: that setting reaches into the closure trigger and turns
-- every lookup there into a full scan of closure (the load at BIG=100000 did not finish in 7 minutes with it; it takes under 2 without).
SET max_parallel_workers_per_gather = 0; SET synchronize_seqscans = off;
SELECT setseed(0.12);
CREATE TEMP TABLE hub AS
  SELECT 30 + 3*(s.o-1) + (m.o-1) AS id, 3*(s.o-1) + (m.o-1) AS h, s.sz, m.md
  FROM unnest(ARRAY[10, 1000, :BIG]) WITH ORDINALITY s(sz, o), unnest(ARRAY[1, 10, 1000]) WITH ORDINALITY m(md, o);
-- every content node, whether A may see it, and a random number that picks the route
CREATE TEMP TABLE n AS
  SELECT 1000 + h.h*100000 + i AS id, h.id AS hub, (i % h.md = h.md - 1) AS vis, random() AS r
  FROM hub h, generate_series(0, h.sz - 1) i
  UNION ALL SELECT 1000 + 9*100000 + i, 39, true, random() FROM generate_series(0, 9) i
  UNION ALL SELECT 1000000 + i, NULL, random() < 0.5, random() FROM generate_series(0, 49999) i
  UNION ALL SELECT 2000000 + i, NULL, random() < 0.5, random() FROM generate_series(0, 49999) i;
INSERT INTO node (id, body, by) SELECT x, 'n', 1 FROM unnest(ARRAY[1,2,3,4,10,11,20,21,22,40,41]) x;
INSERT INTO node (id, body, by) SELECT id, 'hub', 1 FROM hub UNION ALL SELECT 39, 'hub', 1;
INSERT INTO node (id, body, by) SELECT 200 + i, 'sub', 1 FROM generate_series(0, 99) i;
INSERT INTO node (id, body, by) SELECT id, 'n', 4 FROM n;
INSERT INTO node (id, body, by) SELECT 3000000 + i, 'm', 4 FROM generate_series(0, :BIG - 1) i;
INSERT INTO node (id, body, by) SELECT 3500000 + i, 'm', 4 FROM generate_series(0, 999) i;
-- who is in what (nesting first, so each member's closure write is small)
INSERT INTO link (src, dst, kind, by) VALUES (2, 10, 1, 1), (10, 11, 1, 1), (21, 20, 1, 1);
INSERT INTO link (src, dst, kind, by) SELECT 200 + i, 40, 1, 1 FROM generate_series(0, 99) i;
-- grants on the fixed nodes
INSERT INTO link (src, dst, kind, by) VALUES (10, 20, 2, 1), (4, 22, 3, 1), (10, 40, 2, 1), (10, 41, 2, 1), (4, 39, 3, 1), (3, 38, 2, 1);
INSERT INTO link (src, dst, kind, by) SELECT 2, id, 2, 1 FROM hub;
-- routes by which A sees a visible node: direct change, team, company, "all", inside Kv, inside Kv2 (inside Kv)
INSERT INTO link (src, dst, kind, by)
  SELECT CASE WHEN r < .3 THEN 2 WHEN r < .5 THEN 10 WHEN r < .65 THEN 11 ELSE 1 END, id, CASE WHEN r < .3 THEN 3 ELSE 2 END, 1
  FROM n WHERE vis AND r < .8;
INSERT INTO link (src, dst, kind, by) SELECT id, CASE WHEN r < .9 THEN 20 ELSE 21 END, 1, 1 FROM n WHERE vis AND r >= .8;
-- a node A may not see: granted to B, or a grant to A that has ended, or inside B's collection
INSERT INTO link (src, dst, kind, by) SELECT 4, id, 3, 1 FROM n WHERE NOT vis AND r < .5;
INSERT INTO link (src, dst, kind, until, by) SELECT 2, id, 2, now() - interval '1 day', 1 FROM n WHERE NOT vis AND r >= .5 AND r < .7;
INSERT INTO link (src, dst, kind, by) SELECT id, 22, 1, 1 FROM n WHERE NOT vis AND r >= .7;
-- S: sees hub 38 (BIG links, A sees 0.1%) and 100 of its targets, by direct grants only
INSERT INTO link (src, dst, kind, by) SELECT 3, id, 2, 1 FROM (SELECT id FROM n WHERE hub = 38 ORDER BY random() LIMIT 100) x;
-- the walked links (kind 100): hub -> targets; each target -> 2 second-step nodes; each of those -> 2 third-step nodes;
-- cycles: 10% of targets link back to their hub, 30% of second-step nodes link to a target of hub 36; some kind-101 noise that a kind-100 walk must not follow
INSERT INTO link (src, dst, kind, by) SELECT hub, id, 100, 1 FROM n WHERE hub IS NOT NULL;
INSERT INTO link (src, dst, kind, by) SELECT id, 1000000 + floor(random()*50000)::int, 100, 1 FROM n, generate_series(1, 2) WHERE hub IS NOT NULL ON CONFLICT DO NOTHING;
INSERT INTO link (src, dst, kind, by) SELECT id, 2000000 + floor(random()*50000)::int, 100, 1 FROM n, generate_series(1, 2) WHERE id BETWEEN 1000000 AND 1999999 ON CONFLICT DO NOTHING;
INSERT INTO link (src, dst, kind, by) SELECT id, hub, 100, 1 FROM n WHERE hub IS NOT NULL AND r < .1;
INSERT INTO link (src, dst, kind, by) SELECT id, 1000 + 6*100000 + floor(random() * :BIG)::int, 100, 1 FROM n WHERE id BETWEEN 1000000 AND 1999999 AND r < .3;
INSERT INTO link (src, dst, kind, by) SELECT id, 2000000 + floor(random()*50000)::int, 101, 1 FROM n WHERE hub IS NOT NULL AND r < .2;
-- collections: BIG members spread over the 100 sub-collections of 40; 1,000 directly in 41
INSERT INTO link (src, dst, kind, by) SELECT 3000000 + i, 200 + i % 100, 1, 1 FROM generate_series(0, :BIG - 1) i;
INSERT INTO link (src, dst, kind, by) SELECT 3500000 + i, 41, 1, 1 FROM generate_series(0, 999) i;
VACUUM ANALYZE;
CREATE TABLE meta AS SELECT id, h, sz, md FROM hub;
GRANT SELECT ON meta TO core_app;
