-- Fixture company. usage: psql -v D=8 -v M=12 < gen.sql   (fresh database holding the two-kind layout: member = kind 1, in = kind 5)
-- ids: 1 "all" · 2 admin A (made the company) · 3 admin B · 4 an outsider · 10 the company group · 11 its handbook (a collection)
--      100+d department d · 200+d that department's folder (a collection) · 1000+(d-1)*M+m person m of department d (m = 1 is its head)
--      9000+j handbook pages · 10000+d*100+j the department's documents · 20000+2p, 20001+2p person p's two private pages · 30000, 30001 the outsider's
\set ON_ERROR_STOP 1
-- The seeded random() numbers are handed out in the order rows are scanned (see fixtures/people, version 2). Here every random() is drawn over
-- generate_series or over a temporary table that has no index and is never analysed, so the scan order cannot change; workers and synchronised
-- scans are switched off as well. Index scans are NOT switched off for the session: that setting reaches into the closure trigger and turns
-- every lookup there into a full scan of closure (the load at BIG=100000 did not finish in 7 minutes with it; it takes under 2 without).
SET max_parallel_workers_per_gather = 0; SET synchronize_seqscans = off;
SELECT setseed(0.2011);
CREATE TEMP TABLE person AS SELECT 1000 + (d-1) * :M + m AS id, d, m FROM generate_series(1, :D) d, generate_series(1, :M) m;
CREATE TEMP TABLE head AS SELECT d, id FROM person WHERE m = 1;
-- nodes. A person's node names itself as its writer.
INSERT INTO node (id, body, by) VALUES (1, 'all', 1);
INSERT INTO node (id, body, by) VALUES (2, 'admin A', 2), (3, 'admin B', 3), (4, 'outsider', 4);
INSERT INTO node (id, body, by) SELECT id, 'person ' || d || '.' || m, id FROM person;
INSERT INTO node (id, body, by) VALUES (10, 'company', 2), (11, 'handbook', 2);
INSERT INTO node (id, body, by) SELECT 100 + h.d, 'department ' || h.d, h.id FROM head h;
INSERT INTO node (id, body, by) SELECT 200 + h.d, 'folder ' || h.d, h.id FROM head h;
INSERT INTO node (id, body, by) SELECT 9000 + j, 'handbook page ' || j, 2 FROM generate_series(0, 4) j;
INSERT INTO node (id, body, by) SELECT 10000 + h.d * 100 + j, 'document ' || h.d || '.' || j, h.id FROM head h, generate_series(0, 4) j;
INSERT INTO node (id, body, by) SELECT 20000 + 2 * id + k, 'private page', id FROM person, generate_series(0, 1) k;
INSERT INTO node (id, body, by) VALUES (30000, 'private page', 4), (30001, 'private page', 4);
-- every person may change their own node
INSERT INTO link (src, dst, kind, by) SELECT id, id, 3, id FROM node WHERE id IN (2, 3, 4) OR id IN (SELECT id FROM person);
-- the company: its creator and the second admin hold change; the group holds see on itself, never change
INSERT INTO link (src, dst, kind, by) VALUES (2, 10, 3, 2), (3, 10, 3, 2), (10, 10, 2, 2), (2, 10, 1, 2), (3, 10, 1, 2);
INSERT INTO link (src, dst, kind, by) VALUES (10, 2, 2, 2), (10, 3, 2, 3);           -- each admin lets the company see their person node
-- departments: the head made it and holds change; admin A holds change too (needed to nest it: a member link needs change on both ends)
INSERT INTO link (src, dst, kind, by) SELECT h.id, 100 + h.d, 3, h.id FROM head h;
INSERT INTO link (src, dst, kind, by) SELECT 2, 100 + h.d, 3, h.id FROM head h;
INSERT INTO link (src, dst, kind, by) SELECT 100 + h.d, 100 + h.d, 2, h.id FROM head h;
INSERT INTO link (src, dst, kind, by) SELECT 100 + h.d, 10, 1, 2 FROM head h;         -- the department is a member of the company
-- members: in their department; each lets the department and the company see their person node
INSERT INTO link (src, dst, kind, by) SELECT id, 100 + d, 1, id FROM person;
INSERT INTO link (src, dst, kind, by) SELECT 100 + d, id, 2, id FROM person;
INSERT INTO link (src, dst, kind, by) SELECT 10, id, 2, id FROM person;
-- about one member in ten is in a second department as well
CREATE TEMP TABLE second AS SELECT id, 1 + (d - 1 + 1 + floor(random() * (:D - 1))::int) % :D AS d2 FROM person WHERE m > 1 AND random() < 0.1 AND :D > 1;
INSERT INTO link (src, dst, kind, by) SELECT id, 100 + d2, 1, id FROM second;
INSERT INTO link (src, dst, kind, by) SELECT 100 + d2, id, 2, id FROM second;
-- collections: the handbook (the company sees it; one page is public) and one folder per department (the department sees it)
INSERT INTO link (src, dst, kind, by) VALUES (2, 11, 3, 2), (10, 11, 2, 2);
INSERT INTO link (src, dst, kind, by) SELECT 2, 9000 + j, 3, 2 FROM generate_series(0, 4) j;
INSERT INTO link (src, dst, kind, by) SELECT 9000 + j, 11, 5, 2 FROM generate_series(0, 4) j;
INSERT INTO link (src, dst, kind, by) VALUES (1, 9000, 2, 2);
INSERT INTO link (src, dst, kind, by) SELECT h.id, 200 + h.d, 3, h.id FROM head h;
INSERT INTO link (src, dst, kind, by) SELECT 100 + h.d, 200 + h.d, 2, h.id FROM head h;
INSERT INTO link (src, dst, kind, by) SELECT h.id, 10000 + h.d * 100 + j, 3, h.id FROM head h, generate_series(0, 4) j;
INSERT INTO link (src, dst, kind, by) SELECT 10000 + h.d * 100 + j, 200 + h.d, 5, h.id FROM head h, generate_series(0, 4) j;
-- private pages: their writer alone
INSERT INTO link (src, dst, kind, by) SELECT by, id, 3, by FROM node WHERE id >= 20000;
-- facts: two on every document, with a seeded amount
INSERT INTO fact (node, body, source, by)
  SELECT n.id, jsonb_build_object('text', 'note ' || f, 'amount', floor(random() * 1000)::int), 'gen', n.by
  FROM (SELECT id, by FROM node WHERE id BETWEEN 9000 AND 19999 ORDER BY id) n, generate_series(1, 2) f;
SELECT setval('node_id_seq', 40000);
VACUUM ANALYZE;
CREATE TABLE meta AS SELECT :D AS departments, :M AS members_per_department, 10 AS company, 2 AS admin, 4 AS outsider, (SELECT count(*) FROM second) AS in_two_departments;
