-- What stays behind in the older base: run by `carry` on the NEW base, over narrow lists of the older one's node, link and fact that the
-- carry read once into the schema carry_from (it is dropped before the checks). Nothing a person wrote is ever left: a record or a
-- statement is left only when one of these classes names it, and each class is the machine's own work.
--   queue     an item of worker:queue that has a result, whatever its age: the new core runs its work as rows of `run`. The newest slot
--             of each automation goes on in run_due. An item with no result is carried whole, and the new worker runs it
--   worker    the worker's statements on records (runs, cursors, places, held windows) and the queue's leases: the new core keeps the
--             newest of each in run_kept, and the check below says it is there. The worker's newest place stays a fact: the carry
--             turns it into a position once (carrying/place.sql)
--   answers   a kept answer (a receipt) older than answers_keep_days
--   versions  a Setup out of force but the three newest of its package, with what is filed in it alone and its ties
--   releases  a stored release (a record at a key release:<name>) but the three newest of its package and keeper and those in force
--   events    an outside event past its term by the new core's own condition (core_events_end): not ended, older than events_keep_days
--             and than the worker's place, no run of it waits, runs or failed unsettled, and no record names it
--   halves    the history line of a tie whose other half lies on a record left behind
--   repeats   a mapped fact of an outside service (source broker:*, kind mapped) that says what the one just before it said: on the same
--             record, of the same source and mapping, the same fields and skipped (by a hash of both). The first of each run of equals and
--             every change stay (A A B A keeps A B A), and so does any fact another fact or a run names as its cause, and any the worker
--             had not read
--   marks     the clock's lapse marks (lapse.mark) and a gate's landed meters (source landed:<setup>v<n>): the machine's own
-- Day counters past meters_keep_days are left by the carry's filter of `meter`, a table and not a list, so they are not here.
-- Psql variables: queue (the key record worker:queue), place (worker:place), conn (the rule of connections), worker (core_worker).
SET ROLE core_owner;
\timing off
-- every step names itself before it runs («step:<name> 0», the carry adds its seconds) and ends within step_limit, so none stands unseen
\if :{?step_limit} \else \set step_limit 300s \endif
SET statement_timeout = :'step_limit';
\echo 'step:lists' 0
CREATE TABLE carry_from.left_node (id uuid PRIMARY KEY, class text NOT NULL);
CREATE TABLE carry_from.left_fact (node uuid NOT NULL, id bigint NOT NULL, class text NOT NULL, PRIMARY KEY (node, id));
CREATE INDEX ON carry_from.f (node);
ANALYZE carry_from.n; ANALYZE carry_from.l; ANALYZE carry_from.f;

-- queue
\echo 'step:queue' 0
CREATE TABLE carry_from.queue AS
  SELECT n.id, n.automation, n.slot FROM carry_from.l k JOIN carry_from.n n ON n.id = k.src WHERE k.kind = 5 AND k.dst = :'queue';
CREATE TABLE carry_from.done AS SELECT DISTINCT node AS id FROM carry_from.f WHERE source = 'queue' AND op = 'done';
ANALYZE carry_from.queue; ANALYZE carry_from.done;
-- an item with no result is carried whole, as a person's record is: the new worker finds it open (queue_open is made again from the
-- queue's ties and core_item_done) and runs it; the line «queue:unfinished» says how many
SELECT count(*)
  FROM carry_from.queue q WHERE NOT EXISTS (SELECT 1 FROM carry_from.done d WHERE d.id = q.id) \gset unf_
\echo queue:unfinished :unf_count
INSERT INTO carry_from.left_node SELECT q.id, 'queue' FROM carry_from.queue q JOIN carry_from.done d ON d.id = q.id ON CONFLICT DO NOTHING;
-- the newest slot of each automation goes on in run_due
CREATE TABLE carry_from.slot AS
  SELECT automation::uuid AS automation, max(slot::bigint) AS slot FROM carry_from.queue
   WHERE automation ~ '^[0-9a-f-]{36}$' AND slot ~ '^[0-9]{1,18}$' GROUP BY 1;

