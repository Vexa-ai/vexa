-- What is asked when something is written that the rules rest on: a Right, a limit, a lying in a Group, a Package put on; where a Node stands, and whether a Group is closed.
-- It decides nothing. Here stands only when it is asked; which act each of these lines is, who may do it, and what can never be, rules.sql says (core_link_acts, core_acts, core_never). Of a
-- Node: a new one is make (guard.sql), another stands is move, another closed is decide. A Group that is opened, or moved and open, is asked as a gift too.
-- Two are not asked: an erase, and what the Brain does by itself after it has asked, as when two have said yes (joining.sql). What can never be is refused to the Brain too, as 23514.
SET ROLE core_owner;

-- The rules take a lock and then look again. In a transaction that sees only what was there when it began, the second look would be of no use.
CREATE FUNCTION core_guard_link_statement() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'links are written at read committed only' USING ERRCODE = '25001'; END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER c_read_committed BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION core_guard_link_statement();

CREATE FUNCTION core_guard_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l public.link; what text; never text;
BEGIN
  IF public.core_marked('erase') THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'DELETE' THEN l := OLD; what := 'end';
  ELSIF TG_OP = 'INSERT' THEN l := NEW; what := 'add';
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    l := NEW; what := CASE WHEN coalesce(NEW.until, 'infinity') < coalesce(OLD.until, 'infinity') THEN 'end' ELSE 'renew' END;      -- to make it last less is to end it
  END IF;
  IF NOT public.core_marked('sweep') THEN PERFORM public.core_refuse(public.core_may_link(l, what = 'end'), l.src, l.dst); END IF;
  never := CASE WHEN what <> 'end' THEN public.core_never(l) END;
  IF never IS NOT NULL THEN RAISE EXCEPTION '%', never USING ERRCODE = '23514'; END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
CREATE TRIGGER c_guard BEFORE INSERT OR UPDATE OF until OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION core_guard_link();

-- One has one line of Right in a Group: a new one takes the place of the old, at the end of the write, for a write may itself say which goes. What the Brain gives by itself, as when somebody
-- signs in or both have said yes, takes nothing away: where they have more by a line of their own, that one stays.
CREATE FUNCTION core_one_right() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE began boolean;
BEGIN
  IF TG_WHEN = 'BEFORE' THEN
    RETURN CASE WHEN NOT public.core_marked('sweep') OR NOT public.core_has_higher_right(NEW) THEN NEW END; END IF;
  began := public.core_begin_by_itself();
  DELETE FROM public.link l WHERE l.src = NEW.src AND l.dst = NEW.dst AND public.core_means(l.kind) = 'right' AND l.seq < NEW.seq
     AND EXISTS (SELECT 1 FROM public.link_right r WHERE r.src = NEW.src AND r.dst = NEW.dst AND r.seq = NEW.seq);
  PERFORM public.core_end_by_itself(began);
  RETURN NULL;
END$$;
CREATE TRIGGER d_one_right BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind BETWEEN 2 AND 4) EXECUTE FUNCTION core_one_right();
CREATE CONSTRAINT TRIGGER d_one_right_stays AFTER INSERT ON link DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.kind BETWEEN 2 AND 4) EXECUTE FUNCTION core_one_right();

-- Where a Node stands, and whether a Group is closed. Whoever keeps a new one is told by rules.sql (core_keeper_of_new).
CREATE FUNCTION core_guard_place() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE never text; keeper uuid; began boolean;
BEGIN
  IF public.core_marked('erase') THEN RETURN NEW; END IF;
  -- The lock: two Groups, each moved into the other at one moment, would each still find the other outside.
  IF TG_OP = 'UPDATE' AND NEW.stands IS DISTINCT FROM OLD.stands THEN PERFORM pg_advisory_xact_lock(hashtext('core_guard_place')); END IF;
  IF TG_OP = 'UPDATE' AND NOT public.core_marked('sweep') THEN
    IF NEW.stands IS DISTINCT FROM OLD.stands THEN PERFORM public.core_must('move', NEW.id, NEW.stands); never := CASE WHEN NEW.stands IS NULL THEN 'a Node stands in a Group' END; END IF;
    IF NEW.closed <> OLD.closed THEN PERFORM public.core_must('decide', NEW.id); END IF;
    IF OLD.kind = 'Group' AND NOT NEW.closed THEN PERFORM public.core_refuse(public.core_gives((public.core_acting()).account, NEW.id, 3, onward => false), NEW.id); END IF;      -- OLD: before a write NEW has no kind yet
  END IF;
  never := coalesce(never, public.core_never_there(NEW, OLD.stands));
  IF never IS NOT NULL THEN RAISE EXCEPTION '%', never USING ERRCODE = '23514'; END IF;
  IF TG_OP = 'INSERT' AND NEW.kind = 'Group' THEN
    keeper := public.core_keeper_of_new(NEW);
    IF keeper IS NOT NULL THEN
      began := public.core_begin_by_itself();
      INSERT INTO public.link (src, dst, kind) VALUES (keeper, NEW.id, 4);
      PERFORM public.core_end_by_itself(began); END IF; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER c_rules_make AFTER INSERT ON node FOR EACH ROW EXECUTE FUNCTION core_guard_place();
CREATE TRIGGER c_rules_move BEFORE UPDATE OF stands, closed ON node FOR EACH ROW WHEN (NEW.stands IS DISTINCT FROM OLD.stands OR NEW.closed <> OLD.closed) EXECUTE FUNCTION core_guard_place();

