-- What was written on a carried base since the switch, counts only, read as core_owner beside schema step 2 (a step of that kind reads
-- no table). Before step 2 and after it alike: the moment of the switch is the time of the carried fact with the highest number under
-- step 2's start, read as core_owner from fact alone. It separates surely only while no carried fact is later than that one, which
-- fact alone cannot tell: a carried fact dated after it would be counted as written since.
SET ROLE core_owner;
SELECT 'the switch ' || f.at || ', carried top fact ' || f.id || ', facts later than it ' || (SELECT count(*) FROM public.fact g WHERE g.at > f.at)
  FROM public.fact f WHERE f.id < 1000000000000 ORDER BY f.id DESC LIMIT 1;
SELECT 'own_delete open ' || count(*) || ', earliest due ' || coalesce(min(due)::text, '-') FROM public.own_delete WHERE closed IS NULL;
SELECT 'called-off deletes still open ' || count(*) || ', of them due now ' || count(*) FILTER (WHERE d.due <= now())
  FROM public.own_delete d JOIN public.fact st ON st.node = d.person AND st.source = 'signin' AND st.body->>'kind' = 'delete-start' AND st.body->>'hash' = d.start
 WHERE d.closed IS NULL
   AND EXISTS (SELECT 1 FROM public.fact o WHERE o.node = d.person AND o.source = 'signin' AND o.by = d.person AND o.body->>'kind' = 'delete-off' AND o.at > st.at);
WITH s AS (SELECT f.at FROM public.fact f WHERE f.id < 1000000000000 ORDER BY f.id DESC LIMIT 1),
     fam AS (SELECT f.node, f.id, f.at, CASE
          WHEN f.source = 'signin' AND f.body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') THEN 'delete ' || (f.body->>'kind')
          WHEN f.source = 'signin' AND f.body->>'kind' = 'verified_email' THEN 'verified_email'
          WHEN f.source = 'erase' AND f.body->>'op' IN ('begin', 'resume') THEN 'erase ' || (f.body->>'op')
          WHEN f.body->>'kind' = 'grant' THEN 'grant'
          WHEN f.source = 'core' AND f.body->>'op' = 'owner.lost' THEN 'owner.lost'
          WHEN f.body->>'kind' = 'loop-cap' OR (f.body ? 'meter' AND f.body ? 'limit') THEN 'limits' END AS k
        FROM public.fact f, s WHERE f.at > s.at)
SELECT 'since the switch ' || x.k || ' ' || count(*) || ', outnumbered by a carried one ' || count(*) FILTER (WHERE EXISTS (
         SELECT 1 FROM public.fact f, s WHERE f.node = x.node AND f.id > x.id AND f.at <= s.at AND f.source = (SELECT source FROM public.fact WHERE id = x.id)
            AND coalesce(f.body->>'kind', f.body->>'op') = (SELECT coalesce(body->>'kind', body->>'op') FROM public.fact WHERE id = x.id)))
  FROM fam x WHERE x.k IS NOT NULL GROUP BY x.k ORDER BY x.k;
