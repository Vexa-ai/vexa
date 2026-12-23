-- core/sql/07-record.sql · the change record. Every node create and edit, and every link added, removed or given another end
-- time, leaves a fact with source `core`: who and when, written by the database, never by the application.
-- Proven by: A7 (33 checks: counts match, a removed link stays provable, the link table rebuilds from the facts with 0 differences,
-- no forging, no skipping). A7 ran with bigint ids, without the rules and the walls; here it runs with both.
SET ROLE core_owner;

CREATE SEQUENCE link_rec_seq;      -- the pair number that joins the two halves of a link record

-- a `core` record can be written only by core_rec (the two functions below run as it)
CREATE FUNCTION fact_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.source = 'core' OR left(NEW.source, 5) = 'core:') AND current_user <> 'core_rec' THEN
    RAISE EXCEPTION 'source "core" is written by the database only' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_source_guard BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_source_guard();

-- A node: one fact per create, one per edit. An edit keeps the whole previous body (large pages edited often: not measured).
-- A create at a key also keeps the key, and its space for a group's key space: core_node_key and core_node_space_key set
-- core.key for this transaction; any role can set a setting, so the key is kept only when it derives exactly this id.
CREATE FUNCTION node_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kk jsonb := nullif(current_setting('core.key', true), '')::jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF kk IS NOT NULL AND NEW.id IS DISTINCT FROM (CASE WHEN kk ? 'space' THEN public.core_space_key_id((kk->>'space')::uuid, kk->>'key')
                                                       ELSE public.core_key_id_of(public.core_caller(), kk->>'key') END) THEN
      kk := NULL;
    END IF;
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.create', 'rev', NEW.rev)
      || CASE WHEN kk IS NULL THEN '{}'::jsonb ELSE jsonb_strip_nulls(jsonb_build_object('key', kk->>'key', 'space', kk->>'space')) END, 'core');
  ELSE
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev, 'prev', OLD.body), 'core');
  END IF;
  RETURN NULL;
END$$;
-- a key record on node n: `node.key` (a key made before keys were kept, proven later by its hash) or `key.alias` (a key that now
-- names n). With no space, the key is in its writer's own space (the record's by), as on node.create. Only the core's own key
-- functions call it (51-key-records.sql); core_app has no EXECUTE.
CREATE FUNCTION core_key_rec(n uuid, op text, key text, space uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF op NOT IN ('node.key', 'key.alias') THEN RAISE EXCEPTION 'not a key record' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_strip_nulls(jsonb_build_object('op', op, 'key', key, 'space', space)), 'core');
END$$;
REVOKE ALL ON FUNCTION core_key_rec(uuid, text, text, uuid) FROM PUBLIC;
-- A link: two half-facts, one on each end. Each carries the action, the kind, which side it is, and a pair number; never the
-- other end. Whoever may see both ends can join the halves. (When the actor is the hidden end, `by` names it: that is the record's job.)
CREATE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; op text; b jsonb;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; op := 'link.remove';
  ELSIF TG_OP = 'INSERT' THEN r := NEW; op := 'link.add';
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NULL; END IF;
    r := NEW; op := 'link.until';
  END IF;
  b := jsonb_build_object('op', op, 'lid', nextval('public.link_rec_seq'), 'kind', r.kind);
  IF op <> 'link.remove' AND r.until IS NOT NULL THEN b := b || jsonb_build_object('until', r.until); END IF;
  IF op <> 'link.remove' AND r.kind IN (2, 3) AND r.until <= now() THEN b := b || '{"lapsed": true}'::jsonb; END IF;   -- C6, decision 14: a grant written with an end already past is on the record as lapsed at once; the clock writes no second one
  INSERT INTO public.fact (node, body, source) VALUES (r.src, b || '{"side": "src"}'::jsonb, 'core'), (r.dst, b || '{"side": "dst"}'::jsonb, 'core');
  RETURN NULL;
END$$;
CREATE TRIGGER node_rec AFTER INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_rec();
CREATE TRIGGER link_rec AFTER INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_rec();
GRANT INSERT ON fact TO core_rec;
GRANT USAGE ON SEQUENCE fact_id_seq, link_rec_seq TO core_rec;

-- The links as the facts alone tell them. For the owner: an upkeep and audit tool, not an application read.
-- (uuid has no max() in Postgres 16, so the ends are picked with array_agg; A7 used max() on bigint.)
CREATE VIEW link_events AS      -- one pass over the half-records, grouped by pair number
  SELECT (body->>'lid')::bigint AS lid, max(body->>'op') AS op, max((body->>'kind')::smallint) AS kind,
         (array_agg(node) FILTER (WHERE body->>'side' = 'src'))[1] AS src, (array_agg(node) FILTER (WHERE body->>'side' = 'dst'))[1] AS dst,
         max((body->>'until')::timestamptz) AS until, (array_agg("by"))[1] AS "by", max(at) AS at
  FROM fact WHERE source = 'core' AND body ? 'lid' GROUP BY 1;
CREATE VIEW link_replayed AS    -- per link: its latest event says whether it exists and its end time; its latest add says who added it and when
  SELECT src, dst, kind, until, "by", at FROM (
    SELECT src, dst, kind,
           (array_agg(until ORDER BY lid DESC))[1] AS until, (array_agg(op ORDER BY lid DESC))[1] AS last_op,
           (array_agg("by" ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS "by",
           (array_agg(at ORDER BY lid DESC) FILTER (WHERE op = 'link.add'))[1] AS at
    FROM link_events GROUP BY src, kind, dst) e
  WHERE last_op <> 'link.remove';
CREATE VIEW link_replay_diff AS
  (SELECT 'in link, not in replay' AS what, * FROM (SELECT src, dst, kind, until, by, at FROM link EXCEPT SELECT * FROM link_replayed) a)
  UNION ALL
  (SELECT 'in replay, not in link', * FROM (SELECT * FROM link_replayed EXCEPT SELECT src, dst, kind, until, by, at FROM link) b);

-- the record functions run as core_rec, not as the owner. Giving a function away needs, for a role that is not a superuser:
-- the right to SET ROLE to the new owner, and the new owner's CREATE on the schema. Both are given for these two statements
-- only and taken back in the same transaction, so afterwards nobody can become core_rec and it can create nothing, as before.
RESET ROLE;
BEGIN;
-- core_owner (the functions' owner) hands them over: it may SET ROLE core_rec for this transaction only; the installing role needs
-- no inherited ownership (step 13: SET only)
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION node_rec() OWNER TO core_rec;
ALTER FUNCTION link_rec() OWNER TO core_rec;
ALTER FUNCTION core_key_rec(uuid, text, text, uuid) OWNER TO core_rec;
-- core_key_alias and core_key_learn run as core_owner and call it: its EXECUTE for core_owner is granted after the owner change,
-- as core_rec (an owner change moves the old owner's grants to the new owner)
SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_key_rec(uuid, text, text, uuid) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;
