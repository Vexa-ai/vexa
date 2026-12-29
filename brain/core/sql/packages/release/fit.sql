-- Whether the records people have fit the kinds a release describes: the `fit` of core_apply's answer (packages/release/release.sql).
SET ROLE core_owner;

-- What keeps one value from fitting its field: {required, values, max, shape, many}.
CREATE FUNCTION core_release_value(f text, v jsonb, spec jsonb) RETURNS SETOF text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE sh jsonb := spec->'shape'; e record; one jsonb;
BEGIN
  IF jsonb_typeof(sh) = 'array' AND jsonb_typeof(sh->0) = 'object' THEN one := sh->0;
  ELSIF jsonb_typeof(sh) = 'object' AND sh <> '{}' THEN
    IF jsonb_typeof(v) <> 'object' THEN RETURN NEXT f || ': an object is declared'; RETURN; END IF;
    RETURN QUERY SELECT f || '.' || s.key || ': required, missing' FROM jsonb_each(sh) s
      WHERE s.value->'required' = 'true' AND coalesce(v->s.key, 'null') IN ('null', '""', '[]');
    FOR e IN SELECT x.key, x.value, sh->x.key AS spec FROM jsonb_each(v) x LOOP
      IF e.spec IS NULL THEN RETURN NEXT f || ': undeclared ' || e.key;
      ELSIF e.value <> 'null' AND jsonb_typeof(e.spec) = 'object' THEN RETURN QUERY SELECT * FROM public.core_release_value(f || '.' || e.key, e.value, e.spec); END IF;
    END LOOP;
    RETURN;
  ELSIF spec->'many' = 'true' THEN one := spec - 'many' - 'shape' - 'required';
  END IF;
  IF one IS NOT NULL THEN
    IF jsonb_typeof(v) <> 'array' THEN RETURN NEXT f || ': a list is declared'; RETURN; END IF;
    FOR e IN SELECT x.value, x.o FROM jsonb_array_elements(v) WITH ORDINALITY x(value, o) LOOP
      RETURN QUERY SELECT * FROM public.core_release_value(format('%s[%s]', f, e.o - 1), e.value,
        CASE WHEN jsonb_typeof(sh) = 'array' THEN jsonb_build_object('shape', one) ELSE one END);
    END LOOP;
    RETURN;
  END IF;
  IF jsonb_typeof(spec->'values') = 'array' AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(spec->'values') x WHERE x = v) THEN
    RETURN NEXT format('%s: %s is not one of %s', f, v, spec->'values');
  END IF;
  IF jsonb_typeof(spec->'max') = 'number' AND jsonb_typeof(v) = 'string' AND length(v #>> '{}') > (spec->>'max')::numeric THEN
    RETURN NEXT format('%s: %s characters, at most %s', f, length(v #>> '{}'), spec->>'max');
  END IF;
END$$;

-- What keeps a body from fitting: a strict type's fields (t), and what the kind would refuse (k). Either may be NULL.
CREATE FUNCTION core_release_misses(b jsonb, t jsonb, k jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(
    SELECT f.key || ': required, missing' FROM jsonb_each(t->'fields') f WHERE f.value->'required' = 'true' AND coalesce(b->f.key, 'null') IN ('null', '""', '[]')
    UNION ALL SELECT x.key || ': not a field of ' || (t->>'name') FROM jsonb_each(b) x WHERE t IS NOT NULL AND x.key <> 'kind' AND NOT coalesce(t->'fields' ? x.key, false)
    UNION ALL SELECT w FROM jsonb_each(b) x, public.core_release_value(x.key, x.value, t->'fields'->x.key) w
               WHERE t IS NOT NULL AND x.key <> 'kind' AND x.value <> 'null' AND jsonb_typeof(t->'fields'->x.key) = 'object'
    UNION ALL SELECT w FROM unnest(CASE WHEN k IS NOT NULL THEN public.core_kind_shape(b, k, b) END) w
    UNION ALL SELECT 'field:' || x.key FROM jsonb_object_keys(b) x(key) WHERE k IS NOT NULL AND x.key NOT IN ('kind', 'shape') AND NOT coalesce(k->'fields' ? x.key, false)) $$;

-- How far a record that did not fit has come: substrate, elaborated or marked for deletion, by the newest word of an operator. NULL: it is live data.
CREATE FUNCTION core_release_stage(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'stage' FROM public.fact f WHERE f.node = n AND f.source <> 'core' AND f.body->>'kind' = 'substrate' AND public.core_place_hand(f.by)
   ORDER BY f.at DESC, f.id DESC LIMIT 1 $$;
-- The few facts that say a stage, by record: a stage is read by one probe, and the staged records are found without reading a kind whole.
CREATE INDEX fact_stage ON public.fact (node, id) WHERE body->>'kind' = 'substrate' AND source <> 'core';

-- One row for each strict type and refusing kind of the release: how many live records there are, and which do not fit. What the release writes
-- itself is not counted. The kind goes into record_head as a value: as a condition of a join it would read every record that has no head yet.
-- The records are those of core_release_ready, and what it asked is not asked again: before a setup is landed it leaves a kind refusing only when
-- core_release_waits found no record that the kind refuses, so here only the type is left to ask (shown). It does not ask that of a setup in
-- force, nor of a record written once: for those the kind is asked here.
CREATE FUNCTION core_release_fit(recs public.core_release_record[]) RETURNS TABLE (kind text, records bigint, misfits jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH d AS MATERIALIZED (
    SELECT r.body->>'name' AS kind, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Type'))->0 AS t, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Kind'))->0 AS k,
           (array_agg(r.once IS NOT TRUE) FILTER (WHERE r.body->>'kind' = 'Kind'))[1] AND NOT EXISTS (SELECT 1 FROM public.landed l
              WHERE l.setup = (SELECT s.id FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' LIMIT 1) AND l.scope = public.core_place_now()) AS shown
      FROM unnest(recs) r WHERE r.body->>'name' IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.id)   -- a type or kind with no version before has no records: none is looked up
       AND ((r.body->>'kind' = 'Type' AND r.body->'strict' = 'true') OR (r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2'))
     GROUP BY 1),
  mine AS MATERIALIZED (SELECT r.id FROM unnest(recs) r),
  x AS MATERIALIZED (SELECT d.kind, d.t, CASE WHEN d.shown THEN NULL ELSE d.k END AS k, n.id, n.body FROM d CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = d.kind OFFSET 0) h JOIN public.node n ON n.id = h.node
                      WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AND n.id NOT IN (SELECT mine.id FROM mine)
                        AND public.core_may_see(n.id) AND public.core_kind_reaches(public.core_place_now(), d.kind, n.id) OFFSET 0),
  w AS MATERIALIZED (SELECT x.kind, x.id, CASE WHEN x.t IS NOT NULL OR x.k IS NOT NULL THEN public.core_release_misses(public.b2_json(x.body), x.t, x.k) END AS why FROM x),
  m AS MATERIALIZED (   -- a stage is read only of a record that does not fit: nearly every record fits, and its facts are not read
    SELECT w.kind, w.id, w.why FROM w WHERE CASE WHEN coalesce(cardinality(w.why), 0) = 0 THEN true ELSE public.core_release_stage(w.id) IS NULL END)
  SELECT d.kind, count(m.id), coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'why', to_jsonb(m.why[1:5])) ORDER BY m.id) FILTER (WHERE cardinality(m.why) > 0), '[]')
    FROM d LEFT JOIN m ON m.kind = d.kind GROUP BY d.kind $$;

-- How many records a refusing kind would refuse, whoever may see them and ended ones too: it is put in force only when there are none.
CREATE FUNCTION core_release_waits(k jsonb) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT count(*) FROM (SELECT public.b2_json(n.body) AS b FROM public.record_head h JOIN public.node n ON n.id = h.node WHERE h.kind = k->>'name' AND public.core_kind_reaches(public.core_place_now(), k->>'name', n.id) OFFSET 0) x
   WHERE cardinality(public.core_release_misses(x.b, NULL, k)) > 0 $$;
