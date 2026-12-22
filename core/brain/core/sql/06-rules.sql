-- core/sql/06-rules.sql · the write rules, in the database. The application role cannot break one with plain SQL.
-- Proven by: A6 (81 checks) and its extension (who may add and end a link), A16 (the same on two kinds, both ends, node edit).
-- The spikes ran these as the caller. Here they run with the owner's rights, because under the walls (08) the caller cannot
-- see every row a rule must look at (for example: another holder's `change` link on the same node).
--
-- The rules:
--   1  a stale edit is refused: the writer states the revision it read (SET rev = <read> + 1)
--   2  a cycle is refused, per kind (04-closure)
--   3  a node always keeps one `change` link with no end time; its creator gets one, written by the database
--   4  no end time on a member or in link (the CHECK on link)
--   5  facts are append-only
--   6  by, at, rev are never supplied by the writer; any write with no caller is refused
--   7  a member or in link needs the right to change BOTH ends; who may end a link: below
SET ROLE core_owner;

-- every link write: a caller must be set, and the transaction must be read committed
-- (the rules take a lock and then look again; under a frozen snapshot the second look would be stale)
CREATE FUNCTION link_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'link writes run at read committed only' USING ERRCODE = '25001';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_guard BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION link_guard();

-- rule 3: a node always keeps at least one change link with no end time. Links with an end time are free and never count.
CREATE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;      -- removers of one node's change links go one at a time
    IF NOT EXISTS (SELECT 1 FROM public.link WHERE dst = OLD.dst AND kind = 3 AND until IS NULL) THEN
      RAISE EXCEPTION 'node % would be left with no change link', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_last_change AFTER UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_last_change();

-- rule 3: creating a node. The database adds the change link from its creator, in the same statement.
-- A group never holds `change` on itself: its creator does. (The group's `see` on itself is an ordinary grant its creator writes.)
CREATE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.link (src, dst, kind) VALUES (public.core_caller(), NEW.id, 3);
  RETURN NULL;
END$$;
CREATE TRIGGER node_owner AFTER INSERT ON node FOR EACH ROW EXECUTE FUNCTION node_owner();

-- rules 1 and 6: an edit needs the right to change the node and states the revision it expects; the database stamps who and when.
-- `SET rev = rev + 1` is a blind bump the database cannot tell from a stated revision: the API must always send the number it read.
CREATE FUNCTION node_edit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.id <> OLD.id THEN RAISE EXCEPTION 'a node''s id cannot change' USING ERRCODE = '23514'; END IF;
  IF NOT public.core_may_change(OLD.id) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), OLD.id USING ERRCODE = '42501';
  END IF;
  IF NEW.rev <> OLD.rev + 1 THEN     -- also catches an edit that states no revision (NEW.rev = OLD.rev)
    RAISE EXCEPTION 'stale edit: it expects revision %, the current one is % (an edit must SET rev = expected + 1)', NEW.rev - 1, OLD.rev
      USING ERRCODE = '23514', CONSTRAINT = 'node_rev';         -- the API answers it as stale_revision (C3a)
  END IF;
  NEW.by := public.core_caller(); NEW.at := now();
  RETURN NEW;
END$$;
CREATE TRIGGER node_edit BEFORE UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_edit();

-- rule 7: who may add and who may end a link.
--   member, in   add: change on BOTH ends.  end: the source itself (leaves), or change on either end.
--   see, change  add: change on the target. Making a grant last longer counts as adding it.
--                end: change on the target, or the holder giving up its own. Never the node's last lasting `change` (rule 3).
--   other kinds  add and end: change on the source.
CREATE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- Open question: any holder of `change` may end another holder's `change`, the creator's included.
      -- Current rule: allowed (except the node's last lasting one, rule 3). The creator has no standing above other editors.
      -- If the answer differs, this line is the one spot that changes.
      ok := r.src = me OR public.core_may_change(r.dst);
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
CREATE TRIGGER link_rights BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_rights();

-- kind 6 `owned_by` (C7): beside link_rights, which already needs change on the source; this fires after it (name order)
CREATE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT (public.core_may_see(NEW.dst) OR EXISTS (SELECT 1 FROM public.link g
       WHERE g.src = NEW.dst AND g.dst = NEW.src AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()))) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the owner is neither seen by the caller nor a holder of see or change on the dependent',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 7 AND NOT public.core_may_change(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -7-> %): kind 7 needs change on its target', public.core_caller(), NEW.src, NEW.dst
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_rights_life BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (6, 7)) EXECUTE FUNCTION link_life_add();

-- rule 5: facts are append-only, by trigger (for every role, the owner included) and by privilege (for the application)
CREATE FUNCTION fact_append_only() RETURNS trigger LANGUAGE plpgsql AS
$$BEGIN RAISE EXCEPTION 'facts are append-only' USING ERRCODE = '23514'; END$$;
CREATE TRIGGER fact_no_change BEFORE UPDATE OR DELETE ON fact FOR EACH ROW EXECUTE FUNCTION fact_append_only();
CREATE TRIGGER fact_no_truncate BEFORE TRUNCATE ON fact FOR EACH STATEMENT EXECUTE FUNCTION fact_append_only();
