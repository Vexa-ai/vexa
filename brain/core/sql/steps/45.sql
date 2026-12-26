-- deploy/migrations/45.sql · step 44 -> 45 (core/sql/57-link-life.sql; C7): owner links (kind 6) and the cascade. Adds core_carry
-- (the queue, owner only), core_lost_rec (owned by core_rec, the `owner.lost` record), end_due_link on link and end_due_node on node_end,
-- core_end_do, core_end_cascade (the worker only), four indexes for removals, link_life_add and its check on link, and the link_add
-- wall made again (kind 6 needs change on its source; link_life_add checks the owner). Structure only: nothing is stored. Code of
-- step 40 on runs on it: nothing older calls the new functions, and a kind-6 link it writes passes the same or a narrower check.
-- Undo: none (forward-only).
-- from_sql: e87e646501a2ff40
-- compat_min: 40
SET ROLE core_owner;
-- ---- core/sql/57-link-life.sql

-- the queue that carries an end to dependents: (node, at, after), owner only (index decisions 23, 44). `after` is the cursor
-- decision 23 names; the cascade below leaves it NULL.
CREATE TABLE core_carry (
  node  uuid PRIMARY KEY,                       -- no key into node: core_erase_self drops an erased node's entry
  at    timestamptz NOT NULL DEFAULT now(),
  after uuid);
CREATE INDEX core_carry_at ON core_carry (at);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy (as queue_open).
ALTER TABLE core_carry ENABLE ROW LEVEL SECURITY; ALTER TABLE core_carry FORCE ROW LEVEL SECURITY;

-- the core's `owner.lost` record: a dependent's owner link went with its ended owner. It reads no table.
CREATE FUNCTION core_lost_rec(n uuid, owner uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (07-record.sql:47-48)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', 'owner.lost', 'owner', owner), 'core');
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_lost_rec(uuid, uuid) FROM PUBLIC;       -- core_owner's EXECUTE: granted in the hand-over below

CREATE FUNCTION end_due_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; gone boolean;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF r.kind = 7 THEN                                          -- a kind-7 link went: the node it named is checked again (decision 23)
    INSERT INTO public.core_carry (node) VALUES (r.dst) ON CONFLICT (node) DO NOTHING;
    RETURN NULL;
  END IF;
  gone := EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = r.dst);
  IF TG_OP = 'DELETE' AND gone THEN PERFORM public.core_lost_rec(r.src, r.dst); END IF;   -- the fact the cascade reads as "lost"
  IF TG_OP = 'DELETE' OR gone                                 -- an owner link left, or one was added onto an owner that has ended,
     OR EXISTS (SELECT 1 FROM public.node_end e, public.fact f                     -- or one was added from a node ended for
                 WHERE f.id = e.fact AND e.node = r.src AND f.body->>'reason' = 'owner') THEN        -- reason owner: C10's revive brings it back (Review 36)
    INSERT INTO public.core_carry (node) VALUES (r.src) ON CONFLICT (node) DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_end_due_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 6) EXECUTE FUNCTION end_due_link();
CREATE TRIGGER link_end_due_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (6, 7)) EXECUTE FUNCTION end_due_link();   -- 110 comes later

-- an end reaches the dependents: every source of a kind-6 link to the ended node is queued (step-04 3b's node_end_due)
CREATE FUNCTION end_due_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT l.src FROM public.link l WHERE l.dst = NEW.node AND l.kind = 6 ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_due AFTER INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION end_due_node();

-- the inner end (decision 34): the cascade's end record, reason and because given. The finalizer check comes with step 12.
CREATE FUNCTION core_end_do(n uuid, reason text, because bigint) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', because));
END$$;
REVOKE ALL ON FUNCTION core_end_do(uuid, text, bigint) FROM PUBLIC;   -- core code only

-- core_end_cascade(lim): at most lim queued nodes checked. A node whose owners all have an end (or whose owner links went with their
-- owners: "lost") is ended for reason `owner`, because = the latest owner end. An ended node that ended for reason `owner` and has a
-- live owner again comes back (decision 35). Returns how many queued nodes it read.
CREATE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT node FROM public.core_carry ORDER BY at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;
REVOKE ALL ON FUNCTION core_end_cascade(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_end_cascade(int) TO core_app;   -- the worker checked inside

-- for removals (SR2 M12): a node's search entries by node, and the three `by` foreign keys, each one probe
CREATE INDEX search_idx_node ON search_idx (node);
CREATE INDEX node_by ON node (by);
CREATE INDEX link_by ON link (by);
CREATE INDEX fact_by ON fact (by);

-- the hand-over, in its own transaction block, as 07-record.sql:70-84: core_owner may SET ROLE core_rec and core_rec may create,
-- for this transaction only; both are taken back before COMMIT. The migration carries these lines without BEGIN and COMMIT.
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_lost_rec(uuid, uuid) OWNER TO core_rec;
SET LOCAL ROLE core_rec;   -- the new owner grants, after the ALTER: a grant made before it would turn into core_rec's own entry
GRANT EXECUTE ON FUNCTION core_lost_rec(uuid, uuid) TO core_owner;   -- core code only: end_due_link here, core_erase_self (C11)
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
SET ROLE core_owner;   -- the file's later sections run as the owner again

-- ---- link_life_add, as in core/sql/06 (C7)
-- kind 6 `owned_by` (C7): beside link_rights, which already needs change on the source; this fires after it (name order)
CREATE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT (public.core_may_see(NEW.dst) OR EXISTS (SELECT 1 FROM public.link g
       WHERE g.src = NEW.dst AND g.dst = NEW.src AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()))) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the owner is neither seen by the caller nor a holder of see or change on the dependent',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  RETURN NEW;   -- C9 adds kind 7's check, as decision 25 sets it
END$$;
CREATE TRIGGER link_rights_life BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (6, 7)) EXECUTE FUNCTION link_life_add();

-- ---- link_add made again with C7's w_add (core/sql/08)
ALTER POLICY link_add ON link WITH CHECK ((((kind = ANY (ARRAY[1, 5])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 6) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 6])) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM public.link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (public.closure c
     JOIN public.link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))));
