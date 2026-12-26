-- deploy/migrations/50.sql · step 49 -> 50: no change to the database. It only records compat_min 49: from here on, code older
-- than step 49 is not ready on this database, so every serving replica reads a tool's on, when, needs_change and opens, and
-- step-49 code may write a Tool that declares them (toolsession.every_replica_reads_offers). Apply only after step 49 runs on
-- every replica: an image at step 50 migrates 49 and 50 together, so step 49's image is deployed first, on its own.
-- core/sql is unchanged (same hash as step 49). Undo: none needed; nothing is stored but the record. The body is SET ROLE core_owner
-- alone: the production step runner refuses a step whose first statement is not SET ROLE core_owner, and a SELECT in a nodata step.
-- from_sql: 0166015727dba949
-- compat_min: 49
SET ROLE core_owner;
