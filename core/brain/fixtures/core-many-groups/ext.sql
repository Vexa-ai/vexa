-- Fixture · core-many-groups, the part after core-people's gen.sql. A3's cohorts on the promoted schema:
-- :COH people in exactly 3, 10, 50 and 200 groups; every one of those groups owns :GP pages, ids interleaved across groups.
-- Written by the owner role with every trigger on, each row with its actor as the caller (like core-people): rules, closure,
-- record, cgrant and search_idx all run. Nothing here is random: every choice is a hash of fixed numbers, so two loads match.
\set ON_ERROR_STOP 1
-- the fixture's own tables (schema fx) are made by the loading superuser; the rows of the core by core_owner (below)
-- counters: groups from gbase, group pages from pbase (both past core-people's last counter, q0 + 500 * teams)
CREATE TABLE fx.mg_meta AS SELECT m.q0 + 500 * m.teams + 10000 AS gbase, :COH::int AS coh, :GP::int AS gp, (m.n / 2)::int AS half FROM fx.meta m;
-- A cohort-K person joins norg leaf groups, each inside a different org (2 groups each: the org by nesting), and nflat flat groups:
-- 2 * norg + nflat = K. Each cohort has its own pool, twice as large as one person joins (A3's construction).
CREATE TABLE fx.mg_coh (k int PRIMARY KEY, ci int, norg int, nflat int);
INSERT INTO fx.mg_coh VALUES (3, 0, 1, 1), (10, 1, 3, 4), (50, 2, 16, 18), (200, 3, 66, 68);
CREATE TABLE fx.mg_grp AS
  SELECT (SELECT gbase FROM fx.mg_meta) + row_number() OVER (ORDER BY k, typ, i, j) AS n, (row_number() OVER (ORDER BY k, typ, i, j) - 1)::int AS gi, k, typ, i, j FROM (
    SELECT k, 'org' AS typ, i, 0 AS j FROM fx.mg_coh, generate_series(0, 2 * norg - 1) i
    UNION ALL SELECT k, 'leaf', i, j FROM fx.mg_coh, generate_series(0, 2 * norg - 1) i, generate_series(0, 1) j
    UNION ALL SELECT k, 'flat', i, 0 FROM fx.mg_coh, generate_series(0, 2 * nflat - 1) i) s;
CREATE TABLE fx.mg_person AS SELECT c.k, (1 + (SELECT half FROM fx.mg_meta) + c.ci * :COH + m)::bigint AS n FROM fx.mg_coh c, generate_series(1, :COH) m;
ALTER TABLE fx.mg_grp ADD COLUMN id uuid; UPDATE fx.mg_grp SET id = fx.id(n);
CREATE TABLE fx.mg_page_base AS SELECT (SELECT max(n) FROM fx.mg_grp) + 1000 AS pbase, (SELECT count(*) FROM fx.mg_grp)::int AS ng;
GRANT SELECT ON ALL TABLES IN SCHEMA fx TO PUBLIC;
-- the vocabulary of core-people (same construction), for page bodies chosen by hash
CREATE TABLE fx.mg_vocab AS SELECT (row_number() OVER () - 1)::int AS i, a || b || c AS w
  FROM unnest(string_to_array('ka lo mi ne ru sa to vi ze pa qu di fo gu be xi', ' ')) a,
       unnest(string_to_array('ra mo li ten dor vex pin sul gar nok', ' ')) b,
       unnest(string_to_array('a is um on ex ia er o ix ant el us ide', ' ')) c;
CREATE UNIQUE INDEX ON fx.mg_vocab (i);
CREATE FUNCTION fx.mg_words(k int, salt bigint) RETURNS text LANGUAGE sql STABLE AS
  $$ SELECT string_agg(v.w, ' ' ORDER BY j) FROM generate_series(1, k) j JOIN fx.mg_vocab v ON v.i = abs(hashint8(salt * 64 + j)) % 2080 $$;

GRANT SELECT ON ALL TABLES IN SCHEMA fx TO PUBLIC;
SET ROLE core_owner;
DO $$
DECLARE boss uuid := fx.id(2); g record; pe record; c record; pbase bigint; ng int; gp int := (SELECT gp FROM fx.mg_meta); r int; x bigint; pid uuid;
BEGIN
  SELECT b.pbase, b.ng INTO pbase, ng FROM fx.mg_page_base b;
  -- groups, made by person 1 (counter 2); each sees itself; a leaf is a member of its org (its maker holds change on both)
  PERFORM fx.as_(boss);
  FOR g IN SELECT * FROM fx.mg_grp ORDER BY n LOOP
    INSERT INTO node (id, body) VALUES (g.id, 'team mg ' || g.k || ' ' || g.typ || ' ' || g.i || '.' || g.j);
    INSERT INTO link (src, dst, kind) VALUES (g.id, g.id, 2);
  END LOOP;
  INSERT INTO link (src, dst, kind) SELECT l.id, o.id, 1 FROM fx.mg_grp l JOIN fx.mg_grp o ON o.k = l.k AND o.typ = 'org' AND o.i = l.i WHERE l.typ = 'leaf' ORDER BY l.n;
  COMMIT;
  -- membership: each person joins norg leaves in distinct orgs and nflat flat groups, chosen by the smallest hashes; and lets each
  -- group it joins see its person node (as core-people's team members do)
  FOR pe IN SELECT p.k, p.n, c2.norg, c2.nflat FROM fx.mg_person p JOIN fx.mg_coh c2 USING (k) ORDER BY p.n LOOP
    pid := fx.id(pe.n);
    FOR c IN (SELECT l.id FROM (SELECT o.i FROM generate_series(0, 2 * pe.norg - 1) o(i) ORDER BY hashint8(pe.n * 100000 + o.i), o.i LIMIT pe.norg) s
                JOIN fx.mg_grp l ON l.k = pe.k AND l.typ = 'leaf' AND l.i = s.i AND l.j = abs(hashint8(pe.n * 100000 + 50000 + s.i)) % 2)
             UNION ALL
             (SELECT l.id FROM (SELECT o.i FROM generate_series(0, 2 * pe.nflat - 1) o(i) ORDER BY hashint8(pe.n * 100000 + 70000 + o.i), o.i LIMIT pe.nflat) s
                JOIN fx.mg_grp l ON l.k = pe.k AND l.typ = 'flat' AND l.i = s.i) LOOP
      PERFORM fx.join(boss, pid, c.id);
      PERFORM fx.as_(pid); INSERT INTO link (src, dst, kind) VALUES (c.id, pid, 2);
    END LOOP;
  END LOOP;
  COMMIT;
  -- group pages: gp per group, made by person 1, granted to the group with change; 2 facts each; 2 plain links each
  -- (one to a page of the same group, one to any group page), so a read has link visibility to check
  PERFORM fx.as_(boss);
  FOR r IN 0 .. gp - 1 LOOP
    INSERT INTO node (id, body) SELECT fx.id(pbase + r * ng + g2.gi), fx.mg_words(30, 7000000 + r * ng + g2.gi) FROM fx.mg_grp g2 ORDER BY g2.gi;
    INSERT INTO link (src, dst, kind) SELECT g2.id, fx.id(pbase + r * ng + g2.gi), 3 FROM fx.mg_grp g2 ORDER BY g2.gi;
    INSERT INTO fact (node, body, source)
      SELECT fx.id(pbase + r * ng + g2.gi), jsonb_build_object('text', fx.mg_words(8, 9000000 + (r * ng + g2.gi) * 2 + f)), 'gen' FROM fx.mg_grp g2, generate_series(1, 2) f ORDER BY g2.gi, f;
    IF r % 20 = 19 THEN COMMIT; PERFORM fx.as_(boss); END IF;
  END LOOP;
  COMMIT; PERFORM fx.as_(boss);
  FOR x IN 0 .. ng * gp - 1 LOOP
    INSERT INTO link (src, dst, kind) VALUES
      (fx.id(pbase + x), fx.id(pbase + (abs(hashint8(x * 3 + 1)) % gp) * ng + (x % ng)), 100),
      (fx.id(pbase + x), fx.id(pbase + abs(hashint8(x * 3 + 2)) % (ng * gp)), 100)
    ON CONFLICT DO NOTHING;
    IF x % 20000 = 19999 THEN COMMIT; PERFORM fx.as_(boss); END IF;
  END LOOP;
END$$;
RESET ROLE;
DROP FUNCTION fx.mg_words(int, bigint);
VACUUM ANALYZE;
