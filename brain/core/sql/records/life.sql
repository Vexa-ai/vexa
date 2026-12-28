-- The head of a record: one row of node_now for each record, beside its body and its history. It says what a read needs without opening
-- the body (kind, size, when, position), whether the record is live, how often it was edited, the last day it was used, and what people
-- set on it. One trigger on node writes it, in the transaction of the write; node_end's trigger keeps the state.
-- Only the functions here and in records/life.sql read it: it has no policy and the application has no right on it.
SET ROLE core_owner;

-- kind: '' when the body names none. state: 1 live, 4 ended, since state_at.
-- checked_at, holds_until, replaced_by, pinned: set by people through the doors below; nothing in the history says them.
CREATE TABLE node_now (
  node           uuid PRIMARY KEY,
  kind           text NOT NULL DEFAULT '',
  bytes          integer NOT NULL,
  at             timestamptz NOT NULL,
  seq            bigint NOT NULL,
  state          smallint NOT NULL DEFAULT 1 CHECK (state IN (1, 4)),
  state_at       timestamptz NOT NULL DEFAULT now(),
  edits          int NOT NULL DEFAULT 0,
  used_on        date NOT NULL DEFAULT current_date,
  checked_at     timestamptz,
  holds_until    timestamptz,
  replaced_by    uuid,
  pinned         boolean NOT NULL DEFAULT false
);
CREATE INDEX node_now_kind_at ON node_now (kind, at, seq) WHERE kind <> '';
CREATE INDEX node_now_used ON node_now (kind, used_on) WHERE NOT pinned;
REVOKE ALL ON node_now FROM PUBLIC;

-- The head as reads by kind see it: kind NULL when the body names none.
CREATE VIEW record_head AS
  SELECT w.node, nullif(w.kind, '') AS kind, w.bytes, w.at, w.seq FROM public.node_now w;
REVOKE ALL ON record_head FROM PUBLIC;

CREATE FUNCTION core_kind_text(b text) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.b2_json(b)->>'kind', '') $$;

-- ---- The writer
-- Made: its head. Edited: kind, size, time, position, count and use.
CREATE FUNCTION node_now_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.node_now (node, kind, bytes, at, seq, state_at, edits, used_on)
      VALUES (NEW.id, public.core_kind_text(NEW.body), octet_length(NEW.body), NEW.at, NEW.seq, NEW.at, NEW.rev - 1, NEW.at::date);
  ELSE
    UPDATE public.node_now w SET kind = public.core_kind_text(NEW.body), bytes = octet_length(NEW.body), at = NEW.at, seq = NEW.seq,
                                 edits = NEW.rev - 1,
                                 used_on = CASE WHEN NEW.at IS DISTINCT FROM OLD.at THEN greatest(w.used_on, current_date) ELSE w.used_on END
     WHERE w.node = NEW.id;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_keep AFTER INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_now_keep();

-- A record that goes takes its head with it, in the same transaction: one pass for all the records a statement deletes.
CREATE FUNCTION node_now_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.node_now w USING gone g WHERE w.node = g.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_gone AFTER DELETE ON node REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_now_gone();

-- An end and its undo, as node_end follows them (records/ends.sql)
CREATE FUNCTION node_now_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN UPDATE public.node_now SET state = 4, state_at = NEW.at WHERE node = NEW.node;
  ELSE UPDATE public.node_now SET state = 1, state_at = now() WHERE node = OLD.node;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_end AFTER INSERT OR DELETE ON node_end FOR EACH ROW EXECUTE FUNCTION node_now_end();

-- ---- Reads
-- The present for a record's answer: the records the caller may see, and no replacement it may not see.
CREATE FUNCTION core_now_of(ids uuid[]) RETURNS TABLE (node uuid, state smallint, checked_at timestamptz, holds_until timestamptz,
  replaced_by uuid, pinned boolean) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, w.state, w.checked_at, w.holds_until, CASE WHEN public.core_may_see(w.replaced_by) THEN w.replaced_by END, w.pinned
    FROM unnest((SELECT public.core_may_see_any(ids))) AS v(id) JOIN public.node_now w ON w.node = v.id
