-- Every node create and edit, and every link added, removed or given another end time, leaves a fact with source `core`: who and when,
-- written by the database, never by the application.
SET ROLE core_owner;

CREATE SEQUENCE link_rec_seq;      -- the pair number that joins the two halves of a link record

-- A node: one fact for its create, one for each edit. A create at a key also keeps the key, and its space for a group's key space.
-- core_node_key and core_node_space_key say the key in core.key for this transaction; any role can set a setting, so the key is kept only
-- when it derives exactly this id.
CREATE FUNCTION node_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kk jsonb := nullif(current_setting('core.key', true), '')::jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF kk IS NOT NULL AND NEW.id IS DISTINCT FROM (CASE WHEN kk ? 'space' THEN public.core_space_key_id((kk->>'space')::uuid, kk->>'key')
                                                       ELSE public.core_key_id_of(public.core_caller(), kk->>'key') END) THEN
      kk := NULL;
    END IF;
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.create', 'rev', NEW.rev)
      || CASE WHEN kk IS NULL THEN '{}'::jsonb ELSE jsonb_strip_nulls(jsonb_build_object('key', kk->>'key', 'space', kk->>'space')) END, 'core');
  ELSE
    INSERT INTO public.node_rev (node, rev, prev) VALUES (NEW.id, NEW.rev,
      CASE WHEN EXISTS (SELECT 1 FROM public.core_trimming t WHERE t.xid = pg_current_xact_id() AND t.node = NEW.id) THEN NEW.body ELSE OLD.body END);
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev), 'core');
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_rec AFTER INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_rec();

-- A link: two half-facts, one on each end. Each carries the action, the kind, which side it is, and a pair number; never the
-- other end. A see link given through a Grant names the Grant (via) on its holder's half only: the record's readers learn nothing of it. Whoever may see both ends can join the halves. (When the actor is the hidden end, `by` names it: that is the record's job.)
-- Written once per statement, for all its links: a write of many links is one write of facts. A right written with an end already past is
-- on the record as lapsed at once, and the clock writes no second one.
CREATE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT x.node, jsonb_build_object('op', 'link.remove', 'lid', l.lid, 'kind', l.kind, 'side', x.side), 'core'
        FROM (SELECT g.src, g.dst, g.kind, nextval('public.link_rec_seq') AS lid FROM gone g OFFSET 0) l,
             LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
    RETURN NULL;
  ELSIF TG_OP = 'INSERT' THEN
    INSERT INTO public.fact (node, body, source)
      SELECT x.node, jsonb_build_object('op', 'link.add', 'lid', l.lid, 'kind', l.kind, 'side', x.side)
             || CASE WHEN l.until IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('until', l.until) END
             || CASE WHEN l.kind IN (2, 3) AND l.until <= now() THEN '{"lapsed": true}'::jsonb ELSE '{}'::jsonb END
             || CASE WHEN l.via IS NOT NULL AND x.side = 'src' THEN jsonb_build_object('via', l.via) ELSE '{}'::jsonb END, 'core'
        FROM (SELECT a.src, a.dst, a.kind, a.until, a.via, nextval('public.link_rec_seq') AS lid FROM added a OFFSET 0) l,
             LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
    RETURN NULL;
  END IF;
  INSERT INTO public.fact (node, body, source)
    SELECT x.node, jsonb_build_object('op', 'link.until', 'lid', l.lid, 'kind', l.kind, 'side', x.side)
           || CASE WHEN l.until IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('until', l.until) END
           || CASE WHEN l.kind IN (2, 3) AND l.until <= now() THEN '{"lapsed": true}'::jsonb ELSE '{}'::jsonb END, 'core'
      FROM (SELECT a.src, a.dst, a.kind, a.until, nextval('public.link_rec_seq') AS lid FROM added a JOIN gone g USING (src, dst, kind)
             WHERE a.until IS DISTINCT FROM g.until OFFSET 0) l,
           LATERAL (VALUES (l.src, 'src'), (l.dst, 'dst')) x(node, side);
  RETURN NULL;
END$$;
CREATE TRIGGER link_rec_i AFTER INSERT ON link REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_rec();
CREATE TRIGGER link_rec_u AFTER UPDATE ON link REFERENCING OLD TABLE AS gone NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION link_rec();

GRANT INSERT ON fact TO core_rec;
GRANT USAGE ON SEQUENCE link_rec_seq TO core_rec;
