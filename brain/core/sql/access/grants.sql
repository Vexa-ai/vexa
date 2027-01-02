-- Which Grants there are, and how one ends. A Grant is a person's yes that somebody acts for them at one outside service, until a day. The Broker keeps the key to
-- that service only while the Grant lives. Whether one lives is asked in every statement: sees.sql. Then what the Broker may read of one person, and at the end until when the key of a job lives.
SET ROLE core_owner;

-- Refuses, unless the caller may ask for these (core_lists). True: those of a person who can act no more are told too.
CREATE FUNCTION core_may_ask_grants(automation uuid, connection text, account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF num_nonnulls(automation, connection, account) = 0 THEN RAISE EXCEPTION 'of whom, or at which Connection' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_refuse(public.core_may_ask(CASE WHEN automation = (public.core_acting()).account AND num_nonnulls(connection, account) = 2 THEN 'grant_to_me' ELSE 'grants' END, account));
  RETURN public.core_comes_by('erase') = 'yes';
END$$;

-- * Those that live, of an Automation, at a Connection or of a person, by their ids, after the one named. active: the Broker has the key. On the day a person is erased
-- theirs are listed too, though they can act no more, so that each can be ended.
CREATE FUNCTION core_living_grants(automation uuid DEFAULT NULL, connection text DEFAULT NULL, account uuid DEFAULT NULL, after uuid DEFAULT NULL, most int DEFAULT 100)
RETURNS TABLE ("grant" uuid, account uuid, automation uuid, connection text, active boolean, until timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT g.id, g.owner, public.core_id_of_text(said->>'automation'), said->>'connection',
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = g.id AND f.body->>'kind' = 'grant' AND f.body->>'state' = 'active'), public.core_grant_end(g.id)
    FROM public.core_may_ask_grants($1, $2, $3) stopped_too, public.node g, public.core_json(g.body) said
   WHERE g.kind = 'Grant' AND g.ended IS NULL AND ($1 IS NULL OR said->>'automation' = $1::text) AND ($2 IS NULL OR said->>'connection' = $2)
     AND ($3 IS NULL OR g.owner = $3) AND ($4 IS NULL OR g.id > $4)
     AND CASE WHEN stopped_too THEN public.core_grant_stands(g.id) ELSE public.core_grant_lives(g.id) END
   ORDER BY g.id LIMIT least(greatest(coalesce($5, 100), 1), 1000) $$;

-- * Ends all that the caller gave at this Connection, NULL: at any. How many of them still lived; the second time 0, and nothing is written. One that ran out ends here too: it
-- gives nothing any more, but what is owned by it goes only when its Node ends (work/owned.sql), and one left behind would hold that for ever.
CREATE FUNCTION core_end_grants(connection text) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := (public.core_acting()).account; mine uuid[]; one uuid; said bigint; lived int := 0;
BEGIN
  IF public.core_comes_by('erase') <> 'yes' THEN PERFORM public.core_by_hand(); END IF;
  mine := ARRAY(SELECT g.id FROM public.node g WHERE g.kind = 'Grant' AND g.owner = me AND g.ended IS NULL
                   AND (core_end_grants.connection IS NULL OR public.core_json(g.body)->>'connection' = core_end_grants.connection) ORDER BY g.id);
  FOREACH one IN ARRAY mine LOOP
    PERFORM 1 FROM public.node g WHERE g.id = one AND g.ended IS NULL FOR UPDATE;            -- two at once: the second finds it over
    CONTINUE WHEN NOT FOUND;
    lived := lived + public.core_grant_stands(one)::int;
    said := public.core_add_fact(one, 'node.end', '{"reason": "revoked"}');                  -- here and not by life/ends.sql, which comes after this folder
    UPDATE public.node g SET ended = said WHERE g.id = one;
  END LOOP;
  RETURN lived;
END$$;

-- However its Node ends, the Fact `revoked` is written in that same write: the Broker looks at nothing else, and drops the key.
CREATE FUNCTION core_grant_ended() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_said_over(NEW.id) THEN
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id,
      jsonb_build_object('kind', 'grant', 'state', 'revoked', 'at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')), 'grant'); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER d_grant_ended AFTER UPDATE OF ended ON node FOR EACH ROW WHEN (OLD.ended IS NULL AND NEW.ended IS NOT NULL AND NEW.kind = 'Grant')
  EXECUTE FUNCTION core_grant_ended();

-- ---- What the Broker reads of one person
-- Their Grants, and the Connections they described themselves: it keeps a key as long as it may read the Node. A Right is only ever in a Group, so these lie in a Group of the person's
-- own where the Broker may see, and nobody else is: one for what is connected, and one for what is being tried, where the Broker's Right has a last moment.

