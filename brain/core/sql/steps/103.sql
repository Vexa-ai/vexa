-- deploy/migrations/103.sql . step 102 -> 103 (core/sql/94-node-head.sql, 69-find-facts.sql, 17 Dec 2026), **NODATA**, speed.
-- A table node_head (node, kind, bytes, at, seq): the body's top-level "kind" (a JSON object body, else NULL), its length in bytes,
-- and the node's own at and seq, one entry per node, kept by one new trigger node_head_set (AFTER INSERT OR UPDATE OR DELETE of node,
-- every update, as core_owner, SECURITY DEFINER, writes only node_head). No column is added to node and no trigger of node is changed.
-- find's detail read (core/api/reads.py FIND_HEADS) reads kind and bytes from core_node_heads (node_head under the caller's sight)
-- and reads no whole body when no fields are named; a node with no head reads the body as before. Nodes written before this step
-- get their head in a later fill step (inserts only); this step writes nothing stored.
-- Callers have no privilege on node_head (REVOKE ALL); core_node_heads returns only heads of nodes the caller may see. Every path that
-- writes node.body fires node_head_set: callers' writes (body, rev), the Erased rewrite (13-erase, 58-restrict, 60-tool-session),
-- and no path in core/sql or core/api runs with session_replication_role. A deleted node's head goes with it (the trigger, on the
-- delete of erase, 13-erase, 58-restrict and 60-tool-session, which switch off only hooks on fact and link); no key references
-- node_head or is held by it.
-- The kind expression, the same text in this trigger (on NEW.body) and the fill's SELECT (on n.body), pg_catalog only:
--   CASE WHEN left(ltrim(body), 1) = '{' THEN body::jsonb ->> 'kind' END   (sha256 of this text, first 16: 9b52fcaf5516635c)
-- The index node_at is dropped: no reader in core/sql or core/api names it (grep, 17 Dec), unread since step 96.
-- Undo: DROP TRIGGER node_head_set ON node; DROP FUNCTION node_head_set(), core_node_heads(uuid[]); DROP TABLE node_head;
-- CREATE INDEX node_at ON node (at, seq); and the API of step 102 (it reads the body, as for a node with no head).
-- from_sql: 3b957ba75a698331
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE node_head (
  node  uuid PRIMARY KEY,
  kind  text,
  bytes integer NOT NULL,
  at    timestamptz NOT NULL,
  seq   bigint NOT NULL
);
REVOKE ALL ON node_head FROM PUBLIC;

-- the head of a body, in catalog terms only (the later fill uses the same expression in its SELECT, without the handler): a body
-- that is not a JSON object has no kind (the root's bare word included), and one that starts like an object but does not parse has
-- none either, as b2_json (class 22 is what pg_input_is_valid reports as invalid: syntax, a NUL (u+0000) escape, an overflow)
CREATE FUNCTION node_head_set() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    DELETE FROM public.node_head WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  BEGIN
    k := CASE WHEN left(ltrim(NEW.body), 1) = '{' THEN NEW.body::jsonb ->> 'kind' END;
  EXCEPTION WHEN data_exception THEN
    k := NULL;
  END;
  INSERT INTO public.node_head (node, kind, bytes, at, seq) VALUES (NEW.id, k, octet_length(NEW.body), NEW.at, NEW.seq)
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, bytes = EXCLUDED.bytes, at = EXCLUDED.at, seq = EXCLUDED.seq;
  RETURN NULL;
END$$;
REVOKE ALL ON FUNCTION node_head_set() FROM PUBLIC;
CREATE TRIGGER node_head_set AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION node_head_set();

-- find's detail read (core/api/reads.py FIND_HEADS): the heads of the given nodes the caller may see; a node with no head, or one
-- the caller may not see, is not returned
CREATE FUNCTION core_node_heads(ids uuid[]) RETURNS TABLE (node uuid, kind text, bytes integer) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.node, h.kind, h.bytes FROM public.node_head h WHERE h.node = ANY (ids) AND public.core_may_see(h.node) $$;
REVOKE ALL ON FUNCTION core_node_heads(uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_heads(uuid[]) TO core_app;

DROP INDEX node_at;
