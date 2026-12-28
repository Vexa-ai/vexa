-- The tables everything else is derived from: node, link, fact. Beside them closure (derived from link), who created each node, and
-- the settings. Every index on these tables is here, so the cost of one write can be read in one place.
-- Derived tables that serve one topic (search, queue, ends, landed setups) are in that topic's file.
SET ROLE core_owner;

-- One counter for the whole core, taken at insert. "Newest" and "first" order by it, never by id: ids can come from keys.
CREATE SEQUENCE core_seq;

-- ---- node: a JSON body with a revision
-- "all" is the node every caller is in. It is never stored in closure. Its id is fixed: 00000000-0000-0000-0000-000000000001.
-- first-operator.sql creates it, the first operator and the operator's group.
CREATE TABLE node (
  id   uuid PRIMARY KEY DEFAULT core_new_id(),               -- a person's node id is their sign-in identity
  body text NOT NULL,
  rev  int  NOT NULL DEFAULT 1,                               -- a stale edit is refused (access/guard.sql)
  by   uuid NOT NULL DEFAULT core_caller() REFERENCES node,   -- who wrote this revision
  at   timestamptz NOT NULL DEFAULT now(),
  seq  bigint NOT NULL DEFAULT nextval('core_seq')
);
CREATE INDEX node_by ON node (by);
-- The tool list starts from the few Tool nodes, and a client's instructions from the few Setups, not from every node.
CREATE INDEX node_tool ON node (id) WHERE body LIKE '%"Tool"%';
CREATE INDEX node_setup ON node (seq) WHERE body LIKE '%"Setup"%';

-- ---- link: src -kind-> dst
-- Three parts by kind: the policies (access/walls.sql) need the grants apart, because a policy on link may not read link itself, and every
-- policy reads grants. Nothing else depends on the parts.
CREATE TABLE link (
  src   uuid NOT NULL REFERENCES node,
  dst   uuid NOT NULL REFERENCES node,
  kind  smallint NOT NULL,   -- 1 member · 2 see · 3 change · 4 same-as · 5 in · 6 owned by · 7 keeps · 100+ declared by setups (110 lands)
  until timestamptz,         -- end time, grants only
  by    uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at    timestamptz NOT NULL DEFAULT now(),
  seq   bigint NOT NULL DEFAULT nextval('core_seq'),
  via   uuid REFERENCES node ON DELETE CASCADE,   -- the Grant this see link was given through; NULL: given by hand. The Grant gone, the sight goes
  PRIMARY KEY (src, kind, dst),
  CHECK (until IS NULL OR kind IN (2, 3)),
  CHECK (via IS NULL OR kind = 2)
) PARTITION BY RANGE (kind);
CREATE TABLE link_member PARTITION OF link FOR VALUES FROM (MINVALUE) TO (2);   -- member
CREATE TABLE link_grant  PARTITION OF link FOR VALUES FROM (2) TO (4);          -- see, change
CREATE TABLE link_other  PARTITION OF link FOR VALUES FROM (4) TO (MAXVALUE);   -- every other kind
CREATE INDEX link_back ON link (dst, kind, src) INCLUDE (until);                -- who may see a record, its end time with it: the table itself is not read
CREATE INDEX link_by ON link (by);                                              -- what one writer filed or granted (access/lost-rights.sql)
CREATE INDEX link_grant_list ON link_grant (src, dst);                          -- core_list: one probe per group the caller is in
CREATE INDEX link_grant_until ON link_grant (until) WHERE until IS NOT NULL;    -- grants past their end time (records/ends.sql)
CREATE INDEX link_grant_via ON link_grant (via) WHERE via IS NOT NULL;          -- the sight a Grant gave (access/lost-rights.sql)

-- ---- fact: what happened to a node; append-only
CREATE TABLE fact (
  node   uuid NOT NULL REFERENCES node,
  id     bigserial,          -- a per-table counter, so the latest facts of a node read straight from the key
  body   jsonb NOT NULL,
  source text NOT NULL,
  by     uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at     timestamptz NOT NULL DEFAULT now(),
  tx     xid8 NOT NULL DEFAULT pg_current_xact_id(),   -- the top-level transaction, for the change stream's window (reading/changes.sql)
  seq    bigint NOT NULL DEFAULT nextval('core_seq'),
  PRIMARY KEY (node, id)
);
CREATE INDEX fact_by ON fact (by);
CREATE INDEX fact_tx ON fact (tx, id);
-- one hook fact per outside event and writer
CREATE UNIQUE INDEX fact_once ON fact (node, (body->>'event_id'), by) WHERE body->>'kind' = 'hook' AND left(source, 7) = 'broker:';
-- one key in one space names one node by alias; a key proven later is kept once (records/keys.sql)
CREATE UNIQUE INDEX fact_key_alias_once ON fact ((coalesce(body->>'space', by::text)), (body->>'key'))
  WHERE source = 'core' AND body->>'op' = 'key.alias';
