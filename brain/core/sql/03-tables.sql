-- core/sql/03-tables.sql · the three tables that hold all truth, and closure, which is derived.
-- Proven by: A1 (three tables match the first spike's speed), A16 (two kinds, the `by` foreign key), A10 (uuid ids).
SET ROLE core_owner;

-- "all" is the node every caller is in. It is never stored in closure. Its id is fixed:
--   00000000-0000-0000-0000-000000000001
-- The first operator is named at install (FIRST_OPERATOR_EMAIL); core/bootstrap.sql creates "all", that node and the operator's group.

CREATE TABLE node (
  id   uuid PRIMARY KEY DEFAULT core_new_id(),        -- a person's node id is their identity account id
  body text NOT NULL,
  rev  int  NOT NULL DEFAULT 1,                        -- a stale edit is refused (06-rules)
  by   uuid NOT NULL DEFAULT core_caller() REFERENCES node,   -- stamped from the caller; the writer is a node (A16: no measurable cost)
  at   timestamptz NOT NULL DEFAULT now()
);

-- One table in three parts by kind. The walls (08) need the grants apart from the rest: a wall on `link` may not read `link`
-- itself, and every wall reads grants (A9 finding 3; A9b ran this layout). Nothing else depends on the parts.
CREATE TABLE link (
  src   uuid NOT NULL REFERENCES node,
  dst   uuid NOT NULL REFERENCES node,
  kind  smallint NOT NULL,                  -- 1 member · 2 see · 3 change · 4 same-as · 5 in · 100+ declared by setups
  until timestamptz,                        -- end time, grants only: never on member or in (A6 rule 4)
  by    uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (src, kind, dst),
  CHECK (until IS NULL OR kind IN (2, 3))
) PARTITION BY RANGE (kind);
CREATE TABLE link_member PARTITION OF link FOR VALUES FROM (MINVALUE) TO (2);   -- kind 1
CREATE TABLE link_grant  PARTITION OF link FOR VALUES FROM (2) TO (4);          -- kinds 2 and 3: see, change
CREATE TABLE link_other  PARTITION OF link FOR VALUES FROM (4) TO (MAXVALUE);   -- same-as, in, and every kind a setup declares
CREATE INDEX link_back ON link (dst, kind, src);
CREATE INDEX link_grant_list ON link_grant (src, dst);   -- list: one probe per group the caller is in (A3: "two passes plus one small index")

CREATE TABLE fact (
  node   uuid NOT NULL REFERENCES node,
  id     bigserial,                         -- a per-table counter, so "latest facts of a node" reads straight from the key (A14)
  body   jsonb NOT NULL,
  source text NOT NULL,
  by     uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (node, id)
);                                          -- append-only (06-rules)

-- Derived from link WHERE kind IN (1, 5), each kind on its own. Written only by the trigger in 04-closure.sql.
-- kind 1 (member): anc is a group that node is a member of; read on the caller's side of the access check.
-- kind 5 (in):     anc is a collection that node is in; read on the node's side. The two kinds are never joined.
-- paths = the number of distinct paths of that one kind from node to anc, so a remove is exact without recomputing (A2).
CREATE TABLE closure (
  node  uuid NOT NULL,
  kind  smallint NOT NULL CHECK (kind IN (1, 5)),
  anc   uuid NOT NULL,
  paths bigint NOT NULL CHECK (paths > 0),
  PRIMARY KEY (node, kind, anc)
);
CREATE INDEX closure_back ON closure (anc, kind, node);

-- The home of the collection depth setting: one row, written only by the owner, value decided by global.
-- NULL = no limit. It applies to `in` only; `member` nests all the way up (A16).
CREATE TABLE core_setting (key text PRIMARY KEY, val int);
INSERT INTO core_setting VALUES ('in_depth', NULL);

-- What the application may do. It can never name by, at, a fact id, or a free rev: the columns are not granted (A6 rule 6).
GRANT SELECT ON node, link, link_grant, fact, closure, core_setting TO core_app;   -- link_grant: the walls read it as the caller
GRANT INSERT (id, body) ON node TO core_app;
GRANT UPDATE (body, rev) ON node TO core_app;
GRANT INSERT (src, dst, kind, until) ON link TO core_app;
GRANT UPDATE (until) ON link TO core_app;
GRANT DELETE ON link TO core_app;
GRANT INSERT (node, body, source) ON fact TO core_app;
GRANT USAGE ON SEQUENCE fact_id_seq TO core_app;
