-- core/sql/94-node-head.sql . step 103 (17 Dec 2026), **NODATA**: speed. Facts the core derives from a record's body, kept beside it
-- in their own table so a read that needs no body does not open it: node_head (node, kind, bytes, at, seq), one entry per node: the
-- body's top-level "kind" when the body is a JSON object (else NULL), its length in bytes, and the node's own at and seq (the order a
-- find by last write walks). Nothing is added to node and no trigger of node is changed: one new trigger, node_head_set, AFTER INSERT
-- OR UPDATE OR DELETE of node, writes the node's head from NEW (every update of node, so at and seq stay the node's own) and removes
-- it with the node. No key references node from here (a no-data step adds no reference to an existing table): the trigger keeps it. Nodes written
-- before this step have no head until a later fill step; every reader reads the body for a node with no head, as before.
-- Callers have no privilege on node_head; the core's own readers (SECURITY DEFINER) read it under the caller's sight.
-- The kind expression, the same text in this trigger (on NEW.body) and the fill's SELECT (on n.body), pg_catalog only:
--   CASE WHEN left(ltrim(body), 1) = '{' THEN body::jsonb ->> 'kind' END   (sha256 of this text, first 16: 9b52fcaf5516635c)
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
