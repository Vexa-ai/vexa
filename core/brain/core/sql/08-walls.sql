-- core/sql/08-walls.sql · the database's own walls (row-level security, forced). A second check under the access functions:
-- a statement by the application role that forgets its access condition still returns and changes nothing it should not.
-- Proven by: A9 (58 hostile statements harmless, 32 rightful succeed), A9b part 2 (the both-ends rule and the member/in split
-- in the walls; 67 hostile, 45 rightful). The walls are inline: no function is called per row.
--
-- Differences from A9b, each needed to put the walls together with the rules (06) and the record (07):
--   · containment is closure kind 5, not a second table `inside` (A16's one closure table);
--   · the holder of a grant may end its own (A6's extension; A9b listed this as not yet in the walls);
--   · the owner and the record role bypass the walls; everything they do is a function in these files.
-- The application's own reads go through core_may_see / core_may_change / core_list (05), never through a wall alone.
SET ROLE core_owner;

DO $do$
DECLARE
  me   text := 'nullif(current_setting(''core.caller'', true), '''')::uuid';
  g    text := '((SELECT public.core_groups())::uuid[])';      -- the caller's side, computed once per query
  live text := '(a.until IS NULL OR a.until > now())';
  see text; chg text; w_add text; w_end text; t text;
BEGIN
  -- may the caller see / change node %1$s: a live grant on the node, or on a collection the node is in.
  -- link_grant shows a caller only the grants held by its own side (policy grant_mine), which is what makes these two lines a check.
  see := '(EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = %1$s AND ' || live || ')'
      || ' OR EXISTS (SELECT 1 FROM public.closure c JOIN public.link_grant a ON a.dst = c.anc WHERE c.node = %1$s AND c.kind = 5 AND ' || live || '))';
  chg := replace(see, 'a.dst =', 'a.kind = 3 AND a.dst =');
  -- adding: member and in need change on both ends; a grant needs change on the target; an owner link (6) needs change on the
  -- source, its owner checked by link_life_add (C7); kind 7 needs change on the source and on the target (C9); any other
  -- kind needs change on the source and sight of the target
  w_add := '((kind IN (1, 5) AND ' || format(chg, 'link.src') || ' AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind IN (2, 3) AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind = 6 AND ' || format(chg, 'link.src') || ')'
        || ' OR (kind = 7 AND ' || format(chg, 'link.src') || ' AND ' || format(chg, 'link.dst') || ')'
        || ' OR (kind NOT IN (1, 2, 3, 5, 6, 7) AND ' || format(chg, 'link.src') || ' AND ' || format(see, 'link.dst') || '))';
  -- ending: member and in by the source itself or change on either end; a grant by change on the target or by its holder;
  -- kind 7 by change on either end (C9)
  w_end := '((kind IN (1, 5) AND (src = ' || me || ' OR ' || format(chg, 'link.src') || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind = 7 AND (' || format(chg, 'link.src') || ' OR ' || format(chg, 'link.dst') || '))'
        || ' OR (kind NOT IN (1, 2, 3, 5, 7) AND ' || format(chg, 'link.src') || '))';
  FOREACH t IN ARRAY ARRAY['node', 'link', 'link_member', 'link_grant', 'link_other', 'fact', 'closure'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  END LOOP;
  EXECUTE 'CREATE POLICY grant_mine ON link_grant FOR SELECT USING (src = ANY ' || g || ')';
  -- closure: my own memberships; and the members of a group, or the contents of a collection, I hold a grant on
  EXECUTE 'CREATE POLICY closure_see ON closure FOR SELECT USING ((kind = 1 AND node = ' || me || ')'
       || ' OR EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = closure.anc AND ' || live || '))';
  EXECUTE 'CREATE POLICY node_see ON node FOR SELECT USING (' || format(see, 'node.id') || ')';
  EXECUTE 'CREATE POLICY node_new ON node FOR INSERT WITH CHECK (true)';   -- a new node is invisible until its change link exists: take the id first, read after
  EXECUTE 'CREATE POLICY node_chg ON node FOR UPDATE USING (' || format(chg, 'node.id') || ') WITH CHECK (' || format(chg, 'node.id') || ')';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (' || format(see, 'fact.node') || ')';
  EXECUTE 'CREATE POLICY fact_add ON fact FOR INSERT WITH CHECK (' || format(chg, 'fact.node') || ')';
  EXECUTE 'CREATE POLICY link_see ON link FOR SELECT USING ('
       || '(kind IN (2, 3) AND src = ANY ' || g || ' AND (until IS NULL OR until > now()))'
       || ' OR (kind IN (1, 2, 3, 5) AND src = ' || me || ')'
       || ' OR (' || format(see, 'link.src') || ' AND ' || format(see, 'link.dst') || ')'
       || ' OR (kind IN (1, 2, 3, 5) AND ' || format(chg, 'link.dst') || '))';
  EXECUTE 'CREATE POLICY link_add ON link FOR INSERT WITH CHECK (' || w_add || ')';
  EXECUTE 'CREATE POLICY link_del ON link FOR DELETE USING (' || w_end || ')';
  EXECUTE 'CREATE POLICY link_upd ON link FOR UPDATE USING (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))'
       || ' WITH CHECK (kind IN (2, 3) AND (src = ' || me || ' OR ' || format(chg, 'link.dst') || '))';
END$do$;
