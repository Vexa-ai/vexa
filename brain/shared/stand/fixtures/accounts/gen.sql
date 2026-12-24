-- A13 data. usage: psql -v M=1000000 < gen.sql
-- 1 all · 2 the billing caller · 3 a caller with no rights · 10 group "billing" (2 in it; change on every account)
-- accounts: 100 hot · 101 102 103 exact tests · 104 refused-path · 1000..1999 the many
-- count: group 20 with 10,000 members (stage "lost"), group 21 with M members (stage "won"); members 2,000,000..
\set ON_ERROR_STOP 1
INSERT INTO node (id, body, by) SELECT x, '{}', 1 FROM unnest(ARRAY[1,2,3,10,20,21,100,101,102,103,104]) x;
INSERT INTO node (id, body, by) SELECT 1000 + i, '{"type":"account"}', 1 FROM generate_series(0, 999) i;
INSERT INTO link (src, dst, kind, by) VALUES (2, 10, 1, 1), (10, 20, 2, 1), (10, 21, 2, 1);
INSERT INTO link (src, dst, kind, by) SELECT 10, id, 3, 1 FROM node WHERE id BETWEEN 100 AND 1999;
INSERT INTO node (id, body, by) SELECT 2000000 + i, '{"stage":"lost"}', 1 FROM generate_series(0, 9999) i;
INSERT INTO node (id, body, by) SELECT 3000000 + i, '{"stage":"won"}', 1 FROM generate_series(0, :M - 1) i;
-- load shortcut: membership here is flat (member -> group), so closure equals the in links; written directly with the trigger off
ALTER TABLE link DISABLE TRIGGER link_closure_iud;
INSERT INTO link (src, dst, kind, by) SELECT 2000000 + i, 20, 1, 1 FROM generate_series(0, 9999) i;
INSERT INTO link (src, dst, kind, by) SELECT 3000000 + i, 21, 1, 1 FROM generate_series(0, :M - 1) i;
ALTER TABLE link ENABLE TRIGGER link_closure_iud;
INSERT INTO closure (node, anc, paths) SELECT src, dst, 1 FROM link WHERE kind = 1 AND dst IN (20, 21);
VACUUM ANALYZE;
