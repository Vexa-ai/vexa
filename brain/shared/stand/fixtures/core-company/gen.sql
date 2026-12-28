-- Fixture · core-company. Run by load.sh after core/install.sh, in one psql session.
-- Every row below is written by role core_app through the rules, the record and the walls: nothing is loaded round them.
\set ON_ERROR_STOP 1
-- Reproducible random numbers: seeded random() values are handed out in scan order, and the planner may pick a different scan
-- from one load to the next (depending on when automatic statistics run). So while the seeded statements run, only one plan is possible.
SET enable_indexscan = off; SET enable_bitmapscan = off; SET enable_indexonlyscan = off; SET max_parallel_workers_per_gather = 0; SET synchronize_seqscans = off;
SELECT setseed(0.42);
-- (load.sh sends fx.sql first: the fixture's own helpers, schema fx)
-- the cast: a name for every node, so a test can say cast['dept_eng'] instead of a number
CREATE TABLE fx.cast (name text PRIMARY KEY, n bigint, id uuid NOT NULL);
INSERT INTO fx.cast VALUES ('all', NULL, fx.all_id());
INSERT INTO fx.cast SELECT x.name, x.n, fx.id(x.n) FROM (VALUES
  ('root', 1), ('admin_a', 2), ('admin_b', 3), ('outsider', 90), ('contractor', 91),
  ('company', 100), ('admins', 101), ('dept_eng', 110), ('dept_sales', 111), ('dept_support', 112),
  ('handbook', 3000), ('public_page', 3001), ('library', 4500), ('outsider_page', 5000)) x(name, n);
INSERT INTO fx.cast SELECT 'member_' || p, p, fx.id(p) FROM generate_series(10, 21) p;                       -- 10-13 eng · 14-17 sales · 18-21 support
INSERT INTO fx.cast SELECT 'page_' || p || '_' || k, 1000 + p * 10 + k, fx.id(1000 + p * 10 + k) FROM generate_series(10, 21) p, generate_series(0, 2) k;
INSERT INTO fx.cast SELECT 'dept_page_' || d || '_' || j, 2000 + d * 10 + j, fx.id(2000 + d * 10 + j) FROM generate_series(0, 2) d, generate_series(0, 4) j;
INSERT INTO fx.cast SELECT 'folder_' || d, 4000 + d, fx.id(4000 + d) FROM generate_series(0, 2) d;
INSERT INTO fx.cast SELECT 'doc_' || d || '_' || j, 4100 + d * 10 + j, fx.id(4100 + d * 10 + j) FROM generate_series(0, 2) d, generate_series(0, 1) j;
GRANT SELECT ON fx.cast TO PUBLIC;

-- From here on every random() is drawn over generate_series inside the block below, in loop order: no table scan decides the order.
-- The plan settings go back to normal, because the rules' triggers need their index lookups to load at speed.
RESET enable_indexscan; RESET enable_bitmapscan; RESET enable_indexonlyscan; RESET max_parallel_workers_per_gather; RESET synchronize_seqscans;
-- root is the operator, as first-operator.sql names one: only the operator group makes a record readable by everyone
INSERT INTO core_operator_id (id) VALUES (fx.id(1));
SET ROLE core_app;
DO $$
DECLARE
  root uuid := fx.id(1); co uuid := fx.id(100); ag uuid := fx.id(101); al uuid := fx.all_id();
  p int; d int; k int; j int; me uuid; dept uuid; first uuid; n uuid;
BEGIN
  -- people create their own nodes (their ids come from outside)
  FOREACH p IN ARRAY ARRAY[1, 2, 3, 90, 91] || ARRAY(SELECT generate_series(10, 21)) LOOP
    PERFORM fx.as_(fx.id(p));
    INSERT INTO fx.node_in (id, body) VALUES (fx.id(p), CASE p WHEN 1 THEN 'root, the first admin' WHEN 2 THEN 'admin a' WHEN 3 THEN 'admin b'
                                                        WHEN 90 THEN 'an outsider' WHEN 91 THEN 'a contractor' ELSE 'member ' || p END);
  END LOOP;
  -- root makes "all", the company, the admins group and three departments. A group holds `see` on itself, never `change`:
  -- its creator holds that (written by the database), and here the admins group is given it too.
  PERFORM fx.as_(root);
  INSERT INTO fx.node_in (id, body) VALUES (al, 'all'), (co, 'the company'), (ag, 'admins of the company'),
                                     (fx.id(110), 'department: engineering'), (fx.id(111), 'department: sales'), (fx.id(112), 'department: support');
  INSERT INTO link (src, dst, kind) SELECT g, g, 2 FROM unnest(ARRAY[co, ag, fx.id(110), fx.id(111), fx.id(112)]) g;         -- each group sees itself
  INSERT INTO link (src, dst, kind) SELECT ag, g, 3 FROM unnest(ARRAY[co, fx.id(110), fx.id(111), fx.id(112)]) g;            -- admins may change the company and the departments
  INSERT INTO link (src, dst, kind) SELECT g, co, 1 FROM unnest(ARRAY[ag, fx.id(110), fx.id(111), fx.id(112)]) g;            -- admins and departments are nested in the company
  INSERT INTO link (src, dst, kind) VALUES (root, ag, 1);                                                                  -- root may change both ends
  INSERT INTO link (src, dst, kind) VALUES (ag, root, 2);
  -- the two admins join the admins group; each lets the group see their person node
  FOREACH p IN ARRAY ARRAY[2, 3] LOOP
    PERFORM fx.join(root, fx.id(p), ag);
    PERFORM fx.as_(fx.id(p)); INSERT INTO link (src, dst, kind) VALUES (ag, fx.id(p), 2);
  END LOOP;
  -- twelve members, four to a department; each lets their department see their person node. Member 13 is in sales as well.
  FOR p IN 10..21 LOOP
    dept := fx.id(110 + (p - 10) / 4);
    PERFORM fx.join(root, fx.id(p), dept);
    PERFORM fx.as_(fx.id(p)); INSERT INTO link (src, dst, kind) VALUES (dept, fx.id(p), 2);
  END LOOP;
  PERFORM fx.join(root, fx.id(13), fx.id(111));
  PERFORM fx.as_(fx.id(13)); INSERT INTO link (src, dst, kind) VALUES (fx.id(111), fx.id(13), 2);
  -- root: a handbook the whole company may see, and a public page
  PERFORM fx.as_(root);
  PERFORM core_node_key('operator:group', E'{\n "kind": "Group",\n "name": "Operator"\n}\n');   -- the operators' group, as in a new brain
  INSERT INTO link (src, dst, kind) VALUES (core_key_id('operator:group'), core_key_id('operator:group'), 2), (root, core_key_id('operator:group'), 1);
  INSERT INTO link (src, dst, kind) VALUES (core_key_id('operator:group'), root, 2);   -- root lets the group it is in see its person node
  INSERT INTO fx.node_in (id, body) VALUES (fx.id(3000), 'the company handbook'), (fx.id(3001), 'a public page');
  INSERT INTO link (src, dst, kind) VALUES (co, fx.id(3000), 2), (al, fx.id(3001), 2);
  -- each member: three own pages, two facts on each, a plain link between two of them and one to the handbook
  FOR p IN 10..21 LOOP
    me := fx.id(p); PERFORM fx.as_(me);
    INSERT INTO fx.node_in (id, body) SELECT fx.id(1000 + p * 10 + x), 'page ' || x || ' of member ' || p || ': ' || md5((p * 10 + x)::text) FROM generate_series(0, 2) x;
    INSERT INTO fact (node, body, source) SELECT fx.id(1000 + p * 10 + x), jsonb_build_object('text', 'fact ' || f || ' on page ' || x || ' of member ' || p), 'gen'
      FROM generate_series(0, 2) x, generate_series(1, 2) f;
    INSERT INTO link (src, dst, kind) VALUES (fx.id(1000 + p * 10), fx.id(1000 + p * 10 + 1), 100), (fx.id(1000 + p * 10), fx.id(3000), 100);
  END LOOP;
  -- each department: five pages made by its first member, which the department may change; a folder the department may see,
  -- with two documents in it that nobody was granted directly
  FOR d IN 0..2 LOOP
    dept := fx.id(110 + d); first := fx.id(10 + d * 4); PERFORM fx.as_(first);
    INSERT INTO fx.node_in (id, body) SELECT fx.id(2000 + d * 10 + x), 'department ' || d || ' page ' || x FROM generate_series(0, 4) x;
    INSERT INTO link (src, dst, kind) SELECT dept, fx.id(2000 + d * 10 + x), 3 FROM generate_series(0, 4) x;
    INSERT INTO fx.node_in (id, body) VALUES (fx.id(4000 + d), 'folder of department ' || d);
    INSERT INTO fx.node_in (id, body) SELECT fx.id(4100 + d * 10 + x), 'document ' || x || ' in the folder of department ' || d FROM generate_series(0, 1) x;
    INSERT INTO link (src, dst, kind) SELECT fx.id(4100 + d * 10 + x), fx.id(4000 + d), 5 FROM generate_series(0, 1) x;
    INSERT INTO link (src, dst, kind) VALUES (dept, fx.id(4000 + d), 2);
  END LOOP;
  -- engineering's folder is also in a library the whole company may see: its documents are reached two levels up. Collections
  -- no collection depth cap (in_depth stays NULL, the default; 02_rules sets its own): from step 54 core_setting_set refuses in_depth
  PERFORM fx.as_(root);
  PERFORM fx.as_(fx.id(10));
  INSERT INTO fx.node_in (id, body) VALUES (fx.id(4500), 'the library');
  INSERT INTO link (src, dst, kind) VALUES (fx.id(4000), fx.id(4500), 5), (co, fx.id(4500), 2);
  -- the contractor: sees the handbook until 2099; held a grant on an engineering page that ended in 2000
  PERFORM fx.as_(root);     INSERT INTO link (src, dst, kind, until) VALUES (fx.id(91), fx.id(3000), 2, '2099-01-01T00:00:00+00');
  PERFORM fx.as_(fx.id(10)); INSERT INTO link (src, dst, kind, until) VALUES (fx.id(91), fx.id(2000), 2, '2000-01-01T00:00:00+00');
  -- the outsider: one private page
  PERFORM fx.as_(fx.id(90)); INSERT INTO fx.node_in (id, body) VALUES (fx.id(5000), 'the outsider''s private page');
END$$;
RESET ROLE;
INSERT INTO fx.cast VALUES ('operators', NULL, core_key_id_of(fx.id(1), 'operator:group'));
ANALYZE;
