-- The walls: what a statement of the API itself reaches in a table. PostgreSQL asks them for every row, so a statement that forgets to ask who may see still gets
-- nothing it should not. They answer by the same functions as the doors, so that both always say the same.
--
-- Whether something may be written is decided by the guards (guard.sql), for every writer alike. A wall lets the write come that far; a row the caller does not see it
-- does not even find. The owner of the database and core_facts pass the walls: all they do is a function in these files.
-- Which columns the API may read and write stands in create/api-may-call.sql: it never writes by, at, seq, tx, the id of a new Node, whose a Node is or who may find it.
SET ROLE core_owner;

-- Round every table there is (tables/tables.sql), so that none can be forgotten. One without a line below has no door for a statement: only functions read it.
DO $$ DECLARE t regclass; BEGIN
  FOR t IN SELECT c.oid FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND c.relowner = 'core_owner'::regrole LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY', t);
  END LOOP;
END$$;

CREATE POLICY node_see    ON node FOR SELECT USING (public.core_may_see(id));
CREATE POLICY node_new    ON node FOR INSERT WITH CHECK (true);
CREATE POLICY node_change ON node FOR UPDATE USING (public.core_may_change(id));

CREATE POLICY fact_see ON fact FOR SELECT USING (public.core_may_see(node) AND public.core_fact_seen(node, source, body, by, EXISTS (SELECT 1 FROM public.core_recalls(ARRAY[node]))));
CREATE POLICY fact_new ON fact FOR INSERT WITH CHECK (true);

CREATE POLICY link_see    ON link FOR SELECT USING (public.core_link_seen(src, dst, kind));
CREATE POLICY link_new    ON link FOR INSERT WITH CHECK (true);
CREATE POLICY link_change ON link FOR UPDATE USING (public.core_means(kind) = 'right');
