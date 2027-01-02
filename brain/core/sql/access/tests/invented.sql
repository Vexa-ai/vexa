-- The half of the invented Brains that lies in the database: they are put in by one statement, and somebody comes into one and tries an act there. No Right is worked out here.
-- A case, as invented.py writes it: {"brain", "all", "nodes": [[name, Kind, whose, stands, closed, ended, inside only]], "links": [[from, to, kind, by, ends in so many hours]], "jobs": {agent: Node},
-- "yes", "asked": [[who, Group, Right, by]], "came": [[Connection, whose]]}. all: which Group is the one of the whole Brain, if any is. yes: everybody said that they want into every Group. asked: two hours ago
-- this one asked them in. came: an event of this person's mail. by: the whole Brain, unless somebody is named. Things are called by names; here they become ids. A test loads this into a database of its own, and nothing else does.
CREATE SCHEMA tried;
CREATE TABLE tried.called (brain text, name text, id uuid NOT NULL, PRIMARY KEY (brain, name));

CREATE FUNCTION tried.id(brain text, name text) RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN $2 IS NOT NULL THEN coalesce((SELECT c.id FROM tried.called c WHERE c.brain = $1 AND c.name = $2), md5($1 || '/' || $2)::uuid) END $$;

-- ---- Put in, past every guard

CREATE FUNCTION tried.fill(cases jsonb) RETURNS void LANGUAGE plpgsql SET session_replication_role = replica AS $$
BEGIN
  INSERT INTO tried.called                                                                 -- the Group a person has for themselves: the core finds it by a name, from which its id follows
    SELECT b, n->>0, CASE WHEN n->>0 = c->>'all' THEN core_all_group() WHEN n->>1 = 'Group' AND n->>2 IS NOT NULL THEN core_id_of_key(tried.id(b, n->>2), 'account-group:' || tried.id(b, n->>2)) ELSE tried.id(b, n->>0) END
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL (SELECT c->>'brain' AS b) its_name CROSS JOIN LATERAL jsonb_array_elements(c->'nodes') n;
  INSERT INTO node (id, body, by, owner, stands, closed, ended, inside_only)
    SELECT tried.id(b, n->>0), jsonb_build_object('kind', n->>1, 'name', n->>0)::text, whose, whose, tried.id(b, n->>3), (n->>4)::boolean, CASE WHEN (n->>5)::boolean THEN 1 END, coalesce((n->>6)::boolean, false)
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL (SELECT c->>'brain' AS b) its_name CROSS JOIN LATERAL jsonb_array_elements(c->'nodes') n
           CROSS JOIN LATERAL (SELECT CASE WHEN n->>1 IN ('Group', 'Note') AND n->>2 IS NULL THEN core_all_group() ELSE tried.id(b, coalesce(n->>2, n->>0)) END AS whose) its
    ON CONFLICT (id) DO UPDATE SET closed = excluded.closed;                                 -- that of the whole Brain is there
  INSERT INTO pass (key, account, until, said)                                              -- what each agent was let do
    SELECT encode(sha256(convert_to('program:' || its.id, 'UTF8')), 'hex'), its.id, 'infinity', '{"program": {"given": {"right": "change"}}}'
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL jsonb_array_elements(c->'nodes') n CROSS JOIN LATERAL (SELECT tried.id(c->>'brain', n->>0) AS id) its WHERE n->>1 = 'Program';
  INSERT INTO link (src, dst, kind, by, until)
    SELECT tried.id(c->>'brain', l->>0), tried.id(c->>'brain', l->>1), (l->>2)::smallint, coalesce(tried.id(c->>'brain', l->>3), core_all_group()), now() + make_interval(hours => (l->>4)::int) FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL jsonb_array_elements(c->'links') l;
  INSERT INTO fact (node, id, body, source, by)                                             -- what ended it
    SELECT tried.id(c->>'brain', n->>0), 1, '{"kind": "node.end"}', 'core', core_all_group() FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL jsonb_array_elements(c->'nodes') n WHERE (n->>5)::boolean;
  INSERT INTO fact (node, body, source, by)
    SELECT p.id, jsonb_build_object('consent', 'member', 'group', g.id, 'right', 'keep', 'until', now() + interval '1 day'), 'consent', p.id
      FROM jsonb_array_elements(cases) c JOIN tried.called p ON p.brain = c->>'brain' JOIN node n ON n.id = p.id AND n.kind = 'User' JOIN tried.called g ON g.brain = p.brain JOIN node x ON x.id = g.id AND x.kind = 'Group'
     WHERE (c->>'yes')::boolean;
  INSERT INTO fact (node, body, source, by, at)
    SELECT tried.id(b, y->>0), jsonb_build_object('consent', 'member', 'group', tried.id(b, y->>1), 'right', y->>2, 'until', now() + interval '1 day'), 'consent', tried.id(b, y->>3), now() - interval '2 hours'
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL (SELECT c->>'brain' AS b) its_name CROSS JOIN LATERAL jsonb_array_elements(c->'asked') y;
  INSERT INTO fact (node, body, source, by)
    SELECT tried.id(b, e->>0), jsonb_build_object('kind', 'hook', 'event_id', '1', 'whose', e->>1), 'broker:' || (e->>0), core_broker_account()
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL (SELECT c->>'brain' AS b) its_name CROSS JOIN LATERAL jsonb_array_elements(c->'came') e;
  INSERT INTO fact (node, body, source, by)                                                 -- whose Keepers sign in again before they act for it
    SELECT tried.id(c->>'brain', g), '{"op": "setting", "key": "keepers_sign_in_again", "value": true}', 'setting', core_all_group() FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL jsonb_array_elements_text(c->'again') g;
  INSERT INTO session (id, account, job, job_until, job_terms, first_job)                    -- each agent is also at a job: at a Node of `jobs`, else at its person, and so in that one's own Group
    SELECT tried.id(b, 'Session ' || (n->>0)), tried.id(b, n->>2), tried.id(b, coalesce(c->'jobs'->>(n->>0), n->>2)), now() + interval '1 day', jsonb_build_object('program', tried.id(b, n->>0)), now()
      FROM jsonb_array_elements(cases) c CROSS JOIN LATERAL (SELECT c->>'brain' AS b) its_name CROSS JOIN LATERAL jsonb_array_elements(c->'nodes') n WHERE n->>1 = 'Program';
  UPDATE node n SET holders = (SELECT must.holders FROM core_holders_of(ARRAY[n.id]) must) FROM jsonb_array_elements(cases) c JOIN tried.called x ON x.brain = c->>'brain' WHERE n.id = x.id;