-- versions
\echo 'step:versions' 0
INSERT INTO carry_from.left_node
  SELECT s.id, 'versions' FROM (
    SELECT n.id, row_number() OVER (PARTITION BY n.name ORDER BY n.seq DESC) AS newer FROM carry_from.n n
     WHERE n.kind = 'Setup' AND NOT EXISTS (SELECT 1 FROM carry_from.landed l WHERE l.setup = n.id)) s
   WHERE s.newer > 3 ON CONFLICT DO NOTHING;
INSERT INTO carry_from.left_node
  SELECT i.src, 'versions' FROM carry_from.l i LEFT JOIN carry_from.left_node g ON g.id = i.dst AND g.class = 'versions'
   WHERE i.kind = 5 AND NOT EXISTS (SELECT 1 FROM carry_from.landed l WHERE l.setup = i.src)
   GROUP BY i.src HAVING bool_and(g.id IS NOT NULL) ON CONFLICT DO NOTHING;

-- releases
\echo 'step:releases' 0
INSERT INTO carry_from.left_node
  SELECT r.id, 'releases' FROM (
    SELECT k.node AS id, row_number() OVER (PARTITION BY n.by, n.package ORDER BY n.seq DESC) AS newer
      FROM carry_from.f k JOIN carry_from.n n ON n.id = k.node WHERE k.source = 'core' AND k.key LIKE 'release:%') r
   WHERE r.newer > 3 AND NOT EXISTS (SELECT 1 FROM carry_from.in_force i WHERE i.id = r.id) ON CONFLICT DO NOTHING;
ANALYZE carry_from.left_node;

-- the worker's own statements and the queue's leases, but its newest place
\echo 'step:worker' 0
CREATE TABLE carry_from.place AS
  SELECT f.node, f.id, f.lo, f.after, f.pos FROM carry_from.f f
   WHERE f.source = 'worker' AND f.by = :'worker' AND f.kind = 'stream_place' ORDER BY f.id DESC LIMIT 1;
INSERT INTO carry_from.left_fact
  SELECT f.node, f.id, 'worker' FROM carry_from.f f
   WHERE ((f.source = 'worker' AND f.kind IN ('run', 'cursor', 'stream_place', 'window_held')) OR (f.source = 'queue' AND f.op = 'lease'))
     AND NOT EXISTS (SELECT 1 FROM carry_from.place p WHERE p.node = f.node AND p.id = f.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = f.node);

-- marks: the clock's lapse marks and a gate's landed meter, which only the machine wrote; the new core counts meters in the used-day
-- table and keeps no mark on a record
INSERT INTO carry_from.left_fact
  SELECT f.node, f.id, 'marks' FROM carry_from.f f
   WHERE ((f.source = 'clock' AND f.op = 'lapse.mark') OR f.source LIKE 'landed:%')
     AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = f.node);

-- answers
\echo 'step:answers' 0
SET enable_nestloop = off;   -- one hash join over the facts, not a look-up for each of them
INSERT INTO carry_from.left_fact
  SELECT f.node, f.id, 'answers' FROM carry_from.f f
   WHERE f.source = 'core' AND f.kind = 'receipt' AND f.at < now() - make_interval(days => public.core_keep_days('answers_keep_days'))
     AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = f.node) ON CONFLICT DO NOTHING;
RESET enable_nestloop;

-- events, by core_events_end's own condition
\echo 'step:events' 0
CREATE TABLE carry_from.named AS SELECT DISTINCT cause AS id FROM carry_from.f WHERE cause IS NOT NULL;
ANALYZE carry_from.named;
-- the term's end, once: core_events_since() sets its own search_path, so in the statement below it would run once a fact
SELECT least(public.core_events_since(), coalesce((SELECT min(since) FROM carry_from.kept_place), '-infinity') - interval '1 hour') AS events_before \gset
INSERT INTO carry_from.left_fact
  SELECT f.node, f.id, 'events' FROM carry_from.f f
   WHERE left(f.source, 7) = 'broker:' AND f.kind = 'hook' AND NOT f.ended AND f.by = :'conn'
     AND f.at < :'events_before'::timestamptz
     AND NOT EXISTS (SELECT 1 FROM carry_from.held h WHERE h.id = f.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.named c WHERE c.id = f.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = f.node) ON CONFLICT DO NOTHING;

