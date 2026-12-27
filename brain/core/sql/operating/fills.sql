-- Whether each fill of older records has ended, in one call: /readyz shows it (records/listener.py reads it at each schema visit), so
-- whoever rolls sees when the fills are through. Each answer is the fill's own mark, a row of core_setting or of the fill's own place;
-- a fill whose first call has not come yet is not ended, and one the switch holds says so. It shows no record, only one answer a fill.
SET ROLE core_owner;

-- A fill of the new tables answers "held" while the switch fills_on is off (records/fill-may.sql), whatever it has done.
CREATE FUNCTION core_fill_shown(done boolean) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_fills_on() THEN to_jsonb(done) ELSE '"held"'::jsonb END $$;

CREATE FUNCTION core_fills() RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object(
    'heads', public.core_heads_filled(),
    'lists', CASE WHEN public.core_lists_fill_on() THEN to_jsonb(public.core_sort_key_begun()   -- not held by fills_on: the lists' fill
                     AND NOT EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE NOT f.done)) ELSE '"stopped"'::jsonb END,
    'consent', public.core_consents_filled(),
    'names', public.core_fill_shown(public.core_names_filled()),
    'earlier_texts', public.core_fill_shown(EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled')),
    'record_state', public.core_fill_shown(public.core_now_filled()),
    'stream', public.core_fill_shown(coalesce((SELECT (s.value->>'done')::boolean FROM public.core_setting s WHERE s.key = 'change_fill'), false)),
    'events', public.core_fill_shown(EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'events_fill' AND s.value->>'done' = 'true')),
    'kind_counts', public.core_fill_shown(public.core_life_filled()),
    'answers', public.core_fill_shown(EXISTS (SELECT 1 FROM public.receipt_fill f WHERE f.done)),
    'search', public.core_fill_shown(EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done)),
    'last_use', public.core_fill_shown(public.core_used_filled()),
    'rights', public.core_fill_shown(public.core_rights_filled()),
    'ties', public.core_fill_shown(public.core_link_log_filled()))
$$;
GRANT EXECUTE ON FUNCTION core_fills() TO core_app;
