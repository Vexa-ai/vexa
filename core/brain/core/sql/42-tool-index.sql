-- core/sql/42-tool-index.sql · schema step 30 (with 41): the tool list starts from the few Tool nodes, by index
-- (27 Nov 2026, corefast.1). mcp.DECLARED filters node bodies with exactly these LIKE tests; without an index the planner started from
-- every `in` link (20k on the stand) and the row policies judged each one: 3.3 s for a 35k-grant owner, 2.2 s for an 11-grant
-- person, growing with the database. With this partial index the same statement, unchanged, starts from the Tool nodes
-- and costs what the tools cost, whatever the database's size (core/tests/20_plan_budget.py). The predicate is DECLARED's own, so its rows
-- are unchanged. (A second index on Setup/Collection bodies was dropped: collections are many, tools are few.) One index over the node table (no table, column, policy or row changes). Building them takes the node table's SHARE lock for the
-- build (writes wait, reads do not): seconds at 50k nodes.
SET ROLE core_owner;

CREATE INDEX node_tool ON node (id) WHERE body LIKE '%"Tool"%';
-- MCP initialize's SETUPS (mcp.py) reads the caller's Setups in core seq order, LIMIT 20: this index hands them over in that order
-- (it was a LIKE over every node body plus core_may_see per row: 14 s a call on the 2-vCPU x100 stand)
CREATE INDEX node_setup ON node (seq) WHERE body LIKE '%"Setup"%';
