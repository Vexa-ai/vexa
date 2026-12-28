-- The write rules, in the database. The application cannot break one with plain SQL.
--
--   1  a stale edit is refused: the writer states the revision it read (SET rev = <read> + 1)
--   2  a cycle is refused, per kind (records/nesting.sql)
--   3  a node always keeps one change link with no end time, held by someone who can act; its creator gets one, written by the database
--   4  only a grant may have an end time (the CHECK on link)
--   5  facts are append-only
--   6  by, at and rev are never supplied by the writer; any write with no caller is refused
--   7  a member or in link needs the right to change both ends; who may add and end each kind of link: link_rights, below
--
-- These run with the owner's rights: behind the walls the caller cannot see every row a rule must look at, for example another
-- holder's change link on the same node.
SET ROLE core_owner;

-- ---- Editing a node
-- An edit needs the right to change the node and states the revision it expects; the database stamps who and when. `SET rev = rev + 1` is a
-- blind bump the database cannot tell from a stated revision: the API must always send the number it read.
CREATE FUNCTION node_edit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.id <> OLD.id THEN RAISE EXCEPTION 'a node''s id cannot change' USING ERRCODE = '23514'; END IF;
  IF NOT public.core_may_change(OLD.id) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), OLD.id USING ERRCODE = '42501';
  END IF;
  IF NEW.rev <> OLD.rev + 1 THEN     -- also catches an edit that states no revision (NEW.rev = OLD.rev)
    RAISE EXCEPTION 'stale edit: it expects revision %, the current one is % (an edit must SET rev = expected + 1)', NEW.rev - 1, OLD.rev
      USING ERRCODE = '23514', CONSTRAINT = 'node_rev';         -- the API answers it as stale_revision
  END IF;
  NEW.by := public.core_caller(); NEW.at := now();
  RETURN NEW;
END$$;
CREATE TRIGGER node_edit BEFORE UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_edit();

-- ---- Creating a node
-- A bounded caller acts for a limited time on what it was granted: the API sets core.bounded to an end time, as it sets core.caller.
-- Unset, nothing below changes. A bounded caller passes no right on, ends only its own links, and owns nothing it makes.
-- the bounded end time of this transaction's caller, or NULL (not bounded). An unreadable, past or more-than-3-hours-away value is
-- refused rather than ignored: a request meant to be bounded never runs unbounded.
CREATE FUNCTION core_bounded_until() RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := nullif(current_setting('core.bounded', true), ''); t timestamptz;
BEGIN
  IF v IS NULL THEN RETURN NULL; END IF;
  IF NOT pg_input_is_valid(v, 'timestamptz') THEN RAISE EXCEPTION 'core.bounded is not a time' USING ERRCODE = '42501'; END IF;
  t := v::timestamptz;
  IF t <= now() OR t > now() + interval '3 hours' THEN RAISE EXCEPTION 'core.bounded is past or over 3 hours away' USING ERRCODE = '42501'; END IF;
  RETURN t;
END$$;

-- The database adds the change link from the creator, in the same statement. A group never holds change on itself: its creator does.
-- A node made by a bounded caller is the operator's; the maker gets change until the bounded time. Its own person node is its own.
CREATE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b timestamptz := public.core_bounded_until(); bt text := current_setting('core.bounded', true); op uuid;
BEGIN
  IF public.core_caller_ended() THEN RAISE EXCEPTION 'caller % has ended: no new node', me USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.new_node', NEW.id::text, true);   -- the one node whose first change link core_laws lets in
  IF b IS NULL OR NEW.id = me THEN
    INSERT INTO public.link (src, dst, kind) VALUES (me, NEW.id, 3);
    INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, me);
    RETURN NULL;
  END IF;
  op := public.core_operator();
  IF op IS NULL OR op = me THEN RAISE EXCEPTION 'a bounded caller needs an operator other than itself' USING ERRCODE = '42501'; END IF;
  -- the two links are the operator's acts, stamped by = operator (as core_join acts as each side): the sweep never counts
  -- them as the maker's, and the laws protect them as the creator's. The caller and the mark are put back before anything else runs.
  PERFORM set_config('core.caller', op::text, true); PERFORM set_config('core.bounded', '', true);
  INSERT INTO public.link (src, dst, kind) VALUES (op, NEW.id, 3);               -- the node's first change link: the operator's, lasting
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, op);
  INSERT INTO public.link (src, dst, kind, until) VALUES (me, NEW.id, 3, b);     -- the maker's change, ending at the bounded time
  PERFORM set_config('core.caller', me::text, true); PERFORM set_config('core.bounded', bt, true);
  RETURN NULL;