CREATE UNIQUE INDEX fact_node_key_once ON fact (node) WHERE source = 'core' AND body->>'op' = 'node.key';
CREATE INDEX fact_made_edit ON fact (node) WHERE source = 'core' AND body->>'op' IN ('node.create', 'node.edit');      -- a record's makes and edits (core_hand_acts)
CREATE INDEX fact_queue_done ON fact (node) WHERE source = 'queue' AND (body->>'op') = 'done';   -- is this item done (work/queue.sql)
CREATE INDEX fact_shape_warn ON fact ((body->>'setup'), node, id) WHERE body->>'op' = 'shape.warn';     -- warnings per setup and node
CREATE INDEX fact_erase ON fact (node) WHERE source = 'erase';                                          -- was this caller erased: read on every signed request
CREATE UNIQUE INDEX fact_confirm_once ON fact (node, tx) WHERE source = 'confirm';                       -- one confirm per act (records/signed.sql)
CREATE INDEX fact_kind_newest ON fact (node, (body->>'kind'), at, id);                           -- the newest fact of a kind on a node
CREATE INDEX fact_kind_node ON fact ((body->>'kind'), node);                                     -- the nodes with facts of a kind

-- A source the core reads as its own state. The application's own statements may not write one, nor a look-alike (records/fact-guards.sql).
-- "core", "core:...", "confirm" and "consent" are guarded there by name.
CREATE TABLE core_reserved_source (source text PRIMARY KEY);
INSERT INTO core_reserved_source VALUES ('queue'), ('erase'), ('sign'), ('worker'), ('consent-used'), ('brain-api:loop-cap'), ('consent_used');   -- both spellings: readers match a source exactly

-- ---- closure: every ancestor of a node, derived from link
-- Written only by the trigger in records/nesting.sql, for two kinds that are never joined:
--   kind 1 (member)  anc is a group that node is a member of; read on the caller's side of the access check
--   kind 5 (in)      anc is a collection that node is in; read on the node's side
-- paths = the number of distinct paths of that one kind from node to anc, so a removal is exact without recomputing.
CREATE TABLE closure (
  node  uuid NOT NULL,
  kind  smallint NOT NULL CHECK (kind IN (1, 5)),
  anc   uuid NOT NULL,
  paths bigint NOT NULL CHECK (paths > 0),
  PRIMARY KEY (node, kind, anc)
);
CREATE INDEX closure_back ON closure (anc, kind, node);

-- ---- core_creator: who a node's own create record names
-- Never taken from the order of links. A bounded caller's node has the operator here (access/guard.sql).
CREATE TABLE core_creator (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, holder uuid NOT NULL);

-- ---- core_setting: only what somebody set
-- value  a setting an operator set; the defaults are code (operating/settings.sql)
-- val    the row in_depth alone: how deep collections may nest, NULL for no limit; groups always nest all the way (records/nesting.sql)
CREATE TABLE core_setting (key text PRIMARY KEY, val int, value jsonb);
INSERT INTO core_setting VALUES ('in_depth', NULL);

-- Was this person erased: their node holds the erase receipt, which only core_erase_self writes (a reserved source). One read of
-- the index fact_erase; every reader asks it here.
CREATE FUNCTION core_erased(person uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = person AND f.source = 'erase' AND f.body->>'op' = 'erase') $$;

-- ---- What the application may do with these tables, behind the policies of access/walls.sql
-- It can never name by, at, seq, tx, a fact id or a new node's id: those columns are not granted. A node at a chosen id is made only
-- through the functions of records/keys.sql.
GRANT SELECT ON node, link, link_grant, fact, closure, core_setting, core_creator, core_reserved_source TO core_app;   -- link_grant: the policies read it as the caller
GRANT INSERT (body), UPDATE (body, rev) ON node TO core_app;
GRANT INSERT (src, dst, kind, until, via), UPDATE (until), DELETE ON link TO core_app;
GRANT INSERT (node, body, source) ON fact TO core_app;
GRANT USAGE ON SEQUENCE fact_id_seq, core_seq TO core_app, core_rec;
GRANT EXECUTE ON FUNCTION core_erased(uuid) TO core_app;
