-- The guard of a Node: every write of one passes here first, whoever writes: a statement of the API, or a function of the Brain. Whether they may, rules.sql
-- says; what a Node is stands here, and is refused as 23514. Links, and where a Node stands: guard-rights.sql. Facts: guard-facts.sql.
-- A new one gets its owner, and the Group it stands in. An edit names the version it read.
-- by, at and rev are never the writer's to say. Two writes pass unasked: an erase, and what the Brain does by itself. Both say so by a note that no login can make
-- (nodes/marks.sql).
SET ROLE core_owner;

-- ---- A Node is made

-- Whose it is: the person's behind the caller, whatever the statement says. An Account is its own, and writes itself.
-- Where it stands: in the Group in whose names it is made, else in the one of the Collection it is made into (`beside`: only the Brain's own functions say it), else in the closed one
-- that this person, or by a Grant the one who gave it, has for themselves. A name and a Collection of two Groups do not go together. Whoever has none of these, as an
-- Automation that acts for nobody, names a Group. What the Brain makes by itself stands where the statement says.
CREATE FUNCTION core_guard_new() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  me public.core_acting := public.core_acting(); person uuid := public.core_person(); own uuid := public.core_group_of_their_own(public.core_done_for());
  called text := public.core_json(NEW.body)->>'kind'; in_names_of uuid := (SELECT m.within FROM public.core_name_made(NEW.id) m);
  beside uuid := public.core_to_stand_in(NEW); place uuid; never text;
BEGIN
  IF NEW.id = me.account OR public.core_marked('sweep') THEN NEW.owner := me.account; RETURN NEW; END IF;
  place := CASE WHEN in_names_of IS NULL OR in_names_of IN (me.account, person) THEN coalesce(beside, own) ELSE in_names_of END;
  NEW.owner := person; NEW.stands := place;
  IF public.core_comes_by('asks') = 'yes' AND beside IS NULL AND public.core_is_question(NEW.id, NEW.body, me.account) THEN RETURN NEW; END IF;      -- this key changes nothing else
  PERFORM public.core_refuse(public.core_may_make(called, place), nullif(place, own), nullif(beside, own));                     -- that one's own Group is there, everybody knows
  never := CASE WHEN called = 'Waiting'                   THEN 'what waits for a yes is kept by the way in called asks'
                WHEN public.core_kind_of_account(called)  THEN 'an Account is made by the Brain alone'
                WHEN beside <> place                      THEN 'its name is one of this Group, and the Collection it goes into stands in another' END;
  IF never IS NOT NULL THEN RAISE EXCEPTION '%', never USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER c_new BEFORE INSERT ON node FOR EACH ROW EXECUTE FUNCTION core_guard_new();

-- The one Node that the way in called asks may make: what waits for this person's yes, under the name of its request in their own names, so that it is kept once.
CREATE FUNCTION core_is_question(node uuid, body text, person uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(said->>'kind' = 'Waiting' AND $1 = coalesce(public.core_node_at(name, $3), public.core_id_of_key($3, name)), false)
    FROM public.core_json($2) said CROSS JOIN LATERAL (SELECT 'yes:' || (said->>'request') AS name) its $$;

-- ---- A Node is changed

-- An edit says which version it read: SET rev = <that one> + 1. So nobody writes over what they have not seen. Whose a Node is, who may find it and whether it
-- lives are no edit: functions of the Brain write those.
-- What somebody said yes to stays as it was written, and nothing becomes an Account or a Group.
-- Whoever takes the mark away that something stays inside (inside_only), lets it out.
CREATE FUNCTION core_guard_edit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me public.core_acting := public.core_acting(); becomes constant text := coalesce(public.core_json(NEW.body)->>'kind', ''); never text;
BEGIN
  IF NEW.id <> OLD.id THEN RAISE EXCEPTION 'the id of a Node cannot change' USING ERRCODE = '23514'; END IF;
  IF public.core_marked('erase') AND ((NEW.body, NEW.rev) = (OLD.body, OLD.rev)                 -- it puts another name under a text that stays,
                                      OR OLD.id = me.account) THEN RETURN NEW; END IF;          -- and empties what the person wrote of themselves
  IF NOT public.core_marked('sweep') THEN
    PERFORM public.core_must(public.core_act_for(OLD.kind), OLD.id);
    IF becomes <> OLD.kind THEN PERFORM public.core_must(public.core_act_for(becomes), OLD.id); END IF;
    IF OLD.inside_only AND NOT NEW.inside_only THEN PERFORM public.core_must('show', OLD.id); END IF;
    never := CASE
      WHEN OLD.kind IN ('Grant', 'Waiting')   THEN 'what a person says yes to is not written anew: ask for another'
      WHEN OLD.kind = 'Program'               THEN 'what a program is called it says itself, where it is let in'
      WHEN OLD.kind <> becomes AND (public.core_kind_of_account(OLD.kind) OR public.core_kind_of_account(becomes) OR 'Group' IN (OLD.kind, becomes) OR becomes IN ('Grant', 'Waiting'))
                                              THEN 'an Account or a Group stays one, and nothing becomes one' END;
    IF never IS NOT NULL THEN RAISE EXCEPTION '%', never USING ERRCODE = '23514'; END IF;
  END IF;
  IF NEW.rev <> OLD.rev + 1 THEN
    RAISE EXCEPTION 'it was changed meanwhile: read it again' USING ERRCODE = '23514', CONSTRAINT = 'node_rev', DETAIL = jsonb_build_object('rev', OLD.rev)::text; END IF;
  NEW."by" := me.account; NEW.at := now();
  RETURN NEW;
END$$;
CREATE TRIGGER c_edit BEFORE UPDATE OF id, body, inside_only, rev, by, at, seq ON node FOR EACH ROW EXECUTE FUNCTION core_guard_edit();
