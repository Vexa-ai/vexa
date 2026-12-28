-- The earlier texts: one row of node_rev for each edit, with the body before it, whole. The edit's fact names the revision only; whoever
-- may read the fact gets the body back with it (core_edit_body). A read of one earlier text is one row, however long the history.
SET ROLE core_owner;

CREATE TABLE node_rev (
  node uuid NOT NULL,
  rev  int  NOT NULL,                                   -- the revision the edit made
  by   uuid NOT NULL DEFAULT core_caller(),
  at   timestamptz NOT NULL DEFAULT now(),
  tx   xid8 NOT NULL DEFAULT pg_current_xact_id(),
  prev text NOT NULL,
  PRIMARY KEY (node, rev)
);
REVOKE ALL ON node_rev FROM PUBLIC;
GRANT INSERT ON node_rev TO core_rec;
-- Its one exception: a release past the newest three of its package, and in force nowhere, keeps only its head, and so do its earlier
-- texts (packages/release/ends.sql, core_releases_trim). Only that function marks a record here, for its own transaction; nobody else
-- may read or write it, so no other record of anyone can be cut this way.
CREATE TABLE core_trimming (xid xid8 NOT NULL, node uuid NOT NULL, PRIMARY KEY (xid, node));
ALTER TABLE core_trimming ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_trimming FORCE ROW LEVEL SECURITY;   -- owner only
REVOKE ALL ON core_trimming FROM PUBLIC;
GRANT SELECT ON core_trimming TO core_rec;                -- node_rec reads its own transaction's mark, nothing else
CREATE POLICY core_trimming_rec ON core_trimming FOR SELECT TO core_rec USING (xid = pg_current_xact_id());

-- The body before an edit, from the edit's fact e of node n.
CREATE FUNCTION core_text_before(n uuid, e jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.prev FROM public.node_rev r WHERE r.node = n AND r.rev = (e->>'rev')::int $$;

-- A fact's body as its reader gets it: an edit's fact carries the body before it for whoever may change the record (change), the
-- audience of the edit's fact itself; the caller says change once for a page of one record. Any other fact is its own body.
CREATE FUNCTION core_edit_body(x uuid, s text, b jsonb, change boolean) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN change AND s = 'core' AND b->>'op' = 'node.edit' AND NOT b ? 'prev'
              THEN coalesce((SELECT b || jsonb_build_object('prev', v.prev) FROM public.node_rev v
                              WHERE v.node = x AND v.rev = (b->>'rev')::int), b)
              ELSE b END $$;
REVOKE ALL ON FUNCTION core_edit_body(uuid, text, jsonb, boolean) FROM PUBLIC;

-- The body at revision r and its sha256, for a caller who may change the node. No answer: no such node, no such revision, or no change on
-- it. b NULL: no text is kept for r.
CREATE FUNCTION core_body_at(x uuid, r int) RETURNS TABLE (b text, h text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.b, encode(sha256(convert_to(t.b, 'UTF8')), 'hex')
    FROM public.node n
   CROSS JOIN LATERAL (SELECT CASE WHEN r = n.rev THEN n.body
                                   ELSE (SELECT v.prev FROM public.node_rev v WHERE v.node = x AND v.rev = r + 1) END AS b) t
   WHERE n.id = x AND r BETWEEN 1 AND n.rev AND public.core_may_change(x) $$;

-- A row lives as long as the fact of its edit: when an erase takes the facts, the earlier texts go with them.
CREATE FUNCTION node_rev_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.node_rev r USING gone g
   WHERE g.source = 'core' AND g.body->>'op' = 'node.edit' AND r.node = g.node AND r.rev = (g.body->>'rev')::int;
  RETURN NULL;
END$$;
CREATE TRIGGER node_rev_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_rev_gone();

-- How many edits and rows do not match: an edit's fact with no row, a row with no edit's fact, or a row whose who, when or transaction
-- is not its fact's. Zero on a whole base.
CREATE FUNCTION core_node_rev_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*)
    FROM (SELECT f.node, (f.body->>'rev')::int AS rev, f.by, f.at, f.tx FROM public.fact f
           WHERE f.source = 'core' AND f.body->>'op' = 'node.edit') e
    FULL JOIN public.node_rev v ON v.node = e.node AND v.rev = e.rev
   WHERE e.node IS NULL OR v.node IS NULL OR (v.by, v.at, v.tx) IS DISTINCT FROM (e.by, e.at, e.tx) $$;

GRANT EXECUTE ON FUNCTION core_body_at(uuid, int) TO core_app;
