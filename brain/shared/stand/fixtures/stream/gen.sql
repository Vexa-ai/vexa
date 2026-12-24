-- A14 data. usage: psql -v BG=50000 < gen.sql
-- 1 all · 2 the caller · 10 team (2 in it) · 100 the hot node (50 facts to start) · 101 a quiet node (4 facts)
-- background: BG nodes from 1000, 20 facts each
\set ON_ERROR_STOP 1
INSERT INTO node (id, body, by) SELECT x, 'n', 1 FROM unnest(ARRAY[1,2,10,100,101]) x;
INSERT INTO node (id, body, by) SELECT 1000 + i, 'page ' || i, 2 FROM generate_series(0, :BG - 1) i;
INSERT INTO link (src, dst, kind, by) VALUES (2, 10, 1, 1), (2, 100, 3, 1), (2, 101, 3, 1);
INSERT INTO link (src, dst, kind, by) SELECT 10, 1000 + i, 3, 1 FROM generate_series(0, :BG - 1) i;
INSERT INTO fact (node, body, source, by)
  SELECT 1000 + i, jsonb_build_object('type', 'run', 'n', f, 'amount', (i * 7 + f) % 1000, 'note', md5((i * 31 + f)::text)), 'gen', 2
  FROM generate_series(1, 20) f, generate_series(0, :BG - 1) i;
INSERT INTO fact (node, body, source, by) SELECT 100, jsonb_build_object('type', 'ledger', 'seq', -f, 'amount', f, 'note', md5(f::text)), 'gen', 2 FROM generate_series(1, 50) f;
INSERT INTO fact (node, body, source, by) SELECT 101, jsonb_build_object('type', 'ledger', 'seq', -f, 'amount', f, 'note', md5(f::text)), 'gen', 2 FROM generate_series(1, 4) f;
VACUUM ANALYZE;
