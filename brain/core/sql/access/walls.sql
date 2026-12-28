-- The walls: row security, forced. A second check under the access functions: a statement of the application that forgets its access
-- condition still returns and changes nothing it should not. The application's own reads go through access/who-sees.sql, never through a
-- wall alone. The owner and the record role are not bound by the walls: everything they do is a function in these files.
--
-- The conditions are built from two named parts, may see and may change, written inline. Some branches call a function per row: fact_see
-- (core_may_change, core_may_see, for a fact kept for those who may change), link_see's operator branch (core_operator_manages), link_add
-- and link_del.
-- Tables that serve one topic have their wall in that topic's file.
SET ROLE core_owner;

DO $do$
DECLARE
  me    text := 'nullif(current_setting(''core.caller'', true), '''')::uuid';
  side  text := '((SELECT public.core_groups())::uuid[])';             -- the caller's side, worked out once per query
  live  text := '(a.until IS NULL OR a.until > now())';
  ended text := '(SELECT public.core_caller_ended())';                 -- an ended caller reads nothing, not even its own links
  see text; chg text; w_add text; w_end text; t text;
BEGIN
  -- may the caller see / change node %1$s: a live grant on the node, or on a collection the node is in.
  -- link_grant shows a caller only the grants held by its own side (policy grant_mine), which is what makes these two lines a check.
  see := '(EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = %1$s AND ' || live || ')'
      || ' OR EXISTS (SELECT 1 FROM public.closure c JOIN public.link_grant a ON a.dst = c.anc WHERE c.node = %1$s AND c.kind = 5 AND ' || live || '))';
  chg := replace(see, 'a.dst =', 'a.kind = 3 AND a.dst =');

  FOREACH t IN ARRAY ARRAY['node', 'link', 'link_member', 'link_grant', 'link_other', 'fact', 'closure'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  END LOOP;

  -- ---- node
  EXECUTE 'CREATE POLICY node_see ON node FOR SELECT USING (' || format(see, 'node.id') || ')';
  EXECUTE 'CREATE POLICY node_new ON node FOR INSERT WITH CHECK (true)';   -- a new node is invisible until its change link exists
  EXECUTE 'CREATE POLICY node_chg ON node FOR UPDATE USING (' || format(chg, 'node.id') || ') WITH CHECK (' || format(chg, 'node.id') || ')';

  -- ---- fact
  -- Whoever may see the node reads what people and packages wrote, and the worker's run records.
  -- The change record, the reserved sources, a consent and a confirmation need change on the node.
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING ('
       || 'CASE WHEN fact.source = ''confirm'' THEN public.core_may_change(fact.node) ELSE ('
       || 'CASE WHEN fact.source = ''worker'' AND (fact.body->>''kind'') = ''run'' THEN public.core_may_see(fact.node) ELSE ('
       || 'CASE WHEN fact.source = ''core'' OR left(fact.source, 5) = ''core:'' OR fact.source = ''consent'''
       ||       ' OR fact.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(fact.node)'
       ||     ' ELSE (' || format(see, 'fact.node') || ') END) END) END)';
  EXECUTE 'CREATE POLICY fact_add ON fact FOR INSERT WITH CHECK (' || format(chg, 'fact.node') || ')';

  -- ---- link
  EXECUTE 'CREATE POLICY grant_mine ON link_grant FOR SELECT USING (src = ANY ' || side || ')';
  EXECUTE 'CREATE POLICY link_see ON link FOR SELECT USING ((('
       ||    '(kind IN (2, 3) AND src = ANY ' || side || ' AND (until IS NULL OR until > now()))'                   -- a live grant of the caller's side
       || ' OR (kind IN (1, 2, 3, 5) AND src = ' || me || ')'                                                      -- the caller's own link
       || ' OR (' || format(see, 'link.src') || ' AND ' || format(see, 'link.dst') || ')'                          -- both ends seen
       || ' OR (kind IN (1, 2, 3, 5) AND ' || format(chg, 'link.dst') || ')'                                       -- into a node the caller may change
       || ' OR (link.kind = 5 AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = link.src AND c.holder = ' || me || '))'   -- where a node it created is filed
       || ' OR (link.kind = 1 AND public.core_operator_manages(link.dst))'                                         -- a member of the operator's group, to an operator
       || ') AND NOT ' || ended || '))';                                                                             -- an ended caller reads none of them

  -- adding: member and in need change on both ends; a grant needs change on the target; an owner link (6) needs change on the source,
  -- its owner checked by core_laws; keeps (7) needs change on both; any other kind needs change on the source and sight of the target
  w_add := '((kind IN (1, 5) AND ' || format(chg, 'link.src') || ' AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind IN (2, 3) AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind = 6 AND ' || format(chg, 'link.src') || ')'
        || ' OR (kind = 7 AND ' || format(chg, 'link.src') || ' AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind NOT IN (1, 2, 3, 5, 6, 7) AND ' || format(chg, 'link.src') || ' AND ' || format(see, 'link.dst') || '))';
  EXECUTE 'CREATE POLICY link_add ON link FOR INSERT WITH CHECK (' || w_add
       || ' OR (link.kind = 1 AND public.core_operator_manages(link.dst) AND public.core_may_change(link.src))'
       || ' OR (link.kind = 110 AND public.core_operator_lands(link.src)))';

  -- ending: member and in by the source itself or change on either end; a grant by its holder or change on the target;
  -- keeps (7) by change on either end; any other kind by change on the source
  w_end := '((kind IN (1, 5) AND (src = ' || me || ' OR ' || format(chg, 'link.src') || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind = 7 AND (' || format(chg, 'link.src') || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind NOT IN (1, 2, 3, 5, 7) AND ' || format(chg, 'link.src') || '))';
  EXECUTE 'CREATE POLICY link_del ON link FOR DELETE USING (' || w_end
       || ' OR (link.kind = 1 AND public.core_operator_manages(link.dst))'
       || ' OR (link.kind = 110 AND public.core_operator_lands(link.src)))';
  EXECUTE 'CREATE POLICY link_upd ON link FOR UPDATE USING (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))'
       || ' WITH CHECK (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))';

  -- ---- closure: the caller's own memberships; the members of a group, or the contents of a collection, its side holds a grant on
  EXECUTE 'CREATE POLICY closure_see ON closure FOR SELECT USING (((kind = 1 AND node = ' || me || ')'
       || ' OR EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = closure.anc AND ' || live || ')) AND NOT ' || ended || ')';
END$do$;

-- ---- core_creator: the nodes the caller created
ALTER TABLE core_creator ENABLE ROW LEVEL SECURITY;
CREATE POLICY creator_mine ON core_creator FOR SELECT
  USING (holder = nullif(current_setting('core.caller', true), '')::uuid AND NOT (SELECT public.core_caller_ended()));
