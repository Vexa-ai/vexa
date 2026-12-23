-- NODATA: reject new values for reserved properties in landed kinds.
-- from_sql: 1d117f807fdfed67
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.landed_kind lk
    WHERE lk.kname = k AND lk.scope IN (
      SELECT '00000000-0000-0000-0000-000000000001'::uuid
      UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = nid AND c.kind = 5
      UNION ALL SELECT unnest(extra))
  LOOP
    IF r.frozen THEN
      RAISE EXCEPTION 'kind % is frozen in a scope this node is in: a newer setup dropped it; items stay readable, not writable', k USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN leaving;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF r.spec IS NULL AND bad IS NOT NULL THEN                       -- Kind/1: refused, word for word as before
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    -- Relation names and retired properties are write-protected even in warn mode.
    -- In warn mode only, legacy values may remain unchanged inside their old scope.
    -- Strict landing and strict edits still require all undeclared properties removed.
    -- b2_in visits every descendant before link_closure_iud adds the new paths.
    -- On entry the old body equals b, but its values are new to the destination.
    -- Existing paths and the implicit global scope are already covered.
    IF jsonb_typeof(r.spec #> '{base,reserved_fields}') = 'array' AND EXISTS (
      SELECT 1 FROM jsonb_object_keys(b) AS prop(field_name)
      WHERE (r.spec #> '{base,reserved_fields}') ? field_name
        AND (old IS NULL OR old->>'kind' IS DISTINCT FROM k
             OR b->field_name IS DISTINCT FROM old->field_name
             OR (r.scope = ANY(extra)
                 AND r.scope <> '00000000-0000-0000-0000-000000000001'::uuid
                 AND NOT EXISTS (SELECT 1 FROM public.closure c
                                 WHERE c.node = nid AND c.kind = 5 AND c.anc = r.scope)))
    ) THEN
      RAISE EXCEPTION 'kind %: cannot write a reserved property', k USING ERRCODE = '23514';
    END IF;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;
