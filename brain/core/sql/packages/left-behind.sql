-- A Package dropped a Kind, or went, and people wrote Nodes of it: what becomes of them?
--
-- Whoever installs decides it, and the install writes it on the Package as a Fact: {"kind": "left", "kinds": {K: {"do": "stay" | "move" | "go", "to": <the Kind it
-- becomes>, "days": how long it stays once ended}}}. The install itself changes none of them: the Brain does it by itself, some at a time.
--   · only Nodes that were there at that moment are meant, and only while the Kind has not come back at that Group
--   · "go" ends what stands in that Group and in the open ones inside. What stands in a closed one is its own Keeper's: it is left, and only read from then on
--   · each gets the Fact `turned` of new-form.sql, which names the decision, and why it was left as it is, if it was
SET ROLE core_owner;

-- * Goes through at most so many Nodes, for each decision from where it got to (reading/reader-places.sql), and moves or ends them. How many it dealt with, those it was refused on
-- too; as many as `most`: there is more. A Package keeps its places by Kind: {K: {"at": <the decision>, "seq": how far, or "done": true}}.
CREATE FUNCTION core_carry_out(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record; s record; d record; v public.node; becomes jsonb; turned jsonb; why jsonb; place jsonb; after bigint; busy boolean; looked int := 0; n int := 0;
BEGIN
  PERFORM public.core_must_be('worker');
  FOR l IN SELECT * FROM public.core_left_decided() x WHERE x.act IN ('move', 'go') LOOP
    EXIT WHEN looked >= most;
    place := (SELECT p.value->l.was FROM public.core_place_of(l.package, 'upkeep') p);
    IF (place->>'at' = l.decision::text) IS NOT TRUE THEN place := jsonb_build_object('at', l.decision, 'seq', 0); END IF;
    CONTINUE WHEN place ? 'done';
    becomes := CASE WHEN l.act = 'move' THEN public.core_taker(l.at_group, l.was, l.becomes) END;
    CONTINUE WHEN l.act = 'move' AND (becomes IS NULL OR coalesce(becomes->'turn' ? 'by', false));                    -- nobody takes them now, or an Automation does it
    after := (place->>'seq')::bigint;
    SELECT x.* INTO s FROM public.core_next_stretch(l.was, after, most - looked) x;
    busy := false;
    FOR d IN SELECT * FROM public.core_left_due(l.act, l.at_group, l.was, l.package, l.decision, after, least(s.upto, l.upto)) LOOP
      SELECT x.* INTO v FROM public.node x WHERE x.id = d.node FOR NO KEY UPDATE SKIP LOCKED;
      IF NOT FOUND THEN busy := true; s.upto := d.seq - 1; EXIT; END IF;                                               -- somebody is at it: from here on the next time
      CONTINUE WHEN v.ended IS NOT NULL OR v.kind <> l.was OR public.core_dealt_with(v.id, l.package, l.decision);     -- done meanwhile
      IF becomes IS NULL THEN why := public.core_turn_or_end(v, NULL, ends => l.decision);
      ELSE
        turned := public.core_turned(becomes->>'name', public.core_json(v.body), becomes->'turn');
        why := nullif(to_jsonb(public.core_text_misses(turned, becomes, turned)), '[]');
        IF why IS NULL THEN why := public.core_turn_or_end(v, turned); END IF;
      END IF;
      PERFORM public.core_note_dealt_with(v.id, l.package, l.decision, why);
      n := n + 1;
    END LOOP;
    looked := looked + s.many;
    place := jsonb_build_object('at', l.decision) || CASE WHEN busy OR (looked >= most AND s.upto < l.upto) THEN jsonb_build_object('seq', s.upto) ELSE '{"done": true}' END;
    PERFORM public.core_save_place(l.package, 'upkeep', NULL, NULL, coalesce((SELECT p.value FROM public.core_place_of(l.package, 'upkeep') p), '{}') || jsonb_build_object(l.was, place));
    IF busy THEN RETURN least(n, most - 1); END IF;
  END LOOP;
  RETURN CASE WHEN looked >= most THEN most ELSE n END;
END$$;

-- ---- What was decided

-- The newest word for each Kind that a Package left at a Group, as an install wrote it. `upto`: its place in the order of all that is written; Nodes made after it are not meant.
CREATE FUNCTION core_left_decided() RETURNS TABLE (at_group uuid, package uuid, decision bigint, was text, act text, becomes text, upto bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.at_group, x.node, x.id, x.was, x.says->>'do', x.says->>'to', x.seq FROM (
    SELECT DISTINCT ON (p.at_group, k.key) p.at_group, f.node, f.id, k.key AS was, k.value AS says, f.seq
      FROM public.fact f JOIN public.core_installed() p ON p.id = f.node
           CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(f.body->'kinds') = 'object' THEN f.body->'kinds' END) k
     WHERE f.body->>'kind' = 'left' AND f.source LIKE 'install:%' ORDER BY p.at_group, k.key, f.id DESC) x
   WHERE NOT EXISTS (SELECT 1 FROM public.core_kinds_declared() d WHERE d.name = x.was AND d.at_group = x.at_group AND NOT d.read_only) $$;

-- The Kind in force that takes the Nodes of another over: the nearest one of that name, at the Group or around it.
CREATE FUNCTION core_taker(at_group uuid, was text, becomes text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.form FROM public.core_kinds_declared() d JOIN public.core_groups_around(ARRAY[$1]) w ON w."group" = d.at_group
   WHERE d.name = $3 AND NOT d.read_only AND d.form->'takes' ? $2 ORDER BY w.steps LIMIT 1 $$;

-- Whether what is decided at a Group about its Nodes of a Kind is about this one.
CREATE FUNCTION core_left_means(act text, at_group uuid, was text, node uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT $2 = ANY (public.core_kind_groups($3, $4, NULL, $2)) AND ($1 <> 'go' OR EXISTS (
    SELECT 1 FROM public.core_groups_around(ARRAY[public.core_stands_in($4)]) w WHERE w."group" = $2 AND w.open)) $$;

-- What waits in this stretch of a Kind, the oldest first.
CREATE FUNCTION core_left_due(act text, at_group uuid, was text, package uuid, decision bigint, after bigint, upto bigint) RETURNS TABLE (node uuid, seq bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT x.id, x.seq FROM public.node x WHERE x.kind = $3 AND x.seq > $6 AND x.seq <= $7 AND x.ended IS NULL
     AND public.core_left_means($1, $2, $3, x.id) AND NOT public.core_dealt_with(x.id, $4, $5) ORDER BY x.seq $$;

-- ---- What goes for good, asked by terms.sql

-- Of what was decided: the Nodes that go for good so many days after they ended.
CREATE FUNCTION core_left_to_go() RETURNS TABLE (kind text, decision bigint, at timestamptz, days int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, w.id, w.at, public.core_term_number(d.value->'days') FROM public.fact w JOIN public.core_installed() p ON p.id = w.node
         CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(w.body->'kinds') = 'object' THEN w.body->'kinds' END) d
   WHERE w.body->>'kind' = 'left' AND w.source LIKE 'install:%' AND d.value->>'do' = 'go' AND public.core_term_number(d.value->'days') IS NOT NULL $$;

-- What ended because its Package went or dropped its Kind, past the days that were decided then. Each end names its decision, so a later one changes nothing for it,
-- and what ended for another reason is not touched.
CREATE FUNCTION core_left_past_term(kind text, after bigint, upto bigint) RETURNS TABLE (node uuid, fact bigint, whole boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, e.id, true FROM public.core_left_to_go() d
         JOIN public.node n ON n.kind = $1 AND n.seq > $2 AND n.seq <= $3 AND n.ended > d.decision JOIN public.fact e ON e.node = n.id AND e.id = n.ended
   WHERE d.kind = $1 AND e.at < now() - make_interval(days => d.days) AND e.body->>'reason' = 'gone' AND e.body->>'because' = d.decision::text AND NOT public.core_still_needed(n.id) $$;