END$$;
CREATE TRIGGER node_owner AFTER INSERT ON node FOR EACH ROW EXECUTE FUNCTION node_owner();

-- Whether h is the keeper of place n (packages/places.sql); of any place, with no n. Nobody signs in as a keeper, so what it may do on the place
-- itself, and its membership there, are nobody's.
CREATE FUNCTION core_keeps_place(h uuid, n uuid DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = h AND (n IS NULL OR p.id = n)); END$$;

-- The erase in progress, one row for its own transaction: while it is there the guards below let that erase delete and rewrite what it
-- takes away, and nothing else. Only core_erase_self writes it (erase/erase.sql), and deletes it before it returns; nobody else may
-- read or write it. last_change: the erase is deleting links, so a record may lose its last change right for a moment.
CREATE TABLE core_erasing (xid xid8 PRIMARY KEY, person uuid NOT NULL, last_change boolean NOT NULL);
ALTER TABLE core_erasing ENABLE ROW LEVEL SECURITY;

-- Links with an end time are free and never count. Someone who can act is an identity that has not ended and was not erased, "all",
-- or a group with at least one member (an ended group still grants). The keeper of a place can act on what it brought there, and on nothing else.
CREATE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL)
     AND NOT EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id() AND e.last_change) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND NOT public.core_keeps_place(l.src, l.dst)
            AND (l.src = public.core_all()
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id)
                              AND NOT public.core_erased(i.id)
                              AND (NOT public.core_keeps_place(i.id) OR EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = i.id)))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1 AND NOT public.core_keeps_place(m.src)))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst
        USING ERRCODE = '23514', CONSTRAINT = 'last_change';     -- the name a sweep keeps the link by (access/lost-rights.sql)
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_last_change AFTER UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_last_change();

-- ---- Adding and ending a link
-- Every link write needs a caller, and a read committed transaction: the rules take a lock and then look again, and under a frozen snapshot
-- the second look would be stale.
CREATE FUNCTION link_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'link writes run at read committed only' USING ERRCODE = '25001';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_guard BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION link_guard();

-- A link is added, made to last longer or shorter, or ended when the decision says so (access/decision.sql). The rules of the caller's class
-- speak only for a link a statement wrote (depth 1): the links the core's own triggers write are not a session's.
CREATE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); op text := 'add'; a public.core_answer; c bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_OP = 'INSERT' THEN r := NEW;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; op := 'end';
  ELSE
    IF NEW.via IS DISTINCT FROM OLD.via THEN   -- the permission a sight was given through is said once, when it is given
      RAISE EXCEPTION 'the permission a see link names is not changed' USING ERRCODE = '42501';
    END IF;
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;   -- core_app may update until alone (records/tables.sql): nothing else moved
    r := OLD; op := CASE WHEN NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until) THEN 'end' ELSE 'renew' END;
    IF op = 'renew' THEN r.until := NEW.until; END IF;          -- a renewal is judged with the end it asks (core_laws)
  END IF;
  -- Under the core's own mark (core_sweeping: a sweep, or an account's record filed by its declaration in access/joining.sql), which only
  -- the owner writes, the caller's rights are not asked: what ends, ends. What is added still keeps the laws that hold whoever asks:
  -- nothing is made public, and no group is filed.
  IF EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id()) THEN
    IF op = 'end' THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
    a := public.core_laws(op, r);
    IF a.allowed IS NULL THEN RAISE EXCEPTION 'the laws gave no answer' USING ERRCODE = '42501'; END IF;
    IF NOT a.told THEN RETURN NEW; END IF;
  ELSE
    a := public.core_decide(op, r, pg_trigger_depth() = 1, true);
  END IF;
  -- a.allowed is never NULL from the laws: they raise first (here and in core_decide); only core_rules may say «no rule speaks», a pass
  IF NOT a.allowed THEN
    IF a.told THEN RAISE EXCEPTION '%', a.reason USING ERRCODE = '42501'; END IF;
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN op = 'end' THEN 'end' ELSE 'add' END, r.src, r.kind, r.dst
      USING ERRCODE = '42501', DETAIL = CASE WHEN public.core_may_see(r.src) AND public.core_may_see(r.dst) THEN a.reason ELSE 'not there, or not yours to do' END;
  END IF;
  -- a consent lets one membership in: it is used up by the link it allowed
  IF TG_OP = 'INSERT' AND r.kind = 1 AND (NOT public.core_may_change(r.src) OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src))) THEN
    c := public.core_consent(r.src, r.dst);
    IF c IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
