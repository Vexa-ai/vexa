-- Putting releases in force in one call: every record of every package named, in one transaction, or nothing.
--
--   core_apply(releases, looked_at, only_try, only_these, at)
--
-- at: the place where they then hold, and at every place below it (places.sql). Everyone, when it is not said.
--
-- It looks (only_try), or writes what was looked at (looked_at: the digest of that answer), or writes if nothing but the kinds of change
-- named would happen (only_these: new, changed, gone, gains, loses, misfits). Misfits are those that would be marked, and, when anything would
-- change, those of a kind that more than a tenth of its records do not fit, the ones an erase left that nobody may mark too: `fit` counts them, so
-- a write in one call stops where a person who had read `fit` would be asked. A look writes everything and takes it back, so what the write would
-- meet, the look meets too. The answer:
--   changes      [{package, key, change}]        new, changed or gone
--                a key may stand for a record that the release does not name: one that goes, or one that others filed in a setup that waited
--   access       [{who, may, record, moves}]     who gains or loses see, change or member
--   fit          [{kind, records, misfits, why}] the records people have, against the kinds the releases describe
--   marked       [{package, record, stage, why}] the records of others that are moved one stage on, below
--   in_the_way   [{package, what, name, why}]    release/checks.sql; with anything here nothing is written
--   digest       of all this, of each text that is written and of each revision it replaces
--
-- Refused with 23514, the constraint saying which: apply_changed_since (this brain or the request is not what was looked at),
-- apply_in_the_way, apply_not_only_these. The detail is the answer.
--
-- Every write is the caller's: the same functions and triggers judge each row as when it is written alone.
SET ROLE core_owner;
SET ROLE core_owner;
-- How its records are written: release/write.sql; what it ends: release/ends.sql; its answer: release/release.sql; one release, planned and done: release/one.sql.

-- ---- The call
CREATE FUNCTION core_apply_busy() RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'another release is being looked at or put in force: nothing was written, ask again when it is done' USING ERRCODE = '55P03', CONSTRAINT = 'apply_another_runs';
END$$;

