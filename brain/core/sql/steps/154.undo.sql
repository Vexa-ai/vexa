-- The way back of step 154: its triggers, functions and the two tables dropped. Nothing else was changed by 154; the facts still
-- hold every event and every queue item's state, and the program of step 153 reads only them.
SET ROLE core_owner;

DROP TRIGGER fact_events_i ON fact;
DROP TRIGGER fact_events_d ON fact;
DROP TRIGGER node_events_d ON node;
DROP FUNCTION core_is_hook(source text, body jsonb);
DROP FUNCTION core_event_writer(writer uuid);
DROP FUNCTION core_events_since();
DROP FUNCTION events_fact();
DROP FUNCTION events_node_gone();
DROP FUNCTION core_events_may();
DROP FUNCTION core_events_fill_more(ms numeric);
DROP FUNCTION core_events_end(lim int);
DROP FUNCTION core_events_filled(n uuid);
DROP FUNCTION core_event_in_diff();
DROP FUNCTION core_event_in_check();
DROP FUNCTION core_event_in_repair();
DROP FUNCTION core_queue_item_diff();
DROP FUNCTION core_queue_item_check();
DROP FUNCTION core_queue_item_repair();
DROP FUNCTION core_queue_item_state(item uuid);
DROP FUNCTION core_event_seen(connection text, event_id text);
DROP FUNCTION core_event_in_of(nodes uuid[]);
DROP FUNCTION core_queue_item_of(nodes uuid[]);
DROP FUNCTION core_event_in_rebuilt();
DROP FUNCTION core_queue_item_rebuilt();
DROP TABLE queue_item, event_in;
DELETE FROM core_setting WHERE key = 'events_fill';
RESET ROLE;