CREATE TRIGGER link_rights BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_rights();

-- The search's ties: a see or change grant between two records falls in one of 256 buckets, each an advisory lock under one key. A write
-- or an erase takes the buckets of the grants it adds or ends, in their order, so two of them never wait on each other in a circle.
CREATE FUNCTION core_grant_tie(s uuid, d uuid) RETURNS int LANGUAGE sql IMMUTABLE AS $$   -- no SET: inlined
  SELECT hashtext(s::text || ':' || d::text) & 255 $$;
CREATE FUNCTION core_grant_ties_lock(ties int[]) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, y.b) FROM (SELECT DISTINCT t AS b FROM unnest(ties) t WHERE t IS NOT NULL ORDER BY 1) y;
END$$;

-- The locks a write will need, all at its start and always in one order, so that no two writes wait for each other in a circle: member links
-- (7001), `in` links (7005), landings (7110), the rows of the nodes it grants on or files in, by id, and the search index's locks, by number.
--   links   the links it will add or end: [{"kind", "src", "dst", "ends": true}]. A record the write makes itself has no id yet: leave it out.
--           What a write leaves out is only locked later, in the order it comes
--   alone   7001 and 7005 are shared when every tie of their kind is one whose lower end has nothing under it (records/nesting.sql says
--           why), at most 256 of them, and nothing is ended that could end filings or rights. Should the write turn out to need one alone
--           after all, it is refused with 40001: start again with alone = true
-- 40001 may also come when another write got in between: the same answer, start again
CREATE FUNCTION core_write_locks(links jsonb, alone boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record; seen uuid[]; files boolean; moves boolean; joins boolean; nests boolean; onto boolean := false;
BEGIN
  SELECT coalesce(bool_or(x.kind = 5), false), coalesce(bool_or(x.kind = 1), false),
         coalesce(bool_or((x.kind = 5 AND x.ends) OR (x.kind IN (1, 3) AND x.ends)), false),
         coalesce(bool_or(x.kind IN (1, 5) AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = x.src AND c.kind = x.kind)), false)
           OR count(*) FILTER (WHERE x.kind = 1) > 256 OR count(*) FILTER (WHERE x.kind = 5 AND x.src IS NOT NULL) > 256,
         public.core_may_see_any(array_agg(DISTINCT x.dst) FILTER (WHERE x.kind IN (2, 3, 5) AND x.dst IS NOT NULL))
    INTO files, joins, moves, nests, seen FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint, ends boolean);
  IF joins AND (moves OR nests OR alone) THEN PERFORM pg_advisory_xact_lock(7001); PERFORM set_config('core.member', 'alone', true);
  ELSIF joins THEN PERFORM pg_advisory_xact_lock_shared(7001); PERFORM set_config('core.member', 'shared', true); END IF;
  IF moves OR (files AND (alone OR nests)) THEN PERFORM pg_advisory_xact_lock(7005); PERFORM set_config('core.filing', 'alone', true);
  ELSIF files THEN PERFORM set_config('core.filing', 'shared', true); PERFORM pg_advisory_xact_lock_shared(7005);
  ELSE
    onto := EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(dst uuid, kind smallint)   -- cgrant_keep's check, read the same way (a range: the index answers it)
                     WHERE x.kind IN (2, 3) AND EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN x.dst AND x.dst AND m.kind = 5));
    IF onto THEN PERFORM pg_advisory_xact_lock_shared(7005); END IF;
  END IF;
  -- the keys of the ties that share a lock, all now and in one order, so that two writes whose ties cross wait instead of deadlocking
  PERFORM CASE WHEN y.low THEN pg_advisory_xact_lock(y.kl, y.h) ELSE pg_advisory_xact_lock_shared(y.kl, y.h) END
     FROM (SELECT CASE x.kind WHEN 1 THEN 7001 ELSE 7005 END AS kl, hashtext(e.id::text) AS h, bool_or(e.low) AS low
             FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint, ends boolean), LATERAL (VALUES (x.src, true), (x.dst, false)) e(id, low)
            WHERE x.kind IN (1, 5) AND x.ends IS NOT TRUE AND x.src IS NOT NULL AND x.dst IS NOT NULL
              AND current_setting(CASE x.kind WHEN 1 THEN 'core.member' ELSE 'core.filing' END, true) = 'shared'
            GROUP BY 1, 2 ORDER BY 1, 2) y;
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(kind smallint) WHERE x.kind = 110) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
  -- each row as strongly as the triggers will lock it, so that none is made stronger later
  FOR l IN SELECT x.dst, bool_or(x.kind = 5 OR x.ends) AS strong, bool_and(x.kind = 5 AND x.ends IS NOT TRUE) AS filed
             FROM jsonb_to_recordset(links) x(dst uuid, kind smallint, ends boolean)
            WHERE x.kind IN (2, 3, 5) AND x.dst = ANY (seen) GROUP BY 1 ORDER BY 1 LOOP
    IF l.filed AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN CONTINUE;
    ELSIF l.strong THEN PERFORM 1 FROM public.node WHERE id = l.dst FOR NO KEY UPDATE;
    ELSE PERFORM 1 FROM public.node WHERE id = l.dst FOR SHARE; END IF;
    -- it got its first content while this write waited for its row: 7005 is needed after all, and may not be taken after a row
    IF NOT (files OR moves OR onto) AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN
      RAISE EXCEPTION 'a record this write grants on became a collection meanwhile: start again' USING ERRCODE = '40001';
    END IF;
  END LOOP;
  PERFORM public.core_grant_ties_lock(ARRAY(SELECT public.core_grant_tie(x.src, x.dst) FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint)
                                              WHERE x.kind IN (2, 3) AND x.src IS NOT NULL AND x.dst = ANY (seen)));