END$$;

-- There is one Group of the whole Brain in a database, so Brains that have it come one after another: `alone` is called once, `clear` before each. Those whom every stand has would be in it too, so
-- they end, and nobody has a Right any more but who gets one here
CREATE TABLE tried.before (id uuid PRIMARY KEY);
CREATE FUNCTION tried.alone() RETURNS void LANGUAGE plpgsql SET session_replication_role = replica AS $$
BEGIN
  DELETE FROM link WHERE core_means(kind) IN ('right', 'limit', 'lies_in');
  UPDATE node SET ended = 1 WHERE core_kind_of_person(kind) OR kind IN ('Group', 'Note') AND id <> core_all_group();
  INSERT INTO tried.before SELECT id FROM node;
END$$;
CREATE FUNCTION tried.clear() RETURNS void LANGUAGE plpgsql SET session_replication_role = replica AS $$
BEGIN
  DELETE FROM link l WHERE core_means(l.kind) IN ('right', 'limit', 'lies_in') OR NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = l.src) OR NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = l.dst);
  DELETE FROM fact f WHERE NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = f.node);
  DELETE FROM session s WHERE NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = s.account);
  DELETE FROM pass p WHERE NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = p.account);
  DELETE FROM node n WHERE NOT EXISTS (SELECT 1 FROM tried.before b WHERE b.id = n.id);
  DELETE FROM tried.called;
END$$;

-- ---- Somebody comes