$$;
-- The heads of these nodes, those the caller may see.
CREATE FUNCTION core_node_heads(ids uuid[]) RETURNS TABLE (node uuid, kind text, bytes integer) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, nullif(w.kind, ''), w.bytes FROM unnest((SELECT public.core_may_see_any(ids))) AS v(id) JOIN public.node_now w ON w.node = v.id $$;

-- The acts of hands on one record, read from its facts by their index when an install asks: made, edit (caused: under an
-- automation's cause) or said (a statement of any source but core). A writer is named as the facts name it: after an erase, by the
-- tombstone's id. It is written to be inlined into the question that asks it (one SELECT, invoker's rights, no SET clause, every name
-- qualified), so EXISTS stops at the first act that answers, and a count of at most k acts reads at most k of them: the bound is the
-- question's, and the answer under it is exact.
CREATE FUNCTION core_hand_acts(n uuid) RETURNS TABLE (by uuid, act text, caused boolean) LANGUAGE sql STABLE AS $$
  SELECT f.by, CASE f.body->>'op' WHEN 'node.create' THEN 'made' WHEN 'node.edit' THEN 'edit' END, f.body ? 'cause'
    FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit')
  UNION ALL
  SELECT f.by, 'said', false FROM public.fact f WHERE f.node = n AND f.source <> 'core'
$$;

-- ---- The doors: each asks the right to change the record first
CREATE FUNCTION core_may_change_or_raise(n uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF n IS NULL OR NOT public.core_may_change(n) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), n USING ERRCODE = '42501';
  END IF;
END$$;

-- Each door asks once, then writes the one row by its key.
CREATE FUNCTION core_pin(n uuid, pin boolean) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_or_raise(n); UPDATE public.node_now SET pinned = pin WHERE node = n $$;
CREATE FUNCTION core_checked(n uuid) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_or_raise(n); UPDATE public.node_now SET checked_at = now() WHERE node = n $$;
CREATE FUNCTION core_holds_until(n uuid, t timestamptz) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_or_raise(n); UPDATE public.node_now SET holds_until = t WHERE node = n $$;
-- The record that replaces n must be one the caller may see: an id is never stored where it would point at what the caller cannot read.
CREATE FUNCTION core_replaced_by(n uuid, r uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_may_change_or_raise(n);
  IF r IS NOT NULL AND (r = n OR NOT public.core_may_see(r)) THEN
    RAISE EXCEPTION 'a record is replaced by another one the caller may see' USING ERRCODE = '22023';
  END IF;
  UPDATE public.node_now SET replaced_by = r WHERE node = n;
END$$;

-- ---- A made table: rebuilt from the truth, and checked against it
-- What the records say of each one whose id lies from lo to hi (NULL: no bound). Inlined where it is asked (no SET, every name
-- qualified), so the range is read by the key.
CREATE FUNCTION core_node_now_from_records(lo uuid DEFAULT NULL, hi uuid DEFAULT NULL) RETURNS TABLE (node uuid, kind text, bytes integer, at timestamptz, seq bigint, state smallint,
  state_at timestamptz, edits int) LANGUAGE sql STABLE AS $$
  SELECT n.id, public.core_kind_text(n.body), octet_length(n.body), n.at, n.seq, CASE WHEN e.node IS NULL THEN 1 ELSE 4 END::smallint,
         coalesce(e.at, n.at), n.rev - 1
    FROM public.node n LEFT JOIN public.node_end e ON e.node = n.id
   WHERE n.id BETWEEN coalesce(lo, '00000000-0000-0000-0000-000000000000') AND coalesce(hi, 'ffffffff-ffff-ffff-ffff-ffffffffffff')
$$;
-- How many records differ: no head, a head with no record, or a head that says something else. state_at of a live record is not in
-- the history, so it is compared for an end only.
CREATE FUNCTION core_node_now_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_now_from_records() r FULL JOIN public.node_now w ON w.node = r.node
   WHERE (w.node, w.kind, w.bytes, w.at, w.seq, w.state, CASE WHEN w.state = 4 THEN w.state_at END, w.edits)
         IS DISTINCT FROM (r.node, r.kind, r.bytes, r.at, r.seq, r.state, CASE WHEN r.state = 4 THEN r.state_at END, r.edits)
$$;
-- Writes every head again from the records, 5,000 at a time in id order so that memory stays bounded; what people set on a record and its
-- day of use stay. Run by core_made_rebuild alone, with the door shut: nothing else writes meanwhile, so it takes no lock.
CREATE FUNCTION core_node_now_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE c bigint := 0; i bigint; lo uuid; hi uuid := '00000000-0000-0000-0000-000000000000';
BEGIN
  DELETE FROM public.node_now w WHERE NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = w.node);
  LOOP
    SELECT (array_agg(b.id ORDER BY b.id))[1], (array_agg(b.id ORDER BY b.id DESC))[1] INTO lo, hi
      FROM (SELECT x.id FROM public.node x WHERE x.id > hi ORDER BY x.id LIMIT 5000) b;
    EXIT WHEN hi IS NULL;
    INSERT INTO public.node_now AS w (node, kind, bytes, at, seq, state, state_at, edits, used_on)
      SELECT r.*, r.at::date FROM public.core_node_now_from_records(lo, hi) r
      ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, bytes = EXCLUDED.bytes, at = EXCLUDED.at, seq = EXCLUDED.seq,
                                       state = EXCLUDED.state, state_at = EXCLUDED.state_at, edits = EXCLUDED.edits,
                                       used_on = greatest(w.used_on, EXCLUDED.used_on);
    GET DIAGNOSTICS i = ROW_COUNT;
    c := c + i;
  END LOOP;
  RETURN c;
