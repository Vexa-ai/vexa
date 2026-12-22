-- core/sql/20-tx-bounds.sql · how long one core_app transaction can hold the stream back (20 Nov 2026). The stream's window
-- closes only when every older transaction holding an xid has ended (17-stream.sql, 19-fact-tx.sql), so one open transaction
-- delays every reader by its length. Postgres 16 has no transaction_timeout (17 has); these two bound what Postgres can:
--   statement_timeout 30s                     one statement (longest legitimate measured: a person's erase, 4.7 s at 624k facts,
--                                             it locks and scans fact, so it grows with the table; a 20,000-fact batch is many
--                                             short statements, 12.7 s in all)
--   idle_in_transaction_session_timeout 5s    a gap between statements inside a transaction (brain-api has none longer than ms)
-- NOT covered by Postgres 16: a transaction of many short statements with short gaps can run without end. brain-api closes that
-- gap itself (core/api/server.py: TX_MAX_S, default 30 s, cancels a transaction past it). A direct core_app client other than
-- brain-api is not bounded beyond the two settings. Set per role: they apply to new sessions.
ALTER ROLE core_app SET statement_timeout = '30s';
ALTER ROLE core_app SET idle_in_transaction_session_timeout = '5s';