-- by: browser, signed in just now, or machine; program: an agent for its person; job: the same at its job. They go, and the next one may come in the same transaction
CREATE FUNCTION tried.person_of(agent uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER AS $$ SELECT n.owner FROM node n WHERE n.id = $1 $$;      -- before anybody came, no row is seen
CREATE FUNCTION tried.comes(b text, who text, by text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE me constant uuid := tried.id(b, who); person constant uuid := tried.person_of(tried.id(b, who));
BEGIN
  IF by = 'job' THEN PERFORM core_act_as(account => person, through => by, session => tried.id(b, 'Session ' || who), program => me);
  ELSIF by = 'program' THEN PERFORM core_act_as(account => me, through => by, acts_for => person);
  ELSIF by = 'long ago' THEN PERFORM core_act_as(account => me, through => 'browser');                            -- they signed in, and not just now
  ELSE PERFORM core_act_as(account => me, through => by, fresh => by = 'browser'); END IF;
END$$;
CREATE FUNCTION tried.goes() RETURNS void LANGUAGE sql AS $$ SELECT set_config('core.acting', '', true), set_config('core.caller', '', true) $$;

-- ---- And does something, written as the API writes it

-- 1: it passes. 0: there is no such thing for them, or they may not. -1: it can never be, whoever does it, or there is nothing to do. keep: it stays done, else nothing of it is kept
CREATE FUNCTION tried.act(b text, a jsonb, keep boolean) RETURNS int LANGUAGE plpgsql AS $$
DECLARE detail text; n int;
BEGIN
  SET CONSTRAINTS ALL DEFERRED;
  PERFORM tried.comes(b, a->>'who', a->>'by');
  n := tried.does(b, a);
  SET CONSTRAINTS ALL IMMEDIATE;                                                          -- what is asked at the end of a write is asked here
  -- What changed nothing is undone as well, with its locks: whoever held the shared one of Groups (access/locks.sql) from it and then asks for it alone could wait for another who does the same
  IF NOT keep OR coalesce(n, 0) = 0 THEN RAISE EXCEPTION 'nothing of it is kept' USING ERRCODE = 'TRIED', DETAIL = coalesce(n, 0)::text; END IF;
  PERFORM tried.goes();
  RETURN CASE WHEN n > 0 THEN 1 ELSE -1 END;
EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS detail = PG_EXCEPTION_DETAIL;
  IF SQLSTATE = 'TRIED' THEN RETURN CASE WHEN detail::int > 0 THEN 1 ELSE -1 END; END IF;
  IF SQLSTATE IN ('42501', 'VX004') OR SQLSTATE = '23514' AND detail = 'last_keeper' THEN RETURN 0; END IF;
  IF SQLSTATE IN ('23514', '22023') OR SQLSTATE LIKE 'VX%' THEN RETURN -1; END IF;
  RAISE;                                                                                  -- a fault, and no answer
END$$;

-- Of these acts the first that passes is done and stays done. -> its place in the list, from 0; NULL: none of them passes
CREATE FUNCTION tried.first(b text, acts jsonb) RETURNS int LANGUAGE plpgsql AS $$
BEGIN
  FOR nth IN 0 .. jsonb_array_length(acts) - 1 LOOP IF tried.act(b, acts->nth, true) = 1 THEN RETURN nth; END IF; END LOOP;
  RETURN NULL;
END$$;

-- How many things it changed
CREATE FUNCTION tried.does(b text, a jsonb) RETURNS int LANGUAGE plpgsql AS $$
DECLARE about constant uuid := tried.id(b, a->>'what'); goes constant uuid := tried.id(b, a->>'to'); other constant uuid := tried.id(b, a->>'other'); gets constant int := (a->>'right')::int; n int := 1; made uuid;
BEGIN
  CASE a->>'act'
    WHEN 'give'       THEN INSERT INTO link (src, dst, kind) VALUES (other, about, gets + 1) ON CONFLICT (src, kind, dst) DO NOTHING RETURNING 1 INTO n;
    WHEN 'take'       THEN SELECT count(*) INTO n FROM unnest(ARRAY[2, 3, 4]) k WHERE core_end_link(other, about, k);
    WHEN 'limit'      THEN INSERT INTO link (src, dst, kind) VALUES (other, about, gets + 11) ON CONFLICT (src, kind, dst) DO NOTHING RETURNING 1 INTO n;
    WHEN 'lift'       THEN SELECT count(*) INTO n FROM unnest(ARRAY[11, 12, 13]) k WHERE core_end_link(other, about, k);
    WHEN 'share'      THEN INSERT INTO link (src, dst, kind) VALUES (about, goes, 7) ON CONFLICT (src, kind, dst) DO NOTHING RETURNING 1 INTO n;
    WHEN 'take_out'   THEN n := core_end_link(about, goes, 7)::int;
    WHEN 'tie'        THEN INSERT INTO link (src, dst, kind) VALUES (about, goes, (a->>'kind')::smallint) ON CONFLICT (src, kind, dst) DO NOTHING RETURNING 1 INTO n;
    WHEN 'mark'       THEN UPDATE node SET inside_only = true, rev = rev + 1 WHERE id = about AND NOT inside_only RETURNING 1 INTO n;
    WHEN 'accept'     THEN n := cardinality(core_accept(about));
    WHEN 'for_good'   THEN UPDATE link SET until = NULL WHERE src = other AND dst = about AND until IS NOT NULL AND core_means(kind) = 'right' RETURNING 1 INTO n;
    WHEN 'edit'       THEN UPDATE node SET body = (body::jsonb || '{"title": "written anew"}')::text, rev = rev + 1 WHERE id = about RETURNING 1 INTO n;
    WHEN 'close'      THEN PERFORM core_close_group(about, (a->>'closed')::boolean);
    WHEN 'move'       THEN PERFORM tried.moves(about, goes);
    WHEN 'end'        THEN IF a->>'what' = a->>'who' THEN PERFORM core_end_account(about); ELSE n := (core_end_node(about, 'person') IS NOT NULL)::int; END IF;
    WHEN 'bring_back' THEN n := (core_bring_back(about, 'person') IS NOT NULL)::int;
    WHEN 'write'      THEN SELECT m.id INTO made FROM core_make_at(NULL, '{"kind": "Note"}', beside => goes) m;
    WHEN 'make'       THEN SELECT m.id INTO made FROM core_make_at(NULL, '{"kind": "Group"}', beside => goes) m;
  END CASE;
  IF made IS NOT NULL THEN INSERT INTO tried.called VALUES (b, a->>'other', made); END IF;
  RETURN n;
END$$;

-- No door of the core moves a Group: the owner of the database writes it, and the guards judge whoever acts
CREATE FUNCTION tried.moves("group" uuid, "to" uuid) RETURNS void LANGUAGE sql SECURITY DEFINER AS $$ UPDATE node SET stands = $2 WHERE id = $1 $$;

GRANT USAGE ON SCHEMA tried TO core_app;
GRANT SELECT, INSERT ON tried.called TO core_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA tried TO core_app;