END$$;

-- The brain-wide ones only, for a write that names no more than its kinds of link and the nodes it grants on: 7005 alone.
CREATE FUNCTION core_kind_locks(kinds smallint[], grants uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid;
BEGIN
  IF 1 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7001); PERFORM set_config('core.member', 'alone', true); END IF;
  IF 5 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7005); PERFORM set_config('core.filing', 'alone', true);
  ELSE
    FOREACH g IN ARRAY coalesce(grants, '{}') LOOP
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN g AND g AND m.kind = 5) THEN
        PERFORM pg_advisory_xact_lock_shared(7005); EXIT;
      END IF;
    END LOOP;
  END IF;
  IF 110 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;

-- ---- Facts are append-only
-- For every role, the owner included; the application has no privilege for it either.
-- Two ways through: an erase, for its own transaction (core_erasing above), and the end of an outside event past its term
-- (events_keep_days, work/events.sql), which is a notice from a service and no knowledge.
CREATE FUNCTION fact_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_LEVEL = 'ROW' AND EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  -- An outside event past its term (work/events.sql, core_events_end): one no record names goes; one a record names as its cause is cut
  -- to its head, once, and keeps every column but its body. Nothing else is ever deleted or changed.
  IF TG_LEVEL = 'ROW' AND left(OLD.source, 7) = 'broker:' AND OLD.body->>'kind' = 'hook' AND NOT OLD.body ? 'ended'
     AND OLD.at < public.core_events_since() THEN
    IF NOT EXISTS (SELECT 1 FROM public.fact c WHERE c.body->'cause' ? 'event' AND c.body->'cause'->'event' = to_jsonb(OLD.id)) THEN
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;                  -- no record names it: it goes
    ELSIF TG_OP = 'UPDATE' AND NEW.body = public.core_event_head(OLD.body) AND to_jsonb(NEW) - 'body' = to_jsonb(OLD) - 'body' THEN
      RETURN NEW;                                                   -- a record names it: cut to its head, nothing else
    END IF;
  END IF;
  RAISE EXCEPTION 'facts are append-only' USING ERRCODE = '23514';
END$$;
CREATE TRIGGER fact_no_change BEFORE UPDATE OR DELETE ON fact FOR EACH ROW EXECUTE FUNCTION fact_append_only();
CREATE TRIGGER fact_no_truncate BEFORE TRUNCATE ON fact FOR EACH STATEMENT EXECUTE FUNCTION fact_append_only();

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_kind_locks(smallint[], uuid[]), core_write_locks(jsonb, boolean) TO core_app;