-- repeats
\echo 'step:repeats' 0
CREATE TABLE carry_from.read_upto AS   -- the worker's place: its kept row first, else its newest place fact; none, and nothing is a repeat
  SELECT lo, after FROM (SELECT k.lo, k.after, 1 AS o FROM carry_from.kept_place k WHERE k.lo IS NOT NULL
                         UNION ALL SELECT p.lo, coalesce(p.after, 0), 2 FROM carry_from.place p WHERE p.lo IS NOT NULL ORDER BY 3 LIMIT 1) x;
CREATE TABLE carry_from.at_position AS   -- a row when that place is a position and not a transaction: then no transaction says what is unread
  SELECT 1 AS yes WHERE EXISTS (SELECT 1 FROM carry_from.kept_place k WHERE k.lo IS NULL)
      OR (NOT EXISTS (SELECT 1 FROM carry_from.kept_place) AND EXISTS (SELECT 1 FROM carry_from.place p WHERE p.pos IS NOT NULL));
CREATE INDEX ON carry_from.ran (id);
INSERT INTO carry_from.left_fact
  SELECT x.node, x.id, 'repeats' FROM (
    SELECT f.node, f.id, f.tx, f.rep, lag(f.rep) OVER (PARTITION BY f.node, f.source, f.map ORDER BY f.id) AS before
      FROM carry_from.f f WHERE f.rep IS NOT NULL) x, carry_from.read_upto r
   WHERE x.rep = x.before AND (x.tx, x.id) <= (r.lo, r.after)
     AND NOT EXISTS (SELECT 1 FROM carry_from.named c WHERE c.id = x.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.held h WHERE h.id = x.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.ran h WHERE h.id = x.id)
     AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = x.node) ON CONFLICT DO NOTHING;

-- halves
\echo 'step:halves' 0
CREATE TABLE carry_from.gone_lid AS
  SELECT DISTINCT o.op, o.lid FROM carry_from.left_node g JOIN carry_from.f o ON o.node = g.id
   WHERE o.source = 'core' AND o.op IN ('link.add', 'link.remove', 'link.until');
INSERT INTO carry_from.left_fact
  SELECT f.node, f.id, 'halves' FROM carry_from.f f JOIN carry_from.gone_lid l ON l.op = f.op AND l.lid = f.lid
   WHERE f.source = 'core' AND NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = f.node) ON CONFLICT DO NOTHING;
ANALYZE carry_from.left_fact;

-- what is carried: the records kept, by a hash the copy joins each piece to
\echo 'step:kept' 0
CREATE TABLE carry_from.kept (id uuid PRIMARY KEY);
INSERT INTO carry_from.kept SELECT n.id FROM carry_from.n n WHERE NOT EXISTS (SELECT 1 FROM carry_from.left_node g WHERE g.id = n.id);
ANALYZE carry_from.kept;

-- each class before the copy, its records and its facts, then the records left by kind: lines «<name> <count>», the carry adds seconds
-- The names are written whole here; a kind is named only when a package in the base declares it, any other is «other»
CREATE TABLE carry_from.said (class text PRIMARY KEY, records text, facts text);
INSERT INTO carry_from.said VALUES ('queue', 'left:queue:records', 'left:queue:facts'), ('versions', 'left:versions:records', 'left:versions:facts'),
  ('releases', 'left:releases:records', 'left:releases:facts'), ('worker', 'left:worker:records', 'left:worker:facts'),
  ('answers', 'left:answers:records', 'left:answers:facts'), ('events', 'left:events:records', 'left:events:facts'),
  ('halves', 'left:halves:records', 'left:halves:facts'), ('marks', 'left:marks:records', 'left:marks:facts'),
  ('repeats', 'left:repeats:records', 'left:repeats:facts');