-- As whoever the place's records belong to (core_place_enter).
CREATE FUNCTION core_apply_here(releases json, looked_at text, only_try boolean, only_these text[]) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE here text := CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN '' ELSE '@' || public.core_place_now() END;
        me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; foreign_key_sent text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one call at a time at each place, a look too, before any other lock; and at the top none beside a write of core_apply_diff's of the same package.
  -- A second one is told so at once: to wait here would hold its connection for as long as the first one runs. A call at another place, above, below
  -- or beside, is not held up and is not told: whoever looks at a release at a group of their own could else keep everybody's from going in
  IF NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here)) OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(heads) e WHERE NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here || ':' || (e->>'package')))) THEN
    PERFORM public.core_apply_busy();
  END IF;
  -- a Setup that may be kept holds still from its check to the end: a right someone writes on it, or anything else linked to it, waits for this
  BEGIN
    PERFORM 1 FROM public.node n WHERE n.id IN (SELECT l.setup FROM public.landed l, jsonb_array_elements(heads) e
                                                 WHERE l.scope = public.core_place_now() AND l.name = e->>'package') FOR UPDATE NOWAIT;
  EXCEPTION WHEN lock_not_available THEN PERFORM public.core_apply_busy();   -- told at once, as the try-locks above
  END;
  every := public.core_release_one_setup(public.core_release_read(me, releases), heads);
  SELECT x.sent INTO foreign_key_sent FROM unnest(every) x WHERE (x.body->>'kind' = 'Setup' AND x.body->>'name' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR (x.body->>'kind' IN ('Installed', 'PackageRelease') AND x.body->>'package' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR EXISTS (SELECT 1 FROM public.node n, public.b2_json(n.body) b WHERE n.id = x.id AND b->>'kind' IN ('Setup', 'Installed', 'PackageRelease')   -- what stands there now
                  AND CASE b->>'kind' WHEN 'Setup' THEN b->>'name' ELSE b->>'package' END <> heads->(x.rel - 1)->>'package') LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record % is another package''s: each names the package of its release', left(foreign_key_sent, 80) USING ERRCODE = '22023'; END IF;
  SELECT array_agg(x.id ORDER BY i), array_agg(x.rel ORDER BY i) INTO made, made_in FROM unnest(every) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i);
  made := coalesce(made, '{}');
  parts := ARRAY(SELECT ROW(h.o, coalesce(y.recs, '{}'))::public.core_release_part FROM generate_series(1, jsonb_array_length(heads)) h(o)
                   LEFT JOIN (SELECT x.rel, array_agg(x ORDER BY x.o) AS recs FROM unnest(every) x GROUP BY x.rel) y ON y.rel = h.o ORDER BY h.o);
  every := NULL;
  SELECT jsonb_object_agg(e->>'package', jsonb_build_object('version', e->'version', 'ends', e->'ends', 'uses', e->'uses', 'names', public.core_release_declares(coalesce(y.release, '{}'), y.installed), 'declares', y.declares))
    INTO about FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) CROSS JOIN LATERAL (
      SELECT (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'PackageRelease'))[1] AS release, (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'Installed'))[1] AS installed,
             (SELECT coalesce(jsonb_agg(DISTINCT k), '[]') FROM unnest(parts[j.o].recs) x CROSS JOIN LATERAL (
                SELECT x.body->>'key' WHERE x.body->>'kind' = 'GlobalDeclaration'
                UNION SELECT jsonb_object_keys(x.body->'declares') WHERE x.body->>'kind' = 'Installed' AND jsonb_typeof(x.body->'declares') = 'object') d(k) WHERE k IS NOT NULL) AS declares
        FROM unnest(parts[j.o].recs) x) y;
  BEGIN
    FOR r IN SELECT o, e->>'package' AS pkg, e->>'version' AS ver, e->'uses' AS uses, nullif(e->'source', 'null') AS source FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
      recs := parts[r.o].recs;
      SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.what, c.name, c.why), '[]') INTO w FROM (
        SELECT * FROM public.core_release_needs(me, r.pkg, r.uses, recs, about, made)
        UNION SELECT * FROM public.core_release_older(me, r.pkg, r.ver, recs) WHERE cardinality(recs) > 0
        UNION SELECT 'older', r.ver, format('%s is in force in version %s', r.pkg, coalesce(i->>'version', 'none')) FROM public.core_release_body(me, 'installed:' || lower(r.pkg)) i
               WHERE cardinality(recs) = 0 AND i->>'version' <> r.ver
        UNION SELECT * FROM public.core_release_taken(me, r.pkg, recs, about) WHERE cardinality(recs) > 0
        UNION SELECT * FROM public.core_release_declared(r.pkg, recs, about)
        UNION SELECT * FROM public.core_release_never_runs(me, recs, made)
        UNION SELECT * FROM public.core_release_open(me, recs)
        UNION SELECT * FROM public.core_release_apart(recs)
        UNION SELECT * FROM public.core_release_adopts(me, r.pkg, recs)) c;
      IF cardinality(recs) = 0 THEN p := public.core_release_leaves_with(me, r.pkg, r.ver);
      ELSE
        waits := public.core_release_waiting(recs, made, made_in);
        late := late || (SELECT coalesce(jsonb_agg(x || jsonb_build_object('package', r.pkg, 'state', 'same')), '[]') FROM jsonb_array_elements(waits) x);
        recs := public.core_release_ready(me, r.pkg, r.ver, public.core_release_until_then(recs, waits));
        p := public.core_release_plan(me, r.pkg, r.ver, recs);
        w := w || coalesce((SELECT jsonb_agg(x) FROM jsonb_array_elements(p->'ways') x WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(w) y WHERE y->>'what' = 'taken' AND y->>'name' = x->>'name')), '[]');
      END IF;
      ways := ways || w || coalesce(p->'held', '[]');
      CONTINUE WHEN jsonb_array_length(p->'ways') > 0;
      changes := changes || public.core_release_changes(r.pkg, recs, p);
      access := access || public.core_release_access(me, recs, p);
      fit := fit || coalesce((SELECT jsonb_agg(jsonb_build_object('kind', f->'kind', 'records', f->'records', 'misfits', jsonb_array_length(f->'misfits'), 'why', f#>'{misfits,0,why,0}') ORDER BY f->>'kind')
                                FROM jsonb_array_elements(p->'fit') f), '[]');
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks' || coalesce(p->'passed', '[]')) WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      -- And what is filed already in a setup that comes into force, whoever may see it: which records, and which revision of each
      deeper := deeper || jsonb_build_object('filed', (SELECT jsonb_agg(DISTINCT jsonb_build_array(n.id, n.rev)) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean),
                                             'plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR (p->>'land_again')::boolean OR p ? 'leaving' OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
        PERFORM public.core_kind_locks('{1,5,110}', '{}'); locked := true;
      END IF;
      PERFORM public.core_release_do(me, r.pkg, r.ver, recs, p, r.source);
    END LOOP;
    IF jsonb_array_length(ways) = 0 AND late <> '[]' THEN                             -- both ends are there now
      access := access || public.core_release_access(me, '{}', jsonb_build_object('plan', late, 'beside', '[]'::jsonb, 'again', '[]'::jsonb, 'moved', '[]'::jsonb, 'dropped', '[]'::jsonb, 'taken', '[]'::jsonb));
      changes := changes || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', x->'package', 'key', x->'key', 'change', 'changed') ORDER BY o), '[]') FROM jsonb_array_elements(late) WITH ORDINALITY z(x, o)
                              WHERE NOT changes @> jsonb_build_array(jsonb_build_object('package', x->'package', 'key', x->'key')));
      deeper := deeper || jsonb_build_object('late', late);
      PERFORM public.core_release_link(public.core_release_adds(late));
    END IF;
    IF jsonb_array_length(ways) = 0 THEN                                              -- asked of what is there now
      FOR r IN SELECT o, e->>'package' AS pkg FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
        ways := ways || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.name, c.why), '[]')
                           FROM public.core_release_never_runs(me, parts[r.o].recs, '{}') c);
      END LOOP;
    END IF;
    answer := jsonb_build_object('changes', changes, 'access', access, 'fit', fit, 'marked', marked, 'in_the_way', ways);
    answer := answer || jsonb_build_object('digest', encode(sha256(convert_to((answer || jsonb_build_object('fit', public.core_release_uncounted(fit), 'deeper', deeper))::text, 'UTF8')), 'hex'));
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;
  EXCEPTION WHEN SQLSTATE '22023' THEN                       -- everything the look wrote is taken back
    IF looked THEN RETURN answer || '{"dry_run": true}'; END IF;
    RAISE;
  END;
  IF looked_at <> answer->>'digest' THEN
    RAISE EXCEPTION 'what would happen is not what was looked at: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since', DETAIL = answer::text;
  ELSIF jsonb_array_length(ways) > 0 THEN
    RAISE EXCEPTION 'it cannot go in: %', (SELECT string_agg(format('%s: %s', x->>'package', x->>'why'), '; ') FROM jsonb_array_elements(ways) x)
      USING ERRCODE = '23514', CONSTRAINT = 'apply_in_the_way', DETAIL = answer::text;
  ELSIF only_these IS NOT NULL THEN
    kinds := ARRAY(SELECT DISTINCT k FROM (SELECT x->>'change' FROM jsonb_array_elements(changes) x UNION SELECT x->>'moves' FROM jsonb_array_elements(access) x
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")'
                                              OR ((changes <> '[]' OR access <> '[]') AND EXISTS (SELECT 1 FROM jsonb_array_elements(fit) f WHERE (f->>'misfits')::bigint * 10 > (f->>'records')::bigint))) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

-- The one way in, whatever is put in force and wherever: at the top an operator's, at a group that of the one who made it. The same release goes in at
-- any place, unchanged. Who asked is kept beside the package, for below the top the writer is the keeper.
CREATE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL,
                           at uuid DEFAULT '00000000-0000-0000-0000-000000000001') RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE asks uuid := public.core_caller(); me uuid; answer jsonb; looked boolean := false; r record; still jsonb; let jsonb;
