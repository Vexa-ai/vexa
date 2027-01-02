-- That a Fact stays as it was written, whose name it carries, and who sets a Setting. Every Fact passes here before it is written. Who may add one, rules.sql says; that nobody writes in the name of another is what a
-- Fact is, and is refused as 23514.
SET ROLE core_owner;

-- ---- A Fact stays as it was written

-- For everybody, the owner of the database too. Two ways through: an erase, and a term that is over goes the same way (packages/terms.sql); and the text before a change
-- of an old version of a Package that says itself its texts are gone (packages/versions.sql), nothing else of the Fact moves.
CREATE FUNCTION core_fact_stays() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_LEVEL = 'ROW' THEN
    IF public.core_marked('erase') THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
    IF TG_OP = 'UPDATE' AND NEW.before IS NULL AND to_jsonb(NEW) - 'before' = to_jsonb(OLD) - 'before'
       AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = OLD.node AND n.kind = 'PackageRelease' AND public.core_json(n.body)->'trimmed' = 'true') THEN RETURN NEW; END IF;
  END IF;
  RAISE EXCEPTION 'a Fact stays as it was written' USING ERRCODE = '23514';
END$$;

-- * An event that an outside service sent is no knowledge: when it goes is said in work/outside-events.sql, by a trigger of its own on just these rows. Each Fact is
-- held by exactly one of the two.
CREATE FUNCTION core_outside_event(source text, body jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS
  $$
BEGIN RETURN left(source, 7) = 'broker:' AND coalesce(body->>'kind' = 'hook', false); END$$;

CREATE TRIGGER c_fact_stays BEFORE UPDATE OR DELETE ON fact FOR EACH ROW WHEN (NOT core_outside_event(OLD.source, OLD.body)) EXECUTE FUNCTION core_fact_stays();
CREATE TRIGGER c_no_truncate BEFORE TRUNCATE ON fact FOR EACH STATEMENT EXECUTE FUNCTION core_fact_stays();

-- ---- Only the Brain speaks in its own name

-- `core` is written by the user core_facts alone, which nobody connects as (create/brains-own-facts.sql). The owner of the database is refused too.
CREATE FUNCTION core_guard_own_name() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_is_brains_source(NEW.source) THEN RAISE EXCEPTION 'this source is written by the Brain alone' USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER c_core_alone BEFORE INSERT ON fact FOR EACH ROW WHEN ((NEW.source = 'core' OR left(NEW.source, 5) = 'core:') AND current_user <> 'core_facts') EXECUTE FUNCTION core_guard_own_name();

-- ---- What nobody is told

-- A link leaves a Fact on both its Nodes (nodes/facts.sql). By one that a Package named, and by «owned by» (6), whoever sees a Node may tie theirs to it, and to one that
-- everybody sees hundreds of Groups do. So where the writer may not change the far Node, and it is in a Group they are not in, its half is quiet: it is kept, so that the
-- links can be made again from their Facts (health/), but it is no news, no page lists it, and nobody is told how many there are. Not so for an install (110): there the Worker
-- follows it. What ends with its owner the Worker follows by the other half. Among people who know each other it is news: the owner hears what a colleague tied to theirs.
-- To file a Node (5) it is enough to see it, and the Collection is the writer's: so the half on a Node that they may not change is quiet for a colleague too.
CREATE FUNCTION core_keep_quiet() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_is_quiet(NEW.node, (NEW.body->>'kind')::smallint) THEN NEW.body := NEW.body || '{"quiet": true}'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER e_quiet BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'side' = CASE NEW.body->>'kind' WHEN '5' THEN 'src' ELSE 'dst' END) EXECUTE FUNCTION core_keep_quiet();

-- ---- A Fact that somebody else adds

-- It is a write, whatever the Node is: a Fact says what happened, and changes nothing of what the Node says.
-- Asked of every statement but those inside the Brain's own functions, which ask for themselves. Who may say what, rules.sql says (core_never_said).
CREATE FUNCTION core_guard_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE never text;
BEGIN
  PERFORM public.core_must(public.core_act_to_say(), NEW.node);
  never := public.core_never_said(NEW.node, NEW.source, NEW.body);
  IF never IS NOT NULL THEN RAISE EXCEPTION '%', never USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER c_guard BEFORE INSERT ON fact FOR EACH ROW WHEN (current_user <> ALL ('{core_owner,core_facts}'::name[])) EXECUTE FUNCTION core_guard_fact();

