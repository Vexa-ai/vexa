-- Links that tie the life of one node to another.
--   kind 6, owned by   the source ends once every owner has ended, and comes back when a live owner returns. The worker carries this on
--                      in batches from core_carry (core_end_cascade).
--   kind 7, keeps      the target cannot be ended while the source is live: not by a person, not by the cascade.
SET ROLE core_owner;

-- The queue that carries an end to what depends on it. `after` is a cursor the cascade does not use: NULL.
CREATE TABLE core_carry (
  node  uuid PRIMARY KEY,                       -- no key into node: core_erase_self drops an erased node's entry
  at    timestamptz NOT NULL DEFAULT now(),
  after uuid);
CREATE INDEX core_carry_at ON core_carry (at);
-- Only the owner's functions read or write it: no grant, and the walls are on with no policy.
ALTER TABLE core_carry ENABLE ROW LEVEL SECURITY;
 ALTER TABLE core_carry FORCE ROW LEVEL SECURITY;

-- ---- An end reaches the nodes it owns
CREATE FUNCTION end_due_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; gone boolean;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF r.kind = 7 THEN                                          -- a kind-7 link went: the node it named is checked again
    INSERT INTO public.core_carry (node) VALUES (r.dst) ON CONFLICT (node) DO NOTHING;
    RETURN NULL;
  END IF;
  gone := EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = r.dst);
  IF TG_OP = 'DELETE' AND gone THEN PERFORM public.core_lost_rec(r.src, r.dst); END IF;   -- the fact the cascade reads as "lost"
  IF TG_OP = 'DELETE' OR gone                                 -- an owner link left, or one was added onto an owner that has ended,
     OR EXISTS (SELECT 1 FROM public.node_end e, public.fact f                     -- or one was added from a node ended for
                 WHERE f.id = e.fact AND e.node = r.src AND f.body->>'reason' = 'owner') THEN        -- reason owner: bringing its owner back brings it back
    INSERT INTO public.core_carry (node) VALUES (r.src) ON CONFLICT (node) DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_end_due_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 6) EXECUTE FUNCTION end_due_link();
CREATE TRIGGER link_end_due_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (6, 7)) EXECUTE FUNCTION end_due_link();

-- An end reaches what depends on it: every node owned by the ended one (a link of kind 6 into it) is queued.
CREATE FUNCTION end_due_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT l.src FROM public.link l WHERE l.dst = NEW.node AND l.kind = 6 ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_due AFTER INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION end_due_node();

-- When entries leave node_end (an undo, an erase), the nodes each one owned are queued; the cascade below brings back each one that ended
-- because its owner did, and so on down the owner links.
CREATE FUNCTION node_end_back() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT DISTINCT l.src FROM gone g, public.link l WHERE l.dst = g.node AND l.kind = 6
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_back AFTER DELETE ON node_end REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_end_back();

-- The core's `owner.lost` record: a node's owner link went with its ended owner. It reads no table.
CREATE FUNCTION core_lost_rec(n uuid, owner uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (records/history.sql)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', 'owner.lost', 'owner', owner), 'core');
  RETURN r;
END$$;

-- One end inside the cascade: its record, with the reason and the end that caused it.
CREATE FUNCTION core_end_do(n uuid, reason text, because bigint) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', because));
END$$;

-- Reads at most lim queued nodes and returns how many it read.
--   a node whose owners have all ended, or whose owner links went with their owners, is ended: reason `owner`, because = the latest end
--   a node ended for that reason that has a live owner again comes back
--   a kept node stays queued until its kind-7 link goes
--   a setup landed on "all" stays queued: only an operator ends one (packages/declarations.sql)
CREATE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken
                 AND public.b2_landed_all(c.node) IS NULL                  -- nor the setup "all"'s landing names: the operator's act
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend: one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry, whose AFTER DELETE queues its own dependents
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;

-- ---- A kept node is not ended
-- The live sources that keep n: the source of a kind-7 link onto n that has no end. A landing does not keep: anyone who may see a
-- setup may land it on a scope of their own, and would stop its creator from ending it.
CREATE FUNCTION core_restricted(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT l.src), '{}') FROM public.link l
   WHERE l.dst = n AND l.kind = 7 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;

-- The refusal names only the sources the caller may see, in words that are the same whether hidden ones exist or not.
CREATE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: "all" and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    RAISE EXCEPTION 'node % is kept by a live source; the ones you may see: %; end those links first',
      NEW.node, coalesce(public.core_may_see_any(h), '{}') USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER node_end_restrict BEFORE INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION node_end_restrict();

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_end_cascade(int) TO core_app;
