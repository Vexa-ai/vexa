-- How is it written?
--
-- All in one write, signed by the Keeper who installs. What a Package brings stands in the Group where it is installed, so it stays when they go. It goes by the steps of the
-- comparison (2-compare.sql) and looks at nothing anew. Who asked for it stands on the Package. What people wrote is not touched: what is to become of it is written down
-- on the Package, and the Brain does it later. Whether they may was asked before (0-install.sql), for the whole of it: so the Brain writes by itself, and what can never be is
-- refused here too.
SET ROLE core_owner;

CREATE FUNCTION core_put_in(packs public.core_sent_package[], steps public.core_install_step[], answer jsonb, at_group uuid, who uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE began boolean;
BEGIN
  PERFORM public.core_lock_first('[{"kind": 3, "ends": true}, {"kind": 5, "ends": true}, {"kind": 110}]', true);         -- before any row is held
  began := public.core_begin_by_itself();
  PERFORM public.core_put_nodes(steps, at_group);
  PERFORM public.core_count_anew();                                -- what follows is asked for each link, and would go through whole tables by a count from before this write
  PERFORM public.core_take_links((SELECT jsonb_agg(l) FROM unnest(steps) s CROSS JOIN LATERAL jsonb_array_elements(s.loses) l WHERE l->>'kind' = '7'));   -- first, for an Automation lies in one Group at most
  PERFORM public.core_put_links((SELECT jsonb_agg(l) FROM unnest(steps) s CROSS JOIN LATERAL jsonb_array_elements(s.gets) l), at_group);
  PERFORM public.core_take_links((SELECT jsonb_agg(l) FROM unnest(steps) s CROSS JOIN LATERAL jsonb_array_elements(s.loses) l));
  PERFORM public.core_put_ends(steps);
  PERFORM public.core_save_version(p.sent, at_group) FROM unnest(packs) p WHERE p.sent ? 'nodes';
  PERFORM public.core_put_facts(packs, steps, answer, who);
  PERFORM public.core_end_by_itself(began);
END$$;

-- ---- The Nodes

-- The Package itself first, then its Kinds, each filed in it at once, so that all the rest is judged by the new form; then who can have a Right, and then what is left. A Group
-- is made closed: whoever joined an open one around it would read there what the Automations see for others.
CREATE FUNCTION core_put_nodes(steps public.core_install_step[], at_group uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s public.core_install_step; made record; counted boolean := false; setups text[] := ARRAY(SELECT x.id::text FROM unnest(steps) x WHERE x.kind = 'Setup');
BEGIN
  FOR s IN SELECT x.* FROM unnest(steps) x WHERE public.core_gets_text(x.act)
            ORDER BY array_position('{Setup,Kind,Group,Identity}'::text[], x.kind) NULLS LAST, x.place NULLS LAST, x.id LOOP
    IF NOT counted AND s.kind NOT IN ('Setup', 'Kind') THEN PERFORM public.core_count_anew(); counted := true; END IF;      -- each Node from here on asks for its Kind
    IF s.act = 'new' THEN
      SELECT * INTO made FROM public.core_make_in(s.name, s.body::text, at_group, s.kind = 'Group');
      IF NOT made.created OR made.id <> s.id THEN RAISE EXCEPTION '% was made by somebody else meanwhile', s.name USING ERRCODE = '23514', CONSTRAINT = 'changed_since'; END IF;
    ELSE
      IF s.act = 'back' THEN PERFORM public.core_unend_do(s.id, 'install', (SELECT n.ended FROM public.node n WHERE n.id = s.id)); END IF;
      IF s.body IS DISTINCT FROM s.before THEN UPDATE public.node n SET body = s.body::text, rev = s.rev + 1 WHERE n.id = s.id; END IF;    -- the wall refuses it when it is another text by now
    END IF;
    IF s.kind IN ('Setup', 'Kind') THEN
      PERFORM public.core_put_links((SELECT jsonb_agg(l) FROM jsonb_array_elements(s.gets) l WHERE l->>'kind' IN ('5', '110') AND l->>'dst' = ANY (setups)), at_group); END IF;
  END LOOP;
END$$;

-- What a version drops, and a Package that is taken out. The Package itself last.
CREATE FUNCTION core_put_ends(steps public.core_install_step[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one uuid;
BEGIN
  FOR one IN SELECT s.id FROM unnest(steps) s WHERE s.act = 'gone' ORDER BY s.kind = 'Setup', s.id LOOP
    PERFORM public.core_end_do(one, 'install');
  END LOOP;
END$$;

-- ---- The links

-- Each kind in a statement of its own, so that the walls see the one before. One that is there already is left.
CREATE FUNCTION core_put_links(links jsonb, at_group uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k smallint;
BEGIN
  FOR k IN SELECT DISTINCT (x->>'kind')::smallint FROM jsonb_array_elements(links) x ORDER BY 1 LOOP
    IF k = 5 THEN                                                          -- filed where each Group has its own, it goes into this Group's: that one has to be there
      PERFORM public.core_own_collection_in(c.id, at_group, true) FROM (SELECT DISTINCT (x->>'dst')::uuid AS id FROM jsonb_array_elements(links) x WHERE x->>'kind' = '5') c
        WHERE public.core_each_has_one(c.id);
      links := (SELECT jsonb_agg(CASE x->>'kind' WHEN '5' THEN x || jsonb_build_object('dst', coalesce(public.core_own_collection_at((x->>'dst')::uuid, at_group), (x->>'dst')::uuid)) ELSE x END)
                  FROM jsonb_array_elements(links) x);
    END IF;
    DELETE FROM public.link l USING jsonb_array_elements(links) x WHERE l.src = (x->>'src')::uuid AND l.dst = (x->>'dst')::uuid AND l.kind = k AND x->>'kind' = k::text AND l.until <= now();   -- ran out
    INSERT INTO public.link (src, dst, kind) SELECT (x->>'src')::uuid, (x->>'dst')::uuid, k FROM jsonb_array_elements(links) x
     WHERE x->>'kind' = k::text AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = (x->>'src')::uuid AND l.dst = (x->>'dst')::uuid AND l.kind = k);
  END LOOP;
END$$;

CREATE FUNCTION core_take_links(links jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.link l USING jsonb_array_elements($1) x WHERE l.src = (x->>'src')::uuid AND l.dst = (x->>'dst')::uuid AND l.kind = (x->>'kind')::smallint $$;

-- ---- What is written down

-- On the Package: who asked for this version, when anything of it moved; and what was decided about the Nodes left behind (left-behind.sql).
CREATE FUNCTION core_put_facts(packs public.core_sent_package[], steps public.core_install_step[], answer jsonb, who uuid) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    SELECT p.setup, jsonb_strip_nulls(jsonb_build_object('kind', 'asked', 'who', $4, 'version', p.version)), 'install:' || p.name FROM unnest($1) p
     WHERE EXISTS (SELECT 1 FROM unnest($2) s WHERE s.package = p.name AND (s.act <> 'kept' OR s.gets <> '[]' OR s.loses <> '[]'));
  INSERT INTO public.fact (node, body, source)
    SELECT p.setup, jsonb_build_object('kind', 'left', 'kinds', jsonb_object_agg(l->>'kind', jsonb_strip_nulls(jsonb_build_object(
             'do', l->'do', 'to', CASE l->>'do' WHEN 'move' THEN l#>'{takers,0}' END, 'days', CASE l->>'do' WHEN 'go' THEN l->'days' END)))), 'install:' || p.name
      FROM jsonb_array_elements($3->'left') l JOIN unnest($1) p ON p.name = l->>'package' WHERE l->>'do' IS NOT NULL GROUP BY p.setup, p.name $$;

-- ---- The wall

-- What a Package brought, only an install changes: the texts and the ends, what is filed in the Package, and with what else it would end (owned by); also when that was taken away,
-- for it comes back in the same Nodes.
-- What the Brain does by itself passes, and so an install does; an erase too, and what the Worker ends by a term. That such a Node does not move, and a Group of it is not
-- opened, access/rules.sql says.
CREATE FUNCTION core_only_by_install() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE what uuid; package uuid; its_name text;
BEGIN
  IF public.core_marked('erase') OR public.core_marked('sweep') THEN RETURN coalesce(NEW, OLD); END IF;
  IF TG_TABLE_NAME = 'node' THEN
    IF OLD.body = NEW.body AND public.core_caller() = public.core_worker_account() THEN RETURN NEW; END IF;
    what := OLD.id; package := public.core_package_holding(OLD.id);
  ELSE
    IF TG_OP = 'DELETE' AND (SELECT count(*) FROM public.node n WHERE n.id IN (OLD.src, OLD.dst)) < 2 THEN RETURN OLD; END IF;      -- an end of it is going away
    what := coalesce(NEW.src, OLD.src); package := CASE coalesce(NEW.kind, OLD.kind) WHEN 6 THEN public.core_package_holding(what) ELSE coalesce(NEW.dst, OLD.dst) END;
  END IF;
  SELECT i.body->>'name' INTO its_name FROM public.core_installed() i WHERE i.id = package;
  IF FOUND THEN RAISE EXCEPTION '% belongs to the Package %: it changes with the next version of that one', what, its_name USING ERRCODE = '23514', CONSTRAINT = 'only_by_install'; END IF;
  RETURN coalesce(NEW, OLD);
END$$;
CREATE TRIGGER d_only_by_install BEFORE UPDATE OF body, ended ON node FOR EACH ROW EXECUTE FUNCTION core_only_by_install();
CREATE TRIGGER d_only_by_install_i BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (5, 6)) EXECUTE FUNCTION core_only_by_install();
CREATE TRIGGER d_only_by_install_d BEFORE DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (5, 6)) EXECUTE FUNCTION core_only_by_install();

-- The Package itself and the versions of it that are kept are written by an install alone. They stand in the Group like all the rest, and the next install goes by what they
-- say: what a Package owns, and what it goes back to. Whoever may change something in the Group could else put another text in under such a name.
CREATE FUNCTION core_says_what_is_installed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE own CONSTANT text[] := '{Setup,PackageRelease}';
BEGIN
  IF public.core_marked('erase') OR public.core_marked('sweep') THEN RETURN NEW; END IF;
  IF public.core_json(NEW.body)->>'kind' = ANY (own) OR (TG_OP = 'UPDATE' AND OLD.kind = ANY (own)) THEN
    RAISE EXCEPTION 'a Package and its versions are written by core_install' USING ERRCODE = '23514', CONSTRAINT = 'only_by_install'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER d_says_what_is_installed BEFORE INSERT OR UPDATE OF body, ended ON node FOR EACH ROW EXECUTE FUNCTION core_says_what_is_installed();

-- A Package is installed at one Group, the one it stands in, and by an install alone. That is never taken back: a Package that is taken out has ended, and comes back in it.
CREATE FUNCTION core_installed_once() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF public.core_marked('sweep') AND EXISTS (SELECT 1 FROM public.node p WHERE p.id = NEW.dst AND p.kind = 'Setup' AND public.core_stands_in(p.id) = NEW.src AND p.ended IS NULL)
       AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.dst = NEW.dst AND public.core_means(i.kind) = 'package') THEN RETURN NEW; END IF;
    RAISE EXCEPTION 'a Package is installed by core_install, at one Group' USING ERRCODE = '23514', CONSTRAINT = 'only_by_install';
  END IF;
  IF TG_OP = 'DELETE' AND (public.core_marked('erase') OR (SELECT count(*) FROM public.node n WHERE n.id IN (OLD.src, OLD.dst)) < 2) THEN RETURN OLD; END IF;
  RAISE EXCEPTION 'that a Package was installed is not taken back: take the Package out, or install the next version' USING ERRCODE = '23514', CONSTRAINT = 'only_by_install';
END$$;
CREATE TRIGGER d_installed_once_i BEFORE INSERT ON link FOR EACH ROW WHEN (core_means(NEW.kind) = 'package') EXECUTE FUNCTION core_installed_once();
CREATE TRIGGER d_installed_once_s BEFORE UPDATE OF until OR DELETE ON link FOR EACH ROW WHEN (core_means(OLD.kind) = 'package') EXECUTE FUNCTION core_installed_once();