-- Is this source the name of the Connection that the Node is, or that the Grant is for. Its name is what it calls itself; one that somebody described for themselves is
-- called by its id.
CREATE FUNCTION core_is_about(node uuid, source text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(bool_or($2 IN ('broker:' || c.id, 'broker:' || (said->>CASE c.kind WHEN 'Grant' THEN 'connection' ELSE 'name' END))), false)
    FROM public.node c CROSS JOIN LATERAL public.core_json(c.body) said
   WHERE c.kind <> 'Group' AND c.id = $1 $$;

-- A source is compared without case, spaces, - and _: a person would read a look-alike as the real one.
CREATE FUNCTION core_fold(source text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT lower(regexp_replace($1, '[\s_-]', '', 'g')) $$;

-- ---- Settings

-- A Setting is a Fact on the Group or the Account where it is set, whichever function writes it, so it is asked here: who decides there. What the Brain sets by itself passes.
CREATE FUNCTION core_guard_setting() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_marked('sweep') THEN RETURN NEW; END IF;
  PERFORM public.core_must('decide', NEW.node);
  IF public.core_setting_place(NEW.node) IS DISTINCT FROM NEW.node THEN RAISE EXCEPTION 'a Setting stands at a Group or at an Account' USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER c_setting BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'setting') EXECUTE FUNCTION core_guard_setting();

-- * Those that may stand at this Group or Account, and the limits, as they hold there; at NULL or «all» every one of the whole Brain. All of them, or the one with this key.
-- Who may ask: core_lists.
CREATE FUNCTION core_settings_seen(at uuid DEFAULT NULL, only_key text DEFAULT NULL)
RETURNS TABLE (key text, value jsonb, usual jsonb, type text, "least" bigint, most bigint, says text, own_value boolean, is_limit boolean, risks text,
               set_at uuid, set_by uuid, set_when timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE asked constant uuid := coalesce(at, public.core_all_group()); brain constant boolean := public.core_comes_by('worker', 'signin') = 'yes';      -- it needs them all before it knows who came
BEGIN
  PERFORM public.core_refuse(public.core_may_ask('settings', asked), asked);
  RETURN QUERY SELECT s.* FROM public.core_settings(at, only_key) s WHERE brain OR asked = public.core_all_group() OR s.own_value OR s.is_limit;
END$$;

-- * One of them as it stands there now, before somebody asks for a change of it, and once more on the page of the yes. What could not come of a yes is refused here, so
-- nobody is asked in vain: a value that does not fit, or a Setting that the person behind the caller may not set. SQL NULL for `becomes`: it is to be taken back.
-- whom: a limit for this one in the Group `at`. value: what was set there, for them or for all; set_at NULL: nothing was, and this is what holds there all the same.
CREATE FUNCTION core_setting_before(setting text, becomes jsonb, at uuid DEFAULT NULL, whom uuid DEFAULT NULL)
RETURNS TABLE (value jsonb, usual jsonb, says text, risks text, set_at uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE asked uuid := coalesce(at, public.core_all_group()); person uuid := public.core_person();
BEGIN
  IF NOT public.core_has(person, 'decide', asked) THEN PERFORM public.core_must('decide', asked); END IF;
  PERFORM public.core_setting_may_stand(public.core_setting_of(setting, asked), becomes, asked, whom);
  RETURN QUERY SELECT CASE WHEN said.node IS NULL THEN s.value ELSE said.body->'value' END, s.usual, s.says, s.risks, said.node
                 FROM public.core_settings_seen(at, setting) s LEFT JOIN public.core_setting_on(public.core_setting_of(setting, asked), asked, whom) said ON said.body ? 'value';
  IF NOT FOUND THEN PERFORM public.core_refuse(NULL, asked); END IF;
END$$;
