-- core/sql/62-erase-receipt.sql · schema step 52: the erase receipt is found by its own index.
--
-- brain-api reads, on every signed request, whether its caller was erased: a fact with source `erase` on the caller's node (the
-- receipt only core_erase_self writes, 13-erase.sql; `erase` is a reserved source, 25-authority.sql). Read as the caller through the
-- walls, that statement found the caller's facts by fact_pkey (node, id) and judged every one of them: a person with 102,781 facts on
-- their own node spent ~26 ms on it per request with JIT off and ~190 ms with JIT on (the stand grown to 137,858 nodes and
-- 2.3 M facts, PostgreSQL 16). This partial index keeps only the receipts (one per erased person), so the read finds none, or the
-- one, at once: 0.08 ms on the same stand.
-- Nothing is stored but the index (nothing else written); its build locks fact (SHARE) while it reads the table once.
SET ROLE core_owner;

CREATE INDEX fact_erase ON fact (node) WHERE source = 'erase';