SELECT x.name || ' ' || sum(x.n) FROM (
  SELECT s.records AS name, count(DISTINCT g.id) AS n FROM carry_from.left_node g JOIN carry_from.said s USING (class) GROUP BY 1
  UNION ALL SELECT s.facts, count(f.id) FROM carry_from.left_node g JOIN carry_from.said s USING (class) JOIN carry_from.f f ON f.node = g.id GROUP BY 1
  UNION ALL SELECT s.facts, count(*) FROM carry_from.left_fact g JOIN carry_from.said s USING (class) GROUP BY 1
  UNION ALL SELECT CASE WHEN n.kind IN (SELECT kname FROM carry_from.declared) THEN 'left:kind:' || n.kind ELSE 'left:kind:other' END, count(*)
              FROM carry_from.left_node g JOIN carry_from.n n ON n.id = g.id GROUP BY n.kind) x
 GROUP BY x.name ORDER BY x.name LIMIT 200;

-- what must be 0 before the copy begins
-- A tie from a kept record to a left one, by the class left and the tie's kind. A grant on a left record (1 member, 2 see, 3 change) is
-- that record's own row and stays behind with it; so do a version's filing (5) and its 110.
CREATE TABLE carry_from.tie AS
  SELECT g.class, l.kind, count(*) AS n FROM carry_from.l l JOIN carry_from.left_node g ON g.id = l.dst
   WHERE l.kind NOT IN (1, 2, 3) AND NOT (g.class = 'versions' AND l.kind IN (5, 110))
     AND EXISTS (SELECT 1 FROM carry_from.kept k WHERE k.id = l.src)
   GROUP BY 1, 2;
SELECT 'must:tie:' || t.class || ':' || t.kind || ' ' || t.n FROM carry_from.tie t ORDER BY 1 LIMIT 50;
-- Unread counts only what an automation can wait for: a version, a release, an outside event. Queue items, the worker's statements,
-- marks, answers and halves are the machine's own record of work already done: no automation waits for them. The worker's place is the one
-- it kept last (read_upto): from step 136 that is its own newest row of run_kept, as place.sql takes it, and the newest place fact is older.
SELECT
  (SELECT coalesce(sum(n), 0) FROM carry_from.tie) AS ties_to_left,
  (SELECT count(*) FROM (SELECT f.node, f.id, f.tx FROM carry_from.f f JOIN carry_from.left_node g ON g.id = f.node
                          WHERE g.class IN ('versions', 'releases', 'events')
                          UNION ALL SELECT f.node, f.id, f.tx FROM carry_from.f f JOIN carry_from.left_fact g ON g.node = f.node AND g.id = f.id
                          WHERE g.class IN ('versions', 'releases', 'events')) x,
          carry_from.read_upto p WHERE NOT EXISTS (SELECT 1 FROM carry_from.at_position) AND (x.tx, x.id) > (p.lo, coalesce(p.after, 0))) AS unread,
  (SELECT count(*) FROM (SELECT f.node, f.kind FROM carry_from.left_fact g JOIN carry_from.f f ON f.node = g.node AND f.id = g.id
                          WHERE g.class = 'worker' AND f.source = 'worker' GROUP BY 1, 2) w
     WHERE NOT EXISTS (SELECT 1 FROM carry_from.kept_said k WHERE k.node = w.node AND k.kind = w.kind)) AS not_in_run_kept,
  (SELECT count(*) FROM carry_from.left_node g JOIN carry_from.n n ON n.id = g.id WHERE n.by NOT IN (:'worker', :'operator')
      AND g.class IN ('queue')) AS written_by_a_person
\gset must_
\echo must:ties_to_left :must_ties_to_left
\echo must:left_unread :must_unread
\echo must:not_in_run_kept :must_not_in_run_kept
\echo must:written_by_a_person :must_written_by_a_person
SELECT (:must_ties_to_left + :must_unread + :must_not_in_run_kept + :must_written_by_a_person) = 0 AS fine \gset
\if :fine
\else
  DO $$ BEGIN RAISE EXCEPTION 'left behind' USING ERRCODE = '23514'; END $$;
\endif