-- * May the Broker read this Connection of the caller's for good: it is connected. Not so while a key is only being tried.
CREATE FUNCTION core_broker_reads(connection uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n CROSS JOIN LATERAL public.core_groups_for_broker(n.owner) b JOIN public.core_places(ARRAY[$1]) p ON p."group" = b.for_good
                  WHERE n.id = $1 AND public.core_is_theirs(n.id, public.core_person()) AND EXISTS (SELECT 1 FROM public.core_rights(public.core_broker_account(), ARRAY[b.for_good], lasts => 'infinity') r
                               WHERE r."right" >= public.core_right_of('see'))) $$;

-- * The owner lets the Broker read it, a Connection or a Grant: until then, or for good. By ordinary writes, so the rules are asked for each;
-- but that the Broker gets its Right there, for a guest does not see it.
CREATE FUNCTION core_let_broker_read(node uuid, until timestamptz DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_by_hand(); one constant uuid := node; last constant timestamptz := until; here uuid; began boolean;
BEGIN
  PERFORM public.core_lock_first('[{"kind": 2}]', true);
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = one AND n.kind IN ('Connection', 'Grant') AND public.core_is_theirs(n.id, me) AND n.ended IS NULL) THEN
    PERFORM public.core_refuse(NULL); END IF;
  here := (SELECT m.id FROM public.core_make_named(CASE WHEN last IS NULL THEN 'connected-group:' ELSE 'tried-group:' END || me,
                                                   jsonb_build_object('kind', 'Group', 'name', CASE WHEN last IS NULL THEN 'Connected' ELSE 'Being connected' END)::text) m);
  INSERT INTO public.link (src, dst, kind) VALUES (one, here, 7) ON CONFLICT (src, kind, dst) DO NOTHING;
  began := public.core_begin_by_itself();
  INSERT INTO public.link AS l (src, dst, kind, until) VALUES (public.core_broker_account(), here, 2, last)
    ON CONFLICT (src, kind, dst) DO UPDATE SET until = excluded.until WHERE l.until < coalesce(excluded.until, 'infinity');
  PERFORM public.core_end_by_itself(began);
  IF last IS NULL THEN PERFORM public.core_broker_reads_no_more(one, only_tried => true); END IF;
END$$;

-- * It reads this Connection no more, and drops the key. only_tried: what was connected before stays so. For the owner, and for the erase of the owner, who can act no more.
CREATE FUNCTION core_broker_reads_no_more(connection uuid, only_tried boolean DEFAULT false) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting(); began boolean;
BEGIN
  IF public.core_comes_by('erase') <> 'yes' THEN PERFORM public.core_by_hand(); END IF;
  IF NOT public.core_is_theirs(connection, me.account) THEN PERFORM public.core_refuse(NULL); END IF;
  began := public.core_begin_by_itself();
  PERFORM public.core_take_from_broker(connection, me.account, only_tried);
  PERFORM public.core_end_by_itself(began);
END$$;

CREATE FUNCTION core_take_from_broker(connection uuid, owner uuid, only_tried boolean) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.link l USING public.core_groups_for_broker($2) b
   WHERE l.src = $1 AND public.core_means(l.kind) = 'lies_in' AND (l.dst = b.tried OR l.dst = b.for_good AND NOT $3) $$;

-- However its Node ends, the Broker may read it no more from that same write on. Brought back, it is connected anew.
CREATE FUNCTION core_connection_ended() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE began constant boolean := public.core_begin_by_itself();
BEGIN
  PERFORM public.core_take_from_broker(NEW.id, NEW.owner, false), public.core_end_by_itself(began);
  RETURN NULL;
END$$;
CREATE TRIGGER d_connection_ended AFTER UPDATE OF ended ON node FOR EACH ROW WHEN (OLD.ended IS NULL AND NEW.ended IS NOT NULL AND NEW.kind = 'Connection')
  EXECUTE FUNCTION core_connection_ended();

-- * Until when the key of a job may live from now on; NULL: no longer, from this moment. Asked when the job is taken, at each sign of life and at each call by the key.
-- `follows`: all that a lasting job follows, one behind the other; empty when it does not last. `began`: when it was first taken.
-- Over is not ended: a meeting at its last stage is still there, and who follows it may finish.
CREATE FUNCTION core_job_key_until(person uuid, "grant" uuid, program uuid, follows uuid[], began timestamptz) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE silent int; longest int := public.core_number('job_longest_hours')::int; last timestamptz;
BEGIN
  IF NOT public.core_job_goes_on(person, "grant", program, follows) THEN RETURN NULL; END IF;
  silent := public.core_number(CASE WHEN cardinality(follows) > 0 THEN 'lasting_job_silent_minutes' ELSE 'agent_silent_minutes' END)::int;
  last := least(now() + make_interval(mins => silent), began + make_interval(hours => longest), public.core_grant_end("grant"));    -- least passes over what is NULL
  RETURN CASE WHEN began IS NOT NULL AND last > now() THEN last END;
END$$;
