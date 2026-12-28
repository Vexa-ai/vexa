-- What applying a package would change, read in one call before the first write. The API (core/api/records/apply.py) then writes the
-- difference in one transaction through the ordinary operations, so every rule applies as to any other write.
--
-- A manager is the name its setup is landed under at the place the caller acts for (packages/places.sql). It owns the nodes filed in that
-- setup, and the nodes at the keys the setup lists in its body's `owns`. A record made in the names of a group it alone lists goes with that
-- group (in_group). The list confers nothing: it only sorts the desired keys into owned and conflict, and names what may be retired. It counts
-- only as an operator landed it: a setup written by anyone else, or after its landing, lists nothing.
--
-- For each desired record: create, same, edit, bring back, or a conflict: another manager's, or a person's own. For the manager: the records
-- to retire. Beside them, facts for whoever decides: what stops fitting a kind, what a landing freezes or drops, what others edited or linked,
-- and every grant, membership and filing added, with what a filing inherits. What the core cannot tell is said to be unknown. Only an
-- operator, or the keeper of a place, is answered. The caller holds the manager's lock first. Whose a record is: packages/apply-owners.sql.
--
-- items is [setup, desired...], each {key, space, body (a JSON object), links: [{kind, dst | dst_key, dst_space}], grants: [{kind, holder |
-- holder_key, holder_space}]} with kinds as numbers (the API resolves link names before). The release is compared as a whole: each question
-- is asked once for all its records, so its cost follows the size of the release and what changed.
SET ROLE core_owner;

CREATE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); place CONSTANT uuid := public.core_place_now();
        sb jsonb := items->0->'body'; towns text[]; cur uuid; lby uuid; base jsonb; ids uuid[]; st uuid; landing boolean; again boolean;
        lists jsonb; unread jsonb; mwhy text; mine uuid[]; conflicts jsonb := '[]'; more jsonb;
        states text[]; back boolean[]; revs int[]; adopted jsonb; gone_ids uuid[]; nown uuid[];
        got jsonb; adds jsonb; filed uuid[]; unowned jsonb; retire jsonb;
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]'; decls jsonb := '{}'; hids jsonb := '{}'; writers jsonb := '[]';
BEGIN
  towns := public.core_apply_asked(me, place, mgr, items);

  -- the setup in force, the ids the desired keys name, and whether the target setup lands (anew, or again)
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = place AND l.name = mgr;
  ids := public.core_apply_ids(me, items);
  -- a release that keeps the Setup in force sends its id (core_release_one_setup); the apply door never keeps one
  IF cur IS NOT NULL AND items->0->>'id' = cur::text AND cur <> ALL (ids) AND public.core_apply_kept_setup(mgr, items->0->'grants') = cur THEN
    ids[1] := cur;
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  again := NOT landing AND public.core_apply_lands_again(cur, sb, base);

  -- the lists of every landed setup, and which of them count for nothing
  lists := public.core_apply_lists(place);
  unread := public.core_apply_unread(place);
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- whose each desired record is; what the manager retires; whose the keys of the target setup's own list are
  SELECT j.states, j.back, j.revs, j.conflicts, j.adopted INTO states, back, revs, more, adopted
    FROM public.core_apply_judge(mgr, place, items, ids, cur, lists) j;
  conflicts := conflicts || more;
  SELECT r.gone_ids, r.conflicts INTO gone_ids, more FROM public.core_apply_retiring(mgr, place, ids, cur, mine, lists) r;
  conflicts := conflicts || more;
  IF landing OR again THEN
    SELECT o.nown, o.conflicts INTO nown, more FROM public.core_apply_new_list(me, mgr, place, towns, lists) o;
    conflicts := conflicts || more;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts)
           || CASE WHEN again THEN '{"land_again": true}'::jsonb ELSE '{}' END;   -- only a kept Setup's answer has it
  END IF;

  -- what is written: each record's state, the links and grants that are not there live, and what the target setup will carry
  SELECT w.got, w.adds, w.filed INTO got, adds, filed FROM public.core_apply_wanted(me, mgr, items, ids, st, states, back, revs) w;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict, unless they go with a group it lists (in_group)
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');
  retire := public.core_apply_retire_facts(gone_ids);

  -- what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing OR again THEN
    SELECT k.misfits, k.removed, k.frozen INTO misfits, removed, frozen FROM public.core_apply_kinds_landing(place, cur, items, ids, filed) k;
    decls := public.core_apply_declarations(mgr, items, ids, filed);
    hids := public.core_apply_holds(mgr, sb);
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  RETURN CASE WHEN again THEN '{"land_again": true}'::jsonb ELSE '{}' END || jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', public.core_apply_access_added(adds, ids)
                                          || jsonb_build_object('unknown', public.core_apply_unknown(decls, hids, unread, adds, got, retire),
                                                                'setup_changed_by', public.core_apply_setters(cur, st, adds))));
END$$;

-- A batch that begins with the op install (api/records/operations.py op_begin) is an install: only the operator begins one. The walls ask
-- the same of each landing on "all" (core_operator_lands); this refuses the batch before its first write.
CREATE FUNCTION core_install_begin() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'an install is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_apply_diff(text, jsonb), core_install_begin() TO core_app;