END$$;

-- ---- Who may call these
-- The application reads a record's present through core_now_of and its heads through core_node_heads, and changes it only through the
-- four doors.
GRANT EXECUTE ON FUNCTION core_now_of(uuid[]), core_node_heads(uuid[]), core_pin(uuid, boolean), core_checked(uuid),
  core_holds_until(uuid, timestamptz), core_replaced_by(uuid, uuid) TO core_app;

-- When a record was last used, as a day: node_now.used_on (records/life.sql). A use is a write of the record's text, a statement on it
-- by a person, a package or an automation, or its opening by id through the API. The day is kept, never who used it.
-- A write of the text keeps the day in node_now's own trigger; a statement here; openings are gathered by the API in memory and sent in
-- one call a minute (core_used). The day moves only forward, so further uses that day read one index entry and write nothing. The
-- health report counts the records nobody used for 90 days.
SET ROLE core_owner;

-- These records were used today: rows taken in id order, so two callers never wait on each other in a circle.
CREATE FUNCTION core_used_mark(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) AND w.used_on < current_date ORDER BY w.node FOR UPDATE),
       done AS (UPDATE public.node_now w SET used_on = current_date FROM due WHERE w.node = due.node RETURNING 1)
  SELECT count(*) FROM done $$;
-- The caller opened these records: only those it may see count.
CREATE FUNCTION core_used(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_used_mark(public.core_may_see_any(ids)) $$;

-- A statement that is not the core's own, a queue or erase mark, or an event from outside: its records were used today, marked once.
CREATE FUNCTION fact_used() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_used_mark(ARRAY(SELECT DISTINCT b.node FROM born b WHERE NOT public.core_source_is_work(b.source)));
  RETURN NULL;
END$$;
-- The Brain's own work is no use of a record: the core, the broker, and the sources reserved to the core (records/tables.sql
-- core_reserved_source), one list; but a person's press (sign), which is.
CREATE FUNCTION core_source_is_work(s text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(left(s, 4) = 'core' OR left(s, 7) = 'broker:'
      OR (s <> 'sign' AND EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE r.source = s)), false) $$;
CREATE TRIGGER fact_used AFTER INSERT ON fact REFERENCING NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION fact_used();

GRANT EXECUTE ON FUNCTION core_used(uuid[]) TO core_app;
