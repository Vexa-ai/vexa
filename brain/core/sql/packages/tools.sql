-- Which declared tools a caller is offered, and whether an operator wrote them.
-- A tool is offered while its setup is landed on the caller's side (the caller, its groups, "all") as the current version under its name,
-- and neither the tool nor its setup has ended. A setup an operator wrote is offered without a landing, until a landing of the same name at
-- the same or a newer version supersedes it. A tool counts as the operator's when a member of the operator's group wrote its current
-- revision, never under an automation's cause.
SET ROLE core_owner;

-- Each tool the caller may see, with its setup, both ends judged in one core_access call. It starts from the tools, goes to the setups and
-- collections that hold one, and keeps those landed on the caller's side and the operator's own: what else a brain holds costs nothing here.
-- A brain keeps every version of a setup, so the two lists are long. They are made first, as arrays, and compared as sets: inside the query a
-- plan only guesses how long they are, and may then compare them row by row. The heads are read once: a record without a head whose text the
-- kind index cannot read is read once, not for each id.
CREATE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; tools uuid[]; hold uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the tools, and of the setups and collections those that hold one
  SELECT array_agg(h.node) FILTER (WHERE h.kind = 'Tool'), array_agg(h.node) FILTER (WHERE h.kind <> 'Tool') INTO tools, hold
    FROM public.record_head h WHERE h.kind IN ('Setup', 'Collection', 'Tool');
  hold := ARRAY(SELECT f.dst FROM unnest(tools) t(id), LATERAL (SELECT l.dst FROM public.link l WHERE l.src = t.id AND l.kind = 5 OFFSET 0) f
                INTERSECT SELECT unnest(hold));
  RETURN QUERY
    WITH lg AS MATERIALIZED (                                                                  -- landed on the caller's side: the current version only
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),
    s AS MATERIALIZED (
      (SELECT lg.dst AS sid FROM lg INTERSECT SELECT unnest(hold))
      UNION
      SELECT o.id FROM (SELECT n.id, public.b2_json(n.body) AS j FROM unnest(hold) u(id) JOIN public.node n ON n.id = u.id   -- an operator's, unless superseded on the caller's side
                         WHERE n.by = ANY (ops) OFFSET 0) o
       WHERE NOT EXISTS (
                SELECT 1 FROM public.landed d
                 WHERE d.scope = ANY (g) AND d.setup <> o.id AND d.name = o.j->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(o.j->'version') = 'number' THEN (o.j->>'version')::numeric ELSE 0 END
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops))))),   -- or a Setup the operator wrote
    k AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, sn.id AS sid, sn.by AS sby
        FROM s JOIN public.node sn ON sn.id = s.sid JOIN public.link l ON l.dst = s.sid AND l.kind = 5
             JOIN public.node t ON t.id = l.src
       WHERE (l.src IN (SELECT unnest(tools))) IS TRUE   -- IS TRUE: looked up in a hash of the tools, never a join
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)                  -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = sn.id)),               -- ended: its Setup or Collection
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT lg.seq FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a) ORDER BY lg.seq LIMIT 1),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- The tools of setups landed on the caller, a group it is in, or "all", whether or not the caller may read the setup itself.
CREATE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid)),
  ls AS MATERIALIZED (   -- the setups in force on the caller, its groups and "all", the current version on each scope only; none once it has ended
    SELECT g.dst AS sid, min(g.seq) AS seq FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst
     WHERE g.kind = 110 AND g.src = ANY (public.core_groups()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g.dst)
     GROUP BY g.dst),
  k AS MATERIALIZED (   -- their tools, from the heads of kind Tool: a setup may hold very many records that are no tool
    SELECT h.node AS tid, f.dst AS sid
      FROM public.node_head h, LATERAL (SELECT l.dst FROM public.link l WHERE l.src = h.node AND l.kind = 5 OFFSET 0) f
     WHERE h.kind = 'Tool' AND f.dst IN (SELECT ls.sid FROM ls)   -- OFFSET 0: from each tool to its setups, never from a setup to all it holds
    UNION ALL   -- a record without a head, by its body: only until the heads are filled
    SELECT l.src, l.dst FROM ls JOIN public.link l ON l.dst = ls.sid AND l.kind = 5
     WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = l.src)
       AND public.core_kind_of(l.src) = 'Tool')
  SELECT t.id, t.body, t.rev, ls.sid, ls.seq, coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM k JOIN ls ON ls.sid = k.sid JOIN public.node t ON t.id = k.tid
   WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
$$;

-- Where the setups a caller is offered tools from are in force on its side (the caller, its groups at any depth, "all"): for each landing, the
-- place, the package's name there, and the place's body only where the caller may see the place. A place the caller is not in gives no row.
-- The names a tool is called by are made from these (api/tools/tool_names.py).
CREATE FUNCTION core_tool_places(setups uuid[]) RETURNS TABLE (setup uuid, place uuid, package text, place_body text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.setup, d.scope, d.name, CASE WHEN public.core_may_see(d.scope) THEN (SELECT n.body FROM public.node n WHERE n.id = d.scope) END
    FROM public.landed d WHERE d.setup = ANY (setups) AND d.scope = ANY (public.core_groups())
   ORDER BY d.at, d.scope
$$;

-- Could the window [lo, hi) of the change stream have changed anyone's list? The change listener asks once a tick, with no caller, and only
-- then are the lists made again. What can: a Tool, Setup or Collection edited, ended or brought back, a membership, a landing, and a filing
-- or a grant on a Tool or Setup or on something that holds one. Clocks that write no fact are the API's to watch.
-- What holds one is found once for the whole window, not once for each grant: from every Tool and Setup up to what they are in (h). A Tool or
-- a Setup is any record whose text holds the word, as the two indexes on the text have it: a record that only mentions it says yes too.
CREATE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core'),
  h AS MATERIALIZED (   -- what was filed or granted and has something in it
    SELECT DISTINCT f.node FROM f
     WHERE ((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
       AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = f.node AND c.kind = 5))
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%')))
    OR (EXISTS (SELECT 1 FROM h) AND EXISTS (   -- one join of two lists; OFFSET 0: from each Tool or Setup up, never from a collection to all it holds
          SELECT h.node FROM h
          INTERSECT
          SELECT up.anc FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                              UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%') t,
                 LATERAL (SELECT c.anc FROM public.closure c WHERE c.node = t.id AND c.kind = 5 OFFSET 0) up))
$$;

-- ---- Vouching: a mark an operator makes on purpose for one revision; any later save clears it
CREATE TABLE core_vouched (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, rev int NOT NULL);
-- The vouch names the revision the operator read. The API refuses it to any agent's token, so code running for the operator cannot vouch.
CREATE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- the vouch names the revision the operator saw; a node already at another revision is refused
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only a member of the operator''s group vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;

-- Whether the mark still stands on the revision it names. The API does not call it: it is the owner's.
CREATE FUNCTION core_vouched_now(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_vouched v JOIN public.node x ON x.id = v.node AND x.rev = v.rev WHERE v.node = n)
$$;

CREATE FUNCTION vouch_clear() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN DELETE FROM public.core_vouched WHERE node = NEW.id; RETURN NULL; END$$;
CREATE TRIGGER node_vouch_clear AFTER UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION vouch_clear();

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_declared(uuid), core_landed_tools(), core_tool_places(uuid[]), core_tools_moved(numeric, numeric), core_vouch(uuid, int)
 TO core_app;