-- «One person always keeps it.» Asked at the end of a write, so that within one somebody may go first and the next be named after. Who goes: whoever leaves or is taken out, whose
-- Right gets a last day, whoever gets a limit that nobody could lift, all who kept it by a Group that loses its Right, and those around a Group that is closed to them or moved. An Account
-- or a Group that ends is asked where every end passes (life/ends.sql). A Group that nobody kept before stops nobody who goes. Which Group it is, is not told: the caller may not know that it is there.
-- The lock: of two who go at one moment each would still see the other. So the second waits until the first is gone, and then looks.
CREATE FUNCTION core_last_keeper() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE groups uuid[]; went uuid[] := '{}';      -- who kept them by what is gone now
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('core_last_keeper'));
  IF TG_OP = 'INSERT' THEN groups := ARRAY(SELECT public.core_would_keep(ARRAY[NEW.dst]));      -- a limit. Whoever still keeps that Group can lift it, and so no other is lost by it
  ELSIF TG_RELID = 'public.node'::regclass THEN groups := ARRAY[NEW.id]; went := ARRAY(SELECT public.core_keepers_of(OLD.stands));
  ELSE
    went := CASE WHEN public.core_is_person(OLD.src) THEN ARRAY[OLD.src] ELSE ARRAY(SELECT public.core_keepers_of(OLD.src)) END;
    IF went <> '{}' THEN groups := OLD.dst || ARRAY(SELECT public.core_could_keep(OLD.dst)); END IF; END IF;
  PERFORM public.core_must_stay_kept(groups, went);
  RETURN NULL;
END$$;
-- * Refuses what was just written, if it leaves one of these Groups without a Keeper, or one at stake with them that any of these people kept: went. Whoever was held back there kept it not,
-- unless somebody who keeps the Group of that limit can lift it.
CREATE FUNCTION core_must_stay_kept(groups uuid[], went uuid[] DEFAULT '{}') RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE lone constant uuid[] := ARRAY(SELECT public.core_left_without_keeper(ARRAY(SELECT public.core_at_stake(groups)))); freed uuid[];
BEGIN
  IF lone = '{}' THEN RETURN; END IF;
  freed := public.core_keeps_for_good(ARRAY(SELECT public.core_limited_near(lone)), '{}', '{}');
  PERFORM public.core_name_another(ARRAY(SELECT g FROM unnest(lone) g WHERE g = ANY (groups)
      UNION SELECT m."group" FROM unnest(went) p CROSS JOIN LATERAL public.core_at_most(ARRAY[p], lone, freed => freed) m WHERE m.at_most = 3),
    'after this a Group would have no Keeper for good: name another one first, or lift some of the limits around it');
END$$;
-- * Says that these Groups need another Keeper first. None: nothing is said.
CREATE FUNCTION core_name_another(groups uuid[], words text) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF groups <> '{}' THEN RAISE EXCEPTION '%', CASE WHEN public.core_all_group() = ANY (groups) THEN 'You alone keep this Brain. Let somebody else keep it first.' ELSE words END
    USING ERRCODE = '23514', DETAIL = 'last_keeper'; END IF;
END$$;
-- * Takes these limits away: a limit is the word of whoever keeps the place, and holds in the Groups inside too. Whoever calls it has asked first whose they are to lift.
CREATE FUNCTION core_limits_go(groups uuid[], who uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE by_itself constant boolean := public.core_begin_by_itself();
BEGIN
  DELETE FROM public.link l USING public.core_limits_in($1, $2) x WHERE l.src = x.src AND l.dst = x.dst AND l.kind = x.kind;
  PERFORM public.core_end_by_itself(by_itself);
END$$;
-- * The limits that stand in these Groups, or with somebody only theirs. One for a Package is none of them, or the Package would get in.
CREATE FUNCTION core_limits_in(groups uuid[], who uuid DEFAULT NULL) RETURNS SETOF public.link LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT l.* FROM public.link l WHERE l.dst = ANY ($1) AND ($2 IS NULL OR l.src = $2) AND l.kind BETWEEN 11 AND 13
  AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = l.src AND (n.kind = 'Group' OR public.core_kind_of_account(n.kind))); END$$;
-- * Those of these Groups in which a limit stands that whoever acts may not lift, asked before anything is written. «When a person goes, a limit goes by itself only where whoever acts could
-- have lifted it.» The person themselves may, wherever they keep the Group: it was their word, and their erase on its day is their act too.
-- most: no more than so many are looked for.
CREATE FUNCTION core_not_theirs_to_lift(person uuid, groups uuid[], most int DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF person = public.core_caller() THEN RETURN '{}'; END IF;
  RETURN ARRAY(SELECT (o.l).dst FROM (SELECT DISTINCT ON (l.dst) l FROM public.core_limits_in(groups) l ORDER BY l.dst) o WHERE public.core_may_link(o.l, true) IS DISTINCT FROM 'yes' LIMIT most);
END$$;
CREATE CONSTRAINT TRIGGER d_keeper_goes   AFTER DELETE ON link DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (OLD.kind = 4 AND OLD.until IS NULL) EXECUTE FUNCTION core_last_keeper();
CREATE CONSTRAINT TRIGGER d_keeper_until  AFTER UPDATE OF until ON link DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (OLD.kind = 4 AND OLD.until IS NULL AND NEW.until IS NOT NULL) EXECUTE FUNCTION core_last_keeper();
CREATE CONSTRAINT TRIGGER d_keeper_limited AFTER INSERT ON link DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (NEW.kind BETWEEN 11 AND 13) EXECUTE FUNCTION core_last_keeper();
CREATE CONSTRAINT TRIGGER d_keeper_closed AFTER UPDATE OF stands, closed ON node DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (NEW.kind = 'Group' AND (NEW.closed AND NOT OLD.closed OR NEW.stands IS DISTINCT FROM OLD.stands)) EXECUTE FUNCTION core_last_keeper();
