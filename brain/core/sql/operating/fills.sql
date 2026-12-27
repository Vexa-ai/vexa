-- Whether each fill of older records has ended, in one call: /readyz shows it (records/listener.py reads it at each schema visit), so
-- whoever rolls sees when the fills are through. Each answer is the fill's own mark, a row of core_setting or of the fill's own place;
-- a fill whose first call has not come yet is not ended. It shows no record, only one yes or no a fill.
SET ROLE core_owner;

CREATE FUNCTION core_fills() RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object(
    'heads', public.core_heads_filled(),
    'lists', NOT EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE NOT f.done),
    'consent', public.core_consents_filled(),
    'names', public.core_names_filled(),
    'earlier_texts', EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled'),
    'record_state', public.core_now_filled(),
    'stream', coalesce((SELECT (s.value->>'done')::boolean FROM public.core_setting s WHERE s.key = 'change_fill'), false),
    'events', EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'events_fill' AND s.value->>'done' = 'true'),
    'kind_counts', public.core_life_filled(),
    'answers', EXISTS (SELECT 1 FROM public.receipt_fill f WHERE f.done),
    'search', EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done),
    'last_use', public.core_used_filled(),
    'rights', public.core_rights_filled(),
    'ties', public.core_link_log_filled())
$$;
GRANT EXECUTE ON FUNCTION core_fills() TO core_app;
