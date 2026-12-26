-- deploy/migrations/52.sql · step 51 -> 52 (core/sql/62-erase-receipt.sql): the erase receipt is found by its own index.
-- brain-api reads, on every signed request, whether its caller was erased; read through the walls, that walked
-- every fact on the caller's own node (~26 ms for a node with ~100,000 facts, JIT off). The partial index keeps only the receipts.
-- Nothing is written by this step but the index (nodata: nothing else, so no backup proof). The build reads fact once under its SHARE
-- lock: writes to fact wait for it (0.57 s for 2.3 M facts on the stand).
-- Code of step 49 on runs on it unchanged (an index only). Undo: DROP INDEX fact_erase.
-- from_sql: e5dee7c85c3e0157
-- compat_min: 49
SET ROLE core_owner;

CREATE INDEX fact_erase ON fact (node) WHERE source = 'erase';
