-- Every write leaves a Fact: who and when. The database writes it, never the application, and the news of it in `change` (reading/changes.sql).
-- A Fact in the Brain's own name has the source `core`. Only the user core_facts may write one (access/guard-facts.sql), and it owns the three functions of this file
-- that do. It may read no table, so they ask what they need by functions.
SET ROLE core_owner;

-- ---- A Node is made or changed

-- Its making keeps the name it was made under; a change keeps the text before. Whose it is, who may find it and whether it is live are written elsewhere.
CREATE FUNCTION core_fact_of_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE name record;
BEGIN
  IF TG_OP = 'INSERT' THEN
    SELECT m.key, m.within INTO name FROM public.core_name_made(NEW.id) m;   -- no row: both are NULL
    INSERT INTO public.fact (node, body, source)
      VALUES (NEW.id, jsonb_strip_nulls(jsonb_build_object('op', 'node.create', 'rev', NEW.rev, 'key', name.key, 'within', name.within)), 'core');
  ELSE
    INSERT INTO public.fact (node, body, before, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev), OLD.body, 'core');
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER c_fact AFTER INSERT OR UPDATE OF body, rev ON node FOR EACH ROW EXECUTE FUNCTION core_fact_of_node();

-- ---- A link is made, gets another end, runs out, or is taken back

-- Two Facts, one on each of its Nodes, written once for all links of a statement. Both have the same number `lid`, and neither names the other Node: whoever may see
-- both can join them. A Node that is gone itself gets none, and neither does whoever is being erased: it would go at the end, one line for each Right they had.
CREATE FUNCTION core_fact_of_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT s.node, public.core_link_said('link.add', l.lid, l.kind, s.side, l.until, l.told), 'core'
        FROM (SELECT a.*, nextval('public.core_seq') AS lid FROM added a OFFSET 0) l, LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) s(node, side);
  ELSIF TG_OP = 'UPDATE' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT s.node, public.core_link_said('link.until', l.lid, l.kind, s.side, l.until, l.told), 'core'
        FROM (SELECT a.*, nextval('public.core_seq') AS lid FROM added a JOIN gone g USING (src, dst, kind)
               WHERE a.until IS DISTINCT FROM g.until OR (a.told AND NOT g.told) OFFSET 0) l, LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) s(node, side);
  ELSE
    INSERT INTO public.fact (node, body, source)
      SELECT s.node, public.core_link_said('link.remove', l.lid, l.kind, s.side, NULL, false), 'core'
        FROM (SELECT g.*, nextval('public.core_seq') AS lid FROM gone g OFFSET 0) l, LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) s(node, side)
       WHERE public.core_can_be_told(s.node);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER c_fact_i AFTER INSERT ON link REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION core_fact_of_link();
CREATE TRIGGER c_fact_u AFTER UPDATE ON link REFERENCING OLD TABLE AS gone NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION core_fact_of_link();
CREATE TRIGGER c_fact_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION core_fact_of_link();

-- What such a Fact says.
CREATE FUNCTION core_link_said(op text, lid bigint, kind smallint, side text, until timestamptz, told boolean) RETURNS jsonb LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (
    SELECT jsonb_strip_nulls(jsonb_build_object('op', op, 'lid', lid, 'kind', kind, 'side', side, 'until', until, 'lapsed', CASE WHEN told THEN true END)));
END$$;

-- A Right that is written with an end already past is told at once: its Fact says that it ran out, and the Worker (core_time_is_up in access) writes no second one. For any
-- other the Worker turns `told` to true when its time is over, and that writes the Fact.
CREATE FUNCTION core_told_at_once() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  NEW.told := coalesce(NEW.until <= now(), false);
  RETURN NEW;
END$$;
CREATE TRIGGER e_told BEFORE INSERT OR UPDATE OF until ON link FOR EACH ROW EXECUTE FUNCTION core_told_at_once();

-- ---- Anything else the Brain says in its own name

-- * Writes one, signed by who acts, and gives its id. There is no other way to do it. Each word it is called with, and what stands beside it: README.md.
CREATE FUNCTION core_add_fact(node uuid, op text, more jsonb DEFAULT '{}') RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE new_id bigint := nextval('public.fact_id_seq');   -- taken first: core_facts may write a Fact, but not read it back
BEGIN
  INSERT INTO public.fact (node, id, body, source) VALUES (core_add_fact.node, new_id, jsonb_build_object('op', op) || jsonb_strip_nulls(more), 'core');
  RETURN new_id;
END$$;

-- ---- Why a write happened

-- Every Fact written by an Automation or at a job carries what caused it: so a text is not taken for its person's own hand. Nobody else may name a cause.
CREATE FUNCTION core_add_cause() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  me    public.core_acting := public.core_said();
  cause jsonb := CASE WHEN public.core_comes_by('job') = 'yes' THEN jsonb_build_object('session', me.session) ELSE me.automation END;
BEGIN
  IF NEW.body ? 'cause' THEN RAISE EXCEPTION 'what caused a Fact is written by the Brain' USING ERRCODE = '22023'; END IF;
  IF cause IS NOT NULL THEN NEW.body := NEW.body || jsonb_build_object('cause', cause); END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER e_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION core_add_cause();

-- ---- What the user core_facts needs for this

-- * Is it there.
CREATE FUNCTION core_is_node(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_is_node.node);
END$$;

-- The same, and it is not the Node of whoever is being erased.
CREATE FUNCTION core_can_be_told(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN public.core_is_node(node) AND NOT (node = public.core_caller() AND public.core_marked('erase'));
END$$;

GRANT INSERT ON fact TO core_facts;
GRANT USAGE ON SEQUENCE fact_id_seq, core_seq TO core_facts;
-- core_name_made it gets in names.sql, which is loaded later.
GRANT EXECUTE ON FUNCTION core_caller(), core_can_be_told(uuid),
  core_link_said(text, bigint, smallint, text, timestamptz, boolean) TO core_facts;
