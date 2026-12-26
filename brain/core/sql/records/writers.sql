-- The functions that may write the source `core`. They run as core_rec, and fact_source_guard (records/history.sql) refuses that source from
-- anyone else, so this list is every way a core record is made.
--
-- To give a function away, a role that is not a superuser needs the right to SET ROLE to the new owner, and the new owner needs CREATE on
-- the schema. Both are given here and taken back at the end: afterwards nobody can become core_rec, and it can create
-- nothing. The new owner grants EXECUTE after the change: an earlier grant would move with the ownership.
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;

ALTER FUNCTION node_rec() OWNER TO core_rec;                                          -- a node created or edited (trigger)
ALTER FUNCTION link_rec() OWNER TO core_rec;                                          -- a link added, ended or changed (trigger)
ALTER FUNCTION core_key_rec(uuid, text, text, uuid) OWNER TO core_rec;                -- a key or an alias (records/keys.sql)
ALTER FUNCTION core_receipt(text, text, jsonb) OWNER TO core_rec;                     -- a write's receipt (records/history.sql)
ALTER FUNCTION core_shape_warn(uuid, uuid, text, text[]) OWNER TO core_rec;           -- a warning (packages/kinds.sql)
ALTER FUNCTION core_end_rec(uuid, text, jsonb) OWNER TO core_rec;                     -- an end, or its undo (records/ends.sql)
ALTER FUNCTION core_lapse_rec(uuid, uuid, smallint, timestamptz) OWNER TO core_rec;   -- a grant past its end time (records/ends.sql)
ALTER FUNCTION core_lost_rec(uuid, uuid) OWNER TO core_rec;                           -- an owner that is gone (records/owners.sql)
ALTER FUNCTION core_erased_rec(uuid, bigint) OWNER TO core_rec;                       -- that an erase took facts out (records/erase.sql)

SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_key_rec(uuid, text, text, uuid), core_shape_warn(uuid, uuid, text, text[]), core_end_rec(uuid, text, jsonb),
  core_lapse_rec(uuid, uuid, smallint, timestamptz), core_lost_rec(uuid, uuid), core_erased_rec(uuid, bigint) TO core_owner;   -- called by the owner's functions
GRANT EXECUTE ON FUNCTION link_rec() TO core_owner;                                                -- to put it on the links' table as a trigger
GRANT EXECUTE ON FUNCTION core_receipt(text, text, jsonb) TO core_app;                          -- called by the API

SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
