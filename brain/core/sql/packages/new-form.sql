-- A Package changed the form of a Kind: how do the Nodes of the old form become new ones?
--
-- The Kind says itself how: {"turn": {"rename": {F: F}, "set": {F: V}, "drop": [F]}}. New Nodes follow the new form from the install on, and the Worker turns those
-- that are there, some at a time.
--   · each is changed by an edit that its owner signs, so the text before stays, and whoever has it open and saves an older one is refused
--   · one that does not fit even then is left as it is, with a Fact that says why, and is not tried again for this text of the Kind
--   · {"turn": {"by": A}}: the Automation A of the same Package does it, and nothing is turned here
--   · {"turn": {"links": {L: {"to": [K]}}}}: links of this name that came to these Nodes from Nodes of those Kinds go out from here to them from now on; "from": the other way.
--     Only what was written before a version first said so, for from then on each is written as it should be. A link keeps who made it and when
--
-- The Facts have the source `turn`: on the Node {"kind": "turned", "said": <the Kind>, "at": <its revision>, "why"?: [..]}, on the Kind
-- {"kind": "all turned", "at", "links"?: how many of them}.
SET ROLE core_owner;

-- * Goes through at most so many Nodes, each Kind from where it got to (reading/reader-places.sql), and turns those of the old form. How many it dealt with, those it left as they
-- were too; as many as `most`: there is more. Of two Workers at once each Node is taken by one.
CREATE FUNCTION core_turn_next(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k record; s record; d record; v public.node; turned jsonb; why jsonb; place jsonb; after bigint; busy boolean; looked int := 0; n int := 0;
        links bigint; since bigint;
BEGIN
  PERFORM public.core_must_be('worker');
  FOR k IN SELECT * FROM public.core_kinds_to_turn() LOOP
    EXIT WHEN looked >= most;
    place := (SELECT p.value FROM public.core_place_of(k.kind, 'upkeep') p);
    after := CASE WHEN place->>'at' = k.rev::text THEN (place->>'seq')::bigint ELSE 0 END;
    links := CASE WHEN after > 0 THEN coalesce((place->>'links')::bigint, 0) ELSE 0 END; since := public.core_links_said_since(k.kind);
    SELECT x.* INTO s FROM public.core_next_stretch(k.form->>'name', after, most - looked) x;
    busy := false;
    FOR d IN SELECT * FROM public.core_old_form_due(k.at_group, k.kind, k.form, k.rev, after, s.upto) LOOP
      SELECT x.* INTO v FROM public.node x WHERE x.id = d.node FOR NO KEY UPDATE SKIP LOCKED;
      IF NOT FOUND THEN busy := true; s.upto := d.seq - 1; EXIT; END IF;                      -- somebody is at it: from here on the next time
      turned := public.core_json(v.body);
      CONTINUE WHEN v.kind <> k.form->>'name' OR public.core_text_misses(turned, k.form, turned) = '{}' OR public.core_dealt_with(v.id, k.kind, k.rev);   -- done meanwhile
      turned := public.core_turned(v.kind, turned, k.form->'turn');
      why := to_jsonb(public.core_text_misses(turned, k.form, turned));
      IF why = '[]' THEN why := public.core_turn_or_end(v, turned); END IF;
      PERFORM public.core_note_dealt_with(v.id, k.kind, k.rev, why);
      n := n + 1;
    END LOOP;
    links := links + (SELECT count(*) FILTER (WHERE public.core_turn_link(l.src, l.kind, l.dst))
                        FROM public.core_links_to_turn(k.form->>'name', k.form#>'{turn,links}', k.at_group, after, s.upto, since) l);
    looked := looked + s.many;
    IF busy OR looked >= most THEN
      PERFORM public.core_save_place(k.kind, 'upkeep', NULL, NULL, jsonb_build_object('at', k.rev, 'seq', s.upto, 'links', links));
      IF busy THEN RETURN least(n, most - 1); END IF;
    ELSE                                                                                      -- all of them: not gone through again until the text of the Kind changes
      INSERT INTO public.fact (node, body, source) VALUES (k.kind, jsonb_strip_nulls(jsonb_build_object('kind', 'all turned', 'at', k.rev, 'links', nullif(links, 0))), 'turn');
    END IF;
  END LOOP;
  RETURN CASE WHEN looked >= most THEN most ELSE n END;
END$$;

-- ---- The text

-- A text as the Kind has it now: renamed, set where it is empty, dropped. When the new name has another value already, the old field stays, and so it does not fit.
CREATE FUNCTION core_turned(called text, body jsonb, turn jsonb) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; out jsonb := body || jsonb_build_object('kind', called);
BEGIN
  IF out IS NULL OR turn IS NULL OR turn ? 'by' THEN RETURN out; END IF;
  FOR r IN SELECT e.key, e.value FROM jsonb_each_text(coalesce(turn->'rename', '{}')) e LOOP
    IF out ? r.key AND (coalesce(out->r.value, 'null') = 'null' OR out->r.value = out->r.key) THEN out := (out || jsonb_build_object(r.value, out->r.key)) - r.key; END IF;
  END LOOP;
  FOR r IN SELECT e.key, e.value FROM jsonb_each(coalesce(turn->'set', '{}')) e LOOP
    IF coalesce(out->r.key, 'null') = 'null' THEN out := out || jsonb_build_object(r.key, r.value); END IF;
  END LOOP;
  RETURN out - ARRAY(SELECT jsonb_array_elements_text(coalesce(turn->'drop', '[]')));
END$$;

-- The text before an edit as the Kind of today has it: a field that only got a new name has not moved.
CREATE FUNCTION core_in_new_form(before jsonb, form jsonb) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF form ? 'turn' AND (before->>'kind' = form->>'name' OR form->'takes' ? (before->>'kind')) THEN RETURN public.core_turned(form->>'name', before, form->'turn'); END IF;
  RETURN before;
END$$;

-- ---- The links

-- Of this stretch of a Kind: the links that lie the other way than it says, those written before `since`. `sent`: the numbers of links that an install brings, by name.
CREATE FUNCTION core_links_to_turn(called text, links jsonb, at_group uuid, after bigint, upto bigint, since bigint, sent jsonb DEFAULT '{}') RETURNS TABLE (src uuid, kind smallint, dst uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH w AS MATERIALIZED (SELECT coalesce((SELECT o.code FROM public.core_link_names() o WHERE o.name = t.key), ($7->>t.key)::int)::smallint AS code, t.value ? 'to' AS goes_out,
                                 ARRAY(SELECT jsonb_array_elements_text(coalesce(t.value->'to', t.value->'from'))) AS kinds FROM jsonb_each($2) t),
       l AS (SELECT v.id, x.src, x.kind, x.dst, x.seq FROM w JOIN public.node v ON v.kind = $1 AND v.seq > $4 AND v.seq <= $5 JOIN public.link x ON x.dst = v.id AND x.kind = w.code
                    JOIN public.node o ON o.id = x.src AND o.kind = ANY (w.kinds) WHERE w.goes_out
             UNION ALL SELECT v.id, x.src, x.kind, x.dst, x.seq FROM w JOIN public.node v ON v.kind = $1 AND v.seq > $4 AND v.seq <= $5 JOIN public.link x ON x.src = v.id AND x.kind = w.code
                    JOIN public.node o ON o.id = x.dst AND o.kind = ANY (w.kinds) WHERE NOT w.goes_out)
  SELECT l.src, l.kind, l.dst FROM l WHERE l.seq < $6 AND $3 = ANY (public.core_kind_groups($1, l.id, NULL, $3)) $$;

-- When the text of a Kind began to say of its links what it says now, as a place in the order of all that is written.
CREATE FUNCTION core_links_said_since(kind uuid) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT max(f.seq) FROM public.node k JOIN public.fact f ON f.node = k.id AND f.source = 'core'
   WHERE k.id = $1 AND (f.body->>'op' = 'node.create' OR (f.body->>'op' = 'node.edit' AND public.core_json(f.before)#>'{turn,links}' IS DISTINCT FROM public.core_json(k.body)#>'{turn,links}')) $$;

-- One of them, as if whoever made it had made it so. Is there one that way already, that one stays. False: it was taken away meanwhile.
CREATE FUNCTION core_turn_link(from_node uuid, code smallint, to_node uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was public.link; signs uuid; by_itself boolean;
BEGIN
  SELECT x.* INTO was FROM public.link x WHERE x.src = from_node AND x.kind = code AND x.dst = to_node FOR UPDATE;
  IF NOT FOUND THEN RETURN false; END IF;
  signs := public.core_write_as(was."by"); by_itself := public.core_begin_by_itself();        -- who made it may see only the one side, or be gone
  DELETE FROM public.link x WHERE x.src = from_node AND x.kind = code AND x.dst = to_node;
  INSERT INTO public.link (src, dst, kind, by, at, seq) VALUES (to_node, from_node, code, was."by", was.at, was.seq) ON CONFLICT (src, kind, dst) DO NOTHING;
  PERFORM public.core_end_by_itself(by_itself); PERFORM public.core_write_as(signs);
  RETURN true;
END$$;

-- ---- What waits

-- The Worker dealt with this Node already: for this text of a Kind (`said`: the Kind, `number`: its revision), or for this decision (the Package, the Fact).
CREATE FUNCTION core_dealt_with(node uuid, said uuid, number bigint) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = $1 AND f.body->>'kind' = 'turned' AND f.source = 'turn' AND f.by = public.core_worker_account()
                                              AND f.body->>'said' = $2::text AND f.body->>'at' = $3::text) $$;

CREATE FUNCTION core_note_dealt_with(node uuid, said uuid, number bigint, why jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source) VALUES ($1, jsonb_strip_nulls(jsonb_build_object('kind', 'turned', 'said', $2, 'at', $3, 'why', $4)), 'turn') $$;

-- The Kinds whose Nodes are turned here, and not all of them yet.
CREATE FUNCTION core_kinds_to_turn() RETURNS TABLE (at_group uuid, kind uuid, form jsonb, rev int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.at_group, d.kind, d.form, v.rev FROM public.core_kinds_declared() d JOIN public.node v ON v.id = d.kind
   WHERE NOT d.read_only AND d.form ? 'turn' AND NOT d.form->'turn' ? 'by'
     AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.kind AND f.body->>'kind' = 'all turned' AND f.source = 'turn' AND f.body->>'at' = v.rev::text AND f.by = public.core_worker_account()) $$;

-- Of this stretch of a Kind: the Nodes that do not fit its new form and were not dealt with, the oldest first.
CREATE FUNCTION core_old_form_due(at_group uuid, kind uuid, form jsonb, rev int, after bigint, upto bigint) RETURNS TABLE (node uuid, seq bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT x.id, x.seq FROM (SELECT v.id, v.seq, public.core_json(v.body) AS body FROM public.node v WHERE v.kind = $3->>'name' AND v.seq > $5 AND v.seq <= $6 OFFSET 0) x
   WHERE public.core_text_misses(x.body, $3, x.body) <> '{}' AND $1 = ANY (public.core_kind_groups($3->>'name', x.id)) AND NOT public.core_dealt_with(x.id, $2, $4) ORDER BY x.seq $$;

-- ---- What terms.sql and left-behind.sql ask too

-- The next stretch of a Kind: its Nodes with `after` < seq <= `upto`, ended ones too. How many they are; fewer than `most`: these are the last.
CREATE FUNCTION core_next_stretch(kind text, after bigint, most int) RETURNS TABLE (upto bigint, many int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(max(s.seq), $2), count(*)::int FROM (SELECT n.seq FROM public.node n WHERE n.kind = $1 AND n.seq > $2 ORDER BY n.seq LIMIT $3) s $$;

-- What is done to one of them, held by whoever calls: it gets this text, signed by whose it is, for they may be in its Group no more; or it ends by this decision. NULL: it is done.
-- Else why it was refused: then nothing of it was written. The code alone, for the message may name what the readers of this Node do not see.
CREATE FUNCTION core_turn_or_end(one public.node, becomes jsonb, ends bigint DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); why jsonb; began boolean;
BEGIN
  BEGIN
    began := public.core_begin_by_itself();
    IF ends IS NOT NULL THEN PERFORM public.core_end_do(one.id, 'gone', ends);
    ELSE
      PERFORM public.core_write_as(one.owner);
      UPDATE public.node x SET body = becomes::text, rev = one.rev + 1 WHERE x.id = one.id;
    END IF;
    PERFORM public.core_end_by_itself(began);
  EXCEPTION WHEN insufficient_privilege OR check_violation OR unique_violation OR foreign_key_violation OR SQLSTATE 'VX004' THEN
    why := jsonb_build_array('refused: ' || SQLSTATE);
  END;
  PERFORM public.core_write_as(me);
  RETURN why;
END$$;