BEGIN
  BEGIN
    me := public.core_place_enter(at);   -- refuses who may not put anything in force here, before anyone is told to wait
    -- one at a time at a group, and one at a time for a person, however many groups they made
    IF at <> '00000000-0000-0000-0000-000000000001' AND NOT (pg_try_advisory_xact_lock(20261217, hashtext('apply@' || at)) AND pg_try_advisory_xact_lock(20261217, hashtext('apply by ' || asks)))
      THEN PERFORM public.core_apply_busy(); END IF;
    let := public.core_boxes_let(at);
    answer := public.core_apply_here(releases, looked_at, only_try, only_these);
    IF at <> '00000000-0000-0000-0000-000000000001' THEN PERFORM public.core_boxes_follow(at, let); END IF;
    SET CONSTRAINTS public.core_kind_node_filed IMMEDIATE; SET CONSTRAINTS public.core_kind_node_filed DEFERRED;     -- its records are met with their kinds here, and not after the answer
    -- what is ended does not wait for the places below that use it: they are counted
    SELECT jsonb_agg(jsonb_build_object('package', x.pkg, 'packages', x.n) ORDER BY x.pkg) INTO still
      FROM (SELECT e->>'package' AS pkg, public.core_release_used_below(e->>'package') AS n FROM json_array_elements(releases) e WHERE json_array_length(e->'records') = 0) x WHERE x.n > 0;
    IF still IS NOT NULL THEN answer := answer || jsonb_build_object('used_below', still); END IF;
    IF at <> '00000000-0000-0000-0000-000000000001' THEN                                         -- a group's automations may do less than everyone's
      SELECT jsonb_agg(jsonb_build_object('key', x.k, 'why', x.why)) INTO still
        FROM (SELECT a->'key' AS k, public.core_not_at_a_group(public.b2_json(a->>'body')) AS why FROM json_array_elements(releases) e, jsonb_array_elements((e->'records')::jsonb) a
               WHERE public.b2_json(a->>'body')->>'kind' = 'Automation') x WHERE x.why IS NOT NULL;
      IF still IS NOT NULL THEN answer := answer || jsonb_build_object('do_not_run', still); END IF;
    END IF;
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;     -- a place's first look leaves no keeper behind
  EXCEPTION WHEN SQLSTATE '22023' THEN IF NOT looked THEN RAISE; END IF;
  END;
  IF NOT only_try THEN PERFORM public.core_releases_trim(me); END IF;   -- a package's releases past its newest three keep their heads
  PERFORM set_config('core.caller', asks::text, true);
  RETURN answer;
END$$;

GRANT EXECUTE ON FUNCTION core_apply(json, text, boolean, text[], uuid) TO core_app;
