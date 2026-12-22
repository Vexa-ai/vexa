-- deploy/migrations/65.sql · step 64 -> 65 (core/sql/70-order-index.sql): the order index's trigger node_order_idx (AFTER INSERT OR
-- UPDATE OF body OR DELETE ON node, order_idx_node; step 64 created the function, not the trigger). NODATA: one trigger on an
-- existing relation and nothing else; nothing stored is written by this step. Why it indexes nothing yet: order_idx_node writes
-- entries only for a kind that already has an order_fill entry, and only core_order_fill creates those; step 64 left order_fill empty
-- and no step up to 70 calls core_order_fill, so on every write the trigger finds no entry of the kind and inserts nothing (a Type
-- written with list_orders calls core_order_drop, which deletes nothing; a delete deletes no entry). Every kind is read the old way,
-- as at step 64. The fill (13 Dec 2026, split out of this step) is its own DATA step after it (deploy/migrations/72.sql), so steps
-- 64-70 roll with no data step; from this step on the trigger keeps whatever a fill writes.
-- Restore text, as the core-steps check prints it for an added trigger: DROP TRIGGER node_order_idx ON node.
-- Undo: DROP TRIGGER node_order_idx ON node (nothing else: order_idx and order_fill are empty).
-- from_sql: 0d64efd45ad8b937
-- compat_min: 56
SET ROLE core_owner;
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();
