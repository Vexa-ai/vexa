-- deploy/migrations/7.sql · step 6 -> 7: core/sql/20-tx-bounds.sql, core_app's statement_timeout 30s and
-- idle_in_transaction_session_timeout 5s (bounds how long one transaction holds the stream back). Role settings only.
-- from_sql: e86a562c45ebbc3e
-- compat_min: 1
ALTER ROLE core_app SET statement_timeout = '30s';
ALTER ROLE core_app SET idle_in_transaction_session_timeout = '5s';
