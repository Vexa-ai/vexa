-- core/sql/53-history.sql · schema step 41: an earlier body, read on purpose (C5a). Today an edit record keeps the body before it
-- whole (07-record node_rec: prev). From C5b on it keeps the one stretch of old text the new text replaced (span {at, cut, old}) and
-- the old body's sha256 (hash), and a kind may keep no old text at all. core_body_at rebuilds the body at a revision from the current
-- one, newest record first, and answers no text rather than a wrong one. Positions count characters, never bytes.
SET ROLE core_owner;

-- the longest common head and tail of two texts, by halving (left() and right() compare bytes): old is what lies between them in o
CREATE FUNCTION core_span(o text, n text, OUT at int, OUT cut int, OUT old text) LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE lo int := 0; hi int := least(length(o), length(n)); m int; t int := 0; th int;
BEGIN
  WHILE lo < hi LOOP m := (lo + hi + 1) / 2; IF left(o, m) = left(n, m) THEN lo := m; ELSE hi := m - 1; END IF; END LOOP;
  th := least(length(o), length(n)) - lo;                                -- the tail never overlaps the head
  WHILE t < th LOOP m := (t + th + 1) / 2; IF right(o, m) = right(n, m) THEN t := m; ELSE th := m - 1; END IF; END LOOP;
  at := lo; cut := length(n) - lo - t; old := substr(o, lo + 1, length(o) - lo - t);
END$$;
REVOKE ALL ON FUNCTION core_span(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_span(text, text) TO core_rec;             -- for node_rec (C5b), which runs as core_rec

-- one edit record undone: the body before it, from the body after it. A record written before C5b keeps that body whole (prev); a
-- later one keeps the replaced span. A record with neither answers NULL.
CREATE FUNCTION core_undo(t text, e jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN e ? 'prev' THEN e->>'prev'
              WHEN e ? 'span' THEN overlay(t PLACING e->'span'->>'old' FROM (e->'span'->>'at')::int + 1 FOR (e->'span'->>'cut')::int) END
$$;
REVOKE ALL ON FUNCTION core_undo(text, jsonb) FROM PUBLIC;

-- the body at revision r and its sha256, for a caller who may change the node: the records' own audience (a core record is read
-- with change, never with see: core_fact_change_only). No answer: no such node, r outside 1..current, or the caller may not change
-- it. b NULL: the records keep no text for r (a record on the way keeps none, fails its hash, or is gone); h then names r when the
-- record that left r carries its hash. An older record (prev) keeps its body whole, so it answers alone, whatever lies above it.
CREATE FUNCTION core_body_at(x uuid, r int) RETURNS TABLE (b text, h text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE cur int; t text; e jsonb; k int; want int; ok boolean := true; hk text;
BEGIN
  SELECT n.body, n.rev INTO t, cur FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR r IS NULL OR r < 1 OR r > cur OR NOT public.core_may_change(x) THEN RETURN; END IF;
  want := cur;                                                           -- the revision the next record must leave
  FOR e IN SELECT f.body FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.edit'
             AND (f.body->>'rev')::int > r ORDER BY f.id DESC LOOP
    k := (e->>'rev')::int;
    IF k = r + 1 AND e ? 'prev' THEN
      b := e->>'prev'; h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN;
    END IF;
    IF ok THEN
      IF k <> want THEN ok := false;                                     -- a record gone: no undo past it
      ELSE
        t := public.core_undo(t, e); want := want - 1;
        IF t IS NULL OR (e ? 'hash' AND encode(sha256(convert_to(t, 'UTF8')), 'hex') IS DISTINCT FROM e->>'hash') THEN ok := false; END IF;
      END IF;
    END IF;
    IF k = r + 1 THEN hk := e->>'hash'; EXIT; END IF;
  END LOOP;
  IF ok AND want = r THEN b := t; h := encode(sha256(convert_to(t, 'UTF8')), 'hex'); ELSE b := NULL; h := hk; END IF;
  RETURN NEXT;
END$$;
REVOKE ALL ON FUNCTION core_body_at(uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_body_at(uuid, int) TO core_app;
