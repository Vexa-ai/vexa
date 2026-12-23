-- core/sql/95-head-walk.sql . step 104 (17 Dec 2026), **NODATA**: speed only. A find ordered by last write (core_find_sorted with no
-- order field) walks the newest heads of its kind through this index, and checks each against the caller's keys, instead of reading
-- and sorting the whole kind; past 20 x lim walked heads it sorts as before. The walk is taken only once every node has its head:
-- the core setting node_head_filled, which only the fill's own later step inserts (core_owner; callers may not write core_setting,
-- and core_setting_set refuses the key). Until then every find sorts as before: no speed until the fill.
SET ROLE core_owner;

CREATE INDEX node_head_kind_at ON public.node_head (kind, at, seq) WHERE kind IS NOT NULL;
