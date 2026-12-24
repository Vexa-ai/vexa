-- State core: the data layer. GENERATED from core/sql by core/build-schema.sh; do not edit.
-- To install, run core/install.sh <db> (it loads the same files in the same order, as a superuser or a managed server's administrator: core/sql/01-roles.sql).

-- ============================================================ core/sql/01-roles.sql
-- core/sql/01-roles.sql · the three roles. Run by a superuser, or by a role that is not one and holds CREATEROLE, CREATEDB and
-- BYPASSRLS and owns the database (a managed server's administrator; PostgreSQL 16 or later; spikes/o3-managed-pg).
--   core_owner  owns every table and function. No login. The walls (08) do not apply to it: its functions are the only way round them.
--   core_app    the application. Login. Walls forced. May do only what the grants in these files say.
--   core_rec    writes the change record (07). No login; nobody can become it.
-- Proven by: A6 (the application role cannot break a rule), A7 (a no-login record role), A9b (owner-rights functions under walls).
-- A9b ran with a superuser as owner; here the owner is an ordinary role that bypasses row security, which is all it needs.
DO $$BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_owner') THEN CREATE ROLE core_owner NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_app')   THEN CREATE ROLE core_app LOGIN; END IF;   -- its password is set by install.sh, never here
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_rec')   THEN CREATE ROLE core_rec NOLOGIN BYPASSRLS; END IF;
END$$;
-- The installing role acts as the owner (every later file: SET ROLE core_owner) and as the application (core/bootstrap.sql: SET
-- LOCAL ROLE core_app). A superuser needs no grant for that. Any other role does: since PostgreSQL 16 creating a role gives ADMIN
-- on it, not SET or INHERIT. core_app must have been created by this same role (here or before the install), or this line refuses.
GRANT core_owner, core_app TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;   -- SET only: every file SETs ROLE explicitly
SELECT format('ALTER DATABASE %I OWNER TO core_owner', current_database()) \gexec
-- as core_owner, the database's owner (so a member of pg_database_owner, which owns schema public since PostgreSQL 15): an installing
-- role that only may SET ROLE to core_owner (no INHERIT, step 13) is not the schema's owner itself
SET ROLE core_owner;
-- the installing role keeps CONNECT by name, granted by the new owner: it would otherwise rely on inheriting ownership, and a
-- managed server revokes CONNECT from PUBLIC (step 13; a grant made before the owner change folds into the owner's own rights)
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), session_user) \gexec
ALTER SCHEMA public OWNER TO core_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- no function of the core is callable unless a later file grants it by name
ALTER DEFAULT PRIVILEGES FOR ROLE core_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO PUBLIC;
RESET ROLE;

-- ============================================================ core/sql/02-ids.sql
-- core/sql/02-ids.sql · who is calling, and the ids the core creates.
SET ROLE core_owner;

-- The caller: a setting on the transaction. The API sets it after it has checked who is calling:
--   SELECT set_config('core.caller', '<the caller's node id>', true);
-- The database trusts the application for this (A9 finding 5). Every write reads it; none takes a caller id as an argument.
-- Proven by: A6 (no caller: refused; a caller that is not an id: refused).
CREATE FUNCTION core_caller() RETURNS uuid LANGUAGE plpgsql STABLE AS $$
DECLARE v text := current_setting('core.caller', true);
BEGIN
  IF v IS NULL OR v = '' THEN RAISE EXCEPTION 'no caller set' USING ERRCODE = '42501'; END IF;
  RETURN v::uuid;
END$$;

-- Every id the core creates is a time-ordered uuid (the uuidv7 layout): 48 bits of milliseconds, the version, then random bits.
-- "Newest first by id" then works with no extra index. Postgres 16 has no uuidv7(); this is the one place ids are made.
-- A person's node id comes from outside (identity's account id) and may be any uuid.
-- Proven by: A10 (time-ordered uuid: at most 1.16 times bigint on any gated read, list or closure write).
CREATE FUNCTION core_new_id() RETURNS uuid LANGUAGE sql VOLATILE AS $$
  SELECT overlay(replace(gen_random_uuid()::text, '-', '')
                 placing lpad(to_hex((extract(epoch FROM clock_timestamp()) * 1000)::bigint), 12, '0') || '7' from 1 for 13)::uuid
$$;
GRANT EXECUTE ON FUNCTION core_caller(), core_new_id() TO core_app, core_rec;

-- ============================================================ core/sql/03-tables.sql
-- core/sql/03-tables.sql · the three tables that hold all truth, and closure, which is derived.
-- Proven by: A1 (three tables match the first spike's speed), A16 (two kinds, the `by` foreign key), A10 (uuid ids).
SET ROLE core_owner;

-- "all" is the node every caller is in. It is never stored in closure. Its id is fixed:
--   00000000-0000-0000-0000-000000000001
-- The first operator is named at install (FIRST_OPERATOR_EMAIL); core/bootstrap.sql creates "all", that node and the operator's group.

CREATE TABLE node (
  id   uuid PRIMARY KEY DEFAULT core_new_id(),        -- a person's node id is their identity account id
  body text NOT NULL,
  rev  int  NOT NULL DEFAULT 1,                        -- a stale edit is refused (06-rules)
  by   uuid NOT NULL DEFAULT core_caller() REFERENCES node,   -- stamped from the caller; the writer is a node (A16: no measurable cost)
  at   timestamptz NOT NULL DEFAULT now()
);

-- One table in three parts by kind. The walls (08) need the grants apart from the rest: a wall on `link` may not read `link`
-- itself, and every wall reads grants (A9 finding 3; A9b ran this layout). Nothing else depends on the parts.
CREATE TABLE link (
  src   uuid NOT NULL REFERENCES node,
  dst   uuid NOT NULL REFERENCES node,
  kind  smallint NOT NULL,                  -- 1 member · 2 see · 3 change · 4 same-as · 5 in · 100+ declared by setups
  until timestamptz,                        -- end time, grants only: never on member or in (A6 rule 4)
  by    uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (src, kind, dst),
  CHECK (until IS NULL OR kind IN (2, 3))
) PARTITION BY RANGE (kind);
CREATE TABLE link_member PARTITION OF link FOR VALUES FROM (MINVALUE) TO (2);   -- kind 1
CREATE TABLE link_grant  PARTITION OF link FOR VALUES FROM (2) TO (4);          -- kinds 2 and 3: see, change
CREATE TABLE link_other  PARTITION OF link FOR VALUES FROM (4) TO (MAXVALUE);   -- same-as, in, and every kind a setup declares
CREATE INDEX link_back ON link (dst, kind, src);
CREATE INDEX link_grant_list ON link_grant (src, dst);   -- list: one probe per group the caller is in (A3: "two passes plus one small index")

CREATE TABLE fact (
  node   uuid NOT NULL REFERENCES node,
  id     bigserial,                         -- a per-table counter, so "latest facts of a node" reads straight from the key (A14)
  body   jsonb NOT NULL,
  source text NOT NULL,
  by     uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (node, id)
);                                          -- append-only (06-rules)

-- Derived from link WHERE kind IN (1, 5), each kind on its own. Written only by the trigger in 04-closure.sql.
-- kind 1 (member): anc is a group that node is a member of; read on the caller's side of the access check.
-- kind 5 (in):     anc is a collection that node is in; read on the node's side. The two kinds are never joined.
-- paths = the number of distinct paths of that one kind from node to anc, so a remove is exact without recomputing (A2).
CREATE TABLE closure (
  node  uuid NOT NULL,
  kind  smallint NOT NULL CHECK (kind IN (1, 5)),
  anc   uuid NOT NULL,
  paths bigint NOT NULL CHECK (paths > 0),
  PRIMARY KEY (node, kind, anc)
);
CREATE INDEX closure_back ON closure (anc, kind, node);

-- The home of the collection depth setting: one row, written only by the owner, value decided by global.
-- NULL = no limit. It applies to `in` only; `member` nests all the way up (A16).
CREATE TABLE core_setting (key text PRIMARY KEY, val int);
INSERT INTO core_setting VALUES ('in_depth', NULL);

-- What the application may do. It can never name by, at, a fact id, or a free rev: the columns are not granted (A6 rule 6).
GRANT SELECT ON node, link, link_grant, fact, closure, core_setting TO core_app;   -- link_grant: the walls read it as the caller
GRANT INSERT (id, body) ON node TO core_app;
GRANT UPDATE (body, rev) ON node TO core_app;
GRANT INSERT (src, dst, kind, until) ON link TO core_app;
GRANT UPDATE (until) ON link TO core_app;
GRANT DELETE ON link TO core_app;
GRANT INSERT (node, body, source) ON fact TO core_app;
GRANT USAGE ON SEQUENCE fact_id_seq TO core_app;

-- ============================================================ core/sql/04-closure.sql
-- core/sql/04-closure.sql · closure is kept by the database, exactly, for both kinds. No application code writes it.
-- Proven by: A2 (path counts; 0 differences after 10,000 random and 16,000 concurrent operations), A16 (two kinds, one lock per kind,
-- collection depth), A10 (uuid ids). A11: finer locks were not worth it; one lock per kind stays.
SET ROLE core_owner;

-- One body for both kinds; each kind has its own write lock (7001 member, 7005 in), so the two do not wait for each other.
-- A cycle is refused per kind. A loop that mixes the kinds is not a cycle: no walk follows both.
CREATE FUNCTION link_closure() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid; d uuid; k smallint; sgn int; maxd int; up int; dn int;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF (NEW.src, NEW.dst, NEW.kind) IS DISTINCT FROM (OLD.src, OLD.dst, OLD.kind) THEN
      RAISE EXCEPTION 'a link''s ends and kind cannot change' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'INSERT' THEN s := NEW.src; d := NEW.dst; k := NEW.kind; sgn := 1; ELSE s := OLD.src; d := OLD.dst; k := OLD.kind; sgn := -1; END IF;
  IF k NOT IN (1, 5) THEN RETURN NULL; END IF;
  PERFORM pg_advisory_xact_lock(7000 + k);   -- writes of one kind are serialised
  IF sgn = 1 THEN
    IF d = '00000000-0000-0000-0000-000000000001' THEN RAISE EXCEPTION '"all" is implicit: nothing is stored in it' USING ERRCODE = '23514'; END IF;
    IF s = d OR EXISTS (SELECT 1 FROM public.closure WHERE node = d AND kind = k AND anc = s) THEN
      RAISE EXCEPTION '% cycle', CASE k WHEN 1 THEN 'member' ELSE 'in' END USING ERRCODE = '23514';
    END IF;
    IF k = 5 THEN                            -- collection depth: `in` only
      SELECT val INTO maxd FROM public.core_setting WHERE key = 'in_depth';
      IF maxd IS NOT NULL THEN
        WITH RECURSIVE u(n, h) AS (SELECT d, 0 UNION ALL SELECT l.dst, u.h + 1 FROM u JOIN public.link l ON l.src = u.n AND l.kind = 5 WHERE u.h <= maxd)
          SELECT max(h) INTO up FROM u;
        WITH RECURSIVE w(n, h) AS (SELECT s, 0 UNION ALL SELECT l.src, w.h + 1 FROM w JOIN public.link l ON l.dst = w.n AND l.kind = 5 WHERE w.h <= maxd)
          SELECT max(h) INTO dn FROM w;
        IF dn + 1 + up > maxd THEN
          RAISE EXCEPTION 'collections nest at most % deep (this link would make %)', maxd, dn + 1 + up USING ERRCODE = '23514';
        END IF;
      END IF;
    END IF;
    -- every (descendant of s, ancestor of d) pair gains the product of the path counts
    INSERT INTO public.closure AS c (node, kind, anc, paths)
      SELECT x.node, k, y.anc, sum(x.paths * y.paths)
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 3
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = c.paths + EXCLUDED.paths;
  ELSE
    -- the same pairs lose the same product; a row that reaches zero is deleted
    WITH delta AS (
      SELECT x.node, y.anc, sum(x.paths * y.paths) AS n
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 2),
    gone AS (DELETE FROM public.closure c USING delta WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths = delta.n)
    UPDATE public.closure c SET paths = c.paths - delta.n FROM delta
      WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths > delta.n;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_closure_iud AFTER INSERT OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_closure();
CREATE TRIGGER link_closure_u  BEFORE UPDATE ON link FOR EACH ROW EXECUTE FUNCTION link_closure();

-- ============================================================ core/sql/05-access.sql
-- core/sql/05-access.sql · THE ACCESS CHECK, in one place, as functions with the owner's rights.
-- A caller may see a node when a `see` or `change` link, not past its end time, goes from the caller, any group the caller is a
-- member of (closure kind 1), or "all", to the node or any collection the node is in (closure kind 5). `change` includes `see`.
-- A grant on a group does not reach its members' own nodes. A grant held by a collection gives nothing to what is in it.
--
-- Proven by: A1 (the shape must start from the node's own grants), A16 (the split), A9b way (a) (these functions under walls;
-- known, accepted cost: up to 2.3 times on the cheapest reads), A3 (list: two passes with a floor, plus one small index),
-- A10 and A12 (how the shape is pinned, below).
--
-- No function takes a caller id: the caller is read from the transaction setting core.caller. None returns a body, a grant or a
-- membership. With no caller set: false, or no rows. A node that does not exist answers the same as one the caller may not see.
-- Every table is named with its schema and the search path is pinned, so a temporary table cannot stand in for one.
SET ROLE core_owner;

-- The caller's side: the caller, every group the caller is a member of, and "all". Used by the walls, once per query.
CREATE FUNCTION core_groups() RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16: an ended caller's side is empty
  RETURN ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
               UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
END$$;

-- core_may_see(node), core_may_change(node): one body, two kind ranges.
-- THE PINNED SHAPE. Two spellings matter and must not be "tidied":
--   COALESCE(a.src, a.src)   the pin: it stops the planner from starting at everything the caller's groups hold (for "all": every
--                            public node) and makes it start from the node's own few grants. It works for any id type
--                            (A1 wrote `a.src + 0`, which uuid does not have; A10 proved this spelling).
--   a.kind BETWEEN lo AND 3  never `IN (2,3)`: BETWEEN keeps the kind inside the index condition (A12 finding 3).
DO $do$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['see:2', 'change:3'] LOOP
    EXECUTE format($f$
    CREATE FUNCTION core_may_%1$s(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN %2$s AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- C16: an ended caller may nothing
    END$$ $f$, split_part(t, ':', 1), split_part(t, ':', 2));
  END LOOP;
END$do$;

-- (pin: the box test is OFFSET 0, one index probe per cgrant row: as a semi-join it hashed every grant, 45 ms at 100k)
-- core_list(before, lim): ids in the caller's own space (granted to the caller or to a group the caller is a member of; not "all"),
-- newest first by id, below the cursor `before` (NULL = from the top), at most 500.
-- It lists what is granted directly AND what is in a collection the caller's side holds a live grant on (any depth), A5's shape:
-- the few granted collections come from cgrant (11-cgrant.sql, derived), and each gives its newest lim contents from closure kind 5.
-- Direct grants: two passes (A3). Pass 1: the newest m grants of each group; the lim-th newest of those is a floor.
-- Pass 2: only the groups that reach the floor are scanned, and only down to it.
CREATE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  RETURN QUERY
    WITH g AS MATERIALIZED (SELECT u.id FROM unnest(ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1)) u(id)),
    m AS MATERIALIZED (SELECT greatest(1, ceil(2.0 * k / greatest(1, (SELECT count(*) FROM g))))::int AS m),
    top AS MATERIALIZED (SELECT g.id, x.dst FROM g,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = g.id AND a.dst < bf AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT (SELECT m.m FROM m)) x),
    b AS MATERIALIZED (SELECT coalesce((SELECT d.dst FROM (SELECT DISTINCT top.dst FROM top) d ORDER BY d.dst DESC OFFSET k - 1 LIMIT 1),
                                       '00000000-0000-0000-0000-000000000000') AS b),
    hot AS (SELECT DISTINCT top.id FROM top WHERE top.dst >= (SELECT b.b FROM b)),
    direct AS (SELECT DISTINCT x.dst FROM hot h,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = h.id AND a.dst < bf AND COALESCE(a.dst, a.dst) >= (SELECT b.b FROM b)   -- pin: the floor is no index key (A17: link_back scanned every recent grant)
                        AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT k) x
             ORDER BY x.dst DESC LIMIT k),
    box AS (SELECT DISTINCT cg.dst FROM public.cgrant cg JOIN g ON cg.src = g.id
             WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0)),
    inbox AS (SELECT x.node AS dst FROM box,
             LATERAL (SELECT c.node FROM public.closure c WHERE c.anc = box.dst AND c.kind = 5 AND c.node < bf ORDER BY c.node DESC LIMIT k) x)
    SELECT u.dst FROM (SELECT direct.dst FROM direct UNION SELECT inbox.dst FROM inbox) u
    ORDER BY u.dst DESC LIMIT k;
END$$;

GRANT EXECUTE ON FUNCTION core_groups(), core_may_see(uuid), core_may_change(uuid), core_list(uuid, int) TO core_app;

-- ============================================================ core/sql/06-rules.sql
-- core/sql/06-rules.sql · the write rules, in the database. The application role cannot break one with plain SQL.
-- Proven by: A6 (81 checks) and its extension (who may add and end a link), A16 (the same on two kinds, both ends, node edit).
-- The spikes ran these as the caller. Here they run with the owner's rights, because under the walls (08) the caller cannot
-- see every row a rule must look at (for example: another holder's `change` link on the same node).
--
-- The rules:
--   1  a stale edit is refused: the writer states the revision it read (SET rev = <read> + 1)
--   2  a cycle is refused, per kind (04-closure)
--   3  a node always keeps one `change` link with no end time; its creator gets one, written by the database
--   4  no end time on a member or in link (the CHECK on link)
--   5  facts are append-only
--   6  by, at, rev are never supplied by the writer; any write with no caller is refused
--   7  a member or in link needs the right to change BOTH ends; who may end a link: below
SET ROLE core_owner;

-- every link write: a caller must be set, and the transaction must be read committed
-- (the rules take a lock and then look again; under a frozen snapshot the second look would be stale)
CREATE FUNCTION link_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'link writes run at read committed only' USING ERRCODE = '25001';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_guard BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION link_guard();

-- rule 3: a node always keeps at least one change link with no end time. Links with an end time are free and never count.
CREATE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;      -- removers of one node's change links go one at a time
    IF NOT EXISTS (SELECT 1 FROM public.link WHERE dst = OLD.dst AND kind = 3 AND until IS NULL) THEN
      RAISE EXCEPTION 'node % would be left with no change link', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_last_change AFTER UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_last_change();

-- rule 3: creating a node. The database adds the change link from its creator, in the same statement.
-- A group never holds `change` on itself: its creator does. (The group's `see` on itself is an ordinary grant its creator writes.)
CREATE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.link (src, dst, kind) VALUES (public.core_caller(), NEW.id, 3);
  RETURN NULL;
END$$;
CREATE TRIGGER node_owner AFTER INSERT ON node FOR EACH ROW EXECUTE FUNCTION node_owner();

-- rules 1 and 6: an edit needs the right to change the node and states the revision it expects; the database stamps who and when.
-- `SET rev = rev + 1` is a blind bump the database cannot tell from a stated revision: the API must always send the number it read.
CREATE FUNCTION node_edit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.id <> OLD.id THEN RAISE EXCEPTION 'a node''s id cannot change' USING ERRCODE = '23514'; END IF;
  IF NOT public.core_may_change(OLD.id) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), OLD.id USING ERRCODE = '42501';
  END IF;
  IF NEW.rev <> OLD.rev + 1 THEN     -- also catches an edit that states no revision (NEW.rev = OLD.rev)
    RAISE EXCEPTION 'stale edit: it expects revision %, the current one is % (an edit must SET rev = expected + 1)', NEW.rev - 1, OLD.rev
      USING ERRCODE = '23514', CONSTRAINT = 'node_rev';         -- the API answers it as stale_revision (C3a)
  END IF;
  NEW.by := public.core_caller(); NEW.at := now();
  RETURN NEW;
END$$;
CREATE TRIGGER node_edit BEFORE UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_edit();

-- rule 7: who may add and who may end a link.
--   member, in   add: change on BOTH ends.  end: the source itself (leaves), or change on either end.
--   see, change  add: change on the target. Making a grant last longer counts as adding it.
--                end: change on the target, or the holder giving up its own. Never the node's last lasting `change` (rule 3).
--   other kinds  add and end: change on the source.
CREATE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- Open question: any holder of `change` may end another holder's `change`, the creator's included.
      -- Current rule: allowed (except the node's last lasting one, rule 3). The creator has no standing above other editors.
      -- If the answer differs, this line is the one spot that changes.
      ok := r.src = me OR public.core_may_change(r.dst);
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;
CREATE TRIGGER link_rights BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_rights();

-- kind 6 `owned_by` (C7): beside link_rights, which already needs change on the source; this fires after it (name order)
CREATE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT (public.core_may_see(NEW.dst) OR EXISTS (SELECT 1 FROM public.link g
       WHERE g.src = NEW.dst AND g.dst = NEW.src AND g.kind IN (2, 3) AND (g.until IS NULL OR g.until > now()))) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the owner is neither seen by the caller nor a holder of see or change on the dependent',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 7 AND NOT public.core_may_change(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -7-> %): kind 7 needs change on its target', public.core_caller(), NEW.src, NEW.dst
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_rights_life BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (6, 7)) EXECUTE FUNCTION link_life_add();

-- rule 5: facts are append-only, by trigger (for every role, the owner included) and by privilege (for the application)
CREATE FUNCTION fact_append_only() RETURNS trigger LANGUAGE plpgsql AS
$$BEGIN RAISE EXCEPTION 'facts are append-only' USING ERRCODE = '23514'; END$$;
CREATE TRIGGER fact_no_change BEFORE UPDATE OR DELETE ON fact FOR EACH ROW EXECUTE FUNCTION fact_append_only();
CREATE TRIGGER fact_no_truncate BEFORE TRUNCATE ON fact FOR EACH STATEMENT EXECUTE FUNCTION fact_append_only();

-- ============================================================ core/sql/07-record.sql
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

-- ============================================================ core/sql/08-walls.sql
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

-- ============================================================ core/sql/09-gate.sql
-- core/sql/09-gate.sql · the gate: usage counted against a declared limit on a named node, exactly, under any number of callers.
-- A limit fact is {"meter": k, "limit": L}; a usage fact is {"meter": k, "use": n} (n may be negative: a release).
-- Over the limit the fact is refused (SQLSTATE VX001); usage with no limit declared is refused (VX002).
-- So "may this start" is the same call as "add the fact": there is no second call to forget.
-- Who may declare a limit or add usage: whoever may change the node (the walls, 08).
-- Proven by: A13 (64 callers to exhaustion, three runs: usage ended at exactly the limit; counter = rebuild from the facts).
-- Known limit, accepted: all callers on ONE node go one at a time (A13: 7.45 ms typical with 64 callers on one node,
-- synchronous_commit off; with durable writes the ceiling is the disk's and is not measured).
-- Not settled: two limit facts at the same instant apply in arrival order (A13 finding 4, not tested).
SET ROLE core_owner;

-- derived from fact, like closure from link: written only by the trigger below; rebuildable (view meter_rebuilt)
CREATE TABLE meter (
  node uuid   NOT NULL,
  key  text   NOT NULL,
  used bigint NOT NULL DEFAULT 0 CHECK (used >= 0),
  lim  bigint NOT NULL,
  PRIMARY KEY (node, key)
) WITH (fillfactor = 50);
CREATE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint; u bigint; l bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF a IS NULL THEN RETURN NEW; END IF;
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND used + a <= lim;   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF NOT FOUND THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_meter_i BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_meter();

-- the counter is seen by whoever may see the node (the same wall as node_see, 08)
GRANT SELECT ON meter TO core_app;
ALTER TABLE meter ENABLE ROW LEVEL SECURITY;
ALTER TABLE meter FORCE ROW LEVEL SECURITY;
CREATE POLICY meter_see ON meter FOR SELECT USING (
  EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = meter.node AND (a.until IS NULL OR a.until > now()))
  OR EXISTS (SELECT 1 FROM public.closure c JOIN public.link_grant a ON a.dst = c.anc
             WHERE c.node = meter.node AND c.kind = 5 AND (a.until IS NULL OR a.until > now())));

-- for the owner: what the counter must equal, from the facts alone, and the differences
CREATE VIEW meter_rebuilt AS
  SELECT node, body->>'meter' AS key, coalesce(sum((body->>'use')::bigint), 0)::bigint AS used,
         (array_agg((body->>'limit')::bigint ORDER BY id DESC) FILTER (WHERE body ? 'limit'))[1] AS lim
  FROM fact WHERE body ? 'meter' GROUP BY 1, 2;
CREATE VIEW meter_diff AS
  (SELECT node, key, used, lim FROM meter EXCEPT SELECT node, key, used, lim FROM meter_rebuilt)
  UNION ALL (SELECT node, key, used, lim FROM meter_rebuilt EXCEPT SELECT node, key, used, lim FROM meter);

-- ============================================================ core/sql/10-upkeep.sql
-- core/sql/10-upkeep.sql · closure upkeep, for the owner: check, compare (with path counts) and repair. A difference means a bug or a
-- hand edit: raise it, then repair. Meant for a schedule (what runs it is not decided here).
-- Proven by: A15 (planted faults found and fixed: a row deleted, a row added, a wrong path count; readers do not notice;
-- never TRUNCATE: it stops every read for the whole rebuild; a repair must end with fresh statistics).
-- A2's compare ignored path counts and missed a wrong count; this one does not.
SET ROLE core_owner;

-- core_closure_check(): how many closure rows fail the one-step rule. 0 means closure is right. Takes no lock: one statement
-- sees link and closure at the same moment. It needs no walk of the graph (A15's one-step check), so its cost does not grow
-- with the number of parallel routes. The rule: a row is right when
--   paths(node, anc) = [node is directly linked to anc] + the sum of paths(m, anc) over every m that node is directly linked to.
-- With no cycle in the links (04 refuses them) only the true closure satisfies this for every row.
-- It says WHETHER closure is wrong, not exactly where: one wrong row also fails the rows that are computed from it.
CREATE FUNCTION core_closure_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH e AS MATERIALIZED (SELECT q.kind, q.node, q.anc, sum(q.k)::bigint AS paths FROM (
      SELECT l.kind, l.src AS node, l.dst AS anc, 1::bigint AS k FROM public.link l WHERE l.kind IN (1, 5)
      UNION ALL
      SELECT l.kind, l.src, c.anc, c.paths FROM public.link l JOIN public.closure c ON c.node = l.dst AND c.kind = l.kind WHERE l.kind IN (1, 5)) q
    GROUP BY 1, 2, 3)
  SELECT count(*) FROM public.closure c FULL JOIN e ON c.kind = e.kind AND c.node = e.node AND c.anc = e.anc WHERE c.paths IS DISTINCT FROM e.paths
$$;

-- core_closure_rebuilt(): what closure must be, from the links alone, with path counts. It follows every path once, so its cost
-- grows with the sum of all path counts: fine for groups and collections as people build them (A15: 1.1 s for 659,000 rows),
-- not for a graph with millions of parallel routes. The diff and the repair below both read it.
CREATE FUNCTION core_closure_rebuilt() RETURNS TABLE (kind smallint, node uuid, anc uuid, paths bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up(kind, node, anc) AS (
    SELECT l.kind, l.src, l.dst FROM public.link l WHERE l.kind IN (1, 5)
    UNION ALL                                    -- every path, so the paths can be counted
    SELECT up.kind, up.node, l.dst FROM up JOIN public.link l ON l.kind = up.kind AND l.src = up.anc)
  SELECT up.kind, up.node, up.anc, count(*)::bigint FROM up GROUP BY 1, 2, 3
$$;

-- core_closure_diff(): exactly the rows that are wrong, missing (stored is NULL) or extra (expected is NULL). No lock.
CREATE FUNCTION core_closure_diff() RETURNS TABLE (kind smallint, node uuid, anc uuid, stored bigint, expected bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(c.kind, r.kind), coalesce(c.node, r.node), coalesce(c.anc, r.anc), c.paths, r.paths
  FROM public.closure c FULL JOIN public.core_closure_rebuilt() r ON c.kind = r.kind AND c.node = r.node AND c.anc = r.anc
  WHERE c.paths IS DISTINCT FROM r.paths
$$;

-- core_closure_repair(): rebuild from the links alone, then fix only the rows that differ. Returns how many rows it changed.
-- It takes both write locks first (7001 member, 7005 in): member and in writes wait for it; reads never do.
-- (A15: 7.4 s at 659,000 rows beside readers.)
CREATE FUNCTION core_closure_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
  DROP TABLE IF EXISTS pg_temp.core_closure_rb;
  CREATE TEMP TABLE core_closure_rb ON COMMIT DROP AS SELECT r.kind, r.node, r.anc, r.paths FROM public.core_closure_rebuilt() r;
  DELETE FROM public.closure c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_closure_rb r WHERE r.kind = c.kind AND r.node = c.node AND r.anc = c.anc);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.closure AS c (node, kind, anc, paths) SELECT r.node, r.kind, r.anc, r.paths FROM pg_temp.core_closure_rb r
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = EXCLUDED.paths WHERE c.paths <> EXCLUDED.paths;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.closure;                        -- a repaired table needs fresh statistics, or membership writes crawl (A15 run 1)
  RETURN a + b;
END$$;

-- ============================================================ core/sql/11-cgrant.sql
-- core/sql/11-cgrant.sql · cgrant: the grants that sit on a collection. Derived, written only by the database, rebuildable from link.
-- A row (src, kind, dst) is a live-or-not `see`/`change` link src -> dst (kind 2 or 3) whose target has at least one `in` link
-- pointing at it. core_list (05) and core_search (12) read it to find the few collections a caller's side holds grants on, so their
-- cost follows those collections, not the number of grants held.
-- Proven by: A5 (list through collections 0.40 to 0.47 ms with the table against 2.6 to 129 ms probing every grant; there the
-- table was built by one statement and the trigger was planned, not run). The triggers below are that plan, tested in
-- core/tests/10_derived.py (kept equal to a rebuild after seeded random writes; planted faults found and repaired).
-- The end time is not copied: whether a grant is live is read from link at query time, so an expiring grant needs no write here.
SET ROLE core_owner;

CREATE TABLE cgrant (
  src  uuid     NOT NULL,
  kind smallint NOT NULL CHECK (kind IN (2, 3)),
  dst  uuid     NOT NULL,
  PRIMARY KEY (src, kind, dst)
);
CREATE INDEX cgrant_dst ON cgrant (dst);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy.
ALTER TABLE cgrant ENABLE ROW LEVEL SECURITY; ALTER TABLE cgrant FORCE ROW LEVEL SECURITY;

-- Upkeep on every grant and `in` write. A grant on d and the first `in` into d, written at the same moment, must not both miss
-- each other. Both serialise on the closure trigger's existing lock for `in` writes (advisory 7005): an `in` write takes it
-- exclusively (04 takes the same lock in the same transaction, so it is one lock), a grant write takes it shared, and only when d
-- already has contents. One key per transaction whatever the number of rows, so a bulk load cannot fill the lock table.
-- Lock order everywhere: 7005 first (this trigger fires before link_closure_iud), then row locks (12-search).
-- Known limit: a grant on d racing the very first `in` into d is not serialised (the grant sees no contents and takes no lock);
-- core_cgrant_check finds such a row and core_cgrant_repair fixes it.
-- "Does d hold any content" is written "m.dst BETWEEN d AND d", never "m.dst = d". Why: `in` links pile up on few targets (a
-- queue, a big collection). Once link_other has statistics, the planner expects "dst = $1" to match a large share of it, so
-- for a first-row question (EXISTS) a cached plan takes a sequential scan of link_other and expects to stop at once. For a
-- target with no content (every new node) that scan reads the whole partition, twice for every grant written: with 100,000
-- queue items a 5,000-node statement passed 30 s (core/tests/13_queue.py on PostgreSQL 17, which takes the cheapest-startup
-- path through the partitioned parent; 16 takes the same scan only while link_other is not yet vacuumed). A range has no such
-- estimate (a fixed small share), so the cached plan is the index (dst, kind, src), which answers both cases in one probe.
-- "ORDER BY src LIMIT 1" does not help: it walks link_other_pkey. core/tests/14_plan_skew.py holds the line.
CREATE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_cgrant_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3, 5)) EXECUTE FUNCTION cgrant_keep();
CREATE TRIGGER link_cgrant_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3, 5)) EXECUTE FUNCTION cgrant_keep();

-- Upkeep, for the owner, like closure's (10-upkeep): what it must be, the difference, the count, the repair. Never TRUNCATE.
CREATE FUNCTION core_cgrant_rebuilt() RETURNS TABLE (src uuid, kind smallint, dst uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.kind BETWEEN 2 AND 3 AND EXISTS (SELECT 1 FROM public.link m WHERE m.dst = a.dst AND m.kind = 5)
$$;
CREATE FUNCTION core_cgrant_diff() RETURNS TABLE (src uuid, kind smallint, dst uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(c.src, r.src), coalesce(c.kind, r.kind), coalesce(c.dst, r.dst), CASE WHEN c.src IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.cgrant c FULL JOIN public.core_cgrant_rebuilt() r ON c.src = r.src AND c.kind = r.kind AND c.dst = r.dst
  WHERE c.src IS NULL OR r.src IS NULL
$$;
CREATE FUNCTION core_cgrant_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_cgrant_diff() $$;
-- The repair holds SHARE on cgrant: grant and `in` writes wait for it (they write cgrant), reads do not. Returns rows changed.
CREATE FUNCTION core_cgrant_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.cgrant IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_cgrant_rb;
  CREATE TEMP TABLE core_cgrant_rb ON COMMIT DROP AS SELECT * FROM public.core_cgrant_rebuilt();
  DELETE FROM public.cgrant c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_cgrant_rb r WHERE r.src = c.src AND r.kind = c.kind AND r.dst = c.dst);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.cgrant SELECT * FROM pg_temp.core_cgrant_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.cgrant;
  RETURN a + b;
END$$;

-- ============================================================ core/sql/12-search.sql
-- core/sql/12-search.sql · private text search: the audience-keyed index search_idx(key, term, node) and core_search(q, lim).
-- Derived, written only by the database, rebuildable from node, link and closure.
-- Proven by: A8 (D3: common-term search 0.67 to 0.71 ms for callers who see 1,000 to 1,000,000 nodes, spread 1.07x; every answer
-- equal to the unindexed LIKE answer; 2.5x the data at 9-word bodies; there the maintenance ran as explicit statements and the
-- trigger was planned, not run). The triggers below are that plan, tested in core/tests/10_derived.py and 11_search.py.
--
-- THE KEY IS WHERE THE GRANT SITS, never who receives it. A row (key, term, node) exists when the node's body has the term and
--   · key holds a `see` or `change` link to the node (any end time: whether it is live is read at query time), or
--   · key is a collection the node is `in` (closure kind 5, any depth).
-- So sharing a collection of 100,000 documents with a group writes the collection's own terms only (A8: 0.34 ms, against 910,017
-- rows if the index were keyed by the grantee). Putting a document in a collection writes its terms once per collection above it.
--
-- The index is a candidate list, never an authority: core_search filters each candidate by the live grant or containment it came
-- from, and ends with the normal access check, core_may_see. A stale row cannot return a node the caller may not see.
SET ROLE core_owner;

-- What a term is: the body lower-cased, split on anything that is not a letter, a digit or _, each word once.
-- Words over 100 characters are left out (a btree key has a size limit; nobody searches for them).
CREATE FUNCTION core_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
  $$ SELECT ARRAY(SELECT DISTINCT t FROM unnest(regexp_split_to_array(lower(coalesce(b, '')), '[^[:alnum:]_]+')) t WHERE t <> '' AND length(t) <= 100) $$;

CREATE TABLE search_idx (
  key  uuid NOT NULL,
  term text NOT NULL,
  node uuid NOT NULL,
  PRIMARY KEY (key, term, node)            -- the only index: "newest matches of one term under one key" is one backward range
);
ALTER TABLE search_idx ENABLE ROW LEVEL SECURITY; ALTER TABLE search_idx FORCE ROW LEVEL SECURITY;   -- owner only, like cgrant

-- the keys of a node, as defined above
CREATE FUNCTION core_search_keys(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT a.src FROM public.link a WHERE a.dst = n AND a.kind BETWEEN 2 AND 3
               UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5)
$$;

-- 1. A body changes: under every key of the node, drop the terms it lost and add the ones it gained. The node's row lock (the
--    UPDATE holds it) is what grant and `in` writes wait on before they read the body (FOR SHARE below), so no write reads a
--    body that is about to change. A new node needs no trigger: its creator's `change` link (06, node_owner) indexes it.
CREATE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_terms(OLD.body); n text[] := public.core_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  INSERT INTO public.search_idx SELECT k, t, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o)) ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_search AFTER UPDATE OF body ON node FOR EACH ROW WHEN (OLD.body IS DISTINCT FROM NEW.body) EXECUTE FUNCTION search_body();

-- 2. A grant is added or removed: the target's terms under the holder. A removal deletes only when no other link still keys the
--    pair (the other grant kind, or the holder being a collection the node is in).
CREATE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    SELECT body INTO b FROM public.node WHERE id = NEW.dst FOR SHARE;
    INSERT INTO public.search_idx SELECT NEW.src, t, NEW.dst FROM unnest(public.core_terms(b)) t ON CONFLICT DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = OLD.src AND a.dst = OLD.dst AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = OLD.dst AND c.kind = 5 AND c.anc = OLD.src) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = OLD.dst FOR SHARE;
    DELETE FROM public.search_idx WHERE key = OLD.src AND term = ANY (public.core_terms(b)) AND node = OLD.dst;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_search_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION search_grant();
CREATE TRIGGER link_search_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION search_grant();

-- 3. Containment changes: closure kind 5 gains or loses (node, anc) pairs (04 writes them; 10's repair too). One statement-level
--    trigger per direction, over the pairs that statement added or removed. Nesting a collection of n documents writes n x terms
--    rows here, under the `in` lock that closure already holds.
CREATE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.search_idx
    SELECT x.anc, t, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x
      JOIN LATERAL (SELECT body FROM public.node WHERE id = x.node FOR SHARE) n ON true, unnest(public.core_terms(n.body)) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  -- First wait for any body edit in flight on these nodes (see 1.), in its own statement: the DELETE below then starts with a
  -- snapshot that includes that edit's rows. (One statement that both waited and deleted would not see rows written meanwhile.)
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.node, x.anc, public.core_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x JOIN public.node n ON n.id = x.node
      WHERE NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  RETURN NULL;
END$$;
CREATE TRIGGER closure_search_i AFTER INSERT ON closure REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION search_in_add();
CREATE TRIGGER closure_search_d AFTER DELETE ON closure REFERENCING OLD TABLE AS dropped FOR EACH STATEMENT EXECUTE FUNCTION search_in_drop();

-- core_search(q, lim): ids of the newest nodes (by id) the caller may see whose body has every term of q, at most 500.
-- Same style as core_list: reads core.caller, never takes a caller id, returns ids only. With no caller, no terms or lim 0: no rows.
-- The caller's keys: the caller, every group it is a member of, "all", and every collection its side holds a live grant on
-- (from cgrant). A8's shape: per key, the newest lim rows of (key, first term) straight from the primary key (index only, no
-- per-row check); merged newest first; the normal access check runs on the merged list only until lim pass (early stop).
-- Exact in every case: a row whose grant ended (or a stale row) fails core_may_see, and when any candidate failed AND fewer than
-- lim passed, a key's deeper rows may have been cut off, so the search runs again with each key's rows filtered by the live
-- grant or containment they came from (the exact pass). The fast pass decides almost always.
-- A3 part 2 (20 Nov): one pass that checked every row and every candidate cost 30 ms for a caller in 200 groups.
CREATE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 20), 0), 500);
        ts text[] := public.core_terms(q);
        ks uuid[]; bx uuid[]; got uuid[]; ncand int;
BEGIN
  IF me IS NULL OR k = 0 OR cardinality(ts) = 0 THEN RETURN; END IF;
  ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
              UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  bx := ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                 AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now())));
  -- fast pass
  WITH cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM unnest(ks || bx) kk(id), LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.node = s.node))
         ORDER BY s.node DESC LIMIT k) x)
  SELECT ARRAY(SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k),
         (SELECT count(*) FROM cand)
    INTO got, ncand;
  IF cardinality(got) = k OR cardinality(got) = ncand THEN RETURN QUERY SELECT unnest(got); RETURN; END IF;
  -- exact pass: some candidate failed the check and fewer than k passed
  RETURN QUERY
    WITH keys AS MATERIALIZED (SELECT u.id, false AS box FROM unnest(ks) u(id) UNION SELECT u.id, true FROM unnest(bx) u(id)),
    cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM keys, LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = keys.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = keys.id AND s2.term = w.t AND s2.node = s.node))
           AND CASE WHEN keys.box THEN EXISTS (SELECT 1 FROM public.closure c WHERE c.node = s.node AND c.kind = 5 AND c.anc = keys.id)
                    ELSE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = keys.id AND a.dst = s.node AND (a.until IS NULL OR a.until > now())) END
         ORDER BY s.node DESC LIMIT k) x)
    SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k;
END$$;
GRANT EXECUTE ON FUNCTION core_search(text, int) TO core_app;

-- Upkeep, for the owner, like closure's: what the index must be, the difference, the count, the repair. Never TRUNCATE.
-- The rebuild reads closure kind 5 as it stands: check closure first (10-upkeep), then this.
CREATE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, node uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k
    JOIN public.node n ON n.id = k.node, unnest(public.core_terms(n.body)) t
$$;
CREATE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(s.key, r.key), coalesce(s.term, r.term), coalesce(s.node, r.node), CASE WHEN s.key IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.search_idx s FULL JOIN public.core_search_rebuilt() r ON s.key = r.key AND s.term = r.term AND s.node = r.node
  WHERE s.key IS NULL OR r.key IS NULL
$$;
CREATE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_search_diff() $$;
-- The repair holds SHARE on search_idx: body, grant and `in` writes wait for it, reads and searches do not. Returns rows changed.
CREATE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.search_idx IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_search_rb;
  CREATE TEMP TABLE core_search_rb ON COMMIT DROP AS SELECT * FROM public.core_search_rebuilt();
  DELETE FROM public.search_idx s WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_search_rb r WHERE r.key = s.key AND r.term = s.term AND r.node = s.node);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.search_idx SELECT * FROM pg_temp.core_search_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.search_idx;
  RETURN a + b;
END$$;

-- ============================================================ core/sql/13-erase.sql
-- core/sql/13-erase.sql · erase: the one door through append-only (operation 4; B6, B7).
-- Not a spike-proven mechanism yet: built 20 Nov 2026 for brain-api's `erase` call, proven by core/api/doors_test.py.
--
-- What it erases (the caller erases THEMSELVES; any other "who may erase whom" is open):
--   * the caller's own content: every node the caller alone holds a lasting `change` on, that is not `in` any collection
--     (a node others co-own, or one filed into a shared collection, is shared content and survives: OPEN, redaction);
--   * every fact on those nodes and on the caller's own node, the change record included (the record of an edit carries the
--     previous body, so it IS content);
--   * every fact the caller wrote anywhere else that is not the change record;
--   * every link touching those nodes or the caller (memberships, grants held or given), and their derived rows
--     (closure, cgrant, search_idx, meter) through the usual triggers plus an explicit sweep.
-- What it keeps:
--   * the caller's node, as a tombstone with body {"kind":"Erased"} and only its own lasting change link: the person's id is the
--     key of "who did what", so the change record of the caller's acts on OTHER people's nodes survives, stamped `by` that id;
--   * a receipt: one fact (source `erase`) on the tombstone with the act's hash, the counts, and every act by OTHERS on the
--     erased nodes (by, op, kind, at) without their content.
-- OPEN: text the caller wrote into others' nodes (current bodies, and `prev` bodies in others' records) is not redacted.
-- Cost: it takes ACCESS EXCLUSIVE on fact and link for the act (the append-only trigger is lifted for this transaction only).
SET ROLE core_owner;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit part: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node holds no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;
GRANT EXECUTE ON FUNCTION core_erase_self(text) TO core_app;

-- ============================================================ core/sql/14-join.sql
-- core/sql/14-join.sql · the two-press join (B6). A `member` link needs change on BOTH ends in one caller
-- (rule 7). When the two rights sit with two people, both press (sign) the same content; brain-api verifies both signatures
-- (core/api/doors.py) and calls this door once. Built 20 Nov 2026, proven by core/api/doors_test.py.
--
-- How it lands WITHOUT lifting any rule: inside one transaction the end's holder `a` grants `b` change on a's end, `b` (now
-- holding change on both ends) adds the member link under the ordinary rules and walls, and `b` gives the temporary grant up.
-- Nobody else ever sees the grant (it lives only inside the transaction); the change record keeps all three acts, stamped by who
-- made each. One press suffices when the same person holds both rights (a = b): then it is the plain member link.
--
-- Trust: the database cannot check Ed25519, so it trusts the API for the presses exactly as it trusts it for core.caller.
-- The door requires that the caller the API set is one of the two signers. OPEN: holding a first press until the second
-- arrives (today the client brings both presses in one call).
SET ROLE core_owner;

CREATE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;            -- x holds the person's end, y the group's
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);                       -- y already holds a change grant on the person
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);          -- temporary: y may change the person's end
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);        -- the member link, by y, under the ordinary rules
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;    -- y gives the temporary grant up
  END IF;
  PERFORM set_config('core.caller', me::text, true);
END$$;
GRANT EXECUTE ON FUNCTION core_join(uuid, uuid, uuid, uuid) TO core_app;

-- ============================================================ core/sql/15-walk.sql
-- core/sql/15-walk.sql · one step of `walk` (A12's design; proven by core/api/walk_test.py, 20 Nov 2026; walk-choice 21 Nov).
-- core_walk_step(x, kind, outward, after, lim, cap): the links of one kind from (outward) or to x, after `after` in id order,
-- each with the access check (core_may_see) on its other end. Two ways to find them; both are exact and in the same order:
--   * link-driven: read at most `cap` links from x's index range and check each. When x has at most `cap` links after `after`,
--     this is the whole answer; otherwise the rows end at the cap and `more` is true (the caller resumes after the last row).
--   * grant-driven (the sparse case, A12's failure): when x has more than `cap` links but the caller's OWN side (the caller and
--     its groups, not "all": live grants, plus the contents of collections they or "all" hold grants on, the keys core_search
--     uses) reaches fewer candidates than x has links, counted up to a fixed bound of 2000 (never the per-call cap: a call's small
--     first cap must not hide a sparse case). "all"'s own grants are not enumerated (A17: they grow with every public node);
--     they are read by id only inside the range of x's links after `after`, at most `cap` of them per call. Candidates x links to
--     are kept, then checked (core_may_see only on those). When "all"'s part was cut at `cap`, rows stop at its last id h, `more`
--     is true, and h itself is returned as a hidden row (seen = false) if it is not a visible answer, so the caller resumes after h.
-- Hidden rows come back with seen = false only to the API, which never shows them (its cursor is sealed).
-- Two known limits (measured 21 Nov ~03:53Z, stand, walk_test's 100,000-link hub, page of 50 over HTTP):
--   (a) a caller whose own side holds more than 2,000 candidates falls back to link-driven, and the sparse case is slow again:
--       own side 102 -> 11.9 ms (0.67x dense, 100 examined); 1,900 -> 19.9 ms (1.12x); 2,500 -> 64.8 ms (3.90x dense), 2,000
--       examined for 3 results per call.
--   (b) "all"'s range read filters expiry before its LIMIT, so many expired "all" grants inside x's link range are read unbounded
--       (not measured; walk_test's expired cut-path case is exact, 400 + 428 expired grants in range).
SET ROLE core_owner;

CREATE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
RETURNS TABLE (node uuid, seen boolean, more boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_generic_plan   -- plans that do not depend on "all"'s size: a custom plan, seeing "all" or the hub's range as
AS $$                                      -- many rows, took the dst-first index for "all"'s range read (A17 100k: every grant in range)
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; c int := greatest(least(coalesce(cap, 2000), 20000), 1);
        lo uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'::uuid); n int; nc int; nl int; ca uuid[]; aa uuid[];
        mn uuid; mx uuid; hi uuid; cut boolean := false;
        allid constant uuid := '00000000-0000-0000-0000-000000000001';
        bound constant int := 2000;   -- fixed: the own-side candidate count the grant-driven path may walk
BEGIN
  IF me IS NULL THEN RETURN; END IF;
  IF outward THEN SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT c + 1) s;
  ELSE            SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT c + 1) s; END IF;
  IF n > c THEN
    WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1),
    gc AS MATERIALIZED (SELECT id FROM g UNION SELECT allid),
    cand AS (SELECT x.id FROM g CROSS JOIN LATERAL (SELECT a.dst AS id FROM public.link_grant a   -- per holder on link_grant_list:
               WHERE (a.src, a.dst) > (g.id, lo) AND a.src = g.id AND (a.until IS NULL OR a.until > now())) x   -- a join seq-scanned every grant (A17 100k)
             UNION ALL SELECT cl.node FROM public.cgrant cg JOIN gc ON cg.src = gc.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
              WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0))
    SELECT array_agg(DISTINCT q.id), count(*) INTO ca, nc FROM (SELECT id FROM cand LIMIT bound + 1) q;   -- UNION ALL: an upper bound
    IF nc <= bound THEN   -- fewer own candidates than links? count x's links only up to nc + 1
      IF outward THEN SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT nc + 1) s;
      ELSE            SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT nc + 1) s; END IF;
    END IF;
    IF nc <= bound AND nl > nc THEN
      ca := coalesce(ca, '{}');
      -- "all"'s part: only ids inside x's link range after lo, in id order, at most c per call
      IF outward THEN
        SELECT l.dst INTO mn FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT 1;
        SELECT l.dst INTO mx FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst DESC LIMIT 1;
      ELSE
        SELECT l.src INTO mn FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT 1;
        SELECT l.src INTO mx FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src DESC LIMIT 1;
      END IF;
      aa := ARRAY(SELECT a.dst FROM public.link_grant a   -- the row bound only link_grant_list (src, dst) serves, with src = and the
                    WHERE (a.src, a.dst) >= (allid, mn) AND a.src = allid AND a.dst <= mx   -- upper bound as its stop keys; plain dst bounds
                    AND (a.until IS NULL OR a.until > now()) ORDER BY a.src, a.dst LIMIT c + 1);   -- took the dst-first index (A17 100k)
      IF cardinality(aa) > c THEN cut := true; hi := aa[c]; aa := aa[1:c]; END IF;
      IF outward THEN
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)   -- linked first: core_may_see only on
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst = u.id LIMIT 1) e   -- x's links; one probe each
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      ELSE
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src = u.id LIMIT 1) e
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      END IF;
      RETURN;
    END IF;
  END IF;
  IF outward THEN
    RETURN QUERY SELECT s.dst, public.core_may_see(s.dst), n > c FROM (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT c) s ORDER BY s.dst;
  ELSE
    RETURN QUERY SELECT s.src, public.core_may_see(s.src), n > c FROM (SELECT l.src FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT c) s ORDER BY s.src;
  END IF;
END$$;
GRANT EXECUTE ON FUNCTION core_walk_step(uuid, smallint, boolean, uuid, int, int) TO core_app;

-- ============================================================ core/sql/16-queue.sql
-- core/sql/16-queue.sql · the work queue: claim and done (B4/B5). Built 20 Nov 2026, proven by
-- core/api/stream_test.py. No new table: a queue is a node; a work item is a node `in` it; a lease and a result are facts
-- (source `queue`) on the item, so the change record already holds the whole history.
--   core_claim(queue, seconds): the first item in the queue (id order) that the caller may change, that has no result and no live
--     lease, taken under a row lock on the item (SKIP LOCKED: two workers never wait on or take the same one); writes a lease fact
--     {op: lease, lease: <uuid>, until} stamped by the caller. A lease past its `until` is no lease: the item is claimable again.
--     Since schema step 9 it walks queue_open (core/sql/22-queue-open.sql: the queue's items with no result), not every `in` link,
--     so its cost follows the open items, not the history; the state is still read from the item's facts under the lock.
--   core_done(item, lease, result): under the same lock, only for the item's newest lease, still live, and no result yet;
--     writes {op: done, lease, result}. So an item is done exactly once, and a worker whose lease ran out cannot finish it.
-- NOT BUILT: the run pass (claim answering a pass that writes as the work's owner). Claim and done run as the claiming caller's
-- own identity; the pass waits for identity's design. Known gap: a caller who may change an item can also add a `queue` fact
-- by hand (it could block or fake its own item, never another's).
SET ROLE core_owner;

CREATE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT (f.body->>'lease')::uuid FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         (SELECT (f.body->>'until')::timestamptz FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;

CREATE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim.queue ORDER BY o.item LOOP   -- open items only (22, A18)
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;                                   -- another worker holds it right now
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

CREATE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  -- a lease is the claimer's alone (step 11, found by an independent run): its id is readable by anyone who sees the item,
  -- so knowing it proves nothing; the lease fact's writer must be the caller
  IF (SELECT f.by FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;
GRANT EXECUTE ON FUNCTION core_claim(uuid, int), core_done(uuid, uuid, jsonb) TO core_app;

-- ============================================================ core/sql/17-stream.sql
-- core/sql/17-stream.sql · stream: events derived from the facts at read time (the change record and every appended fact),
-- filtered by the caller's access check when read. No events table. Built 20 Nov 2026, proven by core/api/stream_test.py.
--
-- Why the cursor is not a fact id: ids come from a sequence, and transactions commit out of id order, so "id > last seen"
-- loses a fact that a slow transaction commits later with a lower id. The cursor is a WINDOW OF TRANSACTIONS instead:
--   h   = the snapshot's xmin when the window was opened: every transaction below it has finished, so the window
--         [previous h, h) is complete and the next one starts where it ends (no loss, no repeat);
--   t   = the earliest start time of any transaction still running then (or now): every fact of a later window was written by
--         a transaction that started at or after t, and fact.at is its transaction's start (now()), so the scan of a window
--         reads facts with at >= t only (index fact_at).
-- Inside a window facts come in id order, `after` resuming a window that was larger than one page.
-- Row xids are 32-bit; they are widened against the current xid8 (exact for rows younger than 2^31 transactions; frozen rows,
-- xid 2, are older than any window).
SET ROLE core_owner;

CREATE INDEX fact_at ON fact (at);

CREATE FUNCTION core_xid_full(x xid, cur xid8) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT cur::text::numeric - ((((cur::text::numeric % 4294967296) - x::text::numeric) + 4294967296) % 4294967296)
$$;

-- a new window's top: (h, t) now
CREATE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric,
         least(now(), coalesce((SELECT min(a.xact_start) FROM pg_stat_activity a WHERE a.backend_xid IS NOT NULL OR a.backend_xmin IS NOT NULL), now()))
$$;

-- the facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first
CREATE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH cur AS (SELECT pg_snapshot_xmax(pg_current_snapshot()) AS c)
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f, cur
   WHERE f.at >= t AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND public.core_xid_full(f.xmin, cur.c) >= lo AND public.core_xid_full(f.xmin, cur.c) < hi
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL AND public.core_may_see(f.node)
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;
GRANT EXECUTE ON FUNCTION core_stream_mark(), core_stream(numeric, numeric, timestamptz, bigint, uuid[], int) TO core_app;

-- core_stream_mark as written in this file reads other sessions' transaction start times, which needs pg_read_all_stats on
-- core_owner. 19-fact-tx.sql replaces it with one that reads no other session, so a fresh install grants nothing here (the
-- grant needed a superuser, or ADMIN on pg_read_all_stats, and 19 took it back: no net change).

-- ============================================================ core/sql/18-durable.sql
-- core/sql/18-durable.sql · the durable-commit pin: a login cannot turn durable commits off for its own writes.
-- Postgres facts this rests on (checked on the stand, postgres:16, core/tests/12_durable.py):
--   * synchronous_commit is a user-settable (USERSET) parameter: any login may SET it, SET LOCAL it, set_config() it, pass it in
--     the connection (PGOPTIONS / options=-c ...), and ALTER ROLE <itself> SET it as its own default. GRANT/REVOKE SET ON PARAMETER
--     (PG 15+) cannot take that away: revoking from PUBLIC does not restrict a USERSET parameter.
--   * the value that counts is the one in force at COMMIT.
-- So the guard is a DEFERRED constraint trigger that runs at COMMIT for every transaction that wrote node, link or fact: after
-- anything the session did inside the transaction, and refuses the commit (SQLSTATE VX003) when synchronous_commit is weaker
-- than "on" AND that value was set by the session, the connection or a role/database default (pg_settings.source), not by the
-- server's own configuration. The server's configuration (superuser only) stays the operator's choice: a dev stand that runs
-- the whole server with synchronous_commit=off is not refused; a production server runs it "on".
-- STILL OPEN, by construction: a session may SET CONSTRAINTS ALL IMMEDIATE (constraint triggers are always deferrable by that
-- statement), so the check fires at the end of the write statement, then SET LOCAL synchronous_commit = off before COMMIT.
-- Postgres has no commit hook in SQL to close that. The operational rule covers it (deploy/README.md): only brain-api holds the
-- core_app login, and brain-api never sets synchronous_commit or SET CONSTRAINTS.
-- Shape: a statement-level trigger on node, link and fact marks the transaction once (a row in durable_mark, keyed by its xid);
-- the deferred trigger sits on durable_mark, not on the core tables, so no trigger event is ever pending on fact or link (erase,
-- 13-erase.sql, ALTERs those tables inside its transaction, which Postgres refuses while events are pending). The mark row is
-- deleted by the deferred trigger itself, so the table stays empty between transactions.
SET ROLE core_owner;

CREATE TABLE durable_mark (tx xid8 PRIMARY KEY);   -- one row per writing transaction, while it runs; empty otherwise

CREATE FUNCTION core_durable_mark() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.durable_mark VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE FUNCTION core_durable_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text; src text;
BEGIN
  SELECT setting, source INTO v, src FROM pg_settings WHERE name = 'synchronous_commit';
  IF v NOT IN ('on', 'remote_apply') AND src NOT IN ('default', 'configuration file', 'command line', 'environment variable') THEN
    RAISE EXCEPTION 'durable commits are required: synchronous_commit = % set by %', v, src USING ERRCODE = 'VX003';
  END IF;
  DELETE FROM public.durable_mark WHERE tx = NEW.tx;
  RETURN NULL;
END$$;

CREATE TRIGGER zz_durable_node AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_link AFTER INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_fact AFTER INSERT ON fact FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE CONSTRAINT TRIGGER durable_guard AFTER INSERT ON durable_mark DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION core_durable_guard();

-- ============================================================ core/sql/19-fact-tx.sql
-- core/sql/19-fact-tx.sql · every fact carries the top-level transaction that wrote it; the stream's window filters on it
-- (20 Nov 2026; replaces 17-stream.sql's scan start t, which lost facts: core/api/README.md § stream).
-- tx = pg_current_xact_id(): the TOP-LEVEL xid, also under a savepoint, so one transaction's facts fall in one window. core_app
-- may insert only (node, body, source) (03-tables.sql), so tx cannot be stated by a caller. The window [lo, hi) = [snapshot xmin
-- at the previous mark, snapshot xmin now): every transaction below hi has finished, so the window is complete; it is read
-- through the index fact_tx, with no start-time bound and no read of other sessions (pg_stat_activity is no longer used).
-- Adding the column fills existing rows with the installing transaction's xid (one rewrite of fact, under a lock, at install).
SET ROLE core_owner;

ALTER TABLE fact ADD COLUMN tx xid8 NOT NULL DEFAULT pg_current_xact_id();
CREATE INDEX fact_tx ON fact (tx, id);
DROP INDEX fact_at;

CREATE OR REPLACE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric, now()     -- t is kept in the answer for the callers; unused
$$;

-- the facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL AND public.core_may_see(f.node)
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

-- (17-stream.sql no longer grants pg_read_all_stats to core_owner on a fresh install, so there is nothing to take back here)

-- ============================================================ core/sql/20-tx-bounds.sql
-- core/sql/20-tx-bounds.sql · how long one core_app transaction can hold the stream back (20 Nov 2026). The stream's window
-- closes only when every older transaction holding an xid has ended (17-stream.sql, 19-fact-tx.sql), so one open transaction
-- delays every reader by its length. Postgres 16 has no transaction_timeout (17 has); these two bound what Postgres can:
--   statement_timeout 30s                     one statement (longest legitimate measured: a person's erase, 4.7 s at 624k facts,
--                                             it locks and scans fact, so it grows with the table; a 20,000-fact batch is many
--                                             short statements, 12.7 s in all)
--   idle_in_transaction_session_timeout 5s    a gap between statements inside a transaction (brain-api has none longer than ms)
-- NOT covered by Postgres 16: a transaction of many short statements with short gaps can run without end. brain-api closes that
-- gap itself (core/api/server.py: TX_MAX_S, default 30 s, cancels a transaction past it). A direct core_app client other than
-- brain-api is not bounded beyond the two settings. Set per role: they apply to new sessions.
ALTER ROLE core_app SET statement_timeout = '30s';
ALTER ROLE core_app SET idle_in_transaction_session_timeout = '5s';

-- ============================================================ core/sql/21-b2-rules.sql
-- core/sql/21-b2-rules.sql · schema step 9 · rules from setups, enforced in the database (spike B2; proven by spikes/b2-rules,
-- hostile writes through brain-api and as core_app directly, and core/tests/08_hostile.py "landed" cases).
--
-- LIMITS (what this does NOT enforce; docs/readiness.md line 6 carries the same list):
--   (a) enforcement keys on the kind name the writer puts in the body; a body with no kind, or another kind name, is not checked.
--   (b) nodes already in a scope are not re-checked when a setup lands there (later fix: a reconcile report at landing).
--       Except a Kind/2 in refuse mode: landing it checks every node of its kind in the scope first (b2_land_kinds).
--   (c) "in a scope" means containment (`in`, closure kind 5), not a grant to the group or membership.
--   (d) moving a large collection into a scope checks every node under it in one statement, unbounded.
--   (e) Kind/1 checks only that no undeclared field is present. Kind/2 also checks types, required fields, values, moves of
--       one field, link shapes and the natural key; in warn mode a miss writes one shape.warn record and the write goes on.
--   (f) a Gate dropped by a newer version keeps its old limit fact (later fix: landing removes limit facts sourced from the older version).
--   (g) the landing on "all" shows its `by` (the operator's id) to every caller.
--   (h) rows one statement can insert under core_app's 30 s cap with the evaluator on (a kind landed): about 33,000 text-body
--       or 29,000 JSON-body rows on the stand at load ~22 (03_record's 20,000-row insert: 17.7 s text, 20.6 s JSON median; the
--       evaluator adds 1.03-1.06x over triggers off; most of the time is the insert itself, ~830-1000 us a row there).
--       Real disk not measured. A kind landed nowhere costs one index probe (landed_kind_kname), no closure walk.
--   (i) a Kind/2 landed in refuse mode on "all" reads every node once, at that landing (26,236 nodes on the 30 Nov copy).
--
--
-- Landing. A group's admin lands a setup on a scope (a group or a collection; "all" for global) by adding ONE link:
--   scope -110-> setup        (kind 110 "lands"; link_rights: change on the scope, so only its admin lands — F5)
-- The setup node is {"kind":"Setup","name":N,"version":V,...} (global's collection carries name and version too).
-- The database then, in the same statement:
--   1 refuses a version that is not newer than the one landed under that name on that scope (forward only);
--   2 refuses a declaration whose shape it does not know (versioned shapes: SHAPE_KNOWN below);
--   3 snapshots what the setup carries (the nodes directly `in` it) into landed / landed_kind: later edits of the
--     setup's nodes change nothing until a newer version is landed;
--   4 kinds the older version declared and the newer one drops stay readable and become frozen (D-frozen);
--   5 a Gate carried with a fixed `limit` writes that limit on the scope as a limit fact (the gate of 09 then refuses);
--   6 global landed on "all": GlobalDeclaration D-depth sets core_setting in_depth; a setup landed on "all": the GlobalDeclarations
--     it carries are copied into landed_decl (64-declarations.sql, step 54).
-- A lands link is never ended: history stays as links, `landed` points at the current version.
--
-- Enforcement on every write (no API code involved, so core_app with plain SQL meets the same refusals):
--   node insert / edit, and every `in` link (for the moved node and everything under it): a node whose body kind K is declared
--   by a setup landed on "all" or on any collection/group it is in must carry only K's declared fields (+ kind, shape),
--   and may not be written at all while K is frozen there. SQLSTATE 23514 (the API answers 409).
--
-- Kind/2 (C14) declares more than names:
--   {"kind":"Kind","name":K,"shape":"Kind/2","mode":"warn"|"refuse",
--    "fields":{F:{"type":T,"max":N,"values":[..],"required":true}},
--    "moves":{"field":F,"start":[..],"to":{S:[from..]},"any":[..]},
--    "links":{"<code>":{"name":N,"to":[kinds]}}, "key":{"field":F,"prefix":P}}
--   warn: a miss writes one shape.warn record on the node (52-shape-warn.sql) and the write goes on. refuse: SQLSTATE 23514.
--   Kind/1 is refuse. A kind's mode moves only with a newer setup of the same name; one setup a kind on a scope, one name a
--   link code across every landed setup, and refuse is landed only on a scope where every node of the kind passes.
SET ROLE core_owner;

CREATE TABLE landed (
  scope   uuid NOT NULL,
  name    text NOT NULL,
  setup   uuid NOT NULL,
  version int  NOT NULL,
  by      uuid NOT NULL,
  at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, name)
);
CREATE TABLE landed_kind (
  scope  uuid NOT NULL,
  kname  text NOT NULL,
  fields text[],                -- NULL while frozen
  frozen boolean NOT NULL DEFAULT false,
  setup  uuid NOT NULL,
  spec   jsonb,                 -- Kind/2's declaration (C14); NULL for Kind/1 and once closed
  mode   text NOT NULL DEFAULT 'refuse' CHECK (mode IN ('warn', 'refuse')),
  PRIMARY KEY (scope, kname)
);
-- read behind the walls: a caller sees a landing only on "all" or on a scope it may see (core_may_see); the triggers below run as
-- core_owner and read every row. No other privilege: callers never write these tables.
CREATE INDEX landed_kind_kname ON landed_kind (kname);
GRANT SELECT ON landed, landed_kind TO core_app;
ALTER TABLE landed ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_kind ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_kind FORCE ROW LEVEL SECURITY;
CREATE POLICY landed_see ON landed FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));
CREATE POLICY landed_kind_see ON landed_kind FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));

CREATE FUNCTION b2_json(t text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS
$$ SELECT CASE WHEN left(ltrim(t), 1) = '{' THEN CASE WHEN pg_input_is_valid(t, 'jsonb') THEN t::jsonb END END $$;   -- cheap test first: a plain-text body is never parsed
-- step 116: the nodes of a kind, by the kind their body names (b2_land_kinds and core_apply_diff read the nodes with no head through
-- it), in built-ins only: the index runs as the writing role, and the gate admits no index calling a function of the core. A body
-- that is a JSON object is in it under its kind (a superset of b2_json's: every reader checks b2_json again); one holding a u0000
-- or surrogate escape (backslash-u), which json->> may not read, is under '' instead, and every lookup reads '' too
CREATE INDEX node_b2_kind ON node ((CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END)) WHERE (CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END) IS NOT NULL;

-- the versioned shapes the evaluator understands; anything else in a setup is refused at landing
CREATE FUNCTION b2_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Kind/2','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

-- Kind/2's own shape, read at landing; NULL when good
CREATE FUNCTION b2_kind_bad(b jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN coalesce(jsonb_typeof(b->'fields'), '') <> 'object' THEN 'fields is an object'
    WHEN coalesce(b->>'mode', 'warn') NOT IN ('warn', 'refuse') THEN 'mode is warn or refuse'
    WHEN EXISTS (SELECT 1 FROM jsonb_each(b->'fields') s(f, d) WHERE coalesce(jsonb_typeof(d), '') <> 'object'
                 OR coalesce(d->>'type', 'any') NOT IN ('any', 'string', 'number', 'boolean', 'object', 'array')
                 OR coalesce(jsonb_typeof(d->'max'), 'number') <> 'number'
                 OR coalesce(jsonb_typeof(d->'values'), 'array') <> 'array') THEN 'a field is {type, max, values, required}'
    WHEN b ? 'moves' AND NOT (b->'fields') ? coalesce(b->'moves'->>'field', '') THEN 'moves names a declared field'
    WHEN b ? 'key' AND NOT (b->'fields') ? coalesce(b->'key'->>'field', '') THEN 'key names a declared field'
    WHEN EXISTS (SELECT 1 FROM jsonb_each(coalesce(b->'links', '{}')) x
                 WHERE x.key !~ '^[1-9][0-9]{2}$' OR x.key = '110' OR x.value->>'name' IS NULL) THEN 'links are codes 100-999 but 110, each named'
  END $$;

-- what one body misses against one Kind/2: type:F max:F value:F required:F move:F. old: the body before an edit, else NULL.
CREATE FUNCTION b2_shape(b jsonb, spec jsonb, old jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(array_agg(x ORDER BY x), '{}') FROM (
    SELECT 'type:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) <> 'null' AND coalesce(d->>'type', 'any') NOT IN ('any', jsonb_typeof(b->f))
    UNION ALL SELECT 'max:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) = 'string' AND jsonb_typeof(d->'max') = 'number' AND length(b->>f) > (d->>'max')::numeric
    UNION ALL SELECT 'value:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) <> 'null' AND jsonb_typeof(d->'values') = 'array'
        AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d->'values') e(v) WHERE e.v = b->f)   -- equal, not contained
    UNION ALL SELECT 'required:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE d->'required' = 'true' AND coalesce(jsonb_typeof(b->f), 'null') = 'null'
    UNION ALL SELECT 'move:' || (m->>'field') FROM (SELECT spec->'moves' AS m) y
      WHERE jsonb_typeof(m) = 'object' AND jsonb_typeof(b->(m->>'field')) <> 'null' AND NOT CASE
        WHEN coalesce(jsonb_typeof(old->(m->>'field')), 'null') = 'null'      -- made, or the field set for the first time
          THEN m->'start' IS NULL OR m->'start' @> jsonb_build_array(b->(m->>'field'))
        WHEN old->(m->>'field') = b->(m->>'field') THEN true
        ELSE coalesce(m->'any' @> jsonb_build_array(b->(m->>'field')), false)
          OR coalesce(m->'to'->(b->>(m->>'field')) @> jsonb_build_array(old->(m->>'field')), false) END
  ) v(x) $$;

-- the natural key, read from C4's mechanism: a kind that declares key {field, prefix} is made under the key prefix || value, so
-- its id is that key's id (core.key, set by core_node_key and core_node_space_key around the insert); an edit of the field needs
-- the new key aliased to the node first (a core key.alias record)
CREATE FUNCTION b2_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE want text; s jsonb;
BEGIN
  IF k IS NULL OR jsonb_typeof(b->(k->>'field')) IS DISTINCT FROM 'string' THEN RETURN '{}'; END IF;
  want := coalesce(k->>'prefix', '') || (b->>(k->>'field'));
  IF length(want) NOT BETWEEN 1 AND 200 THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;   -- no key is longer (C4, 37)
  IF old IS NULL THEN
    s := nullif(current_setting('core.key', true), '')::jsonb;
    IF s->>'key' IS DISTINCT FROM want THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;
    IF nid IS DISTINCT FROM (CASE WHEN s ? 'space' THEN public.core_space_key_id((s->>'space')::uuid, want)
                                  ELSE public.core_key_id_of(public.core_caller(), want) END) THEN
      RETURN ARRAY['key:' || (k->>'field')];
    END IF;
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT EXISTS (
      SELECT 1 FROM public.fact f WHERE f.node = nid AND f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = want) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

-- one node against the kinds landed above it. ancs: the scopes it sits under (closure kind 5 plus any extra); "all" always.
-- old: the body before an edit (moves, key), else NULL. leaving: only whether the old kind is closed (an edit away from it).
CREATE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.landed_kind lk
    WHERE lk.kname = k AND lk.scope IN (
      SELECT '00000000-0000-0000-0000-000000000001'::uuid
      UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = nid AND c.kind = 5
      UNION ALL SELECT unnest(extra))
  LOOP
    IF r.frozen THEN
      RAISE EXCEPTION 'kind % is frozen in a scope this node is in: a newer setup dropped it; items stay readable, not writable', k USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN leaving;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF r.spec IS NULL AND bad IS NOT NULL THEN                       -- Kind/1: refused, word for word as before
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

CREATE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;
CREATE TRIGGER b2_node AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION b2_node();

-- an `in` link: the moved node and everything under it now sit under dst and dst's collections
CREATE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT anc FROM public.closure WHERE node = NEW.dst AND kind = 5);
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5) LOOP
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body));   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_in AFTER INSERT ON link FOR EACH ROW EXECUTE FUNCTION b2_in();

-- a declared link (code >= 100, not 110): the source's Kind/2 lists the code, and the target's kind is one it names
CREATE FUNCTION b2_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; dk text; r record; l jsonb;
BEGIN
  SELECT public.b2_json(n.body)->>'kind' INTO k FROM public.node n WHERE n.id = s;
  IF k IS NULL OR NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k AND spec ? 'links') THEN RETURN; END IF;
  SELECT public.b2_json(n.body)->>'kind' INTO dk FROM public.node n WHERE n.id = d;
  FOR r IN SELECT lk.* FROM public.landed_kind lk
           WHERE lk.kname = k AND lk.spec ? 'links' AND lk.scope IN (
             SELECT '00000000-0000-0000-0000-000000000001'::uuid
             UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = s AND c.kind = 5) LOOP
    l := r.spec->'links'->(code::text);
    CONTINUE WHEN l IS NOT NULL AND (NOT l ? 'to' OR coalesce(l->'to' @> to_jsonb(dk), false));
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: link % to a % is not declared for it in a scope this node is in', k, code, coalesce(dk, 'node')
        USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

-- what a landing does with the kinds a setup carries (b2_land calls it under lock 7110): one setup a kind on a scope; the
-- older setup's kinds closed unless carried again; Kind/2 snapshot with its mode; one name a link code; refuse only on a
-- scope where every node of the kind passes; its refusal counts and names only what the caller may see (step 48)
CREATE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n
           WHERE n.id = l.src AND l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM (SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n WHERE n.id = l.src AND l.dst = st AND l.kind = 5) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again (step 85)
  SELECT jsonb_object_agg(lk.kname, jsonb_build_object('spec', lk.spec, 'mode', lk.mode, 'frozen', lk.frozen)) INTO prev
    FROM public.landed_kind lk WHERE lk.scope = sc;
  -- kinds: the older setup's stay read-only unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters (step 85): only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- step 105: the records of those kinds in two arms: nodes whose head (node_head, step 103) names one of them, through
  -- node_head_kind_at; and the nodes with no head (written before step 103) whose kind is one of them, through node_b2_kind
  -- (step 116: an index lookup, not a read of every such body). One read of the records, whatever the number of refuse-mode kinds
  -- (step 61): each body is parsed once (OFFSET 0 keeps the parse inside the read) and met with the kinds by name; the first kind
  -- by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = ANY (todo))
          UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n
           WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) = ANY (todo || ''::text)   -- step 116: node_b2_kind, then b2_json
             AND public.b2_json(n.body)->>'kind' = ANY (todo)
             AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND (sc = '00000000-0000-0000-0000-000000000001'
          OR x.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
     AND (cardinality(public.b2_shape(x.b, lk.spec, x.b)) > 0
          OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f
                      WHERE f NOT IN ('kind', 'shape') AND NOT (lk.spec->'fields') ? f))
   GROUP BY lk.kname ORDER BY lk.kname LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, d.vis,
      coalesce(d.ids, '{}')
      USING ERRCODE = '23514';
  END IF;
END$$;

-- landing: scope -110-> setup
CREATE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb; lim bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind <> 110 THEN RETURN NEW; END IF;
  IF NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst;
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  SELECT * INTO prev FROM public.landed WHERE scope = NEW.src AND name = nm FOR UPDATE;
  IF FOUND AND v <= prev.version THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT n.id, public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src
           WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries (C14)
  PERFORM public.b2_land_decls(NEW.src, NEW.dst, nm);   -- on "all": the declarations it carries (64-declarations.sql, step 54)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (NEW.src, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || NEW.dst || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND NEW.src = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (NEW.src, nm, NEW.dst, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  RETURN NEW;
END$$;
-- named after link_rights so the right to land is checked first (row triggers fire in name order)
CREATE TRIGGER rules_land BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION b2_land();

-- the functions are the triggers' own: nobody calls them directly (a trigger runs regardless of EXECUTE)
REVOKE EXECUTE ON FUNCTION b2_json(text), b2_shape_known(text), b2_check(uuid, jsonb, uuid[], jsonb, boolean), b2_node(), b2_in(),
  b2_land(), b2_kind_bad(jsonb), b2_shape(jsonb, jsonb, jsonb), b2_key(uuid, jsonb, jsonb, jsonb), b2_link(uuid, uuid, int),
  b2_land_kinds(uuid, uuid, uuid, text) FROM PUBLIC;

-- ============================================================ core/sql/22-queue-open.sql
-- core/sql/22-queue-open.sql · queue_open: the items of each queue that have no result yet. Derived, written only by the database,
-- rebuildable from link and fact. core_claim (16) walks it instead of every `in` link of the queue, so a claim costs in open
-- items, not in the queue's history (A18: ~0.8 s a claim at 4,005 items, 1,511 s to drain 10,000 with 12 workers).
-- A row (queue, item) is an `in` link item -> queue (kind 5) whose item has no `queue` fact {op: done}. Leases are not copied:
-- claim still reads the item's state from its facts under the row lock, so the table only has to hold every open item; it is kept
-- exact anyway (core_queue_open_check counts rows missing and rows extra).
-- "done" and where a done item lives are unchanged: the item stays `in` its queue; only this index forgets it.
-- Exact under concurrency: every write that can change a row's truth for an item serialises on that item's node row.
--   core_done holds FOR NO KEY UPDATE on the item; the done trigger takes it too (a hand-written done fact, the known gap of 16);
--   the `in` trigger takes FOR SHARE on the item, which waits for a done in flight and then reads it (read committed: a new
--   snapshot per statement). So an `in` link and a done on the same item, at the same moment, never both miss each other.
-- A done fact removed (erase of its writer: 13 deletes the facts the erased person wrote) gives the item back to its queues
-- when no other done fact remains.
-- Cost (A18 condition 1, spikes/a18-claim-history/cost.json; stand, postgres:16 capped 2 CPUs/2 GB, brain-api on the host, shared
-- host; the real disk not measured): every ordinary `in` write pays it, the core cannot tell a queue from a collection:
-- p50 1.084x not durable, 1.033x durable (one /v1/batch: node + `in` link). An `in` write now waits for an open edit of its source
-- node (the FOR SHARE below). Kept in reserve: mark a node as a queue at its first claim and keep the open list only for those,
-- so ordinary collections pay nothing; taken up when the cost on ordinary writes is seen on the real disk or in production counters.
SET ROLE core_owner;

CREATE TABLE queue_open (
  queue uuid NOT NULL,
  item  uuid NOT NULL,
  PRIMARY KEY (queue, item)
);
CREATE INDEX queue_open_item ON queue_open (item);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy.
ALTER TABLE queue_open ENABLE ROW LEVEL SECURITY; ALTER TABLE queue_open FORCE ROW LEVEL SECURITY;

CREATE FUNCTION core_item_done(x uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;
-- step 93 (speed): core_item_done's probe, answered from this partial index (its predicate is the function's own text, so the
-- index is chosen for it); before, every fact of the node was read and filtered (~96 ms per `in` link measured)
CREATE INDEX fact_queue_done ON public.fact (node) WHERE source = 'queue' AND (body->>'op') = 'done';

CREATE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.src FOR SHARE;
    IF NOT public.core_item_done(NEW.src) THEN
      INSERT INTO public.queue_open VALUES (NEW.dst, NEW.src) ON CONFLICT DO NOTHING;
    END IF;
  ELSE
    DELETE FROM public.queue_open WHERE queue = OLD.dst AND item = OLD.src;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_queue_open_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION queue_open_link();
CREATE TRIGGER link_queue_open_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind = 5) EXECUTE FUNCTION queue_open_link();

CREATE FUNCTION queue_open_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.node FOR NO KEY UPDATE;
    DELETE FROM public.queue_open WHERE item = NEW.node;
  ELSIF NOT public.core_item_done(OLD.node) THEN
    INSERT INTO public.queue_open SELECT k.dst, k.src FROM public.link k WHERE k.src = OLD.node AND k.kind = 5 ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_queue_open_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'queue' AND NEW.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();
CREATE TRIGGER fact_queue_open_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'queue' AND OLD.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();

-- Upkeep, for the owner, like cgrant's (11): what it must be, the difference, the count, the repair. Never TRUNCATE.
CREATE FUNCTION core_queue_open_rebuilt() RETURNS TABLE (queue uuid, item uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.dst, k.src FROM public.link k WHERE k.kind = 5
     AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;
CREATE FUNCTION core_queue_open_diff() RETURNS TABLE (queue uuid, item uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(o.queue, r.queue), coalesce(o.item, r.item), CASE WHEN o.queue IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.queue_open o FULL JOIN public.core_queue_open_rebuilt() r ON o.queue = r.queue AND o.item = r.item
  WHERE o.queue IS NULL OR r.queue IS NULL
$$;
CREATE FUNCTION core_queue_open_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_queue_open_diff() $$;
-- The repair holds SHARE on queue_open: `in` writes and done facts wait for it (they write queue_open), reads do not. Rows changed.
CREATE FUNCTION core_queue_open_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.queue_open IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_queue_open_rb;
  CREATE TEMP TABLE core_queue_open_rb ON COMMIT DROP AS SELECT * FROM public.core_queue_open_rebuilt();
  DELETE FROM public.queue_open o WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_queue_open_rb r WHERE r.queue = o.queue AND r.item = o.item);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.queue_open SELECT * FROM pg_temp.core_queue_open_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.queue_open;
  RETURN a + b;
END$$;

-- ============================================================ core/sql/23-own-ids.sql
-- core/sql/23-own-ids.sql · only you can create your own id; every other node id is minted by the core, or derived from the caller
-- and the caller's own key (schema step 12; the access hole found by an independent run, 21 Nov 2026).
--
-- The hole: any caller could create a node at any id, held change on it (rule 3), and with a member link inherited what that id
-- held. Created at a person's future identity id, it took that person over. The class closes at the root:
--   * core_app may no longer set node.id (INSERT on the body column only: the id is the column default, core_new_id());
--   * core_node_self(body) creates the caller's OWN person node, at the caller's id, which only that caller's token can be;
--   * core_node_key(key, body) creates, or finds again, the node at core_key_id(key): derived from the caller the core itself
--     established and the caller's key, so a key names a node only inside the caller's own space (a write key: a repeat writes
--     nothing twice and answers the existing node);
--   * any explicit other id from core_app meets the column privilege ("permission denied", 42501) before the database looks for
--     the row, so a hidden existing id and a free id are refused the same way (no oracle).
-- core_owner (install, bootstrap, fixtures loaded by the owner) keeps INSERT on id: it is not a caller path.
--
-- The derivation, exactly (for anything outside the core that names derived ids, e.g. the panel's adapter or the seeds loader):
--   core_key_id(key) = the first 16 bytes of sha256( '4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12' || ':' || <caller uuid, lower-case text>
--                      || ':' || <key> ), with the version nibble set to 8 and the variant bits to 10 (RFC 9562 "uuid v8").
--   core_key_id_of(owner, key) is the same with a named owner.
SET ROLE core_owner;

REVOKE INSERT (id) ON node FROM core_app;
GRANT INSERT (body) ON node TO core_app;

-- the one derivation, for a named owner (node_rec's stamp, the alias and find functions); core_key_id is the caller's case
CREATE FUNCTION core_key_id_of(owner uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF owner IS NULL THEN RAISE EXCEPTION 'an owner is a node id' USING ERRCODE = '22023'; END IF;
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || owner::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- version 8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;
CREATE FUNCTION core_key_id(key text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS
  $$ SELECT public.core_key_id_of(public.core_caller(), key) $$;        -- definer, as core_node_key: core_key_id_of stays off core_app

CREATE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

-- a minted id the caller can learn: a plain INSERT with RETURNING cannot read back a node that has no change link yet (the walls)
CREATE FUNCTION core_node_new(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid := public.core_new_id();
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.node (id, body) VALUES (n, body);
  RETURN n;
END$$;

-- -> (id, created): created false when the caller's node at this key already exists (nothing written)
CREATE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 97: its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  SELECT f.node INTO a FROM public.fact f                    -- an alias in the caller's own space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = me::text
     AND NOT f.body ? 'space' AND f.body->>'key' = key;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_key_id_of(uuid, text), core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) TO core_app;

-- ============================================================ core/sql/24-consent-join.sql
-- core/sql/24-consent-join.sql · joining gives members and the admin no rights over the person (schema step 14; defect A of the
-- an independent run, 21 Nov 2026: the documented join recipe had the person grant the group change on their own node, so every
-- co-member and the admin could then edit, erase or re-link the person).
-- The person writes, on their own node, a fact with source "consent":
--   {"consent": "member", "group": "<group id>", "until": "<timestamp>"}   ("until" required, at most 7 days after the fact)
-- A holder of change on that group may then add the member link (person -> group) once, before "until"; the insert writes
-- {"consent_used": "<fact id>", "group": ...} beside it, so a consent is used once. Only the person can write it (fact.by is the
-- caller and cannot be set). Leaving is unchanged: the person ends their own member link.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF NOT ok AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent');
        ok := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- Open question: any holder of `change` may end another holder's `change`, the creator's included.
      -- Current rule: allowed (except the node's last lasting one, rule 3). The creator has no standing above other editors.
      -- If the answer differs, this line is the one spot that changes.
      ok := r.src = me OR public.core_may_change(r.dst);
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- the door: the walls admit a member link only with change on both ends, so a consent join goes through core_member_add, which
-- inserts exactly one member link as core_owner; rule 7 (link_rights above) still decides, with the caller the API set.
CREATE FUNCTION core_member_add(person uuid, grp uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
END$$;
REVOKE EXECUTE ON FUNCTION core_member_add(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_member_add(uuid, uuid) TO core_app;

-- ============================================================ core/sql/25-authority.sql
-- core/sql/25-authority.sql · schema step 15: who may write the core's own state, who may end an owner, what a container reaches,
-- and the search index's per-pair lock (rights plan R4, R6, R5).
-- The device: inside a core SECURITY DEFINER function current_user is core_owner; a caller's own statement runs as core_app.
SET ROLE core_owner;

-- ---- the operator: one definition, the id named at install (R1/R13); written by bootstrap or, on an upgrade, from "all"'s creator
CREATE TABLE core_operator_id (id uuid PRIMARY KEY);
INSERT INTO core_operator_id (id)
  SELECT l.src FROM link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1;
CREATE FUNCTION core_operator() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT id FROM public.core_operator_id LIMIT 1),
                  (SELECT l.src FROM public.link l WHERE l.dst = '00000000-0000-0000-0000-000000000001' AND l.kind = 3 ORDER BY l.at, l.src LIMIT 1))
$$;

-- ---- R6: identity and creator, recorded by the core
-- an identity node: one that holds change on itself. Only core_node_self makes that link (a node's id = its creator's), and a
-- self link on any other node is refused below, so the link marks identities exactly from step 15 on.
CREATE VIEW core_identity AS SELECT l.src AS id FROM link l WHERE l.kind = 3 AND l.src = l.dst AND l.until IS NULL
  AND l.src <> '00000000-0000-0000-0000-000000000001';
CREATE TABLE core_creator (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, holder uuid NOT NULL);
-- B1: the creator is who the node's own create record names (07: node.create, stamped `by` the creator), never link order
INSERT INTO core_creator SELECT DISTINCT ON (f.node) f.node, f.by FROM fact f
 WHERE f.source = 'core' AND f.body->>'op' = 'node.create' AND EXISTS (SELECT 1 FROM node n WHERE n.id = f.node) ORDER BY f.node, f.id;
INSERT INTO core_creator SELECT DISTINCT ON (l.dst) l.dst, l.src FROM link l WHERE l.kind = 3 ORDER BY l.dst, l.at, l.src
  ON CONFLICT (node) DO NOTHING;   -- only for a node with no create record (fixtures loaded around the record)
CREATE TABLE core_pass (xid xid8 NOT NULL, person uuid NOT NULL);      -- core_join's signed pass for one transaction (owner only)

CREATE OR REPLACE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.link (src, dst, kind) VALUES (public.core_caller(), NEW.id, 3);
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, public.core_caller());
  RETURN NULL;
END$$;

-- rule 3, counted on holders someone can act as: an identity, "all", or a node with at least one member. An ended identity cannot
-- act (C16), so it does not count; an ended group still does (index decision 11).
CREATE OR REPLACE FUNCTION link_last_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.kind = 3 AND OLD.until IS NULL AND (TG_OP = 'DELETE' OR NEW.until IS NOT NULL) THEN
    PERFORM 1 FROM public.node WHERE id = OLD.dst FOR NO KEY UPDATE;
    IF EXISTS (SELECT 1 FROM public.node WHERE id = OLD.dst) AND NOT EXISTS (
         SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 3 AND l.until IS NULL
            AND (l.src = '00000000-0000-0000-0000-000000000001'
                 OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = i.id))
                 OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))) THEN
      RAISE EXCEPTION 'node % would be left with no change link held by anyone who can act', OLD.dst USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NULL;
END$$;

-- ---- rule 7 with step 15's lines (R6, R5; step 14's consent mark moves to the reserved source consent-used)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- joins a person: theirs, consent or signed join
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;


-- core_join: the person's own press passes rule 7's "joins a person" line for this transaction only (x = the person's end holder)
CREATE OR REPLACE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = person THEN INSERT INTO public.core_pass VALUES (pg_current_xact_id(), person); END IF;
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
    PERFORM set_config('core.caller', x::text, true);
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;
  END IF;
  DELETE FROM public.core_pass WHERE xid = pg_current_xact_id();
  PERFORM set_config('core.caller', me::text, true);
END$$;

-- ---- R4: reserved facts. A caller's own statement (core_app) may not write a source the core reads as its state.
CREATE TABLE core_reserved_source (source text PRIMARY KEY);
INSERT INTO core_reserved_source VALUES ('queue'), ('erase'), ('sign'), ('worker'), ('consent-used'), ('brain-api:loop-cap');
GRANT SELECT ON core_reserved_source TO core_app;
CREATE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE r.source = NEW.source) THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_a_reserved BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_reserved();

-- the core's own writers of those sources
CREATE FUNCTION core_sign_record(act_hash text, act text, n_ops int, relayed_by uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN   -- S3: the record's body is built here from typed values only; no caller-chosen body reaches a core writer
  INSERT INTO public.fact (node, body, source) VALUES (public.core_caller(),
    jsonb_build_object('op', 'signed-act', 'hash', act_hash, 'act', act, 'ops', n_ops, 'result', 'done', 'relayed_by', relayed_by), 'sign')
  RETURNING id INTO r;
  RETURN r;
END$$;
CREATE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
-- the keepers' daily cap: the cap is the operator's newest loop-cap fact; anyone who may see the node pays one unit
CREATE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND f.by = public.core_operator() ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;
REVOKE EXECUTE ON FUNCTION core_operator(), core_sign_record(text, text, int, uuid), core_worker_record(uuid, jsonb), core_cap_charge(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_operator(), core_sign_record(text, text, int, uuid), core_worker_record(uuid, jsonb), core_cap_charge(uuid, text) TO core_app;

-- ---- R5: a check that lists what breaks the container rule (verify fails on any row)
CREATE FUNCTION core_containment_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))
$$;

-- B2: a database from before step 15 may hold `in` links step 15 refuses (a person or a group filed in a collection). The migration
-- ends them (they would hand the container's editors rights over people) and reports how many; verify fails on any left.
CREATE FUNCTION core_containment_repair() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  PERFORM set_config('core.caller', coalesce(public.core_operator(), '00000000-0000-0000-0000-000000000001')::text, true);   -- the act is the operator's
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  DELETE FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1));
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  RETURN n;
END$$;

-- ---- search_idx: one writer per (key, node) pair at a time, the check reading committed state (the 10_derived shortfall, 22 Nov)
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks
  IF TG_OP = 'INSERT' THEN
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    INSERT INTO public.search_idx SELECT s, t, d FROM unnest(public.core_terms(b)) t ON CONFLICT DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_terms(b)) AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  INSERT INTO public.search_idx
    SELECT x.anc, t, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x
      JOIN LATERAL (SELECT body FROM public.node WHERE id = x.node FOR SHARE) n ON true, unnest(public.core_terms(n.body)) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.node, x.anc, public.core_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x JOIN public.node n ON n.id = x.node
      WHERE NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  RETURN NULL;
END$$;

-- ---- cgrant: the same class of race, closed the same way (one lock taken before the check)
CREATE OR REPLACE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  -- step 15: the target's row orders a grant write against an `in` write on the same target (a grant added while the target's
  -- first `in` link was uncommitted missed both sides: the 10_derived cgrant shortfall, 22 Nov). Grants share, `in` excludes;
  -- the checks below are new statements, so they read what the other committed.
  -- (a grant's removal takes the same strength as rule 3's own lock on the node, so the two never deadlock)
  IF r.kind = 5 OR TG_OP = 'DELETE' THEN PERFORM 1 FROM public.node WHERE id = r.dst FOR NO KEY UPDATE;
  ELSE PERFORM 1 FROM public.node WHERE id = r.dst FOR SHARE; END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;

-- ============================================================ core/sql/26-provenance.sql
-- core/sql/26-provenance.sql · schema step 16: provenance and order (rights plan R1, R3, R7, R9).
SET ROLE core_owner;

-- ---- R3: one core sequence, assigned at insert; "newest" and "first" order by it, never by id (ids can be chosen through keys)
CREATE SEQUENCE core_seq;
GRANT USAGE ON SEQUENCE core_seq TO core_app, core_rec;   -- core_rec writes the change record (07)
ALTER TABLE node ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
ALTER TABLE link ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
ALTER TABLE fact ADD COLUMN seq bigint NOT NULL DEFAULT nextval('core_seq');
GRANT SELECT (seq) ON node, link, fact TO core_app;

-- ---- R1: "the operator wrote it" is a mark the operator makes on purpose for one revision; any later save clears it.
-- core_vouch asks the caller to BE the operator; brain-api also refuses it to any token carrying an `agent` claim (the worker's
-- and its scripts' tokens carry agent: worker), so code running for the operator can never vouch.
CREATE TABLE core_vouched (node uuid PRIMARY KEY REFERENCES node ON DELETE CASCADE, rev int NOT NULL);
CREATE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- S1: the vouch names the revision the operator saw; a node already at another revision is refused
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN RAISE EXCEPTION 'only the operator vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;
CREATE FUNCTION core_vouched_now(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_vouched v JOIN public.node x ON x.id = v.node AND x.rev = v.rev WHERE v.node = n)
$$;
CREATE FUNCTION vouch_clear() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN DELETE FROM public.core_vouched WHERE node = NEW.id; RETURN NULL; END$$;
CREATE TRIGGER node_vouch_clear AFTER UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION vouch_clear();
REVOKE EXECUTE ON FUNCTION core_vouch(uuid, int), core_vouched_now(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_vouch(uuid, int), core_vouched_now(uuid) TO core_app;

-- ---- F2: claim takes open items in the core's order (seq), never by id
CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT o.item FROM public.queue_open o JOIN public.node nn ON nn.id = o.item WHERE o.queue = core_claim.queue ORDER BY nn.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

-- ---- R7: `see` gives the current body and facts written as content; the change record, reserved sources and consent need change
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''core'' OR left(fact.source, 5) = ''core:'' OR fact.source = ''consent'''
       || ' OR fact.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(fact.node) ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

-- ---- rule 7 with step 16's R9 line (otherwise step 15's)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- joins a person: theirs, consent or signed join
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane version
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN ok := false;
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;



-- ============================================================ core/sql/27-filing.sql
-- core/sql/27-filing.sql · schema step 17: filing never outlives revocation (an independent run F1, F2), and F3–F5,
-- and tools from a setup landed on a group reach its members.
-- The mechanism: when X loses a route to change a node, the core re-checks, as X, the links X wrote (link.by): an `in` link out of a
-- node and a grant on a node; each on a node X can no longer change ends in the same transaction (core_sweep). Decided at the time:
-- X's change link ended or given a past end; X's membership ended; a change grant held by a group ended (its members, any depth);
-- a change grant on a container ended. Not decided at the time (core_filing_check counts them, core_filing_repair ends them): a grant
-- that expires by the clock, a node taken out of a shared container, a membership chain broken more than one group up.
-- The check is a pure read and tests the route WITHOUT the links X wrote on the node (a filing into X's own collection gives X a
-- route by itself, so "X may still change it" says nothing). The repair is the owner's: it runs with no caller, acts as the
-- operator, and passes the link rules by a one-transaction mark only the owner can write (core_sweeping), as core_join does.
SET ROLE core_owner;

CREATE INDEX link_by_written ON link (by) WHERE kind IN (2, 3, 5);

CREATE TABLE core_sweeping (xid xid8 PRIMARY KEY);      -- core_filing_repair's mark for one transaction (owner only)

CREATE FUNCTION core_fold(s text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT lower(regexp_replace(coalesce(s, ''), '[\s_-]', '', 'g')) $$;
GRANT EXECUTE ON FUNCTION core_fold(text) TO core_app;   -- the fact guard runs as the caller
INSERT INTO core_reserved_source VALUES ('consent_used') ON CONFLICT DO NOTHING;   -- meter and loop-cap facts are guarded by their body (fact_reserved), not by source: usage is written with source "meter"

-- the sweep: links X wrote on nodes X can no longer change (X's own creations never), each node tried in its own subtransaction so
-- rule 3 (a node keeps a change link) keeps the links it needs
CREATE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; me text := current_setting('core.caller', true); ended int := 0; k int;
        actor text := coalesce(nullif(current_setting('core.caller', true), ''), public.core_operator()::text, x::text);   -- no caller: the owner's repair, recorded as the operator
BEGIN
  IF x IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.sweep', '1', true);
  FOR n IN SELECT DISTINCT CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END FROM public.link l
            WHERE l.by = x AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = x) LOOP
    BEGIN
      PERFORM set_config('core.caller', actor, true);
      DELETE FROM public.link l WHERE l.by = x AND ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n));
      GET DIAGNOSTICS k = ROW_COUNT;
      PERFORM set_config('core.caller', x::text, true);
      IF public.core_may_change_kept(n) THEN RAISE EXCEPTION 'keep' USING ERRCODE = 'VX099'; END IF;   -- X still reaches n, its end aside (C16): undo
      PERFORM set_config('core.caller', coalesce(me, ''), true);
      ended := ended + k;
    EXCEPTION WHEN OTHERS THEN PERFORM set_config('core.caller', coalesce(me, ''), true);   -- kept (still reached, or rule 3)
    END;
  END LOOP;
  PERFORM set_config('core.sweep', '', true);
  RETURN ended;
END$$;

CREATE FUNCTION link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid;
BEGIN
  IF current_setting('core.sweep', true) = '1' THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
  IF TG_OP = 'UPDATE' AND NOT (NEW.until IS NOT NULL AND NEW.until <= now()) THEN RETURN NULL; END IF;
  -- core_node_space_key drops the maker's own change on the node it just made (core.key_made names the node): no sweep, as nothing is
  -- lost but the route to that node, whose links the maker wrote as its creator (the sweep leaves those). core.key_made is only a
  -- hint; what is checked here makes the skip right whoever set it: the one losing change made the node, nothing is in it, and
  -- nobody else wrote a grant on it or a filing of it. Then this delete ends no route that a link anyone wrote stands on
  IF TG_OP = 'DELETE' AND OLD.kind = 3 AND current_setting('core.key_made', true) = OLD.dst::text
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind IN (2, 3) AND l.by <> OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = OLD.dst AND l.kind = 5 AND l.by <> OLD.src) THEN RETURN NULL; END IF;
  PERFORM public.core_sweep(OLD.src);
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER link_sweep_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 3)) EXECUTE FUNCTION link_sweep();
CREATE TRIGGER link_sweep_u AFTER UPDATE OF until ON link FOR EACH ROW WHEN (OLD.kind = 3) EXECUTE FUNCTION link_sweep();

-- what the moment cannot decide: counted by verify, ended by the operator's repair
-- core_may_change's body for a named person (the check reads; it never sets the caller)
CREATE FUNCTION core_changes_as(w uuid, x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1
                                              UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;
-- (writer, node): the writer wrote a filing or a grant on a node they did not create and, those links set aside, cannot change:
-- no live change grant on the node itself written by someone else, and no filing by someone else into a container they change.
-- The same answer the sweep reaches by ending the links and asking (containment has no cycles), without writing.
CREATE FUNCTION core_filing_stale() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.w, q.n FROM (SELECT DISTINCT l.by AS w, CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AS n FROM public.link l
            WHERE l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = l.by)) q
   WHERE NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = q.n AND a.kind = 3 AND a.by <> q.w AND (a.until IS NULL OR a.until > now())
                        AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT q.w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = q.w AND c.kind = 1
                                                                UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)))
     AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.src = q.n AND i.kind = 5 AND i.by <> q.w AND (i.until IS NULL OR i.until > now())
                        AND public.core_changes_as(q.w, i.dst))
$$;
-- F4 on data older than step 17: a Group node still filed in a collection
CREATE FUNCTION core_filed_groups() RETURNS TABLE (src uuid, dst uuid, wrote uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src, l.dst, l.by FROM public.link l JOIN public.node n ON n.id = l.src
   WHERE l.kind = 5 AND n.body LIKE '%"Group"%' AND CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb->>'kind' END = 'Group'
$$;
CREATE FUNCTION core_filing_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_filing_stale()) + (SELECT count(*) FROM public.core_filed_groups()) $$;
-- the owner's repair: ends what the check counts. Each pass can uncover the next level (a container swept frees its contents'
-- filings), so it runs until a pass ends nothing. What rule 3 keeps stays, and stays counted.
CREATE FUNCTION core_filing_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE w uuid; r record; t int := 0; k int; me text := current_setting('core.caller', true);
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  LOOP
    k := 0;
    FOR w IN SELECT DISTINCT writer FROM public.core_filing_stale() LOOP k := k + public.core_sweep(w); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM set_config('core.sweep', '1', true);
  FOR r IN SELECT * FROM public.core_filed_groups() LOOP
    PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text, r.wrote::text), true);
    DELETE FROM public.link l WHERE l.src = r.src AND l.dst = r.dst AND l.kind = 5; t := t + 1;
  END LOOP;
  PERFORM set_config('core.sweep', '', true); PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- F1(a): a node's creator sees every `in` link out of her node (and so can end it: the walls allow change on the source)
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'link' AND policyname = 'link_see';
  EXECUTE 'DROP POLICY link_see ON link';
  EXECUTE 'CREATE POLICY link_see ON link FOR SELECT USING ((' || q || ') OR (link.kind = 5 AND EXISTS (SELECT 1 FROM public.core_creator c'
       || ' WHERE c.node = link.src AND c.holder = nullif(current_setting(''core.caller'', true), '''')::uuid)))';
END$$;
GRANT SELECT ON core_creator TO core_app;
ALTER TABLE core_creator ENABLE ROW LEVEL SECURITY;
CREATE POLICY creator_mine ON core_creator FOR SELECT USING (holder = nullif(current_setting('core.caller', true), '')::uuid);

-- F4: a Group node is never filed in a collection, members or not
CREATE FUNCTION link_no_group_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.node n WHERE n.id = NEW.src AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Group') THEN
    RAISE EXCEPTION 'a group is never filed in a collection' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_no_group_in BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION link_no_group_in();

-- the group offering: the tools of setups landed on the caller, a group the caller is in, or "all", by the scope's creator, whether
-- or not the caller may read the setup node itself (R2)
CREATE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), public.core_vouched_now(t.id)
    FROM public.link g JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
   GROUP BY t.id, t.body, t.rev, s.id
$$;
REVOKE EXECUTE ON FUNCTION core_landed_tools(), core_sweep(uuid), core_changes_as(uuid, uuid), core_filing_stale(), core_filed_groups(), core_filing_repair() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_landed_tools() TO core_app;

-- rule 7 with step 17's sweep exemption (otherwise step 16's) and the fact guard with F3 and F5
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) ends links whose writer
  -- lost the route; no caller rule applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- joins a person: theirs, consent or signed join
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane version
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only with a numeric version from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;



-- ============================================================ core/sql/28-verify.sql
-- core/sql/28-verify.sql · schema step 18: a narrow login for brain-verify. The check functions stay the owner's;
-- core_verify may run exactly one SECURITY DEFINER report and nothing else: no table, no other function (no USAGE on schema
-- public), one connection. Its password is set by the deployer like core_app's (a SCRAM verifier, never in a statement).
SET ROLE core_owner;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_verify') THEN
    RESET ROLE; CREATE ROLE core_verify LOGIN CONNECTION LIMIT 1; SET ROLE core_owner;
  END IF;
END $$;
-- core_verify reaches nothing in public: PUBLIC's default USAGE on the schema is taken back, and the core's own roles get it by name
REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO core_app, core_rec;

CREATE SCHEMA core_report;
REVOKE ALL ON SCHEMA core_report FROM PUBLIC;
CREATE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on, step 13): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
END$$;
REVOKE EXECUTE ON FUNCTION core_report.verify_report() FROM PUBLIC;
GRANT USAGE ON SCHEMA core_report TO core_verify;
GRANT EXECUTE ON FUNCTION core_report.verify_report() TO core_verify;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO core_verify', current_database()); END $$;

-- ============================================================ core/sql/29-changes.sql
-- core/sql/29-changes.sql · which nodes changed in the stream's newly closed window, for the change listener (24 Nov 2026:
-- no trigger; each server checks for changes 4 times a second).
-- Each brain-api process asks this once every 0.25 s (core/api/listen.py) and wakes the waiting GET /v1/stream requests on the
-- nodes it names; a woken request reads core_stream(...) as its own caller, so the access check per event is unchanged.
-- Nothing on the write path: no trigger, no notification, no lock at commit (a NOTIFY serialises every commit).
-- The window is exactly the stream's own (17-stream.sql, 19-fact-tx.sql): [lo, hi) of top-level transaction ids, hi = the
-- snapshot's xmin now, so every transaction below hi has ended and the window is complete. lo NULL: no window yet, only hi.
-- Answers node ids only (no body, no source, no writer), at most lim (1..1000) of them; whole = true when more nodes changed than
-- that, and the caller then treats the window as "every node". It runs with no caller: core_app (brain-api's own login) learns
-- which node ids changed and nothing else, as it already holds every row behind the walls.
SET ROLE core_owner;

CREATE FUNCTION core_stream_changes(lo numeric, lim int) RETURNS TABLE (hi numeric, nodes uuid[], whole boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric AS h, greatest(least(coalesce(lim, 1000), 1000), 1) AS n),
       c AS (SELECT DISTINCT f.node FROM public.fact f, m
              WHERE lo IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < m.h::text::xid8 LIMIT (SELECT n + 1 FROM m))
  SELECT m.h, (SELECT array_agg(c.node) FROM c), (SELECT count(*) FROM c) > m.n FROM m
$$;
REVOKE ALL ON FUNCTION core_stream_changes(numeric, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_stream_changes(numeric, int) TO core_app;

-- ============================================================ core/sql/30-cause.sql
-- core/sql/30-cause.sql · why a write happened (automation.v1 cause; worker rebuild; contracts sealed 24 Nov 2026).
--   * The worker inside brain-api runs an automation's step in a transaction that sets `core.cause` (set_config, local to the
--     transaction) to {automation, rev, item, event?, depth}. Outside one, a fact may not carry source automation:<id> (refused)
--     and a body that carries its own `cause` key is refused (400), so a cause is never forged. Every fact inserted in that transaction gets it as body.cause: the
--     facts the step writes and the change records node_rec and link_rec write. depth counts the hops of a chain; it has no top here
--     (schema step 33, 2 Dec 2026: the worker stops a chain on a loop or its starter's cap a minute (operator's Limits record),
--     never on a fixed depth), and anyone who may see a fact sees why it was written. The core's cause replaces a `cause`
--     key the step's own body carried. No caller can set it: only brain-api connects (deploy/README.md § Nobody connects directly),
--     and brain-api sets it only in the worker.
--   * A malformed cause, or a depth that is not a whole number of at least 1, refuses the write (fails closed).
--   * broker.v1 event: one hook fact per (node, event_id, writer) from a broker source; a replay is 23505, which brain-api answers
--     409. The writer is in the key so nobody can take an event id first and block the broker's own hook.
--     The same index (fact_once) keeps one receipt per (caller's node, request id, caller) (49-request.sql); kind is in the key,
--     so an event id and a request id never collide.
SET ROLE core_owner;

CREATE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, never a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
  END IF;
  BEGIN j := c::jsonb; EXCEPTION WHEN others THEN j := NULL; END;
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;
CREATE TRIGGER fact_b_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_cause();

CREATE UNIQUE INDEX fact_once ON fact (node, (body->>'kind'), (CASE body->>'kind' WHEN 'hook' THEN body->>'event_id' ELSE body->>'request' END), by)
  WHERE (body->>'kind' = 'hook' AND left(source, 7) = 'broker:') OR (body->>'kind' = 'receipt' AND source = 'core');

-- ============================================================ core/sql/31-run-visible.sql
-- core/sql/31-run-visible.sql · schema step 21: an automation's run record is readable by whoever may see the automation
-- (R1, 24 Nov 2026; sealed automation.v1: the last run is a fact on the Automation, visible to its scope).
--   The provenance rule (26-provenance.sql, R7) shows reserved-source facts (worker, queue, sign, erase, ...) only to holders of
--   change. One kind is let through to holders of see: source worker AND body.kind run. Only the core writes such a fact
--   (core_worker_record: the operator, source worker, R4 reserved), so widening its read lets nobody write or fake one. Every
--   other fact keeps exactly the rule it had: the old policy is kept whole as the ELSE branch.
SET ROLE core_owner;

DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''worker'' AND (fact.body->>''kind'') = ''run'''
       || ' THEN public.core_may_see(fact.node) ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'worker' AND (f.body->>'kind') = 'run' THEN public.core_may_see(f.node)
              WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

-- ============================================================ core/sql/32-public.sql
-- core/sql/32-public.sql · schema step 21 (numbered 20 until the worker lands): who may make a node readable by everyone (publish design,
-- 24 Nov 2026 18:36Z, R5). Before this step any holder of change on a node could grant "all" see or change on it (rule 7, kinds
-- 2 and 3 need change on the target only). Now a grant FROM "all" (see or change, added or lengthened) is accepted only from the
-- operator, a member of the operator group (any depth), or a holder of change on that group. Ending such a grant (unpublishing)
-- keeps rule 7. Putting a node `in` a collection "all" may see (any depth) makes it readable by everyone as well, so that is held to
-- the same rule (found in review). Generic access, no product words: the group is the one bootstrap creates (operator:group, keyed by the operator).
SET ROLE core_owner;

CREATE FUNCTION core_public_grantor(me uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); g uuid; h bytea;
BEGIN
  IF me IS NULL OR op IS NULL THEN RETURN false; END IF;
  IF me = op THEN RETURN true; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || op::text || ':operator:group', 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- the same id core_key_id('operator:group') gives the operator (23-own-ids)
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);
  g := encode(h, 'hex')::uuid;
  RETURN EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.anc = g AND c.kind = 1)
      OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = g AND l.kind = 3 AND (l.until IS NULL OR l.until > now()));
END$$;

-- named before link_rights, so it fires first (row triggers fire in name order); it only refuses, never allows.
-- Two ways make a node readable by everyone, and both are held to the same rule (05-access: a grant on a collection reaches what
-- is in it, any depth): a grant from "all" on the node, and filing the node `in` a collection that "all" may already see.
CREATE FUNCTION link_public() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE adds boolean := TG_OP = 'INSERT' OR (NEW.until IS DISTINCT FROM OLD.until
                                             AND NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until)));
BEGIN
  IF NOT adds THEN RETURN NEW; END IF;          -- ending or shortening a link keeps rule 7 (unpublishing)
  IF NEW.src = '00000000-0000-0000-0000-000000000001' AND NEW.kind IN (2, 3)
     AND NOT (TG_OP = 'INSERT' AND NEW.kind = 3 AND NEW.src = public.core_caller()
              AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = NEW.dst AND kind = 3))   -- a new node's first change link (rule 7's own exemption)
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not make node % readable by everyone (only the operator group publishes)', public.core_caller(), NEW.dst
      USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 5 AND NEW.dst <> '00000000-0000-0000-0000-000000000001'   -- `in` "all" itself: refused by rule 2 (implicit)
     AND EXISTS (SELECT 1 FROM public.link a
                 WHERE a.dst = ANY (ARRAY[NEW.dst] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = NEW.dst AND c.kind = 5))
                   AND a.kind BETWEEN 2 AND 3 AND a.src = '00000000-0000-0000-0000-000000000001'
                   AND (a.until IS NULL OR a.until > now()))
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not put node % in %, which everyone may see: that makes it readable by everyone (only the operator group publishes)',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_public BEFORE INSERT OR UPDATE ON link FOR EACH ROW EXECUTE FUNCTION link_public();
REVOKE EXECUTE ON FUNCTION core_public_grantor(uuid) FROM PUBLIC;

-- ============================================================ core/sql/33-bounded.sql
-- core/sql/33-bounded.sql · a bounded caller: acts only on what it was granted, passes no right on, and owns nothing it makes
-- (R13, 24 Nov 2026). Changes no stored data: two replaced functions
-- and one new one, no table, no column, no row.
-- The mark: brain-api sets the transaction setting core.bounded to an end time, for a request whose signed token says so, the same
-- way it sets core.caller (the database trusts brain-api for both). Empty or unset: today's rules, unchanged, for every caller.
-- For a bounded caller:
--   B1  it adds no see, change, member or in link, and makes no grant last longer. It may end only links it is the source of (give
--       up its own grant, leave). Other link kinds keep today's rule (change on the source).
--   B2  a node it makes (other than its own person node) is the operator's: node_owner, acting as the operator (unbounded, as
--       core_join acts as each side), records the operator as creator, writes the operator's lasting change and gives the maker a
--       change that ends at the bounded time; both links are stamped by = operator. The create record still names the maker (07).
--   B3  the only see/change insert it can cause as itself is its own person node's first change link (core_node_self, node_owner,
--       trigger depth > 1). (Review 1: rev 3's first text wrote the operator's link as the maker, so the sweep could end it.)
SET ROLE core_owner;

-- the bounded end time of this transaction's caller, or NULL (not bounded). An unreadable, past or more-than-3-hours-away value is
-- refused rather than ignored: a request meant to be bounded never runs unbounded.
CREATE FUNCTION core_bounded_until() RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := nullif(current_setting('core.bounded', true), ''); t timestamptz;
BEGIN
  IF v IS NULL THEN RETURN NULL; END IF;
  IF NOT pg_input_is_valid(v, 'timestamptz') THEN RAISE EXCEPTION 'core.bounded is not a time' USING ERRCODE = '42501'; END IF;
  t := v::timestamptz;
  IF t <= now() OR t > now() + interval '3 hours' THEN RAISE EXCEPTION 'core.bounded is past or over 3 hours away' USING ERRCODE = '42501'; END IF;
  RETURN t;
END$$;
REVOKE ALL ON FUNCTION core_bounded_until() FROM PUBLIC;

-- B2: node_owner (25-authority.sql) with the bounded branch. Unbounded callers, and a bounded caller's own person node
-- (core_node_self: id = caller), take today's path.
CREATE OR REPLACE FUNCTION node_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); b timestamptz := public.core_bounded_until(); bt text := current_setting('core.bounded', true); op uuid;
BEGIN
  IF public.core_caller_ended() THEN RAISE EXCEPTION 'caller % has ended: no new node', me USING ERRCODE = '42501'; END IF;   -- C16
  IF b IS NULL OR NEW.id = me THEN
    INSERT INTO public.link (src, dst, kind) VALUES (me, NEW.id, 3);
    INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, me);
    RETURN NULL;
  END IF;
  op := public.core_operator();
  IF op IS NULL OR op = me THEN RAISE EXCEPTION 'a bounded caller needs an operator other than itself' USING ERRCODE = '42501'; END IF;
  -- the two links are the operator's acts, stamped by = operator (as core_join acts as each side): the step-17 sweep never counts
  -- them as the maker's, and S6/R6 protect them as the creator's. The caller and the mark are put back before anything else runs.
  PERFORM set_config('core.caller', op::text, true); PERFORM set_config('core.bounded', '', true);
  INSERT INTO public.link (src, dst, kind) VALUES (op, NEW.id, 3);               -- the node's first change link: the operator's, lasting
  INSERT INTO public.core_creator (node, holder) VALUES (NEW.id, op);
  INSERT INTO public.link (src, dst, kind, until) VALUES (me, NEW.id, 3, b);     -- the maker's change, ending at the bounded time
  PERFORM set_config('core.caller', me::text, true); PERFORM set_config('core.bounded', bt, true);
  RETURN NULL;
END$$;

-- B1, B3: rule 7 as of 27-filing.sql, unchanged above the marked block, plus the bounded block before the final refusal
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or the operator, on "all"), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me)
            OR (r.src = '00000000-0000-0000-0000-000000000001' AND me = public.core_operator())) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- ============================================================ core/sql/34-confirm.sql
-- core/sql/34-confirm.sql · the confirm record: "the person pressed this answer themselves" (R14,
-- 24 Nov 2026). A fact with the reserved source `confirm`, its body built here from
-- typed values only (the S3 pattern of core_sign_record), written only inside the confirm door's transaction: brain-api sets the
-- transaction-local setting core.via = 'confirm' in that one door (core/api/confirm.py) and nowhere else, so every other path (a bearer
-- of any claim, the connector, a session cookie, a batch, the worker) leaves it unset and this function refuses. `confirm` is in
-- reserved by code below (the fact guard refuses it from any caller's own statement, look-alikes included; only holders of change read it).
-- The record binds to an edit of the same node made in this same transaction by the same caller, to revision request_rev + 1: the
-- closing edit and its record are one act, all or none. An approval binds to the approved node's core-stamped revision and the
-- sha256 of its whole body as stored (checked here, in the act), and the record names the Type node and revision that defined the
-- answer, so no later edit of the Request, the approved node or the Type changes what the record says was confirmed. The record
-- carries `by` (the presser); who counts as the approver is the reader's rule (the watcher's --approver), not the core's.
-- Additive and row-free: one new function, a replaced guard, read policy and stream function; code of step 19 runs on it unchanged.
SET ROLE core_owner;

-- "confirm" is reserved by CODE, not by a stored row (this step writes no row of data): the three readers of the reserved
-- sources each name it themselves, with exactly the behaviour a core_reserved_source row would give:
--   1. the fact guard refuses it (and its look-alikes, after folding) from any caller's own statement;
--   2. the read rule (policy fact_see) shows a confirm fact only to holders of change on its node;
--   3. the change stream (core_stream) lists it only to holders of change.
-- A policy and two functions are replaced (catalog only); core_reserved_source is not touched.
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''confirm'' THEN public.core_may_change(fact.node)'
       || ' ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'worker' AND (f.body->>'kind') = 'run' THEN public.core_may_see(f.node)
              WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent' OR f.source = 'confirm'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

CREATE FUNCTION core_confirm_record(node uuid, choice text, request_rev int, approves_node uuid, approves_rev int, approves_sha256 text,
  type_node uuid, type_rev int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint; via text := current_setting('core.via', true); me uuid := public.core_caller();
BEGIN
  IF via IS DISTINCT FROM 'confirm' THEN
    RAISE EXCEPTION 'a confirm comes only from the confirm door' USING ERRCODE = '42501';
  END IF;
  IF me IS NULL OR node IS NULL OR NOT public.core_may_change(node) THEN
    RAISE EXCEPTION 'may not confirm on this node' USING ERRCODE = '42501';
  END IF;
  IF choice IS NULL OR length(choice) NOT BETWEEN 1 AND 40 OR choice ~ '[[:cntrl:]]' OR request_rev IS NULL OR request_rev < 1
     OR (approves_sha256 IS NOT NULL AND approves_sha256 !~ '^[0-9a-f]{64}$')
     OR ((approves_node IS NULL) <> (approves_rev IS NULL) OR (approves_node IS NULL) <> (approves_sha256 IS NULL))
     OR (approves_rev IS NOT NULL AND approves_rev < 1) OR type_node IS NULL OR type_rev IS NULL OR type_rev < 1 THEN
    RAISE EXCEPTION 'a confirm names a choice, the revision read and, if any, what it approves' USING ERRCODE = '22023';
  END IF;
  -- the closing edit: this node is now at request_rev + 1, and that edit was made in this transaction by this caller
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_confirm_record.node AND n.rev = request_rev + 1)
     OR NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'core'
                     AND f.body->>'op' = 'node.edit' AND f.body->>'rev' = (request_rev + 1)::text
                     AND f.tx = pg_current_xact_id() AND f.by = me) THEN
    RAISE EXCEPTION 'a confirm goes with its own edit of the node, in the same act' USING ERRCODE = '42501';
  END IF;
  -- what it approves and the Type that said what an answer is: exactly as they stand now, in this act (review findings 1 and 6)
  IF approves_node IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = approves_node AND n.rev = approves_rev
       AND public.core_may_see(n.id) AND encode(sha256(convert_to(n.body, 'UTF8')), 'hex') = approves_sha256) THEN
    RAISE EXCEPTION 'what it approves is not at the revision and bytes that were confirmed' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = type_node AND n.rev = type_rev AND public.core_may_see(n.id)) THEN
    RAISE EXCEPTION 'the answer''s definition is not at the revision that was read' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'confirm' AND f.tx = pg_current_xact_id()) THEN
    RAISE EXCEPTION 'one confirm per act' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_confirm_record.node,
    jsonb_build_object('op', 'confirm', 'choice', choice, 'request_rev', request_rev, 'approves_node', approves_node,
                       'approves_rev', approves_rev, 'approves_sha256', approves_sha256, 'type_node', type_node, 'type_rev', type_rev,
                       'via', via), 'confirm')
  RETURNING id INTO r;
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_confirm_record(uuid, text, int, uuid, int, text, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_confirm_record(uuid, text, int, uuid, int, text, uuid, int) TO core_app;

-- ============================================================ core/sql/35-db-cpu.sql
-- core/sql/35-db-cpu.sql · database CPU at 1,000 people (25 Nov 2026; load test:
-- Postgres 2.8 of 4 cores, the listener's poll ~25% of it). Catalog only: no stored row is written.
--
-- 1. core_stream_changes (29-changes.sql), same signature, same answer. The old body compared f.tx with the window's top through a
--    join to the CTE m, so the top was no index key: as a SQL function the body is optimised with lo unknown, Postgres saw only
--    "tx >= lo" (a third of the table) and walked fact_pkey over EVERY fact, filtering tx (auto_explain on the 25 Nov stand: Rows
--    Removed by Filter 18,923 to return 60; 18.4 ms a call at 1,000 people, growing with the fact table, times 4 a second per API
--    process). Now both ends of the window are index keys of fact_tx (the top is a scalar subquery, so a parameter of the scan),
--    and the scan sits under OFFSET 0 so it stays a range scan of fact_tx: the cost is the window's own facts, whatever the table's
--    size. The window is the same [lo, hi), hi the same snapshot xmin; the node ids, the limit and `whole` are the same.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_stream_changes(lo numeric, lim int) RETURNS TABLE (hi numeric, nodes uuid[], whole boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS MATERIALIZED (SELECT pg_snapshot_xmin(pg_current_snapshot()) AS x, greatest(least(coalesce(lim, 1000), 1000), 1) AS n),
       c AS (SELECT DISTINCT w.node FROM (SELECT f.node FROM public.fact f                   -- pin: OFFSET 0 keeps the range scan alone
                                           WHERE lo IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < (SELECT m.x FROM m) OFFSET 0) w
              LIMIT (SELECT m.n + 1 FROM m))
  SELECT m.x::text::numeric, (SELECT array_agg(c.node) FROM c), (SELECT count(*) FROM c) > m.n FROM m
$$;

-- 2. core_may_see_any(ids): the ids among these the caller may see, each by exactly core_may_see's rule (05-access.sql), in one call.
--    core_may_see answers one node per call and works out the caller's side (the caller, its groups, "all") again on every call;
--    a node read with ends asks it once per link and once per end (14.5 M calls, ~17% of the database's time at 1,000 people).
--    Here the caller's side is worked out once, then each id gets core_may_see's own test: a live `see` or `change` link from that
--    side to the node or to a collection the node is in (closure kind 5). Within one statement this is the same answer as calling
--    core_may_see on each id: a STABLE function reads the calling statement's snapshot, and now() is the transaction's.
--    The same two pins as core_may_see (COALESCE(a.src, a.src), a.kind BETWEEN 2 AND 3). With no caller set, or NULL: no ids.
--    NULL elements and repeats are dropped; the order of the answer is not meaningful. It returns only ids it was given.
CREATE FUNCTION core_may_see_any(ids uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN ARRAY(SELECT DISTINCT u.x FROM unnest(ids) u(x) WHERE u.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
      AND a.kind BETWEEN 2 AND 3
      AND COALESCE(a.src, a.src) = ANY (g)
      AND (a.until IS NULL OR a.until > now())));
END$$;
REVOKE ALL ON FUNCTION core_may_see_any(uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_may_see_any(uuid[]) TO core_app;

-- ============================================================ core/sql/36-sum.sql
-- core/sql/36-sum.sql · schema step 26: core_sum, the sum of one numeric field over the nodes linked to a node by one kind, counting
-- only what a named group wrote (25 Nov 2026; the total is derived, never stored).
--   A member counts only when ALL are true:
--     1. the link that joins it to the node is of the kind named, and was written (link.by) by the group or a member of it;
--     2. the member was created (core_creator.holder, 25-authority) by the group or a member of it;
--     3. its current revision was written (node.by) by the group or a member of it, so a later edit by anyone else stops it counting;
--     4. the caller may see it (an aggregate never reports what the caller could not read one by one);
--     5. its body is a JSON object, of the kind named when one is named (body.kind), whose field is a JSON number.
--   1–3 are why a node someone outside the group writes and links there is never summed: its writer is not in
--   the group. A member that passes 1–4 and is of the kind named but whose field is not a number is counted in `skipped`.
--   "By the group" is the group itself, a member of it (closure kind 1, any depth), or a holder of a live change grant on it (its
--   admins, directly or through a group they are in): the same check as brain-api's op_writer. Grants (kinds 1, 2, 3) are
--   never summed over.
--   No caller, or a node the caller may not see: no row (the API answers 404, as for any node it may not see). The same for a
--   group the caller may not see: whether someone is in a group is answered only to who may see that group (08-walls), so
--   a sum over a hidden group would tell membership. A member of the group
--   (or a holder of change on it) is answered too: it learns only its own membership, which it already knows.
SET ROLE core_owner;

CREATE FUNCTION core_in_group(w uuid, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT w IS NOT NULL AND (w = grp
    OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = w AND c.kind = 1 AND c.anc = grp)
    OR EXISTS (SELECT 1 FROM public.link a WHERE a.dst = grp AND a.kind = 3 AND (a.until IS NULL OR a.until > now())
                AND a.src = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1))))
$$;
REVOKE EXECUTE ON FUNCTION core_in_group(uuid, uuid) FROM PUBLIC;     -- core_sum's own check; a membership is never answered alone

CREATE FUNCTION core_sum(x uuid, k smallint, outward boolean, field text, grp uuid, mkind text)
RETURNS TABLE (total numeric, counted bigint, skipped bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR x IS NULL OR grp IS NULL OR field IS NULL OR k IS NULL OR k IN (1, 2, 3) OR NOT public.core_may_see(x) OR NOT public.core_may_see(grp) THEN RETURN; END IF;   -- review core-fg #1: only who may see the group (never a member alone: that would probe others' membership)
  RETURN QUERY
    WITH m AS (
      SELECT l.dst AS id FROM public.link l WHERE outward AND l.src = x AND l.kind = k AND public.core_in_group(l.by, grp)
      UNION ALL
      SELECT l.src FROM public.link l WHERE NOT outward AND l.dst = x AND l.kind = k AND public.core_in_group(l.by, grp)),
    q AS (
      SELECT CASE WHEN left(ltrim(n.body), 1) = '{' AND pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb END AS b
        FROM m JOIN public.node n ON n.id = m.id
        JOIN public.core_creator cr ON cr.node = n.id
       WHERE public.core_in_group(cr.holder, grp) AND public.core_in_group(n.by, grp) AND public.core_may_see(n.id)),
    r AS (
      SELECT q.b, coalesce(jsonb_typeof(q.b -> field) = 'number', false) AS num FROM q
       WHERE q.b IS NOT NULL AND (mkind IS NULL OR q.b ->> 'kind' = mkind))
    SELECT coalesce(sum((r.b ->> field)::numeric) FILTER (WHERE r.num), 0), count(*) FILTER (WHERE r.num), count(*) FILTER (WHERE NOT r.num)
      FROM r;
END$$;
GRANT EXECUTE ON FUNCTION core_sum(uuid, smallint, boolean, text, uuid, text) TO core_app;

-- ============================================================ core/sql/37-space-keys.sql
-- core/sql/37-space-keys.sql · schema step 26: a node at a key in a GROUP's key space, made only by a member of that group (25 Nov 2026:
-- one record per outside identity, found again by any member, e.g. one per run).
--
-- core_node_key (step 12) derives a key's id from the caller, so a key names a node only inside the caller's own space. Several
-- identities that act for one group (each automation has its own identity) need one shared space, so what one writes another finds
-- by the same key. The class stays closed at the root:
--   * core_space_key_id(space, key) = the first 16 bytes of sha256( '4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12' || ':space:' || <space uuid,
--     lower-case text> || ':' || <key> ), uuid v8. The ':space:' tag keeps it apart from every core_key_id (whose middle piece is a
--     uuid), so no caller's own key and no space key can name the same node;
--   * core_node_space_key(space, key, body) creates, or finds again, that node, and only when the caller is in the group by
--     core_in_group (a member at any depth, or a holder of a live change grant on it): anyone else is refused (42501) before the
--     database looks for the row, the same whether or not it exists (no oracle);
--   * a node it creates is the caller's (core_creator, as any create) and the group has change on it (one link, written by the
--     caller in the same statement), so every member may edit it and core_sum counts it as the group's. The maker's own change
--     link (node_owner's) is dropped in the same call: the maker edits only as a member, so leaving the group stops its edit
--     (found in security review).
--   * the derivation for anything outside the core: seedkeys.space_key_id.
SET ROLE core_owner;

CREATE FUNCTION core_space_key_id(space uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF space IS NULL THEN RAISE EXCEPTION 'a space is a node id' USING ERRCODE = '22023'; END IF;
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:space:' || space::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- uuid v8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;

-- -> (id, created): created false when the node at this space key already exists (nothing written)
CREATE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid;
BEGIN
  IF NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group writes a node in its key space' USING ERRCODE = '42501';
  END IF;
  SELECT f.node INTO a FROM public.fact f                    -- an alias in this key space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = space::text
     AND f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (27-filing.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) TO core_app;

-- ============================================================ core/sql/38-own-linked.sql
-- core/sql/38-own-linked.sql · schema step 27: core_own_linked(x, k), the caller's own nodes linked to x by kind k by the caller,
-- with their bodies, in one indexed read (25 Nov 2026: an index on (node, kind)).
-- Why: read as the caller through the walls, the nodes linked to one node cost in proportion to EVERY node the caller has a grant
-- on (the walls build a hash of the caller's grants per statement and merge across them): at 100,000 nodes held, 10,101 linked
-- nodes read in 860 ms on the stand (Postgres 17, 2 CPUs), too slow for a reader with a 1 s deadline under 16 callers.
-- What it answers: (id, body, mine) of each node n such that
--   1. a link n -> x of kind k (>= 100, never a grant or membership) exists and the caller wrote it (link.by);
--   2. the caller created n (core_creator.holder);
--   3. the caller may see x (core_may_see).
-- mine says whether the caller also wrote n's current revision (node.by); when it did not, body is NULL (someone else's text is never
-- returned) but the row is: a reader that sums such nodes must learn that one of its own was changed by another, not lose it silently.
-- Nothing someone else made or linked is ever in the answer. Each body returned is text the caller itself wrote last,
-- so no per-node visibility check is made: core_may_see_any over 10,000 ids cost 55 ms of a 125 ms read (stand, 25 Nov), and a
-- body the caller wrote is not news to it even if it later gave its own grant up. JIT is off for it: compiling took
-- ~240 ms of a 360 ms read at 10,000 rows. No caller, x unseen, or k < 100: no rows. Catalog only; no stored row.
SET ROLE core_owner;

CREATE FUNCTION core_own_linked(x uuid, k smallint) RETURNS TABLE (id uuid, body text, mine boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH me AS (SELECT nullif(current_setting('core.caller', true), '')::uuid AS me)
  SELECT n.id, CASE WHEN n.by = me.me THEN n.body END, n.by = me.me FROM me, public.link l
    JOIN public.node n ON n.id = l.src
    JOIN public.core_creator cr ON cr.node = l.src
   WHERE l.dst = x AND l.kind = k AND l.by = me.me AND cr.holder = me.me AND k >= 100 AND public.core_may_see(x)
$$;
REVOKE ALL ON FUNCTION core_own_linked(uuid, smallint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_own_linked(uuid, smallint) TO core_app;

-- ============================================================ core/sql/39-node-links.sql
-- core/sql/39-node-links.sql · schema step 28: core_node_links(x, lk, ek, la_dir, la_kind, la_id, lim), one window of a node's links,
-- costing the window, not the node (26 Nov 2026: node reads on a live deployment took ~1 s; a client reads links_limit=1 of every listed node).
-- Why: the node read listed its links as core_app, so the walls (08-walls link_see: both sides seen) judged EVERY link of the node,
-- and core_may_see_any then judged every other side again, before LIMIT kept one. On a node with ~2,000 links Postgres hashed all
-- of the caller's grants twice for the walls (the operator: 37,234 rows each; stand, Postgres 17, 4 CPUs) and checked 1,388
-- linked nodes: 50-86 ms for one link, every time, growing with the node's links and with the caller's grants.
-- What it answers: exactly the rows the read listed before, in its order (out before in, then kind, then the other side's id),
-- after the cursor (la_dir, la_kind, la_id; NULL = from the top), at most lim of them:
--   each link x -> y (dir out) or y -> x (dir in) of a kind >= 100 (= lk when lk is given), whose other side y the caller may see
--   (core_may_see's own condition, via core_may_see_any: the check the read applied), and, when ek is given, whose other side's
--   body.kind is one of ek. Nothing when there is no caller or the caller may not see x (the walls' "both sides" for kind >= 100).
-- How: the links of each direction are read in that order straight from their index (link pkey (src, kind, dst); link_back
-- (dst, kind, src)), a chunk at a time (2 x lim, at least 64, then x4 up to 20,000), and each chunk's other sides get one
-- core_may_see_any; it stops once lim rows are found. A window costs its own rows (plus the hidden ones between them), never the
-- caller's grants. No body is returned. Catalog only; no stored row. JIT off (as 38).
SET ROLE core_owner;

CREATE FUNCTION core_node_links(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int)
RETURNS TABLE (id uuid, kind smallint, dir text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        d text; ak smallint; ai uuid; ids uuid[]; ks smallint[]; vis uuid[]; chunk int; n int := 0; got int;
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  IF NOT public.core_may_see(x) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;            -- the cursor is past every out link
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst) INTO ids, ks
          FROM (SELECT l.dst, l.kind FROM public.link l
                 WHERE l.src = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src) INTO ids, ks
          FROM (SELECT l.src, l.kind FROM public.link l
                 WHERE l.dst = x AND l.kind >= 100 AND (lk IS NULL OR l.kind = lk) AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      vis := public.core_may_see_any(ids);
      RETURN QUERY SELECT u.i, u.k, d FROM unnest(ids, ks) WITH ORDINALITY AS u(i, k, o)
        WHERE u.i IN (SELECT v.v FROM unnest(vis) AS v(v))
          AND (ek IS NULL OR (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb') THEN e.body::jsonb->>'kind' END
                              FROM public.node e WHERE e.id = u.i) = ANY (ek))
        ORDER BY u.o LIMIT lim - n;
      GET DIAGNOSTICS got = ROW_COUNT;
      n := n + got;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;
REVOKE ALL ON FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) TO core_app;

-- ============================================================ core/sql/40-last-facts.sql
-- core/sql/40-last-facts.sql · schema step 29: core_last_facts(ids, kinds, scan), the node read's `last_fact` of each end in one call,
-- with the fact wall judged once per end instead of once per fact (27 Nov 2026: a reader opening one node read
-- GET /v1/node/<id> with 500 linked nodes and 14 last_fact_kinds 22 times, 2.8 s on average, 2.3 s alone, on a live deployment).
-- Why: the read's LAST_FACTS ran as core_app, so the fact table's row policy (fact_see: 08-walls, 26-provenance, 31-run-visible,
-- 34-confirm) judged EVERY one of each end's up to `scan` newest facts with core_may_change / the see wall, before the kind filter
-- kept one: 110 linked nodes x ~73 facts = 8,000 policy checks, 81,239 buffers, 228 ms on the stand (Postgres 17, 51k nodes, 3.6M facts),
-- and up to 500 x 200 = 100,000 checks per read.
-- What it answers: exactly what LAST_FACTS answered as core_app: for each id the caller may see (core_may_see_any: the walls' see
-- check, which is fact_see's last case), the newest fact whose body.kind is one of kinds among that node's `scan` newest facts the
-- caller may see under fact_see; nodes with none are not listed. fact_see per fact, with the node's two answers worked out once:
--   source 'confirm'                                        -> may change the node
--   source 'worker' with body.kind 'run'                    -> may see the node
--   source 'core', 'core:...', 'consent' or a reserved one  -> may change the node
--   any other                                               -> may see the node
-- So on a node the caller may see: every fact when it may also change the node, else every fact but the change-only ones.
-- How: per id one core_may_change (in a MATERIALIZED CTE: inlined, Postgres re-ran it for every fact), then the node's newest facts from fact_pkey (node, id) with that filter, `scan` of them, then
-- the kind. Nothing with no caller. Catalog only; no stored row. JIT off (as 38, 39).
SET ROLE core_owner;

CREATE FUNCTION core_last_facts(ids uuid[], kinds text[], scan int)
RETURNS TABLE (node uuid, id bigint, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR kinds IS NULL OR scan IS NULL OR scan < 1 THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT u.x AS id, public.core_may_change(u.x) AS chg FROM unnest(public.core_may_see_any(ids)) AS u(x))
    SELECT v.id, lf.id, lf.body, lf.source, lf.by, lf.at
      FROM v CROSS JOIN LATERAL (
        SELECT f.id, f.body, f.source, f.by, f.at
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = v.id
                   AND (v.chg OR NOT (f.source = 'confirm'
                        OR (NOT (f.source = 'worker' AND (f.body->>'kind') = 'run')
                            AND (f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent' OR f.source = ANY (res)))))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf;
END$$;
REVOKE ALL ON FUNCTION core_last_facts(uuid[], text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_last_facts(uuid[], text[], int) TO core_app;

-- ============================================================ core/sql/41-tool-changes.sql
-- core/sql/41-tool-changes.sql · schema step 30: core_tools_moved(lo, hi), whether a closed window of the stream could have changed
-- anyone's MCP tool list (27 Nov 2026, corefast.1). The change listener (core/api/listen.py) asks it once per tick that named changed
-- nodes, and only then does brain-api rebuild its shared tool lists (core/api/mcp.py). Before: every open GET /mcp stream rebuilt its
-- caller's list every 2 s (a LIKE scan over every node), ~1.5 tx/s per stream at ~100k rows each; 8 streams stalled /readyz.
-- What can change a tool list (mcp.DECLARED and core_landed_tools, 27-filing): a Tool, Setup or Collection node edited (or edited away
-- from one; a new node has no link yet, so it offers nothing), a membership (kind 1, the caller's groups), a landing (kind 110), an `in`
-- link (kind 5) from a Tool or Setup or from a node with one among its contents, and a see/change grant (kinds 2, 3) on a Tool or Setup or
-- on a node with one among its contents (a Setup's visibility moves MCP initialize's instructions) (core_may_see reaches through `in`, 05-access). Every one leaves a `core` fact (07-record) in the window.
-- Filing a leaf into a folder, or granting a folder with no Tool in it, changes no list and answers no (independent review 27 Nov).
-- "A Tool among its contents" is asked from the Tool side (the few Tool nodes by node_tool, 42-tool-index, then the closure key), so a
-- grant on a 50k-item folder costs what the tools cost, not 50k body tests. Clocks that write no fact (a link's until, a vouch, a
-- closure repair) are brain-api's (mcp.SSE_REFRESH_S).
-- The window is the stream's own [lo, hi) of top-level transaction ids (29-changes). Runs with no caller and answers one boolean: no
-- id, body or writer leaves it. Catalog only: no table, column, index or policy is touched.
SET ROLE core_owner;

CREATE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core')
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%'
                 OR EXISTS (SELECT 1 FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                                           UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%' OFFSET 0) t
                             WHERE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = t.id AND c.kind = 5 AND c.anc = f.node)))))
$$;
REVOKE ALL ON FUNCTION core_tools_moved(numeric, numeric) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tools_moved(numeric, numeric) TO core_app;

-- ============================================================ core/sql/42-tool-index.sql
-- core/sql/42-tool-index.sql · schema step 30 (with 41): the tool list starts from the few Tool nodes, by index
-- (27 Nov 2026, corefast.1). mcp.DECLARED filters node bodies with exactly these LIKE tests; without an index the planner started from
-- every `in` link (20k on the stand) and the row policies judged each one: 3.3 s for a 35k-grant owner, 2.2 s for an 11-grant
-- person, growing with the database. With this partial index the same statement, unchanged, starts from the Tool nodes
-- and costs what the tools cost, whatever the database's size (core/tests/20_plan_budget.py). The predicate is DECLARED's own, so its rows
-- are unchanged. (A second index on Setup/Collection bodies was dropped: collections are many, tools are few.) One index over the node table (no table, column, policy or row changes). Building them takes the node table's SHARE lock for the
-- build (writes wait, reads do not): seconds at 50k nodes.
SET ROLE core_owner;

CREATE INDEX node_tool ON node (id) WHERE body LIKE '%"Tool"%';
-- MCP initialize's SETUPS (mcp.py) reads the caller's Setups in core seq order, LIMIT 20: this index hands them over in that order
-- (it was a LIKE over every node body plus core_may_see per row: 14 s a call on the 2-vCPU x100 stand)
CREATE INDEX node_setup ON node (seq) WHERE body LIKE '%"Setup"%';

-- ============================================================ core/sql/43-page-path.sql
-- core/sql/43-page-path.sql · schema step 31 (corefast.2, 27 Nov 2026): the page path costs its answer, not the caller's grants times
-- its rows. Load x100 on the stand (Postgres 17, 2 vCPU, 4 GB, 10 pooled backends; 100 owners of ~10k grants, a page every ~10 s,
-- no MCP): page p95 12.1 s, Postgres at 204% of 2 CPUs; pg_stat_statements top: the fact page of a node (the row policy fact_see judged
-- every scanned fact, core_may_change once per record fact) 152 s, core_may_see_any 136 s, core_last_facts 128 s, core_stream 127 s,
-- /v1/count 118 s (236 ms a call), the per-row access check 2.27 M calls 111 s, the durable guard's pg_settings read 15 s.
-- The class: one access answer worked out again and again inside one statement (per fact, per end, per window row), each time with
-- the caller's side (the caller, its groups, "all") looked up afresh. Here the caller's side is looked up once per statement and
-- each node gets both answers (see, change) from ONE probe of its grants; every rule stays exactly core_may_see's and core_may_change's
-- (05-access.sql) and fact_see's (08, 26, 31, 34). Catalog only: no table, column, index or policy changes; no stored row.
SET ROLE core_owner;

-- 1. core_access(ids): the ids among these the caller may see, each with whether it may also change it. One probe per id of the live
--    `see`/`change` links into the node or a collection it is in (closure kind 5), held by the caller's side: the highest kind found
--    (2 or 3) answers both: found = core_may_see, 3 = core_may_change (change includes see). The same two pins as core_may_see
--    (COALESCE(a.src, a.src), a.kind BETWEEN 2 AND 3). NULLs and repeats dropped; no caller: no rows. Internal: no grant to core_app
--    (core_may_see_any and core_may_change already answer the same to a caller, one way at a time).
CREATE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, chg boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    SELECT t.x, t.k = 3 FROM (
      SELECT u.x, (SELECT max(a.kind) FROM public.link a
                    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
                      AND a.kind BETWEEN 2 AND 3
                      AND COALESCE(a.src, a.src) = ANY (g)
                      AND (a.until IS NULL OR a.until > now())) AS k
        FROM (SELECT DISTINCT v.x FROM unnest(ids) AS v(x) WHERE v.x IS NOT NULL) u OFFSET 0) t   -- OFFSET 0: one probe per id, not one per use of k
     WHERE t.k IS NOT NULL;
END$$;
REVOKE ALL ON FUNCTION core_access(uuid[]) FROM PUBLIC;

-- fact_see (08-walls, 26-provenance, 31-run-visible, 34-confirm) per fact, on a node the caller may see: a "change-only" fact needs
-- change on its node; any other needs sight. change-only: source 'confirm'; else (not a worker's `run`) source 'core', 'core:...',
-- 'consent' or a reserved source (core_reserved_source). The same test as core_last_facts (40) and core_stream (34).
CREATE FUNCTION core_fact_change_only(source text, body jsonb, res text[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT source = 'confirm' OR (NOT coalesce(source = 'worker' AND (body->>'kind') = 'run', false)
         AND (source = 'core' OR left(source, 5) = 'core:' OR source = 'consent' OR source = ANY (res)))
$$;
REVOKE ALL ON FUNCTION core_fact_change_only(text, jsonb, text[]) FROM PUBLIC;

-- 2. core_node_page(x, before, kinds, lim): the node read's head and its fact page in one call. Exactly what the read answered as
--    core_app: the node (id, body, rev, by, at) when the caller may see it (node_see = core_may_see), can_change = core_may_change, and
--    its facts newest first, below `before`, of `kinds` (body.kind; NULL = any), at most lim, those fact_see lets the caller read.
--    Before: fact_see judged every fact the page scanned (one core_may_change per record fact, the see wall per other fact): on a pin
--    read with fact_kinds every one of its facts was judged to find one. Now the node's two answers are worked out once and the facts
--    are read from fact_pkey (node, id) newest first with that one filter. No row when the caller may not see x.
CREATE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- step 69 (13 Dec 2026): with kinds, when the node has fewer than 256 facts of them (counted in the kind index, fact_kind_newest
  -- (node, kind, at, id), at most 256 entries read), those facts are read from that index and sorted by id: the same answer, however far
  -- back they are. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds)
                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;
REVOKE ALL ON FUNCTION core_node_page(uuid, bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_page(uuid, bigint, text[], int) TO core_app;

-- 3. core_node_ends(ids, cap, kinds, scan): the node read's ends (ends=1) and, with kinds, each end's last_fact, in one call with one
--    access answer per end. Exactly the rows of NODE_ENDS (the ends the caller may see; in id order, an end whose body would take the
--    running total of end bodies past cap comes with body NULL) and of core_last_facts for the ends with a body (the newest fact of one
--    of kinds among the end's `scan` newest facts fact_see shows the caller, or NULL). Before: the ends were judged three times
--    (core_may_see_any for the bodies, again for the last facts, then core_may_change once per end, each working out the caller's side).
CREATE FUNCTION core_node_ends(ids uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF ids IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a),
    e AS MATERIALIZED (
      SELECT n.id, CASE WHEN sum(octet_length(n.body)) OVER (ORDER BY n.id) <= cap THEN n.body END AS body, n.rev, n.by, n.at, v.chg
        FROM v JOIN public.node n ON n.id = v.id)
    SELECT e.id, e.body, e.rev, e.by, e.at, lf.f, octet_length(lf.f::text)
      FROM e LEFT JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = e.id AND (e.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND e.body IS NOT NULL AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf ON true
     ORDER BY e.id;
END$$;
REVOKE ALL ON FUNCTION core_node_ends(uuid[], bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_ends(uuid[], bigint, text[], int) TO core_app;

-- 4. core_last_facts (40), same signature, same rows: the ends judged once each by core_access (both answers in one probe) instead of
--    core_may_see_any and then one core_may_change per end. Kept for code of step 29-30, which still calls it.
CREATE OR REPLACE FUNCTION core_last_facts(ids uuid[], kinds text[], scan int)
RETURNS TABLE (node uuid, id bigint, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR kinds IS NULL OR scan IS NULL OR scan < 1 THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT v.id, lf.id, lf.body, lf.source, lf.by, lf.at
      FROM v CROSS JOIN LATERAL (
        SELECT f.id, f.body, f.source, f.by, f.at
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = v.id AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf;
END$$;

-- 5. core_stream (34), same signature, same rows in the same order, now PL/pgSQL with a generic plan (a SQL function is planned again on
--    every call: ~1 ms of planning per stream read under load). The window [lo, hi) is read from fact_tx by its two keys (parameters of
--    the generic plan, so a range scan of the window, as core_stream_changes in 35), only (id, node, change-only) of each fact; then the window's
--    distinct nodes get one core_access call (the caller's side once, one probe per node), and only the page that passes is joined back
--    to fact for its bodies. Before: core_may_see / core_may_change once per fact of the window, each working out the caller's side.
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w JOIN v ON v.id = w.node WHERE v.chg OR NOT w.co
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- 6. the durable guard (18), same refusals: synchronous_commit is read with current_setting (the value in force), and pg_settings (a
--    view over every setting, 2.5 ms a call under load: once per writing transaction) only when that value is weaker than "on", to
--    name its source. The value current_setting answers is pg_settings.setting.
CREATE OR REPLACE FUNCTION core_durable_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := current_setting('synchronous_commit'); src text;
BEGIN
  IF v NOT IN ('on', 'remote_apply') THEN
    SELECT setting, source INTO v, src FROM pg_settings WHERE name = 'synchronous_commit';
    IF v NOT IN ('on', 'remote_apply') AND src NOT IN ('default', 'configuration file', 'command line', 'environment variable') THEN
      RAISE EXCEPTION 'durable commits are required: synchronous_commit = % set by %', v, src USING ERRCODE = 'VX003';
    END IF;
  END IF;
  DELETE FROM public.durable_mark WHERE tx = NEW.tx;
  RETURN NULL;
END$$;

-- 7. core_declared(sh): the rows of mcp.DECLARED (27 Nov, u100 on the stand: the top statement, 195 of 313 s of statement time at 50
--    users, 0.96 s mean under load; its plan inlined the row policies of node and link four times over: ~15 ms and 1,200 buffers just to
--    plan, every tools/list and every stream open), as one function with no policy inlined: each Tool `in` a Setup or Collection (the
--    few Tools by node_tool, 42) is kept when its parent is landed (kind 110) on the caller's side (link pkey, one probe per side member)
--    or was written by the operator; only those rows are then judged, all in one core_access call. The same rows as DECLARED read as
--    core_app for every row brain-api keeps (landed_seq not null, or sv), each with the same columns:
--      a row: t, s and the link t -> s `in` all visible to the caller (node_see = core_may_see; an `in` link whose two ends the caller
--             sees is visible, link_see's both-sides case)
--      shared: s = sh, or an `in` link s -> sh visible to the caller (link_see for kind 5 with s seen: sh seen, or change on sh, or the
--              caller created s, core_creator)
--      tv, sv: t / s written by core_operator()
--      landed_seq: the lowest seq of a landing on s from the caller's side (the caller, its groups, "all") visible to the caller
--                  (link_see for kind 110: both ends seen)
CREATE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; op uuid := public.core_operator();
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')),
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)),
    k AS MATERIALIZED (SELECT c.* FROM c WHERE c.sby = op OR c.sid IN (SELECT lg.dst FROM lg)),
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = op),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = op)
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;
REVOKE ALL ON FUNCTION core_declared(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_declared(uuid) TO core_app;

-- (core_node_page, core_node_ends and core_last_facts also run with enable_bitmapscan off: under a generic plan a node's newest facts
-- were read as a bitmap of ALL its facts and sorted, 6,700 buffers for an owner node of 10k record facts and facts_limit=1; the
-- backward scan of fact_pkey (node, id) reads the page only: 8 buffers.)
-- 8. a generic plan for the per-call functions of the node read (plan_cache_mode = force_generic_plan, as the functions above): PL/pgSQL
--    used a custom plan, so every call planned its statements again with the caller's side spelled out as a constant (core_access as
--    first written: 0.55 ms a call, 0.02 ms of it executing). Their plans are index probes whatever the values; the answers are unchanged.
ALTER FUNCTION core_may_see_any(uuid[]) SET plan_cache_mode = force_generic_plan;
ALTER FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) SET plan_cache_mode = force_generic_plan;

-- ============================================================ core/sql/44-account-rights.sql
-- core/sql/44-account-rights.sql · schema step 32 on the live line (2 Dec 2026): a settings revision reaches every existing Person.
-- values.new_account declares nodes in a Person's own Group's key space and the rights other Groups have on them; sign-in writes them,
-- as the Person, when the key is missing, and never again. A revision that adds a right (1 Dec 18:49Z) so never reached a node made
-- before it, and that Group could file nothing there (observed 2 Dec on a live deployment).
-- core_identities(): every identity, to the operator only. core_account_rights(person, entries): for one Person, each declared right
-- missing on a node of theirs that exists is added as that Person (the authority sign-in uses); only added, none taken away; one the
-- core refuses is left as it is. Each added link is recorded on its node (link.add). The worker calls it for every identity when
-- the declaration differs from the one last applied (connections.declared_pass).
SET ROLE core_owner;

CREATE FUNCTION core_identities() RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_operator() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'only the operator lists the identities' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT i.id FROM public.core_identity i ORDER BY i.id;
END$$;

CREATE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR public.core_caller() IS DISTINCT FROM op THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      PERFORM set_config('core.caller', op::text, true);
      holder := public.core_key_id(r->>'group');                  -- the Group's seed node: the operator's node at that key
      PERFORM set_config('core.caller', person::text, true);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

REVOKE EXECUTE ON FUNCTION core_identities(), core_account_rights(uuid, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_identities(), core_account_rights(uuid, jsonb) TO core_app;

-- ============================================================ core/sql/45-stream-top.sql
-- core/sql/45-stream-top.sql · a window's top sized by what is in it (C11): from lo, the top with about lim facts below it, never past
-- the stream's top now. A reader catching up reads a backlog in windows of about lim facts each, through fact_tx (19-fact-tx.sql).
-- Answers a position only, never a fact.
SET ROLE core_owner;
CREATE FUNCTION core_stream_top(lo numeric, lim int) RETURNS TABLE (h numeric, t timestamptz, more boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric AS h),
       s AS (SELECT least(m.h, coalesce((SELECT f.tx::text::numeric + 1 FROM public.fact f
                                          WHERE f.tx >= lo::text::xid8 AND f.tx < m.h::text::xid8
                                          ORDER BY f.tx OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1), m.h)) AS h, m.h AS now_h FROM m)
  SELECT s.h, now(), s.h < s.now_h FROM s
$$;
REVOKE ALL ON FUNCTION core_stream_top(numeric, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_stream_top(numeric, int) TO core_app;

-- ============================================================ core/sql/46-links.sql
-- core/sql/46-links.sql · schema step 35: links and grants listed exactly as the walls show them (08-walls link_see), any kind
-- (census § 2, line 18). link_see shows a link to a caller when (a) it is a live see or change grant held by the caller's own side,
-- (b) it is a member, see, change or in link whose holder is the caller itself, (c) the caller may see both its sides, or (d) it is
-- a member, see, change or in link into a node the caller may change. Listing from x (which the caller must see, as 39): (c) is
-- "the other side seen".
-- core_link_list(x, lk, ek, la_dir, la_kind, la_id, lim, ended): 39's window (out before in, then kind, then the other side's id; the
--   same chunks and indexes), any kind when lk is given (kinds >= 100 when not), ended grants only when `ended`; each link with
--   until, by, at and readable (the other side seen); ek keeps readable other sides of those body kinds only.
-- core_grant_set(x, via, ended): the see and change grants on x, and with via on every collection x is in that the caller may see,
--   each with `shown` (link_see's four cases), readable (the holder seen) and the holder's kind (person: core_identity; group: it
--   has members; other). Owner-only: core_grant_list answers the shown ones in order, core_grant_hidden counts the rest; both read it.
SET ROLE core_owner;
CREATE FUNCTION core_link_list(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; chx boolean; d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  SELECT a.chg INTO chx FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END)))   -- (d)
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;
CREATE FUNCTION core_grant_set(x uuid, via boolean, ended boolean)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, shown boolean,
               holder_kind text, holder_ended boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; g uuid[]; vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL OR NOT public.core_may_see(x) THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  -- the targets: x, and with via each collection x is in at any depth that the caller may see (an unseen one adds nothing, not even
  -- a count: x's filing in it is not the caller's to learn, as filed_in shows only the filings the walls show)
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    SELECT l.dst, l.src, l.kind, l.until, l.by, l.at, l.src = ANY (sid),
           (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
           OR l.src = me                                                                                     -- (b)
           OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
           OR l.dst = ANY (cid),                                                                             -- (d)
           CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END,
           l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL                                   -- the holder has ended (C16): marked where the holder is readable
      FROM public.link_grant l
     WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now());
END$$;
CREATE FUNCTION core_grant_list(x uuid, via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (dst uuid, holder uuid, kind smallint, until timestamptz, by uuid, at timestamptz, readable boolean, holder_ended boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.dst, s.holder, s.kind, s.until, s.by, s.at, s.readable, s.holder_ended FROM public.core_grant_set(x, via, ended) s
   WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
   ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)
$$;
CREATE FUNCTION core_grant_hidden(x uuid, via boolean, ended boolean) RETURNS TABLE (kind smallint, holder_kind text, n bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.kind, s.holder_kind, count(*) FROM public.core_grant_set(x, via, ended) s WHERE NOT s.shown GROUP BY 1, 2 ORDER BY 1, 2
$$;
REVOKE ALL ON FUNCTION core_link_list(uuid, int, text[], text, smallint, uuid, int, boolean), core_grant_set(uuid, boolean, boolean),
    core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int), core_grant_hidden(uuid, boolean, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_link_list(uuid, int, text[], text, smallint, uuid, int, boolean),
    core_grant_list(uuid, boolean, boolean, uuid, uuid, smallint, int), core_grant_hidden(uuid, boolean, boolean) TO core_app;

-- ============================================================ core/sql/47-find.sql
-- core/sql/47-find.sql · schema step 36: find (census § 2, line 2). The search index orders by seq (26-provenance R3: given at insert,
-- never set by a caller), not by id: most ids are key hashes (23-own-ids), so "newest by id" was hash order. Two derived terms per
-- (key, node): '#kind:<kind>' and '#all'. core_terms splits words on anything but letters, digits and _, so no word has '#' or ':'.
-- core_find reads one set from the index: a kind, words, a predicate.v1 condition, a scope, an order, a cursor. Sight stays
-- core_access (43); nothing here decides it.
SET ROLE core_owner;

-- the derived terms of a body: '#all', and '#kind:<kind>' when the body is a JSON object whose kind is a string of 1..94 characters
-- ('#kind:' and 94 make core_terms' 100, the longest term a btree key accepts here)
-- (one expression, no FROM: it is inlined, so find's reads while the fill runs (3c) make no function call per node)
CREATE FUNCTION core_find_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(public.b2_json(b) -> 'kind') = 'string' AND length(public.b2_json(b) ->> 'kind') BETWEEN 1 AND 94
              THEN ARRAY['#all', '#kind:' || (public.b2_json(b) ->> 'kind')] ELSE ARRAY['#all'] END
$$;
-- every term the index keeps for a body: its words, then the derived terms. Every writer below calls this and nothing else, so a
-- later step that indexes declared fields only replaces this one body. STABLE: that step reads each kind's declaration.
-- step 90 (speed): exactly core_terms(b) || core_find_terms(b), with the body parsed as JSON once. core_find_terms inlined names
-- b2_json(b) three times, and each inlined b2_json parses the body twice (pg_input_is_valid, then the cast): six parses a body. Here
-- b2_json(b) is one column of a subquery kept apart by OFFSET 0 (so it is not pulled up and copied into each use), and the CASE is
-- core_find_terms' own, read on that column. core_find_terms itself is unchanged: find's reads keep it inlined.
CREATE FUNCTION core_index_terms(b text) RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS
  $$ SELECT public.core_terms(b) || CASE WHEN jsonb_typeof(x.j -> 'kind') = 'string' AND length(x.j ->> 'kind') BETWEEN 1 AND 94
                                         THEN ARRAY['#all', '#kind:' || (x.j ->> 'kind')] ELSE ARRAY['#all'] END
       FROM (SELECT public.b2_json(b) AS j OFFSET 0) x $$;
REVOKE ALL ON FUNCTION core_find_terms(text), core_index_terms(text) FROM PUBLIC;

-- 0. The index gains seq in place, and nothing in this step writes an entry (expand, then fill). seq is nullable: an entry made before this
--    step has none until the fill (3b) gives it its node's seq; every entry written from this step on carries it. The key
--    (key, term, node) stays: a node's seq is unique (one sequence, 26), so it names the same entry, and every writer and the fill find
--    an entry by it whether it has its seq or not. search_idx_seq keeps the entries that have their seq: "the next entries of one term
--    under one key, by seq, either way" is one range; node rides along for index-only reads. core_search_fill is the fill's place: empty,
--    the fill has not begun; upto, the last node it filled (by id); done, every entry has its seq and every derived term is there.
--    A new brain has nothing to fill: this file's last statement writes done (an upgrade's step leaves that to the fill).
ALTER TABLE public.search_idx ADD COLUMN seq bigint;
CREATE UNIQUE INDEX search_idx_seq ON public.search_idx (key, term, seq) INCLUDE (node) WHERE seq IS NOT NULL;
CREATE TABLE core_search_fill (upto uuid, done boolean NOT NULL);

-- 1. The upkeep: what the index must carry, as one definition; the difference, the count and the repair compare (key, term, seq, node).
--    The return shapes gain seq, so the two are made again; core_search_check reads the new diff as is. An entry the fill has not
--    reached yet differs from its definition (no seq, no derived terms), and the check counts it: until the fill is done the check
--    says how much is left. The repair rebuilds every entry, so after it the fill is done.
DROP FUNCTION core_search_diff();
DROP FUNCTION core_search_rebuilt();
CREATE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t.term, n.seq, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k, public.node n, unnest(public.core_index_terms(n.body)) t(term)
   WHERE n.id = k.node
$$;
CREATE OR REPLACE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.search_idx IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_search_rb;
  CREATE TEMP TABLE core_search_rb ON COMMIT DROP AS SELECT * FROM public.core_search_rebuilt();
  WITH x AS (DELETE FROM public.search_idx s WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_search_rb r
                                                      WHERE r.key = s.key AND r.term = s.term AND r.seq = s.seq AND r.node = s.node) RETURNING 1)
  SELECT count(*) INTO a FROM x;
  WITH y AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT r.key, r.term, r.seq, r.node FROM pg_temp.core_search_rb r
             ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*) INTO b FROM y;
  DELETE FROM public.core_search_fill;
  INSERT INTO public.core_search_fill (upto, done) VALUES (NULL, true);
  ANALYZE public.search_idx;
  RETURN a + b;
END$$;
CREATE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
#variable_conflict use_column
-- bounded: nothing is materialized, hashed or sorted whole (a production-size index is GBs; no temp files). extra: one pass over the
-- index in its stored order (a node's entries lie together), each entry looked up: its node and seq, its key's grant or `in`, its
-- term in the body (the body's terms worked out once per run of one node); missing: one pass over the key-node pairs (each pair
-- once: a grant of kind 2, else of kind 3, else `in`), each expected entry looked up by the index's key. The same answer as
-- "index EXCEPT core_search_rebuilt()" and its reverse.
DECLARE r record; last uuid; ts text[];
BEGIN
  FOR r IN SELECT i.key AS k, i.term AS t, i.seq AS q, i.node AS d, n.seq AS nq, n.body AS b
             FROM public.search_idx i LEFT JOIN public.node n ON n.id = i.node LOOP
    IF r.d IS DISTINCT FROM last THEN last := r.d; ts := CASE WHEN r.nq IS NULL THEN NULL ELSE public.core_index_terms(r.b) END; END IF;
    IF r.nq IS NULL OR r.q IS DISTINCT FROM r.nq OR NOT (r.t = ANY (ts))
       OR NOT (EXISTS (SELECT 1 FROM public.link a WHERE a.src = r.k AND a.dst = r.d AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.d AND c.kind = 5 AND c.anc = r.k)) THEN
      key := r.k; term := r.t; seq := r.q; node := r.d; what := 'extra'; RETURN NEXT;
    END IF;
  END LOOP;
  RETURN QUERY
  SELECT k.key, t.term, n.seq, k.node, 'missing'::text FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
      UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
      UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0);   -- one lookup per expected entry, as core_search_check (never one match over the whole index)
END$$;
-- core_search_check: the count of core_search_diff without listing it, in one pass over the key-node pairs and a count of the index.
-- Both sides are sets (the index is unique on key, term, node; each pair and each term is taken once), so with m expected entries
-- missing, |index EXCEPT expected| = |index| - (|expected| - m), and the diff counts |index| - |expected| + 2m. No temp files.
CREATE OR REPLACE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
  SELECT (SELECT count(*) FROM public.search_idx) - count(*) + 2 * count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s
           WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq))
    FROM (SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
          UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
          UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
$$;

-- 3. The writers, each as it stands today: search_body as 12 wrote it, search_grant, search_in_add and search_in_drop as 25 wrote them
--    (the same per-pair locks, in the same order, before the same FOR SHARE reads). What differs: seq in each entry, core_index_terms
--    in place of core_terms, and the columns named in each INSERT. An entry is still named by (key, term, node), so a writer finds an
--    entry the fill has not reached; one it adds while that node's old entries wait for the fill carries its seq at once.
CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o))
    ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
    -- step 93 (speed): the pair is already indexed when its '#all' entry is there. Every writer that adds '#all' (this one, search_in_add,
    -- the fill, the repair) adds all of the body's terms in the same statement, search_body keeps them current under every key, and the
    -- removals take all of them; so '#all' present means every term is present, and the INSERT below would add nothing.
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    -- one arbiter: an entry is named by (key, term, node); seq is its node's, one value of core_seq per node, so (key, term, seq)
    -- names only this node's entries
    INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
      ON CONFLICT (key, term, node) DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_index_terms(b)) AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  -- step 90 (speed): each node's terms once (MATERIALIZED, once per distinct node), not once per (node, collection) pair: the
  -- same entries (key, term, seq, node), the same FOR SHARE on the same nodes, the same locks first
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_index_terms(b.body) AS ts
                            FROM d, LATERAL (SELECT body, seq FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.anc, x.node, public.core_index_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x, public.node n
      WHERE n.id = x.node
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  RETURN NULL;
END$$;

-- 3b. The fill: the next `lim` nodes by id past upto, each under every key it has, get what the writers above give a node: its seq on
--     every word entry made before this step, and every term core_index_terms names that is missing (the derived terms). It first gets the
--     writers' per-pair locks in their order, then the bodies FOR SHARE (as search_in_drop does), and reads the keys again under them,
--     so a grant or `in` that goes meanwhile leaves no entry behind. One fill at a time (one more advisory lock, tried, never waited on).
--     Returns the entries it changed, 0 when another fill has the lock, NULL once done (nothing left; it writes done). A node made
--     after this step needs nothing (its writers gave every entry its seq); the fill passes over it all the same.
--     Who runs it: brain-api's change listener, the one with the leader lock (core/api/listen.py), a few batches every SCHEMA_S.
CREATE FUNCTION core_search_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE pos uuid; ns uuid[]; a bigint; b bigint;
BEGIN
  IF coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN RETURN NULL; END IF;
  IF NOT pg_try_advisory_xact_lock(20261205, 36) THEN RETURN 0; END IF;
  SELECT f.upto INTO pos FROM public.core_search_fill f;
  ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim);
  -- the fill yields to writers: each pair lock and each node lock only if free (a writer has one: answer 0 now, the leader
  -- calls again later), so a writer never queues behind a batch, and a batch never waits with locks a writer needs
  IF EXISTS (SELECT 1 FROM (SELECT DISTINCT (hashtext(k::text || ':' || y.id::text) & 255) AS b FROM unnest(ns) y(id),
                                   unnest(public.core_search_keys(y.id)) k ORDER BY 1) x
              WHERE NOT pg_try_advisory_xact_lock(20261122, x.b)) THEN RETURN 0; END IF;
  BEGIN
    PERFORM 1 FROM public.node n WHERE n.id = ANY (ns) ORDER BY n.id FOR SHARE NOWAIT;
  EXCEPTION WHEN lock_not_available THEN RETURN 0;
  END;
  DROP TABLE IF EXISTS pg_temp.core_search_fp;
  CREATE TEMP TABLE core_search_fp ON COMMIT DROP AS
    SELECT k AS key, n.id AS node, n.seq, n.body FROM public.node n, unnest(public.core_search_keys(n.id)) k WHERE n.id = ANY (ns);
  WITH u AS (UPDATE public.search_idx s SET seq = p.seq FROM pg_temp.core_search_fp p, unnest(public.core_terms(p.body)) t(term)
              WHERE s.key = p.key AND s.term = t.term AND s.node = p.node AND s.seq IS NULL RETURNING 1)
  SELECT count(*) INTO a FROM u;
  WITH i AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT p.key, t, p.seq, p.node FROM pg_temp.core_search_fp p,
                                                                          unnest(public.core_index_terms(p.body)) t
             ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*) INTO b FROM i;
  DROP TABLE pg_temp.core_search_fp;
  DELETE FROM public.core_search_fill;
  IF coalesce(cardinality(ns), 0) < lim THEN
    INSERT INTO public.core_search_fill (upto, done) VALUES (NULL, true);
    RETURN NULL;
  END IF;
  INSERT INTO public.core_search_fill (upto, done) VALUES (ns[cardinality(ns)], false);
  RETURN a + b;
END$$;
REVOKE ALL ON FUNCTION core_search_fill(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_search_fill(int) TO core_app;

-- 3c. While the fill runs (not done), find reads each key's candidates from what the index is built from, so they are the entries the
--     filled index has: a leading word, from that word's entries (every writer keeps every word entry, filled or not) with the
--     node's seq; a leading derived term, from the key's nodes (grants 2, 3 and `in`, as core_search_rebuilt) whose derived terms name
--     it. Every further term: a word by its entry, a derived term from the body. Slower than the index, never different.
CREATE FUNCTION core_find_gap(k uuid, t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.seq, n.id FROM public.node n
   WHERE n.id IN (SELECT s.node FROM public.search_idx s WHERE left(t1, 1) <> '#' AND s.key = k AND s.term = t1
                  UNION ALL SELECT a.dst FROM public.link a WHERE left(t1, 1) = '#' AND a.src = k AND a.kind BETWEEN 2 AND 3
                  UNION ALL SELECT c.node FROM public.closure c WHERE left(t1, 1) = '#' AND c.anc = k AND c.kind = 5)
     AND (left(t1, 1) <> '#' OR t1 = ANY (public.core_find_terms(n.body)))
     AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT CASE WHEN left(w.t, 1) = '#' THEN w.t = ANY (public.core_find_terms(n.body))
                       ELSE EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = k AND s2.term = w.t AND s2.node = n.id) END)
$$;
REVOKE ALL ON FUNCTION core_find_gap(uuid, text, text[]) FROM PUBLIC;

-- 4. core_find: the ids of one set, by seq. The set: nodes whose entries carry the leading term (the first word, else '#kind:<kind>',
--    else '#all') and every other named term under the same key; in the scope; that the caller may see (core_access); whose record
--    matches cond (core_when, predicate.v1). One call passes over at most `scan` entries per key, merged by seq, the first `scan` of
--    them (a number sets how much one read answers, never how much is seen); it answers what matched and, as a last line with id
--    NULL, the seq where it stopped, so the next call reads on past it. No last line: nothing is left. `ended` is taken and not read
--    yet: no node is ended until the end fact exists (it adds one line below). Scopes:
--      inside (a collection): the caller must see it, and then sees all in it at any depth (05); only nodes in it (closure kind 5)
--      held   (a group): the caller must be it or in it (core_groups); only nodes it has a live grant on, of kind hk (2, 3; NULL either)
--      neither: core_search's keys: the caller's side (itself, its groups, "all") and the collections that side has a live grant on
CREATE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[]; rs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO rid, rs FROM (
    SELECT c.x, c.s, c.i FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a, public.node v
     WHERE a.id = c.x AND v.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(v.body) IS NOT NULL THEN v.body::json END), cond, now()))
     ORDER BY c.i LIMIT lim) z;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

-- 5. core_find_sorted: the same set, every candidate read (no scan bound), in the order of `at` (f NULL) or of the record field f.
--    A field's values order as times when they are times (core_epoch: RFC 3339 with a zone, or an integer epoch as written), else as text
--    COLLATE "C"; present before absent; then seq. Past the cursor (ah: had a value, ae, av, aseq). More than `most` candidates
--    after the scope: SQLSTATE 54000, which the door answers 400 sort_ceiling, never a cut list.
CREATE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- the matches with their order key: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of the
  -- five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). One statement for both
  -- directions: up flips each key
  RETURN QUERY SELECT m.x, m.s, m.h, m.e, m.v FROM (
    SELECT c.x, c.s, o.h, o.e, o.v, o.e IS NOT NULL AS en, coalesce(o.e, 0) AS ec, coalesce(o.v, '') COLLATE "C" AS vc
      FROM unnest(cn, cs) c(x, s), public.core_access(cn) a, public.node n,
           LATERAL (SELECT CASE WHEN f IS NULL THEN true ELSE (public.b2_json(n.body) ->> f) IS NOT NULL END AS h,
                           CASE WHEN f IS NULL THEN extract(epoch FROM n.at) ELSE public.core_epoch(CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json -> f END) END AS e,
                           CASE WHEN f IS NOT NULL THEN public.b2_json(n.body) ->> f END AS v) o
     WHERE a.id = c.x AND n.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json END), cond, now()))) m
   WHERE ah IS NULL
      OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
      OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
   ORDER BY CASE WHEN up THEN NOT m.h ELSE m.h END DESC, CASE WHEN up THEN NOT m.en ELSE m.en END DESC,
            CASE WHEN up THEN -m.ec ELSE m.ec END DESC, CASE WHEN up THEN NULL ELSE m.vc END DESC, CASE WHEN up THEN m.vc END,
            CASE WHEN up THEN -m.s ELSE m.s END DESC
   LIMIT lim;
END$$;
REVOKE ALL ON FUNCTION core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
    core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
    core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int) TO core_app;

-- 6. core_search keeps its signature and answers find with words: newest by seq, at most 500, no cursor here (the door reads on
--    through core_find); a query with no word answers nothing, as 12 did. Its one caller, reads.search, moves to core_find; this body
--    serves code of step compat_min..35.
CREATE OR REPLACE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id FROM public.core_find(NULL, q, NULL, NULL, NULL, NULL, false, NULL, false,
                                    CASE WHEN cardinality(public.core_terms(q)) > 0 THEN least(greatest(coalesce(lim, 20), 0), 500) ELSE 0 END,
                                    2000) f WHERE f.id IS NOT NULL
$$;

-- a new brain starts with an empty index: nothing to fill (deploy/migrations/36.sql leaves this out: on an upgrade the fill writes it)
INSERT INTO core_search_fill (upto, done) VALUES (NULL, true);

-- ============================================================ core/sql/48-predicate.sql
-- core/sql/48-predicate.sql · predicate.v1 in SQL: core_when(ctx, w, t) answers what the worker's own evaluator (automations.py) answers on every case in
-- core/contracts/predicate.v1/golden (the core's 56_predicate.py runs both over them). ctx {"record": ...} as json, which keeps each number as
-- written; t is the clock for past, future and the windows. A path missing is SQL NULL; a present null is JSON null (exists is true), as
-- at_path's MISSING and None. A time is RFC 3339 with a zone, or an integer epoch written without exponent or fraction: 1e3 and 1000.0
-- are not times, as epoch() refuses the float json.loads gives for them (jsonb would write 1e3 as 1000, so the record is read as json).
-- A time has at most 6 fraction digits: one with more is no time here and in epoch() (datetime keeps 6, timestamptz rounds the
-- rest), and find's check refuses one in a where. Equality is jsonb's at any depth: true is never 1, false never 0.
SET ROLE core_owner;
CREATE FUNCTION core_epoch(x json) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN json_typeof(x) = 'number' AND (x #>> '{}') !~ '[.eE]' THEN (x #>> '{}')::numeric             -- an integer epoch, as written
    WHEN json_typeof(x) = 'string'
         AND (x #>> '{}') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
         AND substr(x #>> '{}', 18, 2) <> '60' AND pg_input_is_valid(x #>> '{}', 'timestamptz')
      THEN extract(epoch FROM (x #>> '{}')::timestamptz) END                                          -- RFC 3339 with a zone
$$;
CREATE FUNCTION core_cmp(o text, a jsonb, b jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN o = 'eq' THEN jsonb_typeof(a) = jsonb_typeof(b) AND a = b
    WHEN o = 'ne' THEN NOT (jsonb_typeof(a) = jsonb_typeof(b) AND a = b)
    WHEN o IN ('lt', 'le', 'gt', 'ge') THEN jsonb_typeof(a) = jsonb_typeof(b) AND CASE jsonb_typeof(a)
         WHEN 'number' THEN CASE o WHEN 'lt' THEN a::numeric < b::numeric WHEN 'le' THEN a::numeric <= b::numeric
                                   WHEN 'gt' THEN a::numeric > b::numeric ELSE a::numeric >= b::numeric END
         WHEN 'string' THEN CASE o WHEN 'lt' THEN (a #>> '{}') COLLATE "C" < (b #>> '{}') WHEN 'le' THEN (a #>> '{}') COLLATE "C" <= (b #>> '{}')
                                   WHEN 'gt' THEN (a #>> '{}') COLLATE "C" > (b #>> '{}') ELSE (a #>> '{}') COLLATE "C" >= (b #>> '{}') END
         ELSE false END
    WHEN o = 'in' THEN jsonb_typeof(b) = 'array' AND EXISTS (SELECT 1 FROM jsonb_array_elements(b) y WHERE jsonb_typeof(y) = jsonb_typeof(a) AND y = a)
    WHEN o = 'contains' THEN CASE jsonb_typeof(a)
         WHEN 'array' THEN EXISTS (SELECT 1 FROM jsonb_array_elements(a) y WHERE jsonb_typeof(y) = jsonb_typeof(b) AND y = b)
         WHEN 'string' THEN jsonb_typeof(b) = 'string' AND strpos(a #>> '{}', b #>> '{}') > 0 ELSE false END
    WHEN o = 'starts_with' THEN jsonb_typeof(a) = 'string' AND jsonb_typeof(b) = 'string' AND starts_with(a #>> '{}', b #>> '{}')
    ELSE false END
$$;
CREATE FUNCTION core_when(ctx json, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; i jsonb; r boolean; x json; o text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  FOR i IN SELECT jsonb_array_elements(w -> j) LOOP
    IF i ? 'all' OR i ? 'any' THEN r := public.core_when(ctx, i, t);
    ELSE
      x := ctx #> string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      e := CASE WHEN o IN ('past', 'future', 'past_within', 'future_within') AND x IS NOT NULL THEN public.core_epoch(x) END;
      r := CASE
        WHEN o = 'exists' THEN x IS NOT NULL
        WHEN o = 'missing' THEN x IS NULL
        WHEN x IS NULL THEN false
        WHEN o = 'past' THEN coalesce(e <= now_s, false)
        WHEN o = 'future' THEN coalesce(e > now_s, false)
        WHEN o = 'past_within' THEN coalesce(e <= now_s AND e >= now_s - (i ->> 'value')::numeric, false)
        WHEN o = 'future_within' THEN coalesce(e > now_s AND e <= now_s + (i ->> 'value')::numeric, false)
        ELSE public.core_cmp(o, x::jsonb, i -> 'value') END;
    END IF;
    IF j = 'all' AND NOT r THEN RETURN false; END IF;
    IF j = 'any' AND r THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;
REVOKE ALL ON FUNCTION core_epoch(json), core_cmp(text, jsonb, jsonb), core_when(json, jsonb, timestamptz) FROM PUBLIC;

-- ============================================================ core/sql/49-request.sql
-- core/sql/49-request.sql · schema step 37: a write applies once per request id (C3a), and a refusal can name an ended
-- grant (access B1). The receipt is a core record on the caller's node, {kind: receipt, request, ops: sha256 of what was sent,
-- answer}, kept once by fact_once (30-cause.sql) and read only by who may change that node (core_fact_change_only).
SET ROLE core_owner;

-- the caller's own receipt for this request id, {ops, answer}, or NULL; the probe is fact_once's own expression
CREATE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body - 'kind' - 'request' FROM public.fact f
   WHERE f.node = public.core_caller() AND f.by = public.core_caller() AND f.source = 'core' AND f.body->>'kind' = 'receipt'
     AND (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END) = rid
$$;
REVOKE ALL ON FUNCTION core_receipt_of(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_receipt_of(text) TO core_app;

-- the receipt, written last in the write's own transaction. Source core, so only this function writes one: it runs as core_rec, as
-- node_rec does (the hand-over below). A twin that committed first has the index entry: 23505 on fact_once rolls this whole write
-- back, and the API answers the twin's receipt.
CREATE FUNCTION core_receipt(rid text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF rid IS NULL OR rid !~ '^[A-Za-z0-9._:-]{8,128}$' OR ops IS NULL OR ops !~ '^[0-9a-f]{64}$' OR jsonb_typeof(answer) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'a receipt names a request id, the hash of what was sent and the answer' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.fact (node, body, source)
    VALUES (public.core_caller(), jsonb_build_object('kind', 'receipt', 'request', rid, 'ops', ops, 'answer', answer), 'core');
END$$;
REVOKE ALL ON FUNCTION core_receipt(text, text, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_receipt(text, text, jsonb) TO core_app;

-- when the caller's change on x ended, else NULL (access B1). Seen and not changed: the latest past end of a change grant from the
-- caller's side (itself, its groups, "all") on x or a collection x is in, or the latest removal of the caller's own member link to
-- a group that still has a live change grant there (link_rec's link.remove half on the caller's node, paired by lid with the
-- group's half, 07-record.sql). Not seen: only the caller's own see or change grants there whose end has passed, links link_see
-- already shows it (08-walls.sql, case b), so it says nothing a 404 hides.
CREATE FUNCTION core_grant_ended(x uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF x IS NULL OR public.core_may_change(x) THEN RETURN NULL; END IF;
  xs := ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5);
  IF NOT public.core_may_see(x) THEN
    RETURN (SELECT max(a.until) FROM public.link a WHERE a.dst = ANY (xs) AND a.kind IN (2, 3) AND a.src = me AND a.until <= now());
  END IF;
  RETURN GREATEST(
    (SELECT max(a.until) FROM public.link a
      WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
    (SELECT max(m.at) FROM public.fact m
      WHERE m.node = me AND m.source = 'core' AND m.body->>'op' = 'link.remove' AND m.body->>'side' = 'src' AND m.body->>'kind' = '1'
        AND EXISTS (SELECT 1 FROM public.link g, public.fact h
                     WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())
                       AND h.node = g.src AND h.source = 'core' AND h.body->>'op' = 'link.remove' AND h.body->>'side' = 'dst'
                       AND h.body->>'kind' = '1' AND h.body->>'lid' = m.body->>'lid')));
END$$;
REVOKE ALL ON FUNCTION core_grant_ended(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_grant_ended(uuid) TO core_app;

-- core_receipt runs as core_rec, not as the owner: the hand-over of 07-record.sql, for this one function
RESET ROLE;
BEGIN;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_receipt(text, text, jsonb) OWNER TO core_rec;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;

-- ============================================================ core/sql/50-locks.sql
-- core/sql/50-locks.sql · C3b: one order for the brain-wide locks. A `member` write locks 7001 and an `in` write 7005 (04-closure.sql),
-- a grant on a node with `in` contents locks 7005 shared (cgrant_keep), a landing 7110 (b2_land), each in the trigger of its write: after
-- locks on nodes and search buckets, in the order of the writes. Two writes with no node in common then waited on each other in a
-- circle (§ 2 C, § 2 D, § 6 D and § 8 C2 of the shake). A transaction that writes links calls core_kind_locks first: it locks them in
-- one order, ascending key, before any other lock. Each trigger keeps its own: a lock the transaction already has is taken again at once.
SET ROLE core_owner;

CREATE FUNCTION core_kind_locks(kinds smallint[], grants uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid;
BEGIN
  IF 1 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7001); END IF;
  IF 5 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7005);
  ELSE
    FOREACH g IN ARRAY coalesce(grants, '{}') LOOP           -- cgrant_keep's check, read the same way (a range: the index answers it)
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN g AND g AND m.kind = 5) THEN
        PERFORM pg_advisory_xact_lock_shared(7005); EXIT;
      END IF;
    END LOOP;
  END IF;
  IF 110 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;
GRANT EXECUTE ON FUNCTION core_kind_locks(smallint[], uuid[]) TO core_app;

-- ============================================================ core/sql/51-key-records.sql
-- core/sql/51-key-records.sql · keys across spaces (census line 3): the key string is kept on the create record (07-record.sql),
-- an alias and a key found again are core records, and one function says which node a key names for a caller. No table: the
-- records are facts, and two partial unique indexes on fact do the lookups. core_key_check runs in verify (28-verify.sql).
SET ROLE core_owner;
CREATE UNIQUE INDEX fact_key_alias_once ON fact ((coalesce(body->>'space', by::text)), (body->>'key'))
  WHERE source = 'core' AND body->>'op' = 'key.alias';                -- one (space, key) names one node by alias
CREATE UNIQUE INDEX fact_node_key_once ON fact (node) WHERE source = 'core' AND body->>'op' = 'node.key';   -- found again once
GRANT EXECUTE ON FUNCTION core_key_id_of(uuid, text), core_space_key_id(uuid, text) TO core_rec;   -- node_rec's stamp check

-- key in space (NULL: the caller's own) now names n. The caller is the space's owner or a member (core_in_group, as
-- core_node_space_key) and may change n. Refused while another node sits at the key's own id (from the end step on: one
-- with no end); a second alias of the same (space, key) is refused by fact_key_alias_once (23505).
CREATE FUNCTION core_key_alias(space uuid, key text, n uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); own boolean := space IS NULL OR space = me; k uuid;
BEGIN
  IF NOT own AND NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group names a key in its key space' USING ERRCODE = '42501';
  END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'an alias needs change on the node it names' USING ERRCODE = '42501'; END IF;
  k := CASE WHEN own THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF k <> n AND EXISTS (SELECT 1 FROM public.node x WHERE x.id = k) THEN
    RAISE EXCEPTION 'another node sits at this key' USING ERRCODE = '23505';
  END IF;
  PERFORM public.core_key_rec(n, 'key.alias', key, CASE WHEN own THEN NULL ELSE space END);
END$$;

-- the node key names for the caller in space s (own: s is an owner's own space): the alias first, then the key's own id; only a
-- node the caller may see (a hidden node and no node answer the same: NULL)
CREATE FUNCTION core_key_at(s uuid, key text, own boolean) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.x FROM (
    SELECT 1 AS o, (SELECT f.node FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = key
                      AND coalesce(f.body->>'space', f.by::text) = s::text AND (f.body ? 'space') <> own) AS x
    UNION ALL
    SELECT 2, CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END) c
  WHERE c.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.x) AND public.core_may_see(c.x)
  ORDER BY c.o LIMIT 1
$$;

-- the caller's own space, then each group it is in (closure kind 1, as core_search reads keys), then `last`. Two groups that name
-- different nodes: VX005 (the API's 409 key_ambiguous), and the caller uses the id.
CREATE FUNCTION core_key_find(key text, last uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); hit uuid := public.core_key_at(me, key, true); got uuid; g uuid;
BEGIN
  IF hit IS NOT NULL THEN RETURN hit; END IF;
  FOR g IN SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1 ORDER BY c.anc LOOP
    got := public.core_key_at(g, key, false);
    IF got IS NOT NULL AND hit IS NOT NULL AND got <> hit THEN
      RAISE EXCEPTION 'key_ambiguous: the key names different nodes in two of your groups' USING ERRCODE = 'VX005';
    END IF;
    hit := coalesce(hit, got);
  END LOOP;
  RETURN coalesce(hit, CASE WHEN last IS NOT NULL THEN public.core_key_at(last, key, true) END);
END$$;

-- the node key names for the caller in one space s, as a read names it (get_node's of or space): own, s is an owner's own space;
-- else a group's key space. In the caller's own space, the operator's and a group it is in, as core_key_find(key, last) walks
-- them: core_key_at, the alias first. In any other space only the key's own id, so an alias says nothing outside the spaces the
-- caller reads. Only a node the caller may see answers; a hidden node and no node answer the same: NULL.
CREATE FUNCTION core_key_find(key text, s uuid, own boolean) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF (own AND s IN (me, public.core_operator())) OR (NOT own AND public.core_in_group(me, s)) THEN RETURN public.core_key_at(s, key, own); END IF;
  k := CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END;
  RETURN CASE WHEN EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) AND public.core_may_see(k) THEN k END;
END$$;

-- a key made before keys were kept, presented again and proven by its hash: kept once, on a node the caller may see
CREATE FUNCTION core_key_learn(key text, space uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF space IS NOT NULL AND NOT public.core_in_group(me, space) THEN RETURN false; END IF;
  k := CASE WHEN space IS NULL THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) OR NOT public.core_may_see(k)
     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k AND f.source = 'core'
                  AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' = 'node.key')) THEN
    RETURN false;
  END IF;
  PERFORM public.core_key_rec(k, 'node.key', key, space);
  RETURN true;
END$$;

-- a node's key: its create record's, else its node.key record's; with no space, the owner is the record's by
CREATE FUNCTION core_node_key_of(n uuid, OUT key text, OUT space uuid, OUT own uuid) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'key', (f.body->>'space')::uuid, CASE WHEN f.body ? 'space' THEN NULL ELSE f.by END
  FROM public.fact f WHERE f.node = n AND f.source = 'core'
    AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' = 'node.key')
  ORDER BY f.id LIMIT 1
$$;

-- verify (28-verify.sql runs every core_*check): key records whose key does not derive their node's id, nodes with two key
-- records, and aliases whose key's own id is another node's. The end step adds "with no end" to the last count.
CREATE FUNCTION core_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS (
    SELECT f.node, f.body->>'op' AS op, CASE WHEN f.body ? 'space' THEN public.core_space_key_id((f.body->>'space')::uuid, f.body->>'key')
                                             ELSE public.core_key_id_of(f.by, f.body->>'key') END AS k
    FROM public.fact f
    WHERE f.source = 'core' AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' IN ('node.key', 'key.alias')))
  SELECT (SELECT count(*) FROM r WHERE r.op <> 'key.alias' AND r.k <> r.node)
       + (SELECT count(*) FROM (SELECT r.node FROM r WHERE r.op <> 'key.alias' GROUP BY r.node HAVING count(*) > 1) d)
       + (SELECT count(*) FROM r WHERE r.op = 'key.alias' AND r.k <> r.node AND EXISTS (SELECT 1 FROM public.node x WHERE x.id = r.k))
$$;

REVOKE ALL ON FUNCTION core_key_alias(uuid, text, uuid), core_key_at(uuid, text, boolean), core_key_find(text, uuid),
  core_key_find(text, uuid, boolean), core_key_learn(text, uuid), core_node_key_of(uuid), core_key_check() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_key_alias(uuid, text, uuid), core_key_find(text, uuid), core_key_find(text, uuid, boolean),
  core_key_learn(text, uuid) TO core_app;

-- ============================================================ core/sql/52-shape-warn.sql
-- core/sql/52-shape-warn.sql · schema step 40 · the warn record of a Kind/2 in warn mode (C14; b2_check and b2_link call b2_warn)
-- One record {op: 'shape.warn', setup, kind, what} on the node that missed, source 'core', written only when `what` differs
-- from the newest shape.warn for that setup on that node: a node edited a hundred times with one miss writes one record.
SET ROLE core_owner;

-- the record itself. core_rec writes it (fact_source_guard), so this only inserts, and only core_owner may call it
CREATE FUNCTION core_shape_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    VALUES (nid, jsonb_build_object('op', 'shape.warn', 'setup', setup, 'kind', k, 'what', to_jsonb(what)), 'core')
$$;

-- the newest warn is read here, as core_owner: core_rec may insert into fact, not read it (07-record.sql:47)
CREATE FUNCTION b2_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;
-- warns per setup and node, newest first: the read above, and whoever counts what a refuse would refuse
CREATE INDEX fact_shape_warn ON fact ((body->>'setup'), node, id) WHERE body->>'op' = 'shape.warn';
REVOKE EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]), b2_warn(uuid, uuid, text, text[]) FROM PUBLIC;
RESET ROLE;

-- core_shape_warn inserts `core` records, so core_rec owns it: the hand-over of 07-record.sql (L70-85), in its own block here
BEGIN;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_shape_warn(uuid, uuid, text, text[]) OWNER TO core_rec;
-- b2_warn runs as core_owner and calls it: its EXECUTE for core_owner is granted after the owner change, as core_rec (an owner change
-- moves the old owner's grants to the new owner)
SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;

-- ============================================================ core/sql/53-history.sql
-- core/sql/53-history.sql · schema step 41: an earlier body, read on purpose (C5a). Today an edit record keeps the body before it
-- whole (07-record node_rec: prev). From C5b on it keeps the one stretch of old text the new text replaced (span {at, cut, old}) and
-- the old body's sha256 (hash), and a kind may keep no old text at all. core_body_at rebuilds the body at a revision from the current
-- one, newest record first, and answers no text rather than a wrong one. Positions count characters, never bytes.
SET ROLE core_owner;

-- the longest common head and tail of two texts, by halving (left() and right() compare bytes): old is what lies between them in o
CREATE FUNCTION core_span(o text, n text, OUT at int, OUT cut int, OUT old text) LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE lo int := 0; hi int := least(length(o), length(n)); m int; t int := 0; th int;
BEGIN
  WHILE lo < hi LOOP m := (lo + hi + 1) / 2; IF left(o, m) = left(n, m) THEN lo := m; ELSE hi := m - 1; END IF; END LOOP;
  th := least(length(o), length(n)) - lo;                                -- the tail never overlaps the head
  WHILE t < th LOOP m := (t + th + 1) / 2; IF right(o, m) = right(n, m) THEN t := m; ELSE th := m - 1; END IF; END LOOP;
  at := lo; cut := length(n) - lo - t; old := substr(o, lo + 1, length(o) - lo - t);
END$$;
REVOKE ALL ON FUNCTION core_span(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_span(text, text) TO core_rec;             -- for node_rec (C5b), which runs as core_rec

-- one edit record undone: the body before it, from the body after it. A record written before C5b keeps that body whole (prev); a
-- later one keeps the replaced span. A record with neither answers NULL.
CREATE FUNCTION core_undo(t text, e jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN e ? 'prev' THEN e->>'prev'
              WHEN e ? 'span' THEN overlay(t PLACING e->'span'->>'old' FROM (e->'span'->>'at')::int + 1 FOR (e->'span'->>'cut')::int) END
$$;
REVOKE ALL ON FUNCTION core_undo(text, jsonb) FROM PUBLIC;

-- the body at revision r and its sha256, for a caller who may change the node: the records' own audience (a core record is read
-- with change, never with see: core_fact_change_only). No answer: no such node, r outside 1..current, or the caller may not change
-- it. b NULL: the records keep no text for r (a record on the way keeps none, fails its hash, or is gone); h then names r when the
-- record that left r carries its hash. An older record (prev) keeps its body whole, so it answers alone, whatever lies above it.
CREATE FUNCTION core_body_at(x uuid, r int) RETURNS TABLE (b text, h text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE cur int; t text; e jsonb; k int; want int; ok boolean := true; hk text;
BEGIN
  SELECT n.body, n.rev INTO t, cur FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR r IS NULL OR r < 1 OR r > cur OR NOT public.core_may_change(x) THEN RETURN; END IF;
  want := cur;                                                           -- the revision the next record must leave
  FOR e IN SELECT f.body FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.edit'
             AND (f.body->>'rev')::int > r ORDER BY f.id DESC LOOP
    k := (e->>'rev')::int;
    IF k = r + 1 AND e ? 'prev' THEN
      b := e->>'prev'; h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN;
    END IF;
    IF ok THEN
      IF k <> want THEN ok := false;                                     -- a record gone: no undo past it
      ELSE
        t := public.core_undo(t, e); want := want - 1;
        IF t IS NULL OR (e ? 'hash' AND encode(sha256(convert_to(t, 'UTF8')), 'hex') IS DISTINCT FROM e->>'hash') THEN ok := false; END IF;
      END IF;
    END IF;
    IF k = r + 1 THEN hk := e->>'hash'; EXIT; END IF;
  END LOOP;
  IF ok AND want = r THEN b := t; h := encode(sha256(convert_to(t, 'UTF8')), 'hex'); ELSE b := NULL; h := hk; END IF;
  RETURN NEXT;
END$$;
REVOKE ALL ON FUNCTION core_body_at(uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_body_at(uuid, int) TO core_app;

-- ============================================================ core/sql/54-worker-id.sql
-- core/sql/54-worker-id.sql · schema step 42 (W3): the worker's own identity. One definition, as the operator has one (25-authority.sql
-- L6-L13): the identity at the operator's seed key core:worker, its own creator (core_node_self). It writes the worker's records and
-- nothing else. brain-api turns away a signed statement naming it (server.py caller()), so only its own worker can act as it.
-- Step 42 writes no data (nodata): the identity, its core_worker_id entry and its three grants are made by core_worker_ensure(),
-- which brain-api calls at start (listen.py, worker.py on()); a new brain gets them from bootstrap.sql. Until then core_worker()
-- is NULL and core_worker_record keeps the step-25 condition (the operator), so code from step 41 on runs on step 42 unchanged.
SET ROLE core_owner;

CREATE TABLE core_worker_id (id uuid NOT NULL UNIQUE);

-- what core_worker_id must be, from the seed key alone: the operator's node at key core:worker (core_key_id, 23-own-ids.sql, with the
-- operator as the caller), when that node is an identity (25-authority.sql L16-L19). The caller is put back as it was found.
CREATE FUNCTION core_worker_rebuilt() RETURNS TABLE (id uuid) LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); k uuid;
BEGIN
  IF op IS NULL THEN RETURN; END IF;
  PERFORM set_config('core.caller', op::text, true);
  k := public.core_key_id('core:worker');
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN QUERY SELECT k WHERE EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = k);
END$$;
CREATE FUNCTION core_worker_diff() RETURNS TABLE (id uuid, what text) LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, 'missing' FROM public.core_worker_rebuilt() r WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_id w WHERE w.id = r.id)
  UNION ALL
  SELECT w.id, 'extra' FROM public.core_worker_id w WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt() r WHERE r.id = w.id)
$$;
-- verify (28-verify.sql runs every core_*check): core_worker_id is the seed key's identity, and the identity is a member of nothing
-- and in nothing (in the operator's group it would vouch as the operator: server.py L1025-L1036). Since step 54 a brain may have no
-- worker identity yet: bootstrap makes no worker identity, and the worker makes its own at its first start (core_worker_ensure).
CREATE FUNCTION core_worker_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_worker_diff())
       + (SELECT count(*) FROM public.link l, public.core_worker_id w WHERE l.src = w.id AND l.kind IN (1, 5))
$$;
-- the repair, and the one writer of core_worker_id: bootstrap.sql, core_worker_ensure and the stands call it. Returns what it changed.
CREATE FUNCTION core_worker_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  LOCK TABLE public.core_worker_id IN EXCLUSIVE MODE;
  WITH d AS (DELETE FROM public.core_worker_id w WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt() r WHERE r.id = w.id) RETURNING 1),
       a AS (INSERT INTO public.core_worker_id (id) SELECT r.id FROM public.core_worker_rebuilt() r ON CONFLICT DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM d) + (SELECT count(*) FROM a)
$$;

CREATE FUNCTION core_worker() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT id FROM public.core_worker_id LIMIT 1
$$;
-- replaces 25-authority.sql L193-L201 in place: worker records are written by the worker's identity alone, never by the operator; on a
-- brain whose identity is not made yet (step 42 before core_worker_ensure ran) the step-25 condition stands: the operator writes them.
-- Step 71 (13 Dec 2026): the worker also writes its records on an Automation filed `in` (kind 5) a live Setup, landed on "all" and
-- not ended (worker.py setups(), live_ids()): it runs such an automation, but its change right comes from worker:automations only,
-- so a Setup-only automation's run fact was refused. Facts with source worker only; no right on the node is given
CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst AND d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                              WHERE l.src = item AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
-- the worker's identity where it is missing (step 42 writes no data): the node at the operator's key core:worker, made by itself, its
-- core_worker_id entry (core_worker_repair), and, when the node is made here, change on worker:queue, worker:stops and worker:automations
-- by the operator, their creator (a seed of these on a new brain names core:worker itself). No argument and no caller input: any
-- core_app session may call it, and a second call writes nothing. True when it made anything. The caller is put back as it was found.
CREATE FUNCTION core_worker_ensure() RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); wk uuid; made boolean := false;
BEGIN
  IF op IS NULL THEN RETURN false; END IF;
  LOCK TABLE public.core_worker_id IN EXCLUSIVE MODE;
  wk := public.core_key_id_of(op, 'core:worker');
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = wk) THEN
    PERFORM set_config('core.caller', wk::text, true);
    PERFORM public.core_node_self('{"kind":"Identity","name":"Worker"}');
    PERFORM set_config('core.caller', op::text, true);
    INSERT INTO public.link (src, dst, kind)
      SELECT wk, n.id, 3 FROM public.node n
       WHERE n.id IN (public.core_key_id_of(op, 'worker:queue'), public.core_key_id_of(op, 'worker:stops'), public.core_key_id_of(op, 'worker:automations'));
    made := true;
  END IF;
  PERFORM set_config('core.caller', op::text, true);
  IF public.core_worker_repair() > 0 THEN made := true; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN made;
END$$;
REVOKE EXECUTE ON FUNCTION core_worker(), core_worker_ensure() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_worker(), core_worker_ensure() TO core_app;

-- ============================================================ core/sql/55-end.sql
-- core/sql/55-end.sql · schema step 43 (C6): the end is a fact (C2) and the lapse record (F17). core_end writes node.end (source core)
-- through core_end_rec, which runs as core_rec: only core_rec writes source core (07-record.sql:10-17). node_end is derived from those
-- facts, kept by trigger, rebuildable; lists filter on it inside SQL (core_ended_at). Access is unchanged: an ended node is read and
-- changed exactly as before. The clock (core_lapse_due, run by the worker) writes a lapse record for each grant past its end time.
SET ROLE core_owner;

CREATE TABLE node_end (
  node    uuid PRIMARY KEY,                                     -- no key into node: core_erase_self drops an erased node's entry
  fact    bigint NOT NULL,                                      -- the node.end fact
  reason  text NOT NULL,                                        -- one word: person | owner | source | ...
  because bigint,                                               -- the end that caused this one (C3's cascade), else NULL
  at      timestamptz NOT NULL, seq bigint NOT NULL, by uuid NOT NULL);
CREATE INDEX node_end_because ON node_end (because) WHERE because IS NOT NULL;   -- step 5: what an end took down
-- core_app reads it under a wall: an entry shows only when the caller may see its node (the node table's own wall decides)
ALTER TABLE node_end ENABLE ROW LEVEL SECURITY; ALTER TABLE node_end FORCE ROW LEVEL SECURITY;
CREATE POLICY node_end_see ON node_end FOR SELECT USING (EXISTS (SELECT 1 FROM public.node v WHERE v.id = node_end.node));
GRANT SELECT ON node_end TO core_app;

-- the record writer: builds only node.end / node.unend bodies; executable by core_owner only; owned by core_rec (dance below)
CREATE FUNCTION core_end_rec(n uuid, op text, b jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF op NOT IN ('node.end', 'node.unend') THEN RAISE EXCEPTION 'not an end record' USING ERRCODE = '22023'; END IF;
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (07-record.sql:47-48)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', op) || b, 'core');
  RETURN r;
END$$;

-- core_end(n, reason): a caller who may change n writes its end. Already ended: nothing written, NULL. "all" and a person's own node
-- (core_identity) are never ended here: erase is their door.
CREATE FUNCTION core_end(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an end names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not end node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  IF n = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = n) THEN
    RAISE EXCEPTION 'a person''s own node and «all» are not ended: erase is their door' USING ERRCODE = '42501';
  END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  -- (C4's step adds here: a held node is refused, naming the node that keeps it)
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', NULL));
END$$;
REVOKE ALL ON FUNCTION core_end(uuid, text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_end(uuid, text) TO core_app;

-- core_unend(n, reason): a caller who may change n brings it back (C10). Not ended: nothing written, NULL. The fact goes through
-- core_end_rec; node_end_keep deletes its node_end entry, and node_end_back queues what n owns for the cascade's revive.
CREATE FUNCTION core_unend(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE e public.node_end;
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an undo names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not bring back node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  SELECT * INTO e FROM public.node_end WHERE node = n;
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.unend', jsonb_build_object('reason', reason, 'undoes', e.fact, 'because', NULL));
END$$;
REVOKE ALL ON FUNCTION core_unend(uuid, text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_unend(uuid, text) TO core_app;

-- core_ended_at(n): when n was ended, or NULL when it has no end (C6's "is ended" function, C2a decision 6). SECURITY INVOKER, so
-- node_end's wall applies: a caller who may not see the end reads NULL.
CREATE FUNCTION core_ended_at(n uuid) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT e.at FROM public.node_end e WHERE e.node = n
$$;
REVOKE ALL ON FUNCTION core_ended_at(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_ended_at(uuid) TO core_app;

CREATE FUNCTION node_end_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.node_end WHERE node = OLD.node AND fact = OLD.id; RETURN NULL; END IF;   -- erase deletes facts
  IF NEW.body->>'op' = 'node.unend' THEN                                 -- C10: the end it undoes leaves node_end
    DELETE FROM public.node_end WHERE node = NEW.node AND fact = (NEW.body->>'undoes')::bigint;
    RETURN NULL;
  END IF;
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_node_end_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend')) EXECUTE FUNCTION node_end_keep();
CREATE TRIGGER fact_node_end_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body->>'op' = 'node.end') EXECUTE FUNCTION node_end_keep();

-- C10 (decision 35): entries that leave node_end (an undo, an erase) queue the nodes each one owned (kind 6) in core_carry; the
-- cascade (57-link-life.sql) brings back each one ended for reason owner, and so on down the owner links
CREATE FUNCTION node_end_back() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT DISTINCT l.src FROM gone g, public.link l WHERE l.dst = g.node AND l.kind = 6
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_back AFTER DELETE ON node_end REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_end_back();
-- upkeep like cgrant's (11-cgrant.sql:63-86): core_node_end_rebuilt / _diff / _check / _repair. rebuilt = each node's node.end fact
-- that no node.unend names in `undoes` (step 5), or, once that fact is gone, the hole mark or receipt that replaced it, with the
-- end's own `at` (decision 39). deploy/bin/verify runs every core_*_check, so verify runs this one too.
CREATE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- C10: an undone end is no end
   ORDER BY f.node, f.id
$$;
CREATE FUNCTION core_node_end_diff() RETURNS TABLE (node uuid, fact bigint, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_node_end_rebuilt()),
       s AS MATERIALIZED (SELECT e.node, e.fact, e.reason, e.because, e.at, e.seq, e."by" FROM public.node_end e)
  SELECT x.node, x.fact, 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
  UNION ALL SELECT y.node, y.fact, 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y
$$;
CREATE FUNCTION core_node_end_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_node_end_diff() $$;
CREATE FUNCTION core_node_end_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.node_end IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_node_end_rb;
  CREATE TEMP TABLE core_node_end_rb ON COMMIT DROP AS SELECT * FROM public.core_node_end_rebuilt();
  DELETE FROM public.node_end e WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_node_end_rb r WHERE r.node = e.node AND r.fact = e.fact
     AND r.reason = e.reason AND r.because IS NOT DISTINCT FROM e.because AND r.at = e.at AND r.seq = e.seq AND r."by" = e."by");
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.node_end SELECT * FROM pg_temp.core_node_end_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.node_end;
  RETURN a + b;
END$$;

-- ---- grants past their end time: the clock's lapse record (F17). No link_lapsed table (decision 14): the clock's watermark on
-- core:lapse says how far it has written.
CREATE INDEX link_grant_until ON link_grant (until) WHERE until IS NOT NULL;
CREATE FUNCTION core_lapse_rec(s uuid, d uuid, k smallint, u timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true);
BEGIN   -- the same two half-facts link_rec writes (07-record.sql:40-42), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$$;
-- core_lapse_due(lim): at most lim lapses written, oldest end first; next_due = the soonest end still ahead. The worker only (W3).
CREATE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to (19-fact-tx.sql)
        m_until timestamptz; m_tx xid8;                  -- the last mark on k (decision 14); none yet: every past end is read
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- Review 36: one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
    FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  w_until := m_until;
  -- decision 14: an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END))
              AND NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid')))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- decision 14: the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  lapsed := n; next_due := (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()); RETURN NEXT;
END$$;
REVOKE ALL ON FUNCTION core_lapse_due(int) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_lapse_due(int) TO core_app;

-- core_lapse_seen(n, b): a clock lapse half (link_rec's link.until with lapsed true, written by core_lapse_rec) that its holder may
-- read, though a core record is change-only (access coverage G6; R8: an outcome at each end). The src half is on the holder's node:
-- the holder reads it, and each member of a holder group (core_groups()), even where it may not see that node (an automation's
-- identity does not see its own). The dst half is on the granted node: whoever had the grant reads it while the grant's link is
-- kept (C8 removes it after remove_after_hours). A half names no other end (07-record.sql), so the dst half is tied to its holder by
-- its lid: the holder's src half carries the same lid. "all"'s has none (N1), so it matches nobody. The owner's: called inside
-- core_stream, never by core_app.
CREATE FUNCTION core_lapse_seen(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(b->>'op' = 'link.until' AND (b->>'lapsed')::boolean AND CASE b->>'side'
    WHEN 'src' THEN n = ANY (public.core_groups())
                    AND n <> '00000000-0000-0000-0000-000000000001'::uuid                         -- N1: never a half on "all"'s node
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = (b->>'kind')::smallint
                               AND l.until = (b->>'until')::timestamptz AND l.src = ANY (public.core_groups())
                               AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid   -- N1: "all"'s lapsed grant, its node-side half stays change-only
                               AND EXISTS (SELECT 1 FROM public.fact y WHERE y.node = l.src AND y.source = 'core'   -- the grant's own lapse:
                                             AND y.body @> jsonb_build_object('side', 'src', 'lid', b->'lid')))      -- its src half, same lid
    ELSE false END, false)
$$;
REVOKE ALL ON FUNCTION core_lapse_seen(uuid, jsonb) FROM PUBLIC;

-- core_stream, re-made (step 31's body, two lines changed for G6): a holder's lapse half passes though it is a core record
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls   -- G6
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- G6: a holder's lapse half
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- Step 64 (70-order-index.sql): when a kind is named, no words are, its index is filled (order_fill done) and the where's top-level all bounds a field the kind's Type lists in
-- list_orders, both bodies below take their candidates from order_idx's range on it (core_order_field, core_order_cands); the filters are unchanged.
-- Step 63 (69-find-facts.sql): a where may read record.facts.<kind>.<field>, the newest fact of that kind the caller may read (its body,
-- with `at` its write time); both bodies below hand core_when_rec the record with those facts (core_rec_facts), only when the where names one.
-- core_find and core_find_sorted, re-made here (CREATE OR REPLACE, the same signatures and grants): 47-find.sql's bodies byte for byte,
-- each with one more match line, which C2a reserved (C2a decision 6): an ended node (core_ended_at) only when `ended` is true.
-- core_find_sorted is re-bodied again (schema step: sorted find speed): the same answers, the order keys from one read of each
-- record and the filters only on the sorted candidates from the front (its own comment says how).
-- core_when_rec(r, b, w, t): core_when(json_build_object('record', <b as json, or null>), w, t) with the record given already parsed: r is
-- b2_json(b). The same answers. core_when reads the record's whole
-- text again for every condition (json #>); here each condition is one lookup in r. A number under a time test is read from the text, as
-- core_epoch needs it as written (jsonb writes 1e3 as 1000). `in` for a string, number, true, false or null is jsonb's own @>, the
-- same equality core_cmp reads item by item. A record with one key twice is read as jsonb and the worker read it (the last).
CREATE FUNCTION core_when_rec(r jsonb, b text, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; a jsonb; i jsonb; y boolean; x jsonb; k text[]; o text; v text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  a := w -> j;
  FOR n IN 0 .. coalesce(jsonb_array_length(a), 0) - 1 LOOP
    i := a -> n;
    IF i ? 'all' OR i ? 'any' THEN y := public.core_when_rec(r, b, i, t);
    ELSE
      k := string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      x := CASE WHEN k[1] = 'record' THEN CASE WHEN cardinality(k) = 1 THEN coalesce(r, 'null'::jsonb) ELSE r #> k[2:] END END;
      IF o = 'exists' THEN y := x IS NOT NULL;
      ELSIF o = 'missing' THEN y := x IS NULL;
      ELSIF x IS NULL THEN y := false;
      ELSIF o IN ('past', 'future', 'past_within', 'future_within') THEN
        v := x #>> '{}';
        e := CASE jsonb_typeof(x) WHEN 'string' THEN                          -- core_epoch's own check, written out: keep the two the same
               CASE WHEN v ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                     AND substr(v, 18, 2) <> '60' AND pg_input_is_valid(v, 'timestamptz') THEN extract(epoch FROM v::timestamptz) END
             WHEN 'number' THEN public.core_epoch(b::json #> k[2:]) END;
        y := coalesce(CASE o WHEN 'past' THEN e <= now_s WHEN 'future' THEN e > now_s
                             WHEN 'past_within' THEN e <= now_s AND e >= now_s - (i ->> 'value')::numeric
                             ELSE e > now_s AND e <= now_s + (i ->> 'value')::numeric END, false);
      ELSIF o = 'in' AND jsonb_typeof(i -> 'value') = 'array' AND jsonb_typeof(x) NOT IN ('array', 'object') THEN y := (i -> 'value') @> x;
      ELSE y := public.core_cmp(o, x, i -> 'value'); END IF;
    END IF;
    IF j = 'all' AND NOT y THEN RETURN false; END IF;
    IF j = 'any' AND y THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;
REVOKE ALL ON FUNCTION core_when_rec(jsonb, text, jsonb, timestamptz) FROM PUBLIC;

-- step 88: the fact kind a where needs on every record it matches: an "exists" on record.facts.<kind>[.<field>] among the conditions
-- of its top-level "all". Such a record holds a fact of that kind (core_rec_facts reads the newest one the caller may read; with none,
-- the path is missing), so a record without any fact of it is no match and need not be judged. NULL when there is none.
CREATE OR REPLACE FUNCTION core_where_needs_fact(w jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT min(split_part(e ->> 'path', '.', 3))
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w) = 'object' AND jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' ELSE '[]'::jsonb END) e
   WHERE jsonb_typeof(e) = 'object' AND NOT (e ? 'all' OR e ? 'any') AND e ->> 'op' = 'exists' AND e ->> 'path' LIKE 'record.facts.%'
     AND split_part(e ->> 'path', '.', 3) <> ''
$$;
REVOKE ALL ON FUNCTION core_where_needs_fact(jsonb) FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        fx text := public.core_where_needs_fact(cond);   -- step 88: a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 91: its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- step 92: few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (step 60: before,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res), k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  IF tm THEN PERFORM public.core_timing_add('core_find.filter', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters, the ended line among them; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim.
-- Step 59 (sorted find speed): the same answers, in two passes. (1) Every candidate's order key from ONE parse of its record (two
-- only when a record of the set starts with { and is no jsonb). (2) From the front of the order (a bounded sort of the keys), the
-- filters (core_access, inside, held, ended, cond) on a block at a time (2 x lim, at least 32, doubling) until lim match: each
-- filter judges one candidate on its own, so the first lim that pass are the ones the one-statement body answered. Before: every
-- candidate was judged and its record parsed ~5 times.
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        wx uuid[]; we numeric[]; wq bigint[]; wn int; wcap int; ce numeric[];   -- step 104: the walk by last write, through node_head_kind_at (kind, at, seq)
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- step 104: ordered by last write (f NULL), of a kind, with no words and no field range, past no cursor or a last-write one: the
  -- nodes' heads walked in that order (node_head_kind_at: kind, at, then seq, the sort's own key; a head's at and seq are its node's,
  -- written with it), at most 20 x lim of them past the cursor; those with an
  -- entry of the kind's term under a key the caller reads by (the same ks, t1 and more, each judged under its own key, one per node)
  -- are the candidates in the sort's order; then the same filters, the first lim. Answered when lim match or the walk reached the
  -- end of the nodes; else the whole set is sorted as before. A node's entries carry its seq (47-find.sql), so the order is the same.
  IF f IS NULL AND words IS NULL AND kind IS NOT NULL AND ofld IS NULL
     AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
     AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
     AND EXISTS (SELECT 1 FROM public.core_setting hs WHERE hs.key = 'node_head_filled') THEN   -- every node has its head (the fill's
    wcap := 20 * lim;                                                   -- setting, written by core_owner only after its read-back)
    IF up THEN
      SELECT array_agg(w.id ORDER BY w.at, w.seq), array_agg(extract(epoch FROM w.at) ORDER BY w.at, w.seq), array_agg(w.seq ORDER BY w.at, w.seq),
             count(*) INTO wx, we, wq, wn FROM (
        SELECT h.node AS id, h.seq, h.at FROM public.node_head h
         WHERE h.kind = core_find_sorted.kind
           AND (ae IS NULL OR (h.at >= to_timestamp(ae::float8) - interval '1 millisecond' AND (extract(epoch FROM h.at), h.seq) > (ae, aseq)))
         ORDER BY h.at, h.seq LIMIT wcap + 1) w;
    ELSE
      SELECT array_agg(w.id ORDER BY w.at DESC, w.seq DESC), array_agg(extract(epoch FROM w.at) ORDER BY w.at DESC, w.seq DESC),
             array_agg(w.seq ORDER BY w.at DESC, w.seq DESC), count(*) INTO wx, we, wq, wn FROM (
        SELECT h.node AS id, h.seq, h.at FROM public.node_head h
         WHERE h.kind = core_find_sorted.kind
           AND (ae IS NULL OR (h.at <= to_timestamp(ae::float8) + interval '1 millisecond' AND (extract(epoch FROM h.at), h.seq) < (ae, aseq)))
         ORDER BY h.at DESC, h.seq DESC LIMIT wcap + 1) w;
    END IF;
    -- a block of the walked nodes at a time (2 x lim, at least 32, doubling): their entries, then the filters, until lim match
    IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
    blk := greatest(2 * lim, 32); sx := '{}'; ss := '{}'; se := '{}';
    WHILE p <= coalesce(wn, 0) AND cardinality(sx) < lim LOOP
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.q ORDER BY c.i), array_agg(c.e ORDER BY c.i) INTO cn, cs, ce FROM (
        -- visible to the caller as the sort's candidates are: an entry (key, t1, node) under one of its keys (one probe of the key's
        -- index each), or the node queued under one of them with t1 among its terms (core_find_queued, step 98); no more terms here
        SELECT c.x, c.e, c.i, CASE WHEN EXISTS (SELECT 1 FROM unnest(ks) kq(id) JOIN public.search_idx s
                                                  ON s.key = kq.id AND s.term = t1 AND s.node = c.x WHERE s.seq IS NOT NULL)
                                     OR EXISTS (SELECT 1 FROM public.search_pending sp JOIN public.node qn ON qn.id = sp.node
                                                 WHERE sp.node = c.x AND sp.key = ANY (ks) AND t1 = ANY (public.core_index_terms(qn.body)))
                                   THEN c.s END AS q
          FROM unnest(wx[p:p + blk - 1], we[p:p + blk - 1], wq[p:p + blk - 1]) WITH ORDINALITY c(x, e, s, i)) c
       WHERE c.q IS NOT NULL;
      IF cn IS NOT NULL THEN
        hit := ARRAY(
          SELECT c.i FROM unnest(cn) WITH ORDINALITY c(x, i), public.core_access(cn) a, public.node nd
           WHERE a.id = c.x AND nd.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR public.core_ended_at(c.x) IS NULL)
             AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
           ORDER BY c.i LIMIT lim - cardinality(sx));
        sx := sx || ARRAY(SELECT cn[j] FROM unnest(hit) j); ss := ss || ARRAY(SELECT cs[j] FROM unnest(hit) j);
        se := se || ARRAY(SELECT ce[j] FROM unnest(hit) j);
      END IF;
      p := p + blk; blk := 2 * blk;
    END LOOP;
    IF cardinality(sx) >= lim OR coalesce(wn, 0) <= wcap THEN
      RETURN QUERY SELECT u.x, u.s, true, u.e, NULL::text FROM unnest(sx, ss, se) WITH ORDINALITY u(x, s, e, o) ORDER BY u.o;
      RETURN;
    END IF;
    cn := NULL; cs := NULL; hit := NULL; res := NULL; sx := NULL; ss := NULL; se := NULL; p := 1;
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- (0) few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first, as
  -- the step-54 body's did, and only what the caller may see is read on; else (2) judges block by block. The answer is the same
  -- either way, core_access judges each id on its own.
  IF cardinality(cn) > 256 THEN
    stp := cardinality(cn) / 64;
    IF (SELECT count(*) FROM public.core_access(ARRAY(SELECT c.x FROM unnest(cn) WITH ORDINALITY c(x, i) WHERE c.i % stp = 0))) < 16 THEN
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.s ORDER BY c.i) INTO cn, cs
        FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a WHERE a.id = c.x;
      IF cn IS NULL THEN RETURN; END IF;
    END IF;
  END IF;
  -- (1) the order key of every candidate: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of
  -- the five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). j is the value at f,
  -- read from ONE parse of the record: h = j ->> is not NULL; v = j's text as ->> gives it (jt); e = core_epoch of the value as the
  -- json text has it. A string is the same string either way, so its epoch is core_epoch's own check and conversion written out
  -- here (a SQL function that calls a STABLE one is not inlined, and a call costs more than the check; keep the two the same):
  -- core_epoch's pattern is matched by mapping every digit to 9 and comparing with its 21 forms (7 fractions x Z, +hh:mm, -hh:mm),
  -- the same strings at a fraction of a regex's cost. A number is read from the json text with core_epoch itself (jsonb would write
  -- 1e3 as 1000); anything else has no epoch. The record is read as b2_json reads it: text whose first character after spaces is {
  -- and that is jsonb. The first try casts it straight (one parse); if any record of the set passes the { check and is no jsonb, the
  -- cast fails and the statement runs again with b2_json itself on each record, so the keys are b2_json's either way. The { check
  -- reads the first 64 characters only (the whole text only when those are all spaces). Each level is OFFSET 0: every value worked
  -- out once, and only for the candidates. The keys are kept as they come; (2) orders them
  LOOP
    BEGIN
      SELECT array_agg(m.x), array_agg(m.s), array_agg(m.h), array_agg(m.e), array_agg(m.v)   -- one aggregate: the same order in each
        INTO sx, ss, sh, se, sv FROM (
          SELECT k.x, k.s, k.h, k.e, k.v, k.e IS NOT NULL AS en, coalesce(k.e, 0) AS ec, coalesce(k.v, '') COLLATE "C" AS vc FROM (
            SELECT b.x, b.s, CASE WHEN f IS NULL THEN true ELSE b.jt IS NOT NULL END AS h,
                   CASE WHEN f IS NULL THEN extract(epoch FROM b.at)
                        WHEN b.jk = 'string'
                         AND translate(b.jt, '0123456789', '9999999999') IN (
                               '9999-99-99T99:99:99Z', '9999-99-99T99:99:99.9Z', '9999-99-99T99:99:99.99Z', '9999-99-99T99:99:99.999Z',
                               '9999-99-99T99:99:99.9999Z', '9999-99-99T99:99:99.99999Z', '9999-99-99T99:99:99.999999Z',
                               '9999-99-99T99:99:99+99:99', '9999-99-99T99:99:99.9+99:99', '9999-99-99T99:99:99.99+99:99',
                               '9999-99-99T99:99:99.999+99:99', '9999-99-99T99:99:99.9999+99:99', '9999-99-99T99:99:99.99999+99:99',
                               '9999-99-99T99:99:99.999999+99:99',
                               '9999-99-99T99:99:99-99:99', '9999-99-99T99:99:99.9-99:99', '9999-99-99T99:99:99.99-99:99',
                               '9999-99-99T99:99:99.999-99:99', '9999-99-99T99:99:99.9999-99:99', '9999-99-99T99:99:99.99999-99:99',
                               '9999-99-99T99:99:99.999999-99:99')
                         AND substr(b.jt, 18, 2) <> '60' AND pg_input_is_valid(b.jt, 'timestamptz')
                          THEN extract(epoch FROM b.jt::timestamptz)
                        WHEN b.jk = 'number' THEN public.core_epoch(b.body::json -> f) END AS e,
                   b.jt AS v
              FROM (SELECT j.x, j.s, j.at, j.body, j.j #>> '{}' AS jt, jsonb_typeof(j.j) AS jk FROM (
                      SELECT t.x, t.s, t.at, t.body,
                             CASE WHEN f IS NULL THEN NULL
                                  WHEN slow THEN public.b2_json(t.body) -> f
                                  WHEN left(ltrim(substr(t.body, 1, 64)), 1) = '{'
                                    OR (ltrim(substr(t.body, 1, 64)) = '' AND left(ltrim(t.body), 1) = '{') THEN t.body::jsonb -> f END AS j
                        FROM (SELECT c.x, c.s, n.at, n.body FROM unnest(cn, cs) c(x, s), public.node n WHERE n.id = c.x AND n.id = ANY (cn) OFFSET 0) t
                      OFFSET 0) j
                    OFFSET 0) b
            OFFSET 0) k) m
         WHERE ah IS NULL
            OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
            OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq));
      EXIT;
    EXCEPTION WHEN OTHERS THEN
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
  cnt := coalesce(cardinality(sx), 0);
  blk := greatest(2 * lim, 32);
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on the block p .. p + blk - 1 of them,
  -- until lim match or none is left; the matches come out in order. No statement reads the candidate arrays by position per entry
  -- (each such read costs a copy of the array); they are matched by position instead.
  WHILE p <= cnt AND got < lim LOOP
    IF ord IS NULL OR cardinality(ord) < least(p + blk - 1, cnt) THEN
      ord := ARRAY(
        SELECT u.i FROM unnest(sh, se, sv, ss) WITH ORDINALITY u(h, e, v, s, i)
         ORDER BY CASE WHEN up THEN NOT u.h ELSE u.h END DESC, CASE WHEN up THEN u.e IS NULL ELSE u.e IS NOT NULL END DESC,
                  CASE WHEN up THEN -coalesce(u.e, 0) ELSE coalesce(u.e, 0) END DESC,
                  CASE WHEN up THEN NULL ELSE coalesce(u.v, '') COLLATE "C" END DESC, CASE WHEN up THEN coalesce(u.v, '') COLLATE "C" END,
                  CASE WHEN up THEN -u.s ELSE u.s END DESC
         LIMIT CASE WHEN ord IS NULL THEN blk ELSE cnt END);
      ox := ARRAY(SELECT s.x FROM unnest(ord) WITH ORDINALITY o(k, n), unnest(sx) WITH ORDINALITY s(x, k) WHERE s.k = o.k ORDER BY o.n);
    END IF;
    hit := ARRAY(
      SELECT c.i + p - 1
        FROM unnest(ox[p:p + blk - 1]) WITH ORDINALITY c(x, i), public.core_access(ox[p:p + blk - 1]) a, public.node nd
       WHERE a.id = c.x AND nd.id = c.x
         AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
         AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                        AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
         AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
         AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
       ORDER BY c.i LIMIT lim - got);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;

-- the two record writers go to core_rec, as 07-record.sql:73-85 does for node_rec and link_rec (one-transaction grants, then taken back);
-- core_rec grants EXECUTE on them to core_owner only
RESET ROLE; BEGIN; GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE; SET LOCAL ROLE core_owner; GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_end_rec(uuid, text, jsonb) OWNER TO core_rec; ALTER FUNCTION core_lapse_rec(uuid, uuid, smallint, timestamptz) OWNER TO core_rec;
SET LOCAL ROLE core_rec;   -- the new owner grants, after the ALTERs: a grant made before them would turn into core_rec's own entry
GRANT EXECUTE ON FUNCTION core_end_rec(uuid, text, jsonb), core_lapse_rec(uuid, uuid, smallint, timestamptz) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec; RESET ROLE; REVOKE core_rec FROM core_owner; COMMIT;

-- ============================================================ core/sql/56-ended-holders.sql
-- core/sql/56-ended-holders.sql · schema step 44: an ended caller has no rights (C16; SR1 R11). The caller's own grants, the grants
-- of every group it is a member of, and those of "all" stop at its end and come back with its undo (C10). No link is deleted: the
-- end fact alone decides (SR2 M13). An ended group keeps granting to its members (index decision 11): only the caller's own end is
-- read here. Ending a node still denies nothing to anyone else.
SET ROLE core_owner;
-- true when this transaction's caller is an ended node; read as the owner, so node_end's wall does not apply. It answers about the
-- caller only. The walls below read it as the caller, so core_app may call it.
-- plpgsql, not sql: an sql body with SET is not cached between calls (07_speed).
CREATE FUNCTION core_caller_ended() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = nullif(current_setting('core.caller', true), '')::uuid);
END$$;
REVOKE ALL ON FUNCTION core_caller_ended() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_caller_ended() TO core_app;
-- the caller's own change on x, its end aside: core_may_change's answer read from links alone, as core_filing_stale reads it. The
-- sweep reads it as X, so the grants an ended X gave stay (O1); core_writer_kept reads it for the public read path (O2). It answers
-- about the caller only. COALESCE(a.src, a.src) is 05-access.sql's pin, kept as in the body it copies (27-filing.sql:65).
CREATE FUNCTION core_may_change_kept(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT nullif(current_setting('core.caller', true), '')::uuid
                             UNION ALL SELECT c.anc FROM public.closure c
                                        WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1
                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;
REVOKE ALL ON FUNCTION core_may_change_kept(uuid) FROM PUBLIC;
-- the caller has change on group g or is a member of it, its end aside: the public read's writer check (server.py by_owner and
-- owner_bytes), so a writer's end does not unpublish what it wrote, whichever arm granted (O2). Read as the owner: no wall decides
-- it. Every other writer check in the API reads through the walls, where an ended caller has nothing.
CREATE FUNCTION core_writer_kept(g uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_kept(g)
      OR EXISTS (SELECT 1 FROM public.closure c
                  WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1 AND c.anc = g)
$$;
REVOKE ALL ON FUNCTION core_writer_kept(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_writer_kept(uuid) TO core_app;
-- an ended caller reads nothing, its own memberships, links and created nodes included (C16, read 1). The other arms of these
-- walls already read link_grant under grant_mine, empty once the caller has ended; the own arms (closure_see node = caller,
-- link_see src = caller, link_see's creator arm, creator_mine) get the guard here, read once per query as a subquery, as the
-- walls read core_groups. Here and not in 08-walls.sql or 27-filing.sql: a policy names its functions when it is made.
DO $do$
DECLARE r record; q text;
BEGIN
  FOR r IN SELECT * FROM (VALUES ('closure', 'closure_see'), ('link', 'link_see'), ('core_creator', 'creator_mine')) v(t, p) LOOP
    SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = r.t AND policyname = r.p;
    EXECUTE format('DROP POLICY %I ON %I', r.p, r.t);
    EXECUTE format('CREATE POLICY %I ON %I FOR SELECT USING ((%s) AND NOT (SELECT public.core_caller_ended()))', r.p, r.t, q);
  END LOOP;
END$do$;
-- the operator and the worker are never ended: an ended one could not act, so nothing could undo it (C16). Every end is this one
-- fact shape (core_end_rec writes it for core_end, the cascade and erase), so one check covers every writer.
CREATE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_end_kept BEFORE INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND NEW.body->>'op' = 'node.end') EXECUTE FUNCTION fact_end_kept();
-- verify: an ended node that a core read still answers for (SR1's check, access census E1). Zero on a sound store.
CREATE FUNCTION core_ended_holder_check() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  FOR r IN SELECT DISTINCT ON (e.node) e.node AS h, a.dst AS t FROM public.node_end e, public.link a
            WHERE a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
              AND (a.src = e.node OR a.src IN (SELECT c.anc FROM public.closure c WHERE c.node = e.node AND c.kind = 1))
            ORDER BY e.node, a.dst LOOP
    PERFORM set_config('core.caller', r.h::text, true);
    IF public.core_may_see(r.t) OR cardinality(public.core_groups()) > 0 THEN n := n + 1; END IF;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN n;
END$$;
REVOKE ALL ON FUNCTION core_ended_holder_check() FROM PUBLIC;
-- the list beside it (O1): live grants an ended identity gave. They stay in force on nodes their owners control, as an ended
-- group's do (decision 11); the owner can revoke them, or C7's cascade can end the nodes. Not a fault, so not a core_*check:
-- verify_report lists their count on its own line, and deploy/bin/verify prints it without failing.
CREATE FUNCTION core_ended_grants() RETURNS TABLE (gave uuid, holder uuid, target uuid, kind int) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.by, a.src, a.dst, a.kind FROM public.link a
   WHERE a.kind BETWEEN 2 AND 3 AND a.src <> a.dst AND (a.until IS NULL OR a.until > now())
     AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = a.by)
$$;
REVOKE ALL ON FUNCTION core_ended_grants() FROM PUBLIC;
-- 28-verify.sql's verify_report, its body plus the last two lines
CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on, step 13): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault (C16, O1): live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
END$$;

-- ============================================================ core/sql/57-link-life.sql
-- core/sql/57-link-life.sql · schema step 45 (C7): owner links (kind 6 owned_by) and the cascade. A dependent (the link's src) is
-- ended once every owner (its dst) has an end; the worker carries it a batch at a time from core_carry. A removed owner link whose owner
-- had ended leaves an `owner.lost` fact on the dependent, written by core_lost_rec as core_rec. Kind 7's checks come with C9.
SET ROLE core_owner;

-- the queue that carries an end to dependents: (node, at, after), owner only (index decisions 23, 44). `after` is the cursor
-- decision 23 names; the cascade below leaves it NULL.
CREATE TABLE core_carry (
  node  uuid PRIMARY KEY,                       -- no key into node: core_erase_self drops an erased node's entry
  at    timestamptz NOT NULL DEFAULT now(),
  after uuid);
CREATE INDEX core_carry_at ON core_carry (at);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy (as queue_open).
ALTER TABLE core_carry ENABLE ROW LEVEL SECURITY; ALTER TABLE core_carry FORCE ROW LEVEL SECURITY;

-- the core's `owner.lost` record: a dependent's owner link went with its ended owner. It reads no table.
CREATE FUNCTION core_lost_rec(n uuid, owner uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (07-record.sql:47-48)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', 'owner.lost', 'owner', owner), 'core');
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_lost_rec(uuid, uuid) FROM PUBLIC;       -- core_owner's EXECUTE: granted in the hand-over below

CREATE FUNCTION end_due_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; gone boolean;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF r.kind = 7 THEN                                          -- a kind-7 link went: the node it named is checked again (decision 23)
    INSERT INTO public.core_carry (node) VALUES (r.dst) ON CONFLICT (node) DO NOTHING;
    RETURN NULL;
  END IF;
  gone := EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = r.dst);
  IF TG_OP = 'DELETE' AND gone THEN PERFORM public.core_lost_rec(r.src, r.dst); END IF;   -- the fact the cascade reads as "lost"
  IF TG_OP = 'DELETE' OR gone                                 -- an owner link left, or one was added onto an owner that has ended,
     OR EXISTS (SELECT 1 FROM public.node_end e, public.fact f                     -- or one was added from a node ended for
                 WHERE f.id = e.fact AND e.node = r.src AND f.body->>'reason' = 'owner') THEN        -- reason owner: C10's revive brings it back (Review 36)
    INSERT INTO public.core_carry (node) VALUES (r.src) ON CONFLICT (node) DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_end_due_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 6) EXECUTE FUNCTION end_due_link();
CREATE TRIGGER link_end_due_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (6, 7)) EXECUTE FUNCTION end_due_link();   -- 110 comes later

-- an end reaches the dependents: every source of a kind-6 link to the ended node is queued (step-04 3b's node_end_due)
CREATE FUNCTION end_due_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT l.src FROM public.link l WHERE l.dst = NEW.node AND l.kind = 6 ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_due AFTER INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION end_due_node();

-- the inner end (decision 34): the cascade's end record, reason and because given. The finalizer check comes with step 12.
CREATE FUNCTION core_end_do(n uuid, reason text, because bigint) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', because));
END$$;
REVOKE ALL ON FUNCTION core_end_do(uuid, text, bigint) FROM PUBLIC;   -- core code only

-- core_end_cascade(lim): at most lim queued nodes checked. A node whose owners all have an end (or whose owner links went with their
-- owners: "lost") is ended for reason `owner`, because = the latest owner end. An ended node that ended for reason `owner` and has a
-- live owner again comes back (decision 35). Returns how many queued nodes it read.
CREATE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT node FROM public.core_carry ORDER BY at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;
REVOKE ALL ON FUNCTION core_end_cascade(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_end_cascade(int) TO core_app;   -- the worker checked inside

-- for removals (SR2 M12): a node's search entries by node, and the three `by` foreign keys, each one probe
CREATE INDEX search_idx_node ON search_idx (node);
CREATE INDEX node_by ON node (by);
CREATE INDEX link_by ON link (by);
CREATE INDEX fact_by ON fact (by);

-- the hand-over, in its own transaction block, as 07-record.sql:70-84: core_owner may SET ROLE core_rec and core_rec may create,
-- for this transaction only; both are taken back before COMMIT. The migration carries these lines without BEGIN and COMMIT.
RESET ROLE;
BEGIN;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_lost_rec(uuid, uuid) OWNER TO core_rec;
SET LOCAL ROLE core_rec;   -- the new owner grants, after the ALTER: a grant made before it would turn into core_rec's own entry
GRANT EXECUTE ON FUNCTION core_lost_rec(uuid, uuid) TO core_owner;   -- core code only: end_due_link here, core_erase_self (C11)
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;
SET ROLE core_owner;   -- the file's later sections run as the owner again

-- ============================================================ core/sql/58-restrict.sql
-- core/sql/58-restrict.sql · schema step 46 (C9): kept nodes. A kind-7 link (keeps) or a 110 landing keeps its target live while its
-- source has no end: a person's end of it, an automation's end of a node its identity did not create, and the cascade all stop at
-- it. "all" and this brain's operator stay live. Only the operator's own erase is refused here; a kind-7 link never refuses a self-erase.
SET ROLE core_owner;

-- the live sources keeping n: the source of a kind-7 or 110 link onto n that has no end (decision 25)
CREATE FUNCTION core_restricted(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT l.src), '{}') FROM public.link l
   WHERE l.dst = n AND l.kind IN (7, 110) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;
REVOKE ALL ON FUNCTION core_restricted(uuid) FROM PUBLIC;

-- 4b: an end refused as a whole, naming the sources the caller may see and counting the rest. db_fail answers 23514 as 409.
CREATE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[]; v uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: «all» and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''          -- an automation's identity on a node it created: the source
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN   -- of its own copy (C3)
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    v := public.core_may_see_any(h);                                -- 35-db-cpu.sql:30
    RAISE EXCEPTION 'node % is kept by % live source(s) through %: % (and % you may not see); end those links first',
      NEW.node, cardinality(h), (SELECT string_agg(DISTINCT CASE l.kind WHEN 7 THEN 'keeps' ELSE '110' END, ', ') FROM public.link l
                                  WHERE l.dst = NEW.node AND l.src = ANY (h) AND l.kind IN (7, 110)),
      v, cardinality(h) - coalesce(cardinality(v), 0) USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER node_end_restrict BEFORE INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION node_end_restrict();

-- 4c: the cascade skips held nodes. A held node's queue entry is never taken, so it stays in core_carry with its "lost" (decision 23);
-- a kind-7 link's removal queues the node again (end_due_link), and the next batch checks it.
CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken (C9)
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;

-- 4d: erase refuses this brain's operator: "all" keeps a live operator (F8). A kind-7 link never refuses a self-erase (decision 37).
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

-- ============================================================ core/sql/59-keep-landing.sql
-- core/sql/59-keep-landing.sql · schema step 48 (F1, F2 and the security review of C9/C7): four functions re-bodied (and b2_land_kinds in 21), each
-- named where it is replaced below. Nothing is stored and every signature and grant stays as it was.
SET ROLE core_owner;

-- F1: b2_land_kinds is changed where it stands, in core/sql/21.

-- F2 (low): core_key_find(key, last) took `last`, the space read after the caller's own and its groups', from the caller. It
-- is the operator's space and nothing else (server.py passes seedkeys.OPERATOR): any other `last` is refused (42501).
CREATE OR REPLACE FUNCTION core_key_find(key text, last uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); hit uuid; got uuid; g uuid;
BEGIN
  IF last IS NOT NULL AND last IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'core_key_find: last is the operator''s space or NULL' USING ERRCODE = '42501';
  END IF;
  hit := public.core_key_at(me, key, true);
  IF hit IS NOT NULL THEN RETURN hit; END IF;
  FOR g IN SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1 ORDER BY c.anc LOOP
    got := public.core_key_at(g, key, false);
    IF got IS NOT NULL AND hit IS NOT NULL AND got <> hit THEN
      RAISE EXCEPTION 'key_ambiguous: the key names different nodes in two of your groups' USING ERRCODE = 'VX005';
    END IF;
    hit := coalesce(hit, got);
  END LOOP;
  RETURN coalesce(hit, CASE WHEN last IS NOT NULL THEN public.core_key_at(last, key, true) END);
END$$;

-- (2) (security review, medium): a 110 landing counted as a keeping source, and anyone who may see a setup may land it on a scope of
-- their own (b2_land), which is never taken back; so a reader could make the setup impossible for its creator to end. Only kind 7
-- keeps now: adding one needs change on its target (link_life_add), the target's own consent. A landing does not need the setup
-- live: landed_kind keeps what it declared.
CREATE OR REPLACE FUNCTION core_restricted(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(DISTINCT l.src), '{}') FROM public.link l
   WHERE l.dst = n AND l.kind = 7 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;

-- (3) (security review, low): the refusal counted the keeping sources the caller may not see and named their link kinds. It now
-- names only the sources the caller may see, in words that are the same whether hidden ones exist or not.
CREATE OR REPLACE FUNCTION node_end_restrict() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h uuid[];
BEGIN
  IF NEW.node = '00000000-0000-0000-0000-000000000001' OR NEW.node = public.core_operator() THEN
    RAISE EXCEPTION 'node % cannot end: «all» and this brain''s operator stay live', NEW.node USING ERRCODE = '23514'; END IF;
  IF coalesce(current_setting('core.cause', true), '') <> ''
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = NEW.node AND c.holder = public.core_caller()) THEN
    RETURN NEW; END IF;
  h := public.core_restricted(NEW.node);
  IF cardinality(h) > 0 THEN
    RAISE EXCEPTION 'node % is kept by a live source; the ones you may see: %; end those links first',
      NEW.node, coalesce(public.core_may_see_any(h), '{}') USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END$$;

-- (4) (security review, low): a kind-6 link was also let through when its target held see or change on the source, which the caller
-- grants itself, so a caller could tie its node to a holder it may not see and learn of that holder's end through the cascade. The
-- target must be one the caller may see.
CREATE OR REPLACE FUNCTION link_life_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.kind = 6 AND NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -6-> %): the target is not one the caller may see',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 7 AND NOT public.core_may_change(NEW.dst) THEN
    RAISE EXCEPTION 'caller % may not add this link (% -7-> %): kind 7 needs change on its target', public.core_caller(), NEW.src, NEW.dst
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- ============================================================ core/sql/60-tool-session.sql
-- core/sql/60-tool-session.sql · schema step 49: an agent's session on the tool endpoint, and the node it has open.
--
-- The tool endpoint hands out a session id when an agent starts (initialize). The session remembers one thing: the node the agent
-- has open. Which tools the agent is offered depends on that node, so it has to outlive one process: a restart or another replica
-- reads the same session from here.
--
-- A session belongs to the caller that started it. Nobody reads the table directly (walls on, no policy); the three functions
-- below are the only way in, and each one answers only for the caller's own sessions. Another caller's session id answers as if
-- it did not exist.
SET ROLE core_owner;

CREATE TABLE tool_session (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- random, so an id cannot be guessed
  caller    uuid NOT NULL,                                -- who started it; nobody else may use it
  open_node uuid,                                         -- the node the agent has open; NULL when nothing is open
  made_at   timestamptz NOT NULL DEFAULT now(),
  used_at   timestamptz NOT NULL DEFAULT now()            -- set when it starts and each time it opens a node
);
CREATE INDEX tool_session_caller ON tool_session (caller, used_at);
ALTER TABLE tool_session ENABLE ROW LEVEL SECURITY;

-- A new session for the caller; its id. Before it is made, the caller's sessions idle for 30 days go, and the caller keeps at
-- most 1,000 sessions (the oldest go first), so an agent that starts again and again does not grow the table without end.
CREATE FUNCTION core_tool_session_new() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); made uuid;
BEGIN
  IF me IS NULL THEN RAISE EXCEPTION 'a session needs a caller' USING ERRCODE = '42501'; END IF;
  DELETE FROM public.tool_session s WHERE s.caller = me AND s.used_at < now() - interval '30 days';
  DELETE FROM public.tool_session s WHERE s.id IN (
    SELECT o.id FROM public.tool_session o WHERE o.caller = me ORDER BY o.used_at DESC, o.id OFFSET 999);
  INSERT INTO public.tool_session (caller) VALUES (me) RETURNING id INTO made;
  RETURN made;
END$$;
REVOKE ALL ON FUNCTION core_tool_session_new() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_new() TO core_app;

-- The node open in one of the caller's sessions. No answer at all: the session is not the caller's, or does not exist.
-- One answer with NULL: the session is the caller's and nothing is open.
CREATE FUNCTION core_tool_session_of(sid uuid) RETURNS TABLE (open_node uuid) LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.open_node FROM public.tool_session s WHERE s.id = sid AND s.caller = public.core_caller()
$$;
REVOKE ALL ON FUNCTION core_tool_session_of(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_of(uuid) TO core_app;

-- The caller opens a node in one of its sessions (NULL closes it). Only a node the caller may see can be open. True when the
-- session is the caller's and now has that node open; false when the session is not the caller's or does not exist.
CREATE FUNCTION core_tool_session_open(sid uuid, node uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF node IS NOT NULL AND NOT public.core_may_see(node) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  UPDATE public.tool_session s SET open_node = node, used_at = now()
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;
REVOKE ALL ON FUNCTION core_tool_session_open(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_open(uuid, uuid) TO core_app;

-- Step 110 (20 Dec 2026): a person's erase also removes what is kept for them alone. A "machine" is a node that is no person and
-- stands for none: the credential service's identity or an identity the operator made of kind Identity (an automation's,
-- worker.identity_of), either with no member at all; or a group the operator made that has members, every node of whose member
-- closure is such an identity. core_erase_machines(h) -> the machines among h. plpgsql: its body is read when called, so it may
-- call functions that later files create.
CREATE FUNCTION core_erase_machines(h uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); c uuid := public.core_rule_connections(); r uuid[];
BEGIN
  WITH k AS (SELECT n.id, n.by, CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END AS kind
               FROM public.node n WHERE n.id = ANY (h)),
       lone AS (                                  -- an identity that stands for nobody: no member closure at all
         SELECT n.id FROM public.node n
          WHERE (n.id = c OR (n.by = op AND (CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END) = 'Identity'))
            AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = n.id AND m.kind = 1 AND m.node <> n.id))
  SELECT coalesce(array_agg(DISTINCT x), '{}') INTO r FROM (
    SELECT k.id AS x FROM k WHERE EXISTS (SELECT 1 FROM lone WHERE lone.id = k.id)
    UNION ALL
    SELECT k.id FROM k WHERE k.by = op AND k.kind = 'Group'
       AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id)
       AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = k.id AND m.kind = 1 AND m.node <> k.id
                          AND NOT EXISTS (SELECT 1 FROM lone WHERE lone.id = m.node))) u WHERE x IS NOT NULL;
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_erase_machines(uuid[]) FROM PUBLIC;

-- Erase (core_erase_self) also forgets tool sessions: the erased caller's own, and every session that has one of the erased nodes
-- open. The body below is the one in 58-restrict.sql with that one DELETE added, next to the other side tables keyed by node.
-- Step 110: the erase set is complete for what is the caller's alone (a fixed point; each round only adds). A node is the caller's
-- alone when no one but the caller and machines may change it, and no one but the caller, machines and the operator itself may see
-- it or is a member of it (the operator's own see is the system's, as on every Grant; "all" and the operator's group, whose members
-- are people, count as someone else). Of those, the set is:
--   A. every one the caller may change for good, in no collection (before step 110: every node only the caller may change, in no
--      collection, whoever else could see it), so the caller's Grant goes too and the credential service drops its key;
--   B. every one the caller may see (a live see of their own, no change) that some machine may change, in no collection: what an
--      automation keeps for the caller alone;
--   C. then, until nothing is added, every one filed only in collections of the set.
--   A node another may change, see or is a member of is kept, as is a collection others share and what is filed in it.
--   Then a node of a kind declared erase.keep:<Kind> (a GlobalDeclaration) leaves the set: it stays, with no link to the caller.
CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
  op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = me AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> me;

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> me AND s.src <> op AND s.src <> ALL (mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3)));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> me AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> me AND s.src <> op AND s.src <> ALL (mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as step 80 reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  t := ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- step 49: its sessions, and any with an erased node open
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;

-- ============================================================ core/sql/61-tool-removal.sql
-- core/sql/61-tool-removal.sql · schema step 51: a declared tool can be taken off the tool list (7 Dec 2026).
--
-- Before this step a Tool stayed offered after each of the three ways to take it off: ending the Tool or its Setup (an ended node is
-- read as before, 55-end.sql, and neither list read node_end), landing a newer version of the Setup without it (a landing link is
-- never taken back, 21-b2-*.sql; the lists counted every kind-110 link, not the version `landed` names as current), and, for a
-- Setup the operator wrote, nothing at all (the operator's path ignored landings). From here:
--   ended      a Tool, or the Setup or Collection it is `in`, with a node_end entry offers nothing (core_ended_at's table, read here as
--              core_owner: the lists are SECURITY DEFINER and judge visibility themselves, as before)
--   landed     a landing (kind 110, scope -> setup) offers its setup's tools only while `landed` names that setup as the current
--              version under its name on that scope
--   operator   a Setup or Collection the operator wrote is offered as before, unless a landing on the caller's side (the caller, its
--              groups, "all") names another setup under the same name at the same or a newer version, and the operator made that
--              landing or wrote that setup: that one supersedes it (a group creator's own same-name setup never does)
-- The tool counter (41-tool-*.sql) also answers yes for an end or an undo (node.end / node.unend) of a Tool, Setup or Collection, so a
-- live session's list is rebuilt and it hears notifications/tools/list_changed. A newer landing already counted (kind 110).
-- Function bodies only: same signatures, results and grants as 27, 41 and 43; nothing is stored (nodata).
SET ROLE core_owner;

-- core_declared (43-*.sql, item 7), with the three cases above
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; op uuid := public.core_operator();
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = op AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM public.node s JOIN public.landed d ON d.scope = ANY (g)
                 WHERE s.id = c.sid AND d.setup <> c.sid
                   AND d.name = public.b2_json(s.body)->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(public.b2_json(s.body)->'version') = 'number'
                                         THEN (public.b2_json(s.body)->>'version')::numeric ELSE 0 END
                   AND (d.by = op                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = op))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = op),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = op)
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- core_landed_tools (27-filing.sql): the group offering, with the ended and landed cases
CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), public.core_vouched_now(t.id)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id
$$;

-- the tool counter (41-tool-*.sql): also an end or an undo of a Tool, Setup or Collection (its node.end / node.unend fact)
CREATE OR REPLACE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core')
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%'
                 OR EXISTS (SELECT 1 FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                                           UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%' OFFSET 0) t
                             WHERE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = t.id AND c.kind = 5 AND c.anc = f.node)))))
$$;

-- ============================================================ core/sql/62-erase-receipt.sql
-- core/sql/62-erase-receipt.sql · schema step 52: the erase receipt is found by its own index.
--
-- brain-api reads, on every signed request, whether its caller was erased: a fact with source `erase` on the caller's node (the
-- receipt only core_erase_self writes, 13-erase.sql; `erase` is a reserved source, 25-authority.sql). Read as the caller through the
-- walls, that statement found the caller's facts by fact_pkey (node, id) and judged every one of them: a person with 102,781 facts on
-- their own node spent ~26 ms on it per request with JIT off and ~190 ms with JIT on (the stand grown to 137,858 nodes and
-- 2.3 M facts, PostgreSQL 16). This partial index keeps only the receipts (one per erased person), so the read finds none, or the
-- one, at once: 0.08 ms on the same stand.
-- Nothing is stored but the index (nothing else written); its build locks fact (SHARE) while it reads the table once.
SET ROLE core_owner;

CREATE INDEX fact_erase ON fact (node) WHERE source = 'erase';

-- ============================================================ core/sql/63-operator-group.sql
-- core/sql/63-operator-group.sql · schema step 53 (8 Dec 2026): operator rights belong to
-- the operator's group, shared equally by its members. Every right the core gave "the operator" (core_operator(), one id) is now given
-- for being a member of operator:group at any depth (closure kind 1), the way core_public_grantor already counted it:
--   landing on "all" (link_rights, kind 110)     vouching (core_vouch)        meter limits and loop caps (fact_reserved)
--   the loop cap read (core_cap_charge)          publishing (core_public_grantor)   core_identities and core_account_rights (44)
--   what the tool list counts as the operator's (core_declared: tv, sv and the superseding landing)
-- Members are equal: any member adds a member (with that person's consent or a signed pass, as for any group) and removes any
-- member; a member may leave. The core refuses to end the last member: its link (link_operator_last) or its node (fact_end_kept).
-- Under an automation's cause (core.cause set: a worker step, run as the automation's identity) no caller is an operator, whoever
-- it acts for (core_is_operator): what a person lends an automation never carries their place in the operator's group.
-- core_operator() stays where one id is needed: the seed key space that operator:group and every seed key are derived from
-- (core_operator_group, core_key_find, the Group keys of core_account_rights), the actor of the repairs and the lasting owner of a
-- bounded caller's node (25, 27, 33), and the keeps (that id and the worker are never ended or erased: 56, 59, 60).
SET ROLE core_owner;

-- the operator's group: the node at seed key operator:group in the first operator's key space (23-own-ids); NULL with no operator
CREATE FUNCTION core_operator_group() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN x.o IS NULL THEN NULL ELSE public.core_key_id_of(x.o, 'operator:group') END FROM (SELECT public.core_operator() AS o) x
$$;
-- the operator's group's members at any depth, walked over live member links whose source has not ended: an ended group on the
-- path breaks the membership of everyone under it (C16); closure keeps neither until nor ends, so it is not read here. skip: a node
-- walked as if it had ended (core_operator_remains: who is left without it)
CREATE FUNCTION core_operator_walk(skip uuid) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE m(node) AS (
    SELECT l.src FROM public.link l WHERE l.dst = public.core_operator_group() AND l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip
    UNION
    SELECT l.src FROM public.link l JOIN m ON l.dst = m.node WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) AND l.src IS DISTINCT FROM skip)
  SELECT node FROM m
$$;
-- a Person (an identity whose node is a Person: never an automation's or the worker's identity) is still a live member of the
-- operator's group, at any depth, without x: x itself, or everyone who is a member only through x when x is a group
CREATE FUNCTION core_operator_remains(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_operator_walk(x) w(node) JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                  WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
$$;
-- x is a member of the operator's group, at any depth, and neither it nor a group on its path has ended (C16). A brain with no node
-- at that key (a stand made from a fixture, before its seeds), or whose group has no live Person at any depth (a brain of
-- step 52 or before, its group still empty), has no member to count: there the operator's id alone is one. Once a person is a
-- member, only members count.
CREATE FUNCTION core_operator_member(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x IS NOT NULL
     AND (x IN (SELECT public.core_operator_walk(NULL))
          OR (x = public.core_operator() AND NOT public.core_operator_remains(NULL)))
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x)
$$;
-- the act is not an automation's: no core.cause on the transaction (30-cause: the worker sets it on every step it runs as run_as)
CREATE FUNCTION core_is_operator_scope(me uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT me IS NOT NULL AND coalesce(current_setting('core.cause', true), '') = ''
$$;
-- the caller me holds operator rights: a member of the operator's group, acting for itself (never under an automation's cause), and
-- stepped up: step 72 (14 Dec 2026: the operator is a role, not an account): membership is the role; a member other than the
-- install root (core_operator(), the seed key space, the lanes' and brain-api's own identity, which nobody signs in as) holds its
-- rights only in a transaction whose core.elevated names it. brain-api alone sets core.elevated (set_config(..., true), per
-- transaction, never by a caller: callers send no SQL), and only for a sign-in session stepped up with a fresh provider sign-in
-- (core/api/signin.py elevated()). An everyday cookie, a connector token or an agent of a member acts as a normal person.
CREATE FUNCTION core_is_operator(me uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_is_operator_scope(me) AND public.core_operator_member(me)
     AND (me = public.core_operator() OR coalesce(current_setting('core.elevated', true), '') = me::text)
$$;
-- d is the operator's group and the caller a member of it: the walls let such a caller read, add and end its member links
CREATE FUNCTION core_operator_manages(d uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d = public.core_operator_group() AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;
-- s is "all" and the caller a member: the walls let it land a setup on "all" and take a landing off (link_rights decides each)
CREATE FUNCTION core_operator_lands(s uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s = '00000000-0000-0000-0000-000000000001'::uuid AND public.core_is_operator(nullif(current_setting('core.caller', true), '')::uuid)
$$;
REVOKE EXECUTE ON FUNCTION core_operator_group(), core_operator_walk(uuid), core_operator_member(uuid), core_is_operator_scope(uuid), core_is_operator(uuid), core_operator_remains(uuid),
  core_operator_manages(uuid), core_operator_lands(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_operator_member(uuid), core_is_operator(uuid), core_operator_manages(uuid), core_operator_lands(uuid) TO core_app;   -- the fact guard and walls (as core_app), brain-api's checks

-- the walls (08-walls.sql) on the operator's group's member links: a member reads them, ends any of them, and adds one whose source it
-- may change (a person through core_member_add, as for any group); and on landings from "all"; link_rights below still decides each act
-- each is the step-52 wall (as pg_policies deparses it after 08-walls and 27-filing) OR the clause for the operator's group
DROP POLICY link_see ON link;
CREATE POLICY link_see ON link FOR SELECT USING ((((((kind = ANY (ARRAY[2, 3])) AND (src = ANY (( SELECT core_groups() AS core_groups)::uuid[])) AND ((until IS NULL) OR (until > now()))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND (src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)) OR (((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[1, 2, 3, 5])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 5) AND (EXISTS ( SELECT 1
   FROM core_creator c
  WHERE ((c.node = link.src) AND (c.holder = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid)))))) AND (NOT ( SELECT core_caller_ended() AS core_caller_ended)))) OR (link.kind = 1 AND public.core_operator_manages(link.dst)));
DROP POLICY link_del ON link;
CREATE POLICY link_del ON link FOR DELETE USING (((((kind = ANY (ARRAY[1, 5])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((src = (NULLIF(current_setting('core.caller'::text, true), ''::text))::uuid) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))) OR ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 7])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))))) OR (link.kind = 1 AND public.core_operator_manages(link.dst)) OR (link.kind = 110 AND public.core_operator_lands(link.src)));
DROP POLICY link_add ON link;
CREATE POLICY link_add ON link FOR INSERT WITH CHECK (((((kind = ANY (ARRAY[1, 5])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = ANY (ARRAY[2, 3])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 6) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind = 7) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))) OR ((kind <> ALL (ARRAY[1, 2, 3, 5, 6, 7])) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.kind = 3) AND (a.dst = link.src) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON (((a.kind = 3) AND (a.dst = c.anc))))
  WHERE ((c.node = link.src) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now())))))) AND ((EXISTS ( SELECT 1
   FROM link_grant a
  WHERE ((a.dst = link.dst) AND ((a.until IS NULL) OR (a.until > now()))))) OR (EXISTS ( SELECT 1
   FROM (closure c
     JOIN link_grant a ON ((a.dst = c.anc)))
  WHERE ((c.node = link.dst) AND (c.kind = 5) AND ((a.until IS NULL) OR (a.until > now()))))))))) OR (link.kind = 1 AND public.core_operator_manages(link.dst) AND public.core_may_change(link.src)) OR (link.kind = 110 AND public.core_operator_lands(link.src)));

-- never empty: a member link of the operator's group (or of a group inside it) is not ended when the group would be left with no
-- live identity. Fires after link_closure_iud (name order), so closure already says what is left. A link whose source had no
-- identity in it (a group with no people) removes nobody and passes.
CREATE FUNCTION link_operator_last() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group();
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  IF TG_OP = 'UPDATE' AND NEW.src = OLD.src AND NEW.dst = OLD.dst AND NEW.kind = OLD.kind
     AND (NEW.until IS NULL OR (OLD.until IS NOT NULL AND NEW.until >= OLD.until)) THEN RETURN NULL; END IF;
  -- a member link removed, moved or ended by time (03-tables lets kind 1 carry no until and refuses a move today; this holds if
  -- that changes) under the operator's group, at any depth: judged on the links as they are after the act (core_operator_walk)
  IF OLD.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = OLD.dst AND c.kind = 1 AND c.anc = g) THEN
    IF (OLD.src IN (SELECT n.id FROM public.node n JOIN public.core_identity i ON i.id = n.id
                     WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
        OR EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node JOIN public.node n ON n.id = c.node
                    WHERE c.anc = OLD.src AND c.kind = 1 AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person'))
       AND NOT public.core_operator_remains(NULL) THEN                -- the act took a person out, and no person is left
      RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
    END IF;
    -- the first operator's id stays a member while the seed paths act as it (brain-api: the open person's budget, the account
    -- rights pass, the Limits record); it leaves when those move to a member check
    IF public.core_operator() IS NOT NULL AND (OLD.src = public.core_operator()
         OR EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = OLD.src AND c.kind = 1 AND c.node = public.core_operator()))
       AND NOT public.core_operator_member(public.core_operator()) THEN
      RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last AFTER UPDATE ON link FOR EACH ROW WHEN (OLD.kind = 1) EXECUTE FUNCTION link_operator_last();
-- the same two checks for a DELETE, once per statement over the links it removed (a bulk delete of member links costs one check,
-- not one per link: 01_closure removes 20,000 at once). It fires after the per-link ones, so closure says what is left.
CREATE FUNCTION link_operator_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group(); o uuid;
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  -- under: the removed member links that were under the operator's group (judged on closure as it is after the statement)
  IF NOT EXISTS (SELECT 1 FROM gone r WHERE r.kind = 1
                    AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))) THEN
    RETURN NULL;
  END IF;
  IF EXISTS (SELECT 1 FROM gone r
              WHERE r.kind = 1 AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))
                AND (r.src IN (SELECT n.id FROM public.node n JOIN public.core_identity i ON i.id = n.id
                                WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')
                     OR EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node JOIN public.node n ON n.id = c.node
                                 WHERE c.anc = r.src AND c.kind = 1 AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person')))
     AND NOT public.core_operator_remains(NULL) THEN                  -- the statement took a person out, and no person is left
    RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
  END IF;
  o := public.core_operator();
  IF o IS NOT NULL AND EXISTS (SELECT 1 FROM gone r
                                WHERE r.kind = 1 AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g))
                                  AND (r.src = o OR EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = r.src AND c.kind = 1 AND c.node = o)))
     AND NOT public.core_operator_member(o) THEN
    RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_operator_last_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_operator_gone();

-- publishing (32-public.sql): the members, at any depth; no longer the one id, nor a holder of change on the group node
CREATE OR REPLACE FUNCTION core_public_grantor(me uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN public.core_is_operator(me);
END$$;

-- link_rights as of 33-bounded.sql, with the operator's group: its members land on "all" and add and remove its members
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- the fact guard as of 34-confirm.sql: a meter limit and a loop cap are written by a member
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a meter limit or a release is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a loop cap is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- the loop cap as of 25-authority.sql: the newest loop-cap fact a member wrote
CREATE OR REPLACE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;

-- vouching as of 26-provenance.sql
CREATE OR REPLACE FUNCTION core_vouch(n uuid, r int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- S1: the vouch names the revision the operator saw; a node already at another revision is refused
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only a member of the operator''s group vouches' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'no such node' USING ERRCODE = '42501'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = n AND rev = r) THEN
    RAISE EXCEPTION 'the node is not at revision % (vouch the revision you read)', r USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.core_vouched (node, rev) VALUES (n, r) ON CONFLICT (node) DO UPDATE SET rev = EXCLUDED.rev;
  RETURN r;
END$$;

-- core_identities and core_account_rights as of 44: called by a member
CREATE OR REPLACE FUNCTION core_identities() RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator lists the identities' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT i.id FROM public.core_identity i ORDER BY i.id;
END$$;

-- op: the seed key space the Groups are named in (one id), not who may call
CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      PERFORM set_config('core.caller', op::text, true);
      holder := public.core_key_id(r->>'group');                  -- the Group's seed node: the operator's node at that key
      PERFORM set_config('core.caller', person::text, true);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

-- never ended as of 56-ended-holders.sql: the install's id and the worker, and the last member of the operator's group
CREATE OR REPLACE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF public.core_operator() IS NOT NULL AND NEW.node <> public.core_operator() AND public.core_operator() IN (SELECT public.core_operator_walk(NULL))
     AND public.core_operator() NOT IN (SELECT public.core_operator_walk(NEW.node)) THEN   -- a group on the first operator's only path
    RAISE EXCEPTION 'node % holds the first operator''s id in the operator''s group and is not ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF NEW.node IN (SELECT public.core_operator_walk(NULL))         -- never the last member, nor a group on the last person's path
     AND public.core_operator_remains(NULL) AND NOT public.core_operator_remains(NEW.node) THEN
    RAISE EXCEPTION 'node % is the last member of the operator''s group and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;

-- the tool list as of 61-tool-removal.sql: what a member wrote counts as the operator's
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one (C16)
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL));   -- no person in the group (or no group): the operator alone (core_operator_member)
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = ANY (ops) AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM public.node s JOIN public.landed d ON d.scope = ANY (g)
                 WHERE s.id = c.sid AND d.setup <> c.sid
                   AND d.name = public.b2_json(s.body)->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(public.b2_json(s.body)->'version') = 'number'
                                         THEN (public.b2_json(s.body)->>'version')::numeric ELSE 0 END
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops)))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- ============================================================ core/sql/64-declarations.sql
-- core/sql/64-declarations.sql · schema step 54 ("the empty brain is only its owner, and the core reads no record a package
-- wrote"). What brain-api serves and how a new account starts are no longer read from a node a package wrote at a fixed key
-- (operator:settings and the nodes it named). A Setup landed on "all" declares them: each GlobalDeclaration/1 it carries
--   {"kind":"GlobalDeclaration","shape":"GlobalDeclaration/1","key":K,"value":V}
-- is copied at the landing into landed_decl (the same snapshot as landed_kind: a later edit of the Setup's nodes changes nothing
-- until a newer version lands), and the core reads them only through core_declarations().
--
-- The keys the core reads (anything else a setup carries under another key is not the core's and is not copied):
--   web.shell                     {served path: node id}            the panel shell's files
--   web.page_frame                node id                           the page document
--   web.path:<path>               node id                           a public path on the operator's web origin
--   web.route:<METHOD> <path>     {answer: {status, body}} | {signed_out: {status, body}}   a declared /api/* answer
--   account.new:<key>             {body, rights: [{group, kind}]}   a node a new account gets at <key> in its own group's key space
--   account.right:<key>:<group>   {kind: see|change}                another setup's group's right on account.new:<key> nodes
--   account.first_grant           {connection, automation, days, service, kind, writers, reader_calls, collection, bytes_calls, bytes_limits}
--   account.grant:<provider>      {connection, automation, days}
--   connect:<name>                {do, title, text, label, provider|scheme, spec, page}
--   sensor:<name>                 true
--   press.server                  {role, group, link, kind, request, key, target, hosts, window, presses}
--   web.host:<hostname>           {paths: {served path: node id}}   a web host the package serves (8 Dec 2026: it goes
--                                                                   to the app);   the request's Host header picks the map
-- Link names: the LinkKind records ({kind: LinkKind, code, name} or {kind: LinkKinds, names: {code: name}}) a setup landed on "all"
-- carries, read through core_link_names().
-- Held: the Setup's body lists the node ids it holds, {"kind":"Setup", ..., "holds": [id, ...]} (resolved at install; a group can
-- never be filed `in` anything, R5). At a landing on "all" the core (1) checks that every id a declaration names is one the setup
-- holds; (2) refuses an id another landed setup holds (landed_hold's key); (3) requires the lander may change each held id;
-- (4) snapshots the list into landed_hold, so a later edit of the body changes nothing until a newer version lands; (5) refuses
-- holding "all", the owner, a person's sign-in identity, the operator's group or a member of it, or a group that
-- administers "all" (holds change on it) or a member of one; (6) releases what a newer version no longer holds, with every
-- declaration that named it. Ending the setup (uninstall) releases everything. Kinds keep their own `in`-based carrying (landed_kind).
--
-- Core settings (core_setting.value, read by anyone, written only through core_setting_set by a member of the operator's group,
-- in effect at once; no value means its default, core_setting_defaults(), which is code): worker_on (true|false: the worker runs
-- automations), broker_identity (the broker's identity id, never the operator's; null: none), own_hosts (the brain's own serving
-- host names, which no package declares), operator_email (the address the first operator was named by at install, lowercase;
-- null: none named). No setup declares any of them. Collection depth (core_setting.val in_depth, which a landed D-depth sets) and the
-- policy limits (the operator:limits record) are as at step 53.
-- Hosts: a setup declares web.host:<hostname> (lowercase DNS, at most 253 characters), never one of the brain's own serving hosts
-- (core setting own_hosts: those names and every name under them). The old operator record web:host:<host> is not read.
--
-- Rules, enforced at the landing (SQLSTATE 23514, the API answers 409):
--   1 one setup a key: a key landed by another setup (another name) refuses the landing; a newer version of the same setup replaces
--     its own keys and drops the ones it no longer carries;
--   2 every node id a declaration names (pages, the automation, the writers, groups) is held by the same setup (its `holds`);
--   3 a key the core reads with a malformed value refuses the landing.
-- Uninstall: ending the setup (node.end) removes its declarations; undoing that end (node.unend) copies them again while "all"'s
-- landing still names that setup, refused when another setup declared one of its keys meanwhile.
-- An account.right whose account.new key is not landed writes nothing (brain-api reads the two together); it stays recorded with
-- the setup that granted it and goes with that setup.
-- Nothing declared: brain-api fails closed (404 on every served path, no account nodes, no Grant, no sensors).
SET ROLE core_owner;

CREATE TABLE landed_decl (
  key   text PRIMARY KEY,
  setup uuid NOT NULL,             -- the Setup node that carries it (the version landed on "all")
  name  text NOT NULL,             -- that Setup's name: a newer version of the same name replaces its own keys
  value jsonb NOT NULL,
  by    uuid NOT NULL              -- who landed it
);
CREATE INDEX landed_decl_setup ON landed_decl (setup);
CREATE INDEX landed_decl_name ON landed_decl (name);
-- step 90 (speed): step 84's evaluator reads its declarations with the LIKE below on each link written; the key's own index
-- serves no LIKE unless the collation is C, so this partial index, on that same predicate, keeps only those keys
CREATE INDEX landed_decl_write_rule ON landed_decl (key text_pattern_ops) WHERE key LIKE 'write.rule:%';
-- what each setup landed on "all" holds: one setup an id
CREATE TABLE landed_hold (
  id    uuid PRIMARY KEY,
  setup uuid NOT NULL,
  name  text NOT NULL
);
CREATE INDEX landed_hold_setup ON landed_hold (setup);
CREATE INDEX landed_hold_name ON landed_hold (name);
-- no policy and no grant: only the functions below (core_owner) read or write them
ALTER TABLE landed_decl ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_decl FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_hold ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_hold FORCE ROW LEVEL SECURITY;

-- a key the core reads -> true; a key in the core's namespaces that is malformed -> false; any other key -> NULL (not the core's)
CREATE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core)[.]' OR k ~ '^(connect|sensor):' THEN false
  END $$;

-- what is wrong with one declaration's value, NULL when nothing (the shapes only; brain-api checks every field again where it reads)
CREATE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
  END $$;

-- the node ids one declaration names (each must be held by its setup)
CREATE FUNCTION b2_decl_ids(k text, v jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
  SELECT array_remove(CASE
    WHEN k = 'web.shell' THEN ARRAY(SELECT e.value FROM jsonb_each_text(v) e)
    WHEN k LIKE 'web.host:%' THEN ARRAY(SELECT e.value FROM jsonb_each_text(v->'paths') e)
    WHEN k = 'web.page_frame' OR k LIKE 'web.path:%' THEN ARRAY[v #>> '{}']
    WHEN k LIKE 'account.new:%' THEN ARRAY(SELECT r->>'group' FROM jsonb_array_elements(v->'rights') r)
    WHEN k LIKE 'account.right:%' THEN ARRAY[split_part(k, ':', 3)]
    WHEN k = 'account.first_grant' THEN ARRAY[v->>'automation', v->>'writers']
    WHEN k LIKE 'account.grant:%' THEN ARRAY[v->>'automation']
    WHEN k = 'press.server' THEN ARRAY[v->>'group']
    ELSE '{}'::text[] END, NULL) $$;

-- the landing's part (b2_land calls it under lock 7110, after the kinds): on "all", the declarations setup st (named nm) carries
CREATE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; k text; ok boolean; bad text; i text; ks text[] := '{}'; vs jsonb[] := '{}'; carried uuid[]; hj jsonb; h uuid;
        gone text[];
BEGIN
  IF sc <> '00000000-0000-0000-0000-000000000001' THEN RETURN; END IF;   -- declarations count only on "all"
  SELECT public.b2_json(n.body)->'holds' INTO hj FROM public.node n WHERE n.id = st;
  IF hj IS NOT NULL AND (jsonb_typeof(hj) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(hj) x
        WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')) THEN
    RAISE EXCEPTION 'setup %: holds is a list of node ids', nm USING ERRCODE = '23514';
  END IF;
  carried := ARRAY(SELECT DISTINCT (x #>> '{}')::uuid FROM jsonb_array_elements(coalesce(hj, '[]')) x);
  FOREACH h IN ARRAY carried LOOP
    IF h = '00000000-0000-0000-0000-000000000001' OR h = public.core_operator()
       OR EXISTS (SELECT 1 FROM public.core_identity c WHERE c.id = h) THEN
      RAISE EXCEPTION 'setup % may not hold %: «all», the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF h = public.core_operator_group() OR public.core_operator_member(h) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                 AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                 AND (a.src = h OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = h AND c.anc = a.src AND c.kind = 1))) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF NOT public.core_may_change(h) THEN
      RAISE EXCEPTION 'setup % holds %, which the lander may not change', nm, h USING ERRCODE = '42501';
    END IF;
    SELECT x.name INTO k FROM public.landed_hold x WHERE x.id = h AND x.name <> nm;
    IF FOUND THEN RAISE EXCEPTION 'setup % holds %, which setup % holds: one setup an id', nm, h, k USING ERRCODE = '23514'; END IF;
  END LOOP;
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'GlobalDeclaration' OR jsonb_typeof(d.b->'key') IS DISTINCT FROM 'string';
    k := d.b->>'key';
    ok := public.b2_decl_key(k);
    CONTINUE WHEN ok IS NULL;                                            -- not a key the core reads
    IF NOT ok THEN RAISE EXCEPTION 'setup % declares %: not a key the core reads', nm, k USING ERRCODE = '23514'; END IF;
    IF NOT d.b ? 'value' THEN RAISE EXCEPTION 'setup % declares % with no value', nm, k USING ERRCODE = '23514'; END IF;
    bad := public.b2_decl_bad(k, d.b->'value');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'setup %: %', nm, bad USING ERRCODE = '23514'; END IF;
    IF k LIKE 'web.host:%' AND EXISTS (SELECT 1 FROM public.core_settings() s
         CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(coalesce(s.value, s.fallback)) = 'array'
                                                           THEN coalesce(s.value, s.fallback) ELSE '[]' END) o
         WHERE s.key = 'own_hosts' AND (substr(k, 10) = o OR substr(k, 10) LIKE '%.' || o)) THEN
      RAISE EXCEPTION 'setup % declares %: the brain''s own serving host is never a package''s', nm, k USING ERRCODE = '23514';
    END IF;
    FOREACH i IN ARRAY public.b2_decl_ids(k, d.b->'value') LOOP
      ok := i ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
      IF ok THEN ok := i::uuid = ANY (carried); END IF;
      IF NOT ok THEN
        RAISE EXCEPTION 'setup %: % names %, which the setup does not hold', nm, k, i USING ERRCODE = '23514';
      END IF;
    END LOOP;
    IF k = ANY (ks) THEN RAISE EXCEPTION 'setup % declares % twice', nm, k USING ERRCODE = '23514'; END IF;
    ks := ks || k; vs := vs || (d.b->'value');
  END LOOP;
  SELECT x.key, x.name INTO d FROM public.landed_decl x WHERE x.key = ANY (ks) AND x.name <> nm ORDER BY x.key LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'declaration % is landed by setup %: one setup a key', d.key, d.name USING ERRCODE = '23514';
  END IF;
  -- (6) what the older version held and this one does not: released, with every declaration that named it
  gone := ARRAY(SELECT x.id::text FROM public.landed_hold x WHERE x.name = nm AND NOT x.id = ANY (carried));
  IF cardinality(gone) > 0 THEN
    DELETE FROM public.landed_decl x WHERE public.b2_decl_ids(x.key, x.value) && gone;
  END IF;
  DELETE FROM public.landed_hold WHERE name = nm;
  INSERT INTO public.landed_hold (id, setup, name) SELECT u, st, nm FROM unnest(carried) u;
  DELETE FROM public.landed_decl WHERE name = nm;                       -- the older version's keys, the dropped ones included
  INSERT INTO public.landed_decl (key, setup, name, value, by)
    SELECT ks[j], st, nm, vs[j], public.core_caller() FROM generate_subscripts(ks, 1) j;
END$$;

-- uninstall: an ended setup's declarations go; an undone end copies them again while "all"'s landing still names that setup
CREATE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = NEW.node;
    DELETE FROM public.landed_decl WHERE setup = NEW.node;
    RETURN NULL;
  END IF;
  SELECT l.name INTO nm FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = OLD.node;
  IF FOUND THEN
    PERFORM pg_advisory_xact_lock(7110);
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', OLD.node, nm);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_decl_end AFTER INSERT OR DELETE ON node_end FOR EACH ROW EXECUTE FUNCTION b2_decl_end();

-- what the core reads: every declaration landed on "all" by a setup that is not ended, by key. Anyone may call it: what brain-api
-- serves to everyone is declared here (served paths, the routes' fixed answers, what a new account gets); nothing private.
CREATE FUNCTION core_declarations() RETURNS TABLE (key text, setup uuid, name text, value jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, d.setup, d.name, d.value FROM public.landed_decl d
   WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
   ORDER BY d.key $$;

-- link names: the LinkKind records carried by the setups landed on "all" (current version, not ended); the earliest landing names a
-- code first. Only codes 100..32767 but 110 (a name never stands for a core kind)
CREATE FUNCTION core_link_names() RETURNS TABLE (code int, name text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (x.code) x.code, x.name FROM (
    SELECT (CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'code' ELSE e.key END) AS c,
           CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'name' ELSE e.value #>> '{}' END AS name, ld.at, n.id
      FROM public.landed ld
      JOIN public.link l ON l.dst = ld.setup AND l.kind = 5
      JOIN public.node n ON n.id = l.src
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) j
      LEFT JOIN LATERAL jsonb_each(CASE WHEN j.b->>'kind' = 'LinkKinds' AND jsonb_typeof(j.b->'names') = 'object' THEN j.b->'names' END) e ON true
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND j.b->>'kind' IN ('LinkKind', 'LinkKinds')
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = n.id)) y
  CROSS JOIN LATERAL (SELECT CASE WHEN y.c ~ '^[0-9]{3,5}$' THEN y.c::int END AS code, y.name) x
  WHERE x.code BETWEEN 100 AND 32767 AND x.code <> 110 AND x.name ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'
  ORDER BY x.code, y.at, y.id $$;

-- core settings (step 54, NODATA): the core's own table keeps only what an operator set (core_setting.value). The defaults are code,
-- below (core_setting_defaults): a brain where nobody set a value reads its default, and this step writes no row. Collection depth
-- (in_depth, val, which 04-closure reads) and the policy limits (the operator:limits record, limits.py) are not core settings here and
-- stay as they are (8 Dec 2026: they leave the core in their own slice, each automation declaring its bounds)
ALTER TABLE core_setting ADD COLUMN value jsonb;
-- the defaults: worker_on true (the worker runs), broker_identity none, own_hosts none (the deployment names its brain's own serving
-- hosts through core_setting_set; the core names no product), operator_email none. A key not listed here is not a core setting
CREATE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb) $$;
-- every core setting: (key, value set, default)
CREATE FUNCTION core_settings() RETURNS TABLE (key text, value jsonb, fallback jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, s.value, d.fallback
    FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key ORDER BY d.key $$;
-- the broker's identity may hold no operator rights (connections.broker_identity reads it again at every use): never the operator's id,
-- never the operator's group or a member of it (core_operator_member), never a group that administers "all" or a member of one
CREATE FUNCTION core_broker_ok(b uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b IS NOT NULL AND b IS DISTINCT FROM public.core_operator() AND b IS DISTINCT FROM public.core_operator_group()
     AND NOT public.core_operator_member(b)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                        AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                        AND (a.src = b OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = b AND c.kind = 1 AND c.anc = a.src))) $$;

CREATE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers «all»'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;


-- core_account_rights as of 63-operator-group.sql (called by a member), and a right may name its group by id (a landed
-- declaration names groups by id); a key is still the operator's node at that key, as before
CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      IF r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        holder := (r->>'group')::uuid;                            -- step 54: the Group's id, as a landed declaration names it
      ELSE
        PERFORM set_config('core.caller', op::text, true);
        holder := public.core_key_id(r->>'group');                -- before step 54: the operator's node at that key
        PERFORM set_config('core.caller', person::text, true);
      END IF;
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

REVOKE EXECUTE ON FUNCTION b2_decl_key(text), b2_decl_bad(text, jsonb), b2_decl_ids(text, jsonb), b2_land_decls(uuid, uuid, text),
  b2_decl_end(), core_declarations(), core_link_names(), core_broker_ok(uuid), core_setting_set(text, jsonb),
  core_setting_defaults(), core_settings() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_declarations(), core_link_names(), core_broker_ok(uuid), core_setting_set(text, jsonb),
  core_setting_defaults(), core_settings() TO core_app;

-- core_declared as of 63-operator-group.sql, and a call under an automation's cause (core.cause set: a worker step) counts no writer
-- as the operator's: no tool or setup is the operator's (tv, sv) and no operator landing supersedes, as core_is_operator answers
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one (C16)
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    sp AS MATERIALIZED (                                                                       -- step 95: each operator-written Setup
      SELECT s.id, j->>'name' AS nm,                                                          -- of c read once: its name and version
             CASE WHEN jsonb_typeof(j->'version') = 'number' THEN (j->>'version')::numeric ELSE 0 END AS ver
        FROM public.node s, LATERAL (SELECT public.b2_json(s.body) AS j) b
       WHERE s.id IN (SELECT c.sid FROM c WHERE c.sby = ANY (ops))),
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = ANY (ops) AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM sp JOIN public.landed d ON d.scope = ANY (g)
                 WHERE sp.id = c.sid AND d.setup <> c.sid
                   AND d.name = sp.nm
                   AND d.version >= sp.ver
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops)))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT lg.seq FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a) ORDER BY lg.seq LIMIT 1),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- never empty, judged on the links as they were BEFORE the statement (link_operator_gone): "under the operator's group" and "the
-- persons under a removed link's source" walk the live member links plus the ones the statement removed, so one statement that
-- cuts P->S and S->G together (core_erase_self by the sole change holder of a group inside the operator's group) is judged as two
-- removals of what was there. What is left is still judged after it (core_operator_remains, core_operator_member).
-- the nodes under x (x included) over live member links whose source has not ended, plus the removed links (gs[i] -> gd[i])
CREATE FUNCTION core_operator_below_was(x uuid, gs uuid[], gd uuid[]) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE dn(node) AS (
    SELECT x
    UNION
    SELECT e.src FROM dn JOIN (SELECT l.src, l.dst FROM public.link l WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
                               UNION ALL SELECT u.s, u.d FROM unnest(gs, gd) u(s, d)) e ON e.dst = dn.node
     WHERE NOT EXISTS (SELECT 1 FROM public.node_end n WHERE n.node = e.src))
  SELECT node FROM dn
$$;
CREATE OR REPLACE FUNCTION link_operator_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group(); o uuid; gs uuid[]; gd uuid[]; b uuid[]; r record; took boolean := false; op_out boolean := false;
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  SELECT array_agg(x.src), array_agg(x.dst) INTO gs, gd FROM gone x WHERE x.kind = 1 AND (x.until IS NULL OR x.until > now());
  IF gs IS NULL THEN RETURN NULL; END IF;
  b := ARRAY(SELECT public.core_operator_below_was(g, gs, gd));          -- the operator's group and everything under it, before
  o := public.core_operator();
  FOR r IN SELECT DISTINCT x.src FROM unnest(gs, gd) x(src, dst) WHERE x.dst = ANY (b) LOOP   -- a removed member link that was under g
    IF NOT took AND EXISTS (SELECT 1 FROM public.core_operator_below_was(r.src, gs, gd) w(node)
                              JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                             WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person') THEN took := true; END IF;
    IF NOT op_out AND o IS NOT NULL AND o IN (SELECT public.core_operator_below_was(r.src, gs, gd)) THEN op_out := true; END IF;
  END LOOP;
  IF took AND NOT public.core_operator_remains(NULL) THEN              -- the statement took a person out, and no person is left
    RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
  END IF;
  IF op_out AND NOT public.core_operator_member(o) THEN
    RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
  END IF;
  RETURN NULL;
END$$;
REVOKE EXECUTE ON FUNCTION core_operator_below_was(uuid, uuid[], uuid[]) FROM PUBLIC;

-- ============================================================ core/sql/65-nodes-read.sql
-- core/sql/65-nodes-read.sql · schema step 55 (Speed P3, 10 Dec 2026): GET /v1/nodes?ids= reads its N nodes in one call that works
-- out the caller's side once and judges the N nodes together, instead of N node reads that each judge their node again and again.
-- Measured 10 Dec on a live deployment: inside one transaction a node still cost 4-5 statements, ~20-40 ms of database time, most of it access
-- checks: the read of one node judged that node for its head and facts (step 31), again in core_link_list, and twice more in core_grant_set (once
-- for core_grant_list, once for core_grant_hidden), each time looking up the caller's side afresh, and core_ended_at judged every
-- listed link's other side through node_end's wall. Here: core_access once for all N ids (both answers, one probe each), the caller's
-- side once, each node's grant set once, a link's end time read only where its other side is readable (node_end's wall shows an end
-- exactly where its node is seen, and readable is that node seen). The same answers in the same order and the same JSON as NODE_ONE's
-- columns; meter and filed_in stay plain reads as core_app in the calling statement. Catalog only: no table, column, index or policy;
-- nothing stored.
SET ROLE core_owner;

-- core_link_win(x, chx, me, g, ...): core_link_list's window (46-links.sql) for a node x the caller already may see, its change on x
-- (chx) and the caller's side (me, g) given. The body is core_link_list's after its own access answer and side. Internal.
CREATE FUNCTION core_link_win(x uuid, chx boolean, me uuid, g uuid[], lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END)))   -- (d)
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;
REVOKE ALL ON FUNCTION core_link_win(uuid, boolean, uuid, uuid[], int, text[], text, smallint, uuid, int, boolean) FROM PUBLIC;

-- core_grants_of(x, me, g, ...): what core_grant_list lists and core_grant_hidden counts for a node x the caller already may see, from
-- ONE pass of core_grant_set's body (46-links.sql) with the caller's side given: both answers as the JSON the node read builds of
-- them (NODE_REST: grants in (dst, holder, kind) order after the cursor, at most lim; hidden counts by (kind, holder_kind)). Internal.
CREATE FUNCTION core_grants_of(x uuid, me uuid, g uuid[], via boolean, ended boolean, a_dst uuid, a_holder uuid, a_kind smallint, lim int)
RETURNS TABLE (grants json, hidden json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE vs uuid[]; sid uuid[]; cid uuid[];
BEGIN
  IF me IS NULL OR x IS NULL THEN RETURN QUERY SELECT '[]'::json, '[]'::json; RETURN; END IF;
  vs := ARRAY(SELECT x UNION SELECT c.anc FROM public.closure c WHERE via AND c.node = x AND c.kind = 5 AND public.core_may_see(c.anc));
  SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid
    FROM public.core_access(vs || ARRAY(SELECT DISTINCT l.src FROM public.link_grant l WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3)) a;
  sid := coalesce(sid, '{}'); cid := coalesce(cid, '{}');
  RETURN QUERY
    WITH s AS MATERIALIZED (
      SELECT l.dst, l.src AS holder, l.kind, l.until, l.by, l.at, l.src = ANY (sid) AS readable,
             (l.src = ANY (g) AND (l.until IS NULL OR l.until > now()))                                       -- (a)
             OR l.src = me                                                                                     -- (b)
             OR (l.src = ANY (sid) AND l.dst = ANY (sid))                                                      -- (c)
             OR l.dst = ANY (cid) AS shown,                                                                    -- (d)
             CASE WHEN EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) THEN 'person'
                  WHEN EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = l.src AND m.kind = 1) THEN 'group' ELSE 'other' END AS holder_kind,
             l.src = ANY (sid) AND public.core_ended_at(l.src) IS NOT NULL AS holder_ended
        FROM public.link_grant l
       WHERE l.dst = ANY (vs) AND l.kind BETWEEN 2 AND 3 AND (ended OR l.until IS NULL OR l.until > now()))
    SELECT (SELECT coalesce(json_agg(json_build_object('dst', t.dst, 'holder', t.holder, 'kind', t.kind, 'until', t.until, 'by', t.by,
                     'at', t.at, 'readable', t.readable, 'holder_ended', t.holder_ended) ORDER BY t.dst, t.holder, t.kind), '[]')
              FROM (SELECT * FROM s WHERE s.shown AND (a_dst IS NULL OR (s.dst, s.holder, s.kind) > (a_dst, a_holder, a_kind))
                     ORDER BY s.dst, s.holder, s.kind LIMIT greatest(coalesce(lim, 0), 0)) t),
           (SELECT coalesce(json_agg(json_build_object('kind', h.kind, 'holder_kind', h.holder_kind, 'count', h.n) ORDER BY h.kind, h.holder_kind), '[]')
              FROM (SELECT s.kind, s.holder_kind, count(*) AS n FROM s WHERE NOT s.shown GROUP BY 1, 2) h);
END$$;
REVOKE ALL ON FUNCTION core_grants_of(uuid, uuid, uuid[], boolean, boolean, uuid, uuid, smallint, int) FROM PUBLIC;

-- core_nodes_read(ids, ...): for each of ids the caller may see (core_access, all at once), what the node read's first statement
-- answers of it (NODE_ONE): the head and the newest facts (as step 31 reads them), the links window as its JSON (core_link_list as
-- NODE_LINKS_WINDOW builds it, `ended` on a link whose other side is readable and has an end), grants and hidden grants
-- (core_grant_list, core_grant_hidden) and the node's own end time (core_ended_at: the caller sees x, so node_end's wall shows its
-- end). One answer per seen id, in no set order; an id not seen or NULL: none; a repeated id: one. The node read's other
-- parameters, the same for every id. Granted to core_app.
CREATE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- C16, as core_access
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- step 89 (17 Dec 2026): step 69's kind probe, per node. With kinds, when the node has fewer than 256 facts of them
           -- (counted in fact_kind_newest (node, kind, at, id), at most 256 entries read), those facts are read from that index and
           -- sorted by id: the same answer. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so a
           -- kind the node has few or none of read every fact of the node. With 256 or more, or no kinds, the walk as before.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds)
                                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, k.body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;
REVOKE ALL ON FUNCTION core_nodes_read(uuid[], bigint, text[], int, int, text[], text, smallint, uuid, int, boolean, boolean, boolean, uuid, uuid, smallint, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_nodes_read(uuid[], bigint, text[], int, int, text[], text, smallint, uuid, int, boolean, boolean, boolean, uuid, uuid, smallint, int) TO core_app;

-- core_nodes_far(nodes, far, cap, kinds, scan): step 31's read of a node's far nodes (each listed link's other side, with its last
-- fact) for many nodes in one call: each (node, far node) pair of the two arrays answered as step 31 answers it for that node: a far
-- node the caller may see, its body NULL once that node's running total of far bodies (in id order) passes cap, its last_fact only
-- with a body. Each distinct far node judged once (core_access) and its last fact read once, whichever nodes list it. Ordered by
-- node, then far node id. Granted to core_app.
CREATE FUNCTION core_nodes_far(nodes uuid[], far uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (node uuid, id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nodes IS NULL OR far IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (SELECT DISTINCT u.nd, u.e FROM unnest(nodes, far) AS u(nd, e) WHERE u.nd IS NOT NULL AND u.e IS NOT NULL),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT p.e FROM p)) a),
    e AS MATERIALIZED (
      SELECT p.nd, n.id, CASE WHEN sum(octet_length(n.body)) OVER (PARTITION BY p.nd ORDER BY n.id) <= cap THEN n.body END AS body,
             n.rev, n.by, n.at, v.chg
        FROM p JOIN v ON v.id = p.e JOIN public.node n ON n.id = v.id),
    l AS MATERIALIZED (
      SELECT k.id, lf.f FROM (SELECT DISTINCT e.id, e.chg FROM e WHERE e.body IS NOT NULL) k CROSS JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = k.id AND (k.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf)
    SELECT e.nd, e.id, e.body, e.rev, e.by, e.at, CASE WHEN e.body IS NOT NULL THEN l.f END,
           CASE WHEN e.body IS NOT NULL THEN octet_length(l.f::text) END
      FROM e LEFT JOIN l ON l.id = e.id
     ORDER BY e.nd, e.id;
END$$;
REVOKE ALL ON FUNCTION core_nodes_far(uuid[], uuid[], bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_nodes_far(uuid[], uuid[], bigint, text[], int) TO core_app;

-- ============================================================ core/sql/66-job-lease.sql
-- core/sql/66-job-lease.sql · schema step 56: a session's lease, and the cause it stamps: each write is tagged with the
-- work it was claimed for.
--
-- A declared tool may say `lease: "take"` or `lease: "end"` (core/api/toolsession.py). After a tool with lease take, the record its
-- first step edited is the session's lease, {job, rev}: the record's id and the rev the claim left. Until a tool with lease end (or
-- another take), every fact written in that session, the change records node_rec and link_rec write included, carries the lease as
-- its cause:
--   body.cause = {job, rev, session}
-- so a record's History says which claimed work wrote each change. The core names no kind here: which tools set and clear a lease is
-- what a Setup declares.
--
-- The stamp: brain-api sets core.session (transaction-local) to the session id the request carries; the trigger reads the lease
-- through core_tool_session_lease, which answers only for a session of core.caller, and only while the leased record exists. A
-- caller cannot set the cause any other way: a body with its own `cause` key is still refused (30-cause.sql), and an automation's
-- step (core.cause set) keeps its own cause; a lease does not stamp the worker's writes.
--
-- Declarations: a Setup landed on "all" may declare inbox:<name> (64-declarations.sql's keys gain one):
--   inbox:<name>   {title, kind, where, show?, lim?}   what the inbox block on tool-endpoint replies lists for a caller: find over `kind`, the
--                                                     predicate.v1 `where` with "$roles" read as the caller's roles; brain-api
--                                                     checks every field again where it reads (core/api/inbox.py)
SET ROLE core_owner;

ALTER TABLE tool_session ADD COLUMN lease jsonb;          -- {job, rev}: the record the session claimed, until a tool clears it

-- The lease of one of the caller's sessions, or NULL: not the caller's session, nothing leased, or the leased record is gone.
CREATE FUNCTION core_tool_session_lease(sid uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.lease FROM public.tool_session s
   WHERE s.id = sid AND s.caller = public.core_caller() AND s.lease IS NOT NULL
     AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = (s.lease->>'job')::uuid)
$$;
REVOKE ALL ON FUNCTION core_tool_session_lease(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_lease(uuid) TO core_app, core_rec;

-- The caller's session now has a lease on job at rev (job NULL clears it). Only a record the caller may change can be leased. True
-- when the session is the caller's; false when it is not, or does not exist.
CREATE FUNCTION core_tool_session_lease_set(sid uuid, job uuid, rev int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF job IS NOT NULL AND NOT public.core_may_change(job) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  IF job IS NOT NULL AND (rev IS NULL OR rev < 1) THEN
    RAISE EXCEPTION 'a lease names the rev the claim left' USING ERRCODE = '22023';
  END IF;
  UPDATE public.tool_session s
     SET lease = CASE WHEN job IS NULL THEN NULL ELSE jsonb_build_object('job', job::text, 'rev', rev) END, used_at = now()
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;
REVOKE ALL ON FUNCTION core_tool_session_lease_set(uuid, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tool_session_lease_set(uuid, uuid, int) TO core_app;

-- 30-cause.sql's trigger, with one case added: outside an automation, a write in a session with a lease carries it as its cause.
CREATE OR REPLACE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb; s text := current_setting('core.session', true); l jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, not a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    IF s IS NOT NULL AND s ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN   -- step 56: the session's lease
      l := public.core_tool_session_lease(s::uuid);
      IF l IS NOT NULL AND l ? 'job' AND l ? 'rev' THEN       -- record.v1 cause, the lease form: {job, rev, session}
        NEW.body := NEW.body || jsonb_build_object('cause', jsonb_build_object('job', l->'job', 'rev', l->'rev', 'session', s));
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  BEGIN j := c::jsonb; EXCEPTION WHEN others THEN j := NULL; END;
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;

-- 64-declarations.sql's key check, with inbox:<name> added
CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- 64-declarations.sql's value check, with inbox:<name>'s shape added
CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim')), false)
      THEN k || ' is {title, kind, where, show?, lim?}'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
  END $$;


-- ============================================================ core/sql/67-lease-guard.sql
-- core/sql/67-lease-guard.sql · schema step 57: what a session that had a lease may not write (10 Dec 2026, found in review: the
-- record a lease was held for does not alter the records that steer it; their owner does).
--
-- Step 56 gave a session a lease, {job, rev}, and stamps it on every fact the session writes. Here:
--   1 the mark: the first time a session is given a lease, tool_session.leased_at is set, and nothing clears it: not the lease's end,
--     not another lease. A session that had one stays marked for its whole life.
--   2 the declaration: a Setup landed on "all" may declare lease.guard:<Kind> (64-declarations.sql's keys gain one):
--       lease.guard:<Kind>   {} | {allow: {field: text, ...}}   (1 to 8 fields)
--     A marked session may not write a node of that kind, except one whose body carries every allow field at exactly that text
--     (e.g. {allow: {state: proposed}}: a marked session may propose, not keep; {}: not at all).
--   3 the refusal (SQLSTATE 42501, the API answers 403): in a marked session of core.caller (core.session, set by brain-api), and
--     outside an automation (core.cause unset: an automation's step keeps its own rights),
--       a node insert or edit of a guarded kind whose new body is not allowed; or an edit of a node whose old body is guarded and
--         not allowed (a kept one is not edited by a marked session, even back to a proposal);
--       a link added or removed whose src is a guarded node not allowed;
--       a node.end or node.unend of a guarded node not allowed.
--     No other write is refused: facts on any node, links from any other node, reads.
-- The core names no kind here: which kinds are guarded is what a Setup declares. With no lease.guard declared, nothing is refused.
SET ROLE core_owner;

ALTER TABLE tool_session ADD COLUMN leased_at timestamptz;   -- when this session first held a lease; not cleared

-- step 56's core_tool_session_lease_set, with one change: being given a lease marks the session (leased_at), for good
CREATE OR REPLACE FUNCTION core_tool_session_lease_set(sid uuid, job uuid, rev int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE done boolean;
BEGIN
  IF job IS NOT NULL AND NOT public.core_may_change(job) THEN
    RAISE EXCEPTION 'not found' USING ERRCODE = '42501';
  END IF;
  IF job IS NOT NULL AND (rev IS NULL OR rev < 1) THEN
    RAISE EXCEPTION 'a lease names the rev the claim left' USING ERRCODE = '22023';
  END IF;
  UPDATE public.tool_session s
     SET lease = CASE WHEN job IS NULL THEN NULL ELSE jsonb_build_object('job', job::text, 'rev', rev) END, used_at = now(),
         leased_at = CASE WHEN job IS NULL THEN s.leased_at ELSE coalesce(s.leased_at, now()) END
   WHERE s.id = sid AND s.caller = public.core_caller()
  RETURNING true INTO done;
  RETURN coalesce(done, false);
END$$;

-- True when this transaction writes for a session of core.caller that had a lease at any time, outside an automation
CREATE FUNCTION core_session_leased() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE s text := current_setting('core.session', true); c text := current_setting('core.cause', true);
BEGIN
  IF c IS NOT NULL AND c <> '' THEN RETURN false; END IF;
  IF s IS NULL OR s !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN false; END IF;
  RETURN EXISTS (SELECT 1 FROM public.tool_session t WHERE t.id = s::uuid AND t.caller = public.core_caller() AND t.leased_at IS NOT NULL);
END$$;
REVOKE ALL ON FUNCTION core_session_leased() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_session_leased() TO core_app, core_rec;

-- NULL when a marked session may write this body; else the kind it may not write. Reads the landed declarations (not ended).
CREATE FUNCTION core_lease_guarded(body text) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; k text; g jsonb;
BEGIN
  IF body IS NULL THEN RETURN NULL; END IF;
  BEGIN b := body::jsonb; EXCEPTION WHEN others THEN RETURN NULL; END;
  IF jsonb_typeof(b) <> 'object' OR jsonb_typeof(b->'kind') <> 'string' THEN RETURN NULL; END IF;
  k := b->>'kind';
  SELECT d.value INTO g FROM public.landed_decl d
   WHERE d.key = 'lease.guard:' || k AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup);
  IF g IS NULL THEN RETURN NULL; END IF;
  IF g ? 'allow' AND b @> (g->'allow') THEN RETURN NULL; END IF;
  RETURN k;
END$$;
REVOKE ALL ON FUNCTION core_lease_guarded(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_lease_guarded(text) TO core_app, core_rec;

-- the same for a node by its id: read as core_owner, since the end record is written as core_rec, which may not read node
CREATE FUNCTION core_lease_guarded_id(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_lease_guarded(x.body) FROM public.node x WHERE x.id = n $$;
REVOKE ALL ON FUNCTION core_lease_guarded_id(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_lease_guarded_id(uuid) TO core_app, core_rec;

CREATE FUNCTION lease_guard_node() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF NOT public.core_session_leased() THEN RETURN NEW; END IF;
  k := coalesce(public.core_lease_guarded(NEW.body), CASE WHEN TG_OP = 'UPDATE' THEN public.core_lease_guarded(OLD.body) END);
  IF k IS NOT NULL THEN
    RAISE EXCEPTION 'a session that had a lease may not write a % (lease.guard)', k USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_node BEFORE INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION lease_guard_node();

CREATE FUNCTION lease_guard_link() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE src uuid; k text;
BEGIN
  IF TG_OP = 'DELETE' THEN src := OLD.src; ELSE src := NEW.src; END IF;
  IF public.core_session_leased() THEN
    k := public.core_lease_guarded_id(src);
    IF k IS NOT NULL THEN
      RAISE EXCEPTION 'a session that had a lease may not link or unlink a % (lease.guard)', k USING ERRCODE = '42501';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_link BEFORE INSERT OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION lease_guard_link();

CREATE FUNCTION lease_guard_end() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF NOT public.core_session_leased() THEN RETURN NEW; END IF;
  k := public.core_lease_guarded_id(NEW.node);
  IF k IS NOT NULL THEN
    RAISE EXCEPTION 'a session that had a lease may not end a % (lease.guard)', k USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER lease_guard_end BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend'))
  EXECUTE FUNCTION lease_guard_end();

-- step 56's key check, with lease.guard:<Kind> added
CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^lease[.]guard:[A-Z][A-Za-z0-9]{0,63}$' THEN true
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- step 56's value check, with lease.guard:<Kind>'s shape added
CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim', 'per'))
         AND (NOT v ? 'per' OR (jsonb_typeof(v->'per') = 'string' AND v->>'per' ~ '^record([.][A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$'
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- step 63: per, a record field path (69-find-facts.sql)
      THEN k || ' is {title, kind, where, show?, lim?, per?}: per is a record field path, record.<field>[.<field>]'
    WHEN k LIKE 'lease.guard:%' AND NOT coalesce(jsonb_typeof(v) = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'allow')
         AND (NOT v ? 'allow' OR (jsonb_typeof(v->'allow') = 'object' AND (SELECT count(*) FROM jsonb_object_keys(v->'allow')) BETWEEN 1 AND 8
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'allow') e WHERE e.key !~ '^[a-z][a-z0-9_]{0,63}$' OR jsonb_typeof(e.value) <> 'string'
                                                                      OR length(e.value #>> '{}') > 200))), false)
      THEN k || ' is {} or {allow: {field: text, ...}}: 1 to 8 fields'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
  END $$;

-- ============================================================ core/sql/68-group-tools.sql
-- 68 (schema step 58): what a landed tool's `tv` means. A tool counts as the operator's when a member of the operator's group wrote
-- its current revision: the one rule core_declared (63, 64) and a node read's `vouched` already follow. core_landed_tools, the offer
-- for a caller who may not see the node it landed on (so for a landing on "all": everyone without a grant on that node), still read
-- step 16's hand-set mark (core_vouched), which nothing has set since: no tool it offered counted as the operator's.
-- As core_declared: under an automation's cause no writer is the operator. Which tools are offered is unchanged (61).
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid))
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id, t.by
$$;

-- ============================================================ core/sql/69-find-facts.sql
-- 69 (schema step 63): find reads a record's newest fact of a kind, and an inbox declaration may fold its items per a field.
-- 1. A find where (predicate.v1) may name record.facts.<kind>.<field>: the newest fact of that kind on the record (by fact id, the
--    newest write time, then id) that the caller may read (as fact_see and the node read judge it: a change-only fact needs change on the
--    node), read as its body with `at` set to the fact's own write time (UTC, RFC 3339), so record.facts.<kind>.at with past,
--    past_within, lt, gt, exists or missing says how long ago that kind was last written. Only the kinds a where names are read,
--    only for candidates the other filters have not already turned down, and each in one probe of fact_kind_newest (node, kind, at, id):
--    no scan of a record's facts. When a where names any record.facts path, record.facts in that where is this view (a body field
--    named facts is not read by it). A where without one is judged exactly as before.
-- 2. inbox:<name> may carry per: a record field path (record.<field>[.<field>], not record.facts): the items fold into one line per
--    distinct value of it, with a count and the newest item as the line (core/api/inbox.py). The value check is b2_decl_bad
--    (67-lease-guard.sql), so a declaration with a bad per is refused when it is landed.
-- Catalog and one index: nothing stored is written or changed.
SET ROLE core_owner;

CREATE INDEX fact_kind_newest ON public.fact (node, (body->>'kind'), at, id);
-- step 92: the nodes with facts of a kind, for a find whose where needs one (core_find)
CREATE INDEX fact_kind_node ON public.fact ((body->>'kind'), node);

-- the fact kinds a where reads through record.facts.<kind>[...], at any depth of all/any; '{}' when none (NULL where: none)
CREATE FUNCTION core_where_fact_kinds(w jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE t(x) AS (
    SELECT w WHERE jsonb_typeof(w) = 'object'
    UNION ALL
    SELECT e FROM t, jsonb_array_elements(CASE WHEN jsonb_typeof(coalesce(t.x -> 'all', t.x -> 'any')) = 'array'
                                               THEN coalesce(t.x -> 'all', t.x -> 'any') ELSE '[]'::jsonb END) e
     WHERE jsonb_typeof(e) = 'object')
  SELECT coalesce(array_agg(DISTINCT split_part(t.x ->> 'path', '.', 3)), '{}'::text[]) FROM t
   WHERE t.x ->> 'path' LIKE 'record.facts.%' AND split_part(t.x ->> 'path', '.', 3) <> ''
$$;
REVOKE ALL ON FUNCTION core_where_fact_kinds(jsonb) FROM PUBLIC;

-- r (a parsed record) with facts: {<kind>: <the newest fact of it n's reader may read, its body with at>} for each kind of fk; r as it is
-- when fk is empty or r is no JSON object. chg: the caller may change n (core_access); res: core_reserved_source (change-only facts)
CREATE FUNCTION core_rec_facts(r jsonb, n uuid, fk text[], chg boolean, res text[]) RETURNS jsonb LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN fk IS NULL OR cardinality(fk) = 0 OR r IS NULL OR jsonb_typeof(r) <> 'object' THEN r
    ELSE r || jsonb_build_object('facts', coalesce((
      SELECT jsonb_object_agg(k.k, f.b) FROM unnest(fk) k(k), LATERAL (
        SELECT CASE WHEN jsonb_typeof(ff.body) = 'object' THEN ff.body ELSE '{}'::jsonb END
               || jsonb_build_object('at', to_char(ff.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS b
          FROM public.fact ff
         WHERE ff.node = n AND (ff.body ->> 'kind') = k.k
           AND (coalesce(chg, false) OR NOT public.core_fact_change_only(ff.source, ff.body, coalesce(res, '{}'::text[])))
         ORDER BY ff.at DESC, ff.id DESC LIMIT 1) f), '{}'::jsonb)) END
$$;
REVOKE ALL ON FUNCTION core_rec_facts(jsonb, uuid, text[], boolean, text[]) FROM PUBLIC;

-- ============================================================ core/sql/70-order-index.sql
-- 70 (schema step 64): an index of the fields a kind's Type lists in list_orders, so a find whose where bounds such a field reads only
-- the records in that range instead of every record of the kind. Expand, then fill (like step 36's search_idx seq): this step leaves
-- the index empty and writes nothing; a kind's index is read only once a fill has covered every record of it.
-- 1. order_idx has, for each record of a kind being filled or filled, each field its Type (the operator's key type:<kind>) lists in
--    list_orders, that field's value three ways, as a where reads it: e = its epoch as the time tests read it (past, future,
--    past_within, future_within: an RFC 3339 string with a zone, or an integer as written), s = a string as lt/le/gt/ge compare strings
--    (COLLATE "C"), x = a number as they compare numbers; with the record's seq. The fields are the Type's whatever its writer
--    (core_order_fields). Owner only (like search_idx): find reads it, no caller does.
--    Step 107: a Type counts only while its current revision was written by the operator (node.by = core_operator(), that one
--    identity): a revision anyone else wrote lists no field (core_order_type), and any write of it drops its kind.
-- 2. order_fill is the fill's place, one entry a kind: absent, the kind has no index; upto, the last node the fill passed (by id); done,
--    every record of the kind has its entries. core_order_fill(kind, lim) covers the next lim nodes by id; a kind is done when a batch
--    reads fewer than lim nodes. A kind's entries and its order_fill entry go together when its Type's list_orders (or name) changes (core_order_drop):
--    the kind is read the old way again until a fill covers it anew.
-- 3. Kept by the write path, for a kind with an order_fill entry: a record's entries are made again whenever its body is written (create,
--    edit, a revision restored, erase: node_order_idx), and go with the record (node_order_idx on its delete: no key into node, as
--    node_end, so step 64 leaves node's catalog as it was). A record write or delete takes a shared lock
--    on its kind (its old kind too) and a fill batch or a drop an exclusive one, so a record written during a fill is indexed by the body
--    it commits: the fill reads it after the write commits, or the write adds its entries after the batch commits.
-- 4. core_find and core_find_sorted (55-end.sql) take their candidates from it when a kind is named, no words are, the kind is done,
--    and the where's top level `all` bounds a listed field (core_order_field): the index range, by seq, past the cursor, at most scan
--    (sorted: most + 1), in place of every entry of the kind. Every filter after it runs as before (access, inside, held, ended, the
--    whole where), so the answer is the same records; only fewer candidates are read. A kind not done is read as before.
--    Step 66: an item that limits a listed field to a set of values (eq a string or a number, in such values, or an any of those on
--    the one field: core_order_eq), in the top-level `all` or as the where itself, is read the same way: the entries of those values (s
--    or x), by seq, through the same indexes, before any range. The kind's own fill serves it (step 65): no new entries, no new fill.
-- 5. The fill's caller: none yet. No caller ships with this step (no grant beyond the owner); every kind is read the old way until
--    a later change runs core_order_fill.
SET ROLE core_owner;

CREATE TABLE order_idx (
  node  uuid NOT NULL,                     -- no key into node (as node_end): node_order_idx drops a record's entries when it goes
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  s     text COLLATE "C",
  x     numeric,
  PRIMARY KEY (node, field)
);
CREATE INDEX order_idx_e ON order_idx (kind, field, e) INCLUDE (seq, node) WHERE e IS NOT NULL;
CREATE INDEX order_idx_s ON order_idx (kind, field, s) INCLUDE (seq, node) WHERE s IS NOT NULL;
CREATE INDEX order_idx_x ON order_idx (kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
ALTER TABLE order_idx ENABLE ROW LEVEL SECURITY; ALTER TABLE order_idx FORCE ROW LEVEL SECURITY;   -- owner only, like search_idx
CREATE TABLE order_fill (
  kind text PRIMARY KEY,
  upto uuid,
  done boolean NOT NULL DEFAULT false
);
ALTER TABLE order_fill ENABLE ROW LEVEL SECURITY; ALTER TABLE order_fill FORCE ROW LEVEL SECURITY;

-- the name of the Type r (a parsed body) is, when node n is at the operator's key type:<name>, whoever wrote it; else NULL (step 107)
CREATE FUNCTION core_order_named(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

-- the name of the Type r (a parsed body) is, when node n is at the operator's key type:<name> and the operator wrote its current
-- revision (step 107: node.by = core_operator(), that one identity, not a member of its group); else NULL
CREATE FUNCTION core_order_type(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_order_named(n, r) WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = n AND x.by = public.core_operator())
$$;

-- the field names a parsed Type body lists in list_orders, sorted, once each ('{}' when none)
CREATE FUNCTION core_order_list(r jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT f.v ->> 0 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r -> 'list_orders') = 'array' THEN r -> 'list_orders'
                                                                       ELSE '[]'::jsonb END) f(v)
                WHERE jsonb_typeof(f.v) = 'string' AND (f.v ->> 0) ~ '^[A-Za-z_][A-Za-z0-9_]{0,63}$' ORDER BY 1)
$$;

-- the fields the Type at the operator's key type:<k> lists in list_orders, while the operator wrote its current revision ('{}'
-- when none, or when another wrote it: core_order_type)
CREATE FUNCTION core_order_fields(k text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT public.core_order_list(t.r) FROM (SELECT n.id, public.b2_json(n.body) AS r FROM public.node n
                     WHERE k IS NOT NULL AND length(k) BETWEEN 1 AND 94 AND public.core_operator() IS NOT NULL
                       AND n.id = public.core_key_id_of(public.core_operator(), 'type:' || k)) t
                    WHERE public.core_order_type(t.id, t.r) = k), '{}'::text[])
$$;

-- the kind a body is indexed under, as core_find_terms names it ('#kind:<kind>'), or NULL
CREATE FUNCTION core_order_kind(r jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(r -> 'kind') = 'string' AND length(r ->> 'kind') BETWEEN 1 AND 94 THEN r ->> 'kind' END
$$;

-- the entries of one record: r its parsed body (b2_json), b its text, fs the fields; a field whose value is no string or number has none
CREATE FUNCTION core_order_rows(n uuid, q bigint, b text, r jsonb, k text, fs text[])
RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, s text, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n, f, k, q,
         CASE jsonb_typeof(r -> f)
           WHEN 'string' THEN CASE WHEN (r ->> f) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                                    AND substr(r ->> f, 18, 2) <> '60' AND pg_input_is_valid(r ->> f, 'timestamptz')
                               THEN extract(epoch FROM (r ->> f)::timestamptz) END      -- core_when_rec's own reading: keep the two the same
           WHEN 'number' THEN public.core_epoch(b::json #> ARRAY[f]) END,
         CASE WHEN jsonb_typeof(r -> f) = 'string' THEN r ->> f END,
         CASE WHEN jsonb_typeof(r -> f) = 'number' THEN (r -> f)::numeric END
    FROM unnest(fs) f WHERE jsonb_typeof(r -> f) IN ('string', 'number')
$$;

-- the entries of the kinds ks and their order_fill entries gone: those kinds are read the old way until a fill covers them again. Rows changed.
CREATE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  DELETE FROM public.order_idx WHERE kind = ANY (ks); GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.order_fill WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

-- a record's entries made again (its body was written), for a kind with an order_fill entry; a Type at its kind's key whose list_orders
-- (or name) changed drops its kind's index (core_order_drop), and its old name's when it left it; a record deleted drops its entries.
-- Step 107: any write of a node at a type:<name> key drops that kind, whatever it changed: a write by another turns them into its
-- writer, so its list counts no more (core_order_type) until the operator writes it again, and a fill then starts anew.
CREATE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[];
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    k0 := public.core_order_kind(public.b2_json(OLD.body));
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.order_idx WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_named(NEW.id, r);
  IF TG_OP = 'UPDATE' THEN o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o); END IF;
  IF tn IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn]); END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF TG_OP = 'UPDATE' THEN DELETE FROM public.order_idx WHERE node = NEW.id; END IF;
  IF k IS NOT NULL AND EXISTS (SELECT 1 FROM public.order_fill f WHERE f.kind = k) THEN
    fs := public.core_order_fields(k);
    IF cardinality(fs) > 0 THEN
      INSERT INTO public.order_idx (node, field, kind, seq, e, s, x) SELECT * FROM public.core_order_rows(NEW.id, NEW.seq, NEW.body, r, k, fs)
        ON CONFLICT DO NOTHING;
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();

-- deploy/bin/verify's check (core_report.verify_report runs every core_*check): order_idx entries whose node is gone, 0 when none.
-- node_order_idx removes them on a delete; a TRUNCATE or a replica-mode restore skips it (core_order_cands reads past them anyway)
CREATE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.order_idx o WHERE NOT EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)
$$;
REVOKE ALL ON FUNCTION core_order_idx_check() FROM PUBLIC;

-- the fill of kind k: the entries of the next lim nodes by id past order_fill's upto (it writes the kind's order_fill entry on its first
-- batch, so writes keep the kind's entries from then on), and done once a batch reads fewer than lim nodes. Returns the entries it wrote, 0 when a
-- write of the kind has its lock (the fill yields: call again later) or k's Type lists no field, NULL once done. Resumable and
-- idempotent: a batch commits with its upto; a batch again writes nothing twice. No caller yet (header, 5).
CREATE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.order_fill f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim);
  INSERT INTO public.order_idx (node, field, kind, seq, e, s, x)
    SELECT o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.order_fill (kind, upto, done) VALUES (k, ns[cardinality(ns)], coalesce(cardinality(ns), 0) < lim)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- true when one where item bounds its field (core_order_field says how)
CREATE FUNCTION core_order_bounds(i jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_typeof(i) = 'object' AND coalesce(i ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
     AND (i ->> 'op' IN ('past', 'future')
          OR (i ->> 'op' IN ('past_within', 'future_within') AND jsonb_typeof(i -> 'value') = 'number')
          OR (i ->> 'op' IN ('lt', 'le', 'gt', 'ge') AND jsonb_typeof(i -> 'value') IN ('string', 'number')))
$$;

-- the field one where item limits to a set of values (step 66), or NULL: an item eq with a string or a number, an item in with a non-empty
-- array of strings and numbers, or an any of such items all on the one field (an object with all or any is a group, as core_when_rec reads
-- it: an all is not one). A record matches such an item only when its field is a string or a number of the set, so the field's
-- order_idx entries with s or x in the set (core_order_cands) are a superset of the matches; core_when_rec still judges each.
CREATE FUNCTION core_order_eq(i jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN count(*) > 0 AND count(*) = count(l.f) AND count(DISTINCT l.f) = 1 THEN min(l.f) END
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(i) IS DISTINCT FROM 'object' OR i ? 'all' THEN '[]'::jsonb
                                   WHEN i ? 'any' THEN CASE WHEN jsonb_typeof(i -> 'any') = 'array' THEN i -> 'any' ELSE '[]'::jsonb END
                                   ELSE jsonb_build_array(i) END) a(v)
    LEFT JOIN LATERAL (
      SELECT substr(a.v ->> 'path', 8) AS f
       WHERE jsonb_typeof(a.v) = 'object' AND NOT (a.v ? 'all' OR a.v ? 'any')
         AND coalesce(a.v ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
         AND ((a.v ->> 'op' = 'eq' AND jsonb_typeof(a.v -> 'value') IN ('string', 'number'))
              OR (a.v ->> 'op' = 'in' AND jsonb_typeof(a.v -> 'value') = 'array' AND jsonb_array_length(a.v -> 'value') > 0
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(a.v -> 'value') y WHERE jsonb_typeof(y) NOT IN ('string', 'number'))))) l ON true
$$;

-- the where's items find reads candidates by: its top-level all's, or the where itself as one item when it is an any (core_when_rec: all
-- first); '[]' else
CREATE FUNCTION core_order_items(w jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' WHEN jsonb_typeof(w) = 'object' AND NOT w ? 'all' AND w ? 'any' THEN jsonb_build_array(w)
              ELSE '[]'::jsonb END
$$;

-- the field of the where's items (core_order_items) that kind k's Type lists and one item limits to a set of values (core_order_eq), else
-- the first that one bounds; or NULL, also while kind k is not done (order_fill): then find reads its candidates as before. An item
-- bounds when its path is record.<field> and its op is past, future, past_within or future_within (with a number), or lt, le, gt or ge
-- with a string or a number; a group (all or any) does not bound. record.facts is never one (step 63 reads it from the facts).
-- Step 66: the sets, and an any at the top; before, only the top-level all's bounds.
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.order_fill d WHERE d.kind = k AND d.done) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k whose field f is inside every bound and in every set the where's items (core_order_items) put on it: by seq
-- (up: ascending), past `below` when given, at most n. A superset of the records the where matches; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lx text;
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.order_idx o WHERE o.kind = %L AND o.field = %L'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(public.core_order_items(w)) a LOOP
    IF public.core_order_eq(i) = f THEN   -- step 66: a set: its strings by s, its numbers by x
      SELECT string_agg(DISTINCT format('%L', y #>> '{}'), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%s', y::numeric), ', ') FILTER (WHERE jsonb_typeof(y) = 'number') INTO ls, lx
        FROM jsonb_array_elements(CASE WHEN i ? 'any' THEN i -> 'any' ELSE jsonb_build_array(i) END) e(x),
             jsonb_array_elements(CASE WHEN e.x ->> 'op' = 'in' THEN e.x -> 'value' ELSE jsonb_build_array(e.x -> 'value') END) y;
      t := t || ' AND (' || concat_ws(' OR ', CASE WHEN ls IS NOT NULL THEN 'o.s IN (' || ls || ')' END,
                                             CASE WHEN lx IS NOT NULL THEN 'o.x IN (' || lx || ')' END) || ')';
      CONTINUE;
    END IF;
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ? 'all' OR i ? 'any' OR i ->> 'path' <> 'record.' || f;
    o := i ->> 'op'; v := i -> 'value';
    t := t || CASE o
      WHEN 'past' THEN format(' AND o.e <= %s', now_s)
      WHEN 'future' THEN format(' AND o.e > %s', now_s)
      WHEN 'past_within' THEN format(' AND o.e <= %s AND o.e >= %s', now_s, now_s - v::numeric)
      WHEN 'future_within' THEN format(' AND o.e > %s AND o.e <= %s', now_s, now_s + v::numeric)
      ELSE CASE WHEN jsonb_typeof(v) = 'string'
                THEN format(' AND o.s %s %L COLLATE "C"', CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END, v #>> '{}')
                ELSE format(' AND o.x %s %s', CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END, v::numeric) END END;
  END LOOP;
  t := t || CASE WHEN below IS NULL THEN '' WHEN up THEN format(' AND o.seq > %s', below) ELSE format(' AND o.seq < %s', below) END
       || CASE WHEN up THEN ' ORDER BY o.seq' ELSE ' ORDER BY o.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  RETURN QUERY EXECUTE t;
END$$;
REVOKE ALL ON FUNCTION core_order_named(uuid, jsonb), core_order_type(uuid, jsonb), core_order_list(jsonb), core_order_fields(text), core_order_kind(jsonb), core_order_rows(uuid, bigint, text, jsonb, text, text[]),
  core_order_drop(text[]), core_order_fill(text, int), core_order_field(text, jsonb), core_order_bounds(jsonb), core_order_cands(text, text, jsonb, bigint, boolean, int),
  core_order_eq(jsonb), core_order_items(jsonb) FROM PUBLIC;

-- ============================================================ core/sql/71-account-in.sql
-- core/sql/71-account-in.sql · schema step 67 (12 Dec 2026): a new account's node filed `in` a collection its declaration names.
-- A new account's declaration (the key read below) may carry "in": [<collection id>, ...] (at most 4). Sign-in writes the node at <key> in the Person's own account
-- group's key space and the rights the entry names (signin.account_nodes); the `in` link from that node to a collection needs change
-- on the collection (link_rights), which the Person lacks, so it is written here, as the Person, only when filing gives nobody
-- a right they did not already get from the same entry's declared rights:
--   * the target is named in that landed declaration (core_declarations(): public, landed by the operator);
--   * the target's body kind is Collection, it is not ended, not a person and not a group;
--   * every live see or change holder on the target and on every collection it is in (kinds 2 and 3, unexpired) is one of the entry's
--     rights groups (its rights and each account.right:<key>:<group>), and a holder of change there is given change by the entry
--     (sight through a container is see; change through a container is change: 05-access.sql);
--   * the source is the node at <key> in the Person's own account group's key space, the Person made it, it is not ended, and it is
--     not a person or a group; the Person may change it, is not ended and is not a bounded caller.
-- Only kind 5, only that source. The link is the Person's (link.by), so the sweep leaves it (the creator's own filing, 27-filing).
-- Depth stays the depth trigger's (04-closure.sql); the B2 checks and every other link trigger still judge the insert; only link_rights' "change
-- on the collection" is replaced by the check above, through the owner's one-transaction mark (core_sweeping, as core_filing_repair).
-- core_account_in_why(person, key, target): NULL when the target may be filed (person NULL: the declaration alone), else why not;
-- it judges only a target the declaration names. core_account_in(person, key, target): 'filed', 'there' (a live link already), or why
-- not; nothing written then. Called by the Person (sign-in) or by a member of the operator's group for a Person (the backfill,
-- connections.rights_all), as core_account_rights. The core names no kind of record or key here: only what is declared.
SET ROLE core_owner;

CREATE FUNCTION core_account_in_why(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; tb jsonb; see uuid[]; chg uuid[]; ts uuid[]; was text := current_setting('core.caller', true); g uuid; n uuid; me uuid := public.core_caller();
BEGIN
  IF k IS NULL OR k !~ '^[a-z][a-z0-9_-]{0,63}$' OR target IS NULL THEN RETURN 'not declared'; END IF;
  SELECT x.value INTO d FROM public.core_declarations() x WHERE x.key = 'account.new:' || k;
  IF d IS NULL OR jsonb_typeof(d->'in') IS DISTINCT FROM 'array' OR jsonb_array_length(d->'in') > 4
     OR NOT (d->'in') @> to_jsonb(ARRAY[target::text]) THEN RETURN 'not declared'; END IF;
  -- the entry's rights groups: its own rights, then each account.right:<key>:<group> another setup declared (connections.new_account)
  SELECT coalesce(array_agg((r->>'group')::uuid) FILTER (WHERE r->>'kind' IN ('see', 'change')), '{}'),
         coalesce(array_agg((r->>'group')::uuid) FILTER (WHERE r->>'kind' = 'change'), '{}')
    INTO see, chg
    FROM (SELECT r FROM jsonb_array_elements(CASE WHEN jsonb_typeof(d->'rights') = 'array' THEN d->'rights' ELSE '[]' END) r
           WHERE jsonb_typeof(r) = 'object' AND r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
          UNION ALL
          SELECT jsonb_build_object('group', split_part(x.key, ':', 3), 'kind', x.value->>'kind') FROM public.core_declarations() x
           WHERE x.key LIKE 'account.right:' || k || ':%' AND split_part(x.key, ':', 3) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') q;
  SELECT public.b2_json(t.body) INTO tb FROM public.node t WHERE t.id = target;
  IF tb IS NULL OR tb->>'kind' IS DISTINCT FROM 'Collection' THEN RETURN 'not a collection'; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = target) THEN RETURN 'ended'; END IF;
  IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = target) OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = target AND l.kind = 1) THEN
    RETURN 'not a collection';
  END IF;
  ts := ARRAY[target] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = target AND c.kind = 5);
  IF EXISTS (SELECT 1 FROM public.link l WHERE l.dst = ANY (ts) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
              AND NOT (l.src = ANY (CASE WHEN l.kind = 3 THEN chg ELSE see END))) THEN
    RETURN 'a holder outside the declared rights';
  END IF;
  IF person IS NULL THEN RETURN NULL; END IF;
  IF me IS DISTINCT FROM person AND NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'only the Person, or the operator for a Person, reads why' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = person) THEN
    RETURN 'not a person';
  END IF;
  g := public.core_key_id_of(person, 'account-group:' || person::text);
  n := public.core_space_key_id(g, k);
  IF NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = n) THEN RETURN 'no node'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder = person)
     OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n)
     OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = 1) THEN RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', person::text, true);
  IF NOT public.core_may_change(n) THEN PERFORM set_config('core.caller', coalesce(was, ''), true); RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN NULL;
END$$;

CREATE FUNCTION core_account_in(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); was text := current_setting('core.caller', true); why text; n uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR public.core_bounded_until() IS NOT NULL
     OR NOT (me = person OR public.core_is_operator(me)) THEN
    RAISE EXCEPTION 'only the Person, or the operator for a Person, files its account node' USING ERRCODE = '42501';
  END IF;
  why := public.core_account_in_why(person, k, target);
  IF why IS NOT NULL THEN RETURN why; END IF;
  n := public.core_space_key_id(public.core_key_id_of(person, 'account-group:' || person::text), k);
  IF EXISTS (SELECT 1 FROM public.link l WHERE l.src = n AND l.dst = target AND l.kind = 5 AND (l.until IS NULL OR l.until > now())) THEN
    RETURN 'there';
  END IF;
  BEGIN
    INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
    PERFORM set_config('core.caller', person::text, true);         -- the Person's link (link.by), as at sign-in
    PERFORM set_config('core.sweep', '1', true);                   -- link_rights: the check above stands for "change on the collection"
    INSERT INTO public.link (src, dst, kind) VALUES (n, target, 5);
    PERFORM set_config('core.sweep', '', true);
    PERFORM set_config('core.caller', coalesce(was, ''), true);
    DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  EXCEPTION WHEN OTHERS THEN                                       -- the depth trigger, a B2 check, ...: nothing written, the mark undone with it
    RETURN 'refused: ' || left(SQLERRM, 200);
  END;
  RETURN 'filed';
END$$;

REVOKE EXECUTE ON FUNCTION core_account_in_why(uuid, text, uuid), core_account_in(uuid, text, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_account_in_why(uuid, text, uuid), core_account_in(uuid, text, uuid) TO core_app;

-- ============================================================ core/sql/72-tally.sql
-- core/sql/72-tally.sql · schema step 68 (12 Dec 2026), step 70 (13 Dec 2026), step 73 (14 Dec 2026): tally, a count of the nodes
-- find answers, grouped by a time bucket in the database; since step 70 also a value of one field over them (of, agg) and a grouping
-- by one field's value (byp); since step 73 by a pair of fields' values (byp with byp2).
-- core_tally(kind, cond, tp, u, hrs, bef, sp, step, most_read, most, ofp, agg, byp, most_groups, most_cells, byp2)
--   -> {buckets: [{at, n, split, v?, split_v?, groups?, other?}], scanned, partial, skipped?}
--   * the nodes are core_find's own (47-find.sql, 55-end.sql): the same keys, candidates, core_access, ended and where, read with
--     core_find itself (kind, no words, cond, not ended, newest first) at most step entries a call, on past each scan bound in the
--     same call, until the index has no more or most_read entries were judged: then partial is true. A node find would hide is not
--     counted, ever.
--   * tp (a record path, 1 to 6 names), u (hour | day | week | month) and hrs (hours, with bef hours before now): the window
--     [now - bef - hrs, now - bef]. cond gets one more item, past_within (hrs + bef) hours on tp (so a listed field reads its index
--     range: 70-order-index.sql), and a node counts in the bucket date_trunc(u, its time) in UTC (a week starts Monday). Every
--     bucket from the window's first to its last is answered, empty ones with 0; more than `most` buckets: 54000, nothing read.
--     tp NULL (with u and hrs): one bucket, at NULL.
--   * sp: at most 8 predicate.v1 conditions; a node counts for every one it passes (core_when_rec over the record as find reads it,
--     record.facts.<kind> through core_rec_facts with the caller's own right), each on its own.
--   * scanned: the nodes find answered (each one the caller may see and the where passes); not a count of hidden ones.
--   * step 70, ofp (a record path, 1 to 6 names) with agg (count | sum | least | most | latest; both or neither): each bucket, each
--     group and other get v beside n, and split_v (one v for each sp condition) beside split. The value is the record's at ofp, read
--     from the record as find reads it, only on the nodes counted. count: the nodes whose value is there (not missing, not JSON null);
--     sum, least, most: over values that are JSON numbers, exact (numeric), answered as text (brain-api answers a whole one as an
--     integer); sum of none is "0", the others of none null. latest: the value on the counted node with the newest time (tp), ties by
--     the greater node id; with no tp, the node newest in find's own order (its index seq, as find answers newest first), ties the
--     same; a node whose value is missing or JSON null is passed over. A counted node whose value does not serve agg (missing, null,
--     or not a number for sum, least, most) adds 1 to the top-level skipped, and its n still counts.
--   * step 70, byp (a record path, 1 to 6 names) with most_groups and most_cells: inside each bucket the nodes are grouped by that
--     field's value as text (#>>; missing or JSON null: the group null); the most_groups groups of the greatest n (ties by value, in
--     byte order, null last) are answered in groups [{value, n, v?, split?, split_v?}], the rest folded into other {groups (how many
--     folded), n, v?, split?, split_v?}. Cells: each bucket counts as its groups plus other, at least 1; more than most_cells: 54000.
--   * with no ofp, agg and byp the answer is the step-68 answer, byte for byte.
--   * step 73, byp2 (a record path, 1 to 6 names, only with byp): a group is the pair (byp's value, byp2's value), each as text as
--     byp's is; ranked the same way (greatest n, ties by the first value, then the second, byte order, null last), each group
--     answered with value2 beside value. With no byp2 the answer is the step-70 answer, byte for byte.
-- Reads only; writes nothing. The core names no kind or field here.
SET ROLE core_owner;

CREATE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int,
                           ofp text[] DEFAULT NULL, agg text DEFAULT NULL, byp text[] DEFAULT NULL, most_groups int DEFAULT NULL,
                           most_cells int DEFAULT NULL, byp2 text[] DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; sqs bigint[] := '{}'; got uuid[]; gots bigint[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint;
        judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb; ncell bigint;
        vz jsonb := CASE agg WHEN 'count' THEN '0'::jsonb WHEN 'sum' THEN '"0"'::jsonb ELSE 'null'::jsonb END;   -- v of no node
        z0 jsonb; zv jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784))
     OR (ofp IS NULL) <> (agg IS NULL)
     OR (agg IS NOT NULL AND (agg NOT IN ('count', 'sum', 'least', 'most', 'latest') OR coalesce(cardinality(ofp), 0) NOT BETWEEN 1 AND 6))
     OR (byp IS NOT NULL AND (coalesce(cardinality(byp), 0) NOT BETWEEN 1 AND 6 OR coalesce(most_groups, 0) < 1 OR coalesce(most_cells, 0) < 1))
     OR (byp2 IS NOT NULL AND (byp IS NULL OR coalesce(cardinality(byp2), 0) NOT BETWEEN 1 AND 6))
     THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial).
  -- Each node's seq with it (find's own order: latest with no tp)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), coalesce(array_agg(f.seq) FILTER (WHERE f.id IS NOT NULL), '{}'),
           count(f.id)::int, (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, gots, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; sqs := sqs || gots; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  z0 := (SELECT coalesce(jsonb_agg(0), '[]'::jsonb) FROM generate_series(1, np));
  zv := (SELECT coalesce(jsonb_agg(vz), '[]'::jsonb) FROM generate_series(1, np));
  -- the count, grouped here: each node once (core_access again, the right find judged it with), its time, each of sp, its group and value.
  -- A bucket's key is its time, or 'infinity' for the one bucket with no tp (answered at null), so every match below is an equality
  WITH q AS (SELECT z.zi, max(z.zs) AS sq FROM unnest(ids, sqs) z(zi, zs) GROUP BY z.zi),
  r AS (
    SELECT v.id, v.body, a.chg, q.sq,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM public.core_access(ARRAY(SELECT q.zi FROM q)) a JOIN public.node v ON v.id = a.id JOIN q ON q.zi = v.id),
  b AS (
    SELECT r.id, r.sq, r.e,
           CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') ELSE 'infinity'::timestamp END AS at,
           ARRAY(SELECT public.core_when_rec(public.core_rec_facts(r.j, r.id, fk, r.chg, res), r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h,
           CASE WHEN byp IS NOT NULL THEN r.j #>> byp END AS gv, CASE WHEN byp2 IS NOT NULL THEN r.j #>> byp2 END AS gv2,
           CASE WHEN ofp IS NOT NULL THEN r.j #> ofp END AS x
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  -- each node's group size first (a window over b itself), then the groups ranked on it: greatest n first, ties by value, null last
  bk AS (SELECT b.*, count(*) OVER (PARTITION BY b.at, b.gv, b.gv2) AS gk_n FROM b),
  bx AS (
    SELECT bk.*, CASE WHEN agg NOT IN ('count', 'latest') THEN coalesce(jsonb_typeof(bk.x) = 'number', false)
                      ELSE coalesce(jsonb_typeof(bk.x) <> 'null', false) END AS ok,
           CASE WHEN jsonb_typeof(bk.x) = 'number' THEN bk.x::numeric END AS xn,
           CASE WHEN byp IS NOT NULL THEN dense_rank() OVER (PARTITION BY bk.at ORDER BY bk.gk_n DESC, bk.gv COLLATE "C" NULLS LAST,
                                                                 bk.gv2 COLLATE "C" NULLS LAST) END AS rk
      FROM bk),
  ex AS (
    SELECT bx.*, l.lvl, l.gk, l.gk2, l.grk, p.i
      FROM bx
      CROSS JOIN LATERAL (SELECT 'b'::text AS lvl, NULL::text AS gk, NULL::text AS gk2, NULL::bigint AS grk
                          UNION ALL SELECT CASE WHEN bx.rk <= most_groups THEN 'g' ELSE 'o' END, CASE WHEN bx.rk <= most_groups THEN bx.gv END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.gv2 END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.rk END WHERE byp IS NOT NULL) l
      CROSS JOIN LATERAL (SELECT 0 AS i UNION ALL SELECT g.i FROM generate_series(1, np) g(i) WHERE bx.h[g.i] = 1) p),
  ag AS (
    SELECT ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i, count(*) AS n, max(ex.rk) AS mrk,
           CASE agg WHEN 'count' THEN to_jsonb(count(*) FILTER (WHERE ex.ok))
                    WHEN 'sum' THEN to_jsonb(coalesce(sum(ex.xn) FILTER (WHERE ex.ok), 0)::text)
                    WHEN 'most' THEN to_jsonb(max(ex.xn) FILTER (WHERE ex.ok)::text)
                    WHEN 'latest' THEN (array_agg(ex.x ORDER BY ex.e DESC NULLS LAST, CASE WHEN tp IS NULL THEN ex.sq END DESC NULLS LAST, ex.id DESC)
                                          FILTER (WHERE ex.ok))[1]
                    WHEN 'least' THEN to_jsonb(((array_agg(ex.xn ORDER BY ex.xn) FILTER (WHERE ex.ok))[1])::text) END AS v
      FROM ex GROUP BY ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i),
  rw AS (
    SELECT ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk, max(ag.n) FILTER (WHERE ag.i = 0) AS n, max(ag.mrk) AS mrk,
           (array_agg(ag.v) FILTER (WHERE ag.i = 0))[1] AS v,
           coalesce(jsonb_object_agg(ag.i::text, ag.n) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sn,
           coalesce(jsonb_object_agg(ag.i::text, coalesce(ag.v, 'null'::jsonb)) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sv
      FROM ag GROUP BY ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk),
  ro AS (
    SELECT rw.at, rw.lvl, rw.gk, rw.gk2, rw.grk, rw.n, rw.mrk,
           jsonb_build_object('n', rw.n) || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(rw.v, vz)) END AS nv,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sn -> g.i::text, '0'::jsonb) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sa,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sv -> g.i::text, vz) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sva
      FROM rw),
  -- a group's or other's split (and split_v) only with sp; a bucket's split always, as at step 68
  gs AS (
    SELECT ro.*, ro.nv || CASE WHEN np = 0 THEN '{}'::jsonb ELSE jsonb_build_object('split', ro.sa)
                            || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('split_v', ro.sva) END END AS o
      FROM ro WHERE ro.lvl <> 'b'),
  gj AS (SELECT gs.at, jsonb_agg(jsonb_build_object('value', gs.gk)
                                  || CASE WHEN byp2 IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value2', gs.gk2) END || gs.o ORDER BY gs.grk) AS groups,
                count(*) AS k
           FROM gs WHERE gs.lvl = 'g' GROUP BY gs.at),
  oj AS (SELECT gs.at, jsonb_build_object('groups', gs.mrk - most_groups) || gs.o AS o FROM gs WHERE gs.lvl = 'o'),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT 'infinity'::timestamp WHERE u IS NULL)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(
           jsonb_build_object('at', CASE WHEN u IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
                              'n', coalesce(tb.n, 0), 'split', coalesce(tb.sa, z0))
           || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(tb.nv -> 'v', vz), 'split_v', coalesce(tb.sva, zv)) END
           || CASE WHEN byp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(gj.groups, '[]'::jsonb)) END
           || CASE WHEN oj.o IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', oj.o) END ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
         || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM bx WHERE NOT bx.ok)) END,
         sum(greatest(1, coalesce(gj.k, 0) + CASE WHEN oj.o IS NULL THEN 0 ELSE 1 END))
    INTO out, ncell
    FROM s LEFT JOIN ro tb ON tb.at = s.at AND tb.lvl = 'b' LEFT JOIN gj ON gj.at = s.at LEFT JOIN oj ON oj.at = s.at;
  IF byp IS NOT NULL AND ncell > most_cells THEN
    RAISE EXCEPTION 'tally: more than % cells', most_cells USING ERRCODE = '54000';
  END IF;
  RETURN out;
END$$;

REVOKE ALL ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int, text[]) TO core_app;

-- ============================================================ core/sql/73-claim-class.sql
-- core/sql/73-claim-class.sql · the claim takes event items before schedule items, from an index (schema step 74, worker-priority,
-- 14 Dec 2026). Why: the worker ground hourly for_each no-ops at 0.1-0.8 s each, claimed in seq order ahead of the events queued
-- after them; a hook event from 15:39 waited behind them, the frontier ~56 minutes behind and growing.
-- queue_open (22) gains two derived columns, written when its row is written and never by an application role:
--   sched  the item's class: true when the item's body, parsed, has a top-level "trigger" that starts with every/ (the worker's
--          every and for_each slot items, their retries, agains and nexts); anything else (an event's item, a body that is no JSON
--          object or has no trigger, a trigger nested inside an event's input) is false, the first class;
--   seq    the item's node.seq when its row was written: the order within a class, as core_claim's order before (nn.seq).
-- A BEFORE INSERT trigger fills both on every insert path (the `in` link trigger, a done fact removed, the repair), so no
-- function of 22 changes. Rows made before this step hold the defaults (false, NULL): core_claim classes them lazily, up to
-- CLASS_BATCH rows of its queue a call (the same derived values the trigger writes; queue_open is rebuildable, never content).
-- core_claim walks the index (queue, sched, seq, item) in its order: no sort of the queue's open items, the first claimable row ends
-- the walk. An unclassed row (seq NULL) sorts after the classed rows of its class until a claim classes it.
SET ROLE core_owner;

ALTER TABLE queue_open ADD COLUMN sched boolean NOT NULL DEFAULT false, ADD COLUMN seq bigint;
CREATE INDEX queue_open_claim ON queue_open (queue, sched, seq, item);
CREATE INDEX queue_open_unclassed ON queue_open (queue) WHERE seq IS NULL;

-- the class of a body: its top-level trigger, parsed (b2_json: a body that is no JSON object is NULL); the strpos test first, so a
-- body with no "trigger" text at all is never parsed
CREATE FUNCTION core_item_sched(b text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(strpos(b, '"trigger"') > 0 AND left(public.b2_json(b)->>'trigger', 6) = 'every/', false)
$$;

CREATE FUNCTION queue_open_class() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s bigint;
BEGIN
  SELECT n.body, n.seq INTO b, s FROM public.node n WHERE n.id = NEW.item;
  NEW.seq := s; NEW.sched := public.core_item_sched(b);
  RETURN NEW;
END$$;
CREATE TRIGGER queue_open_class BEFORE INSERT ON queue_open FOR EACH ROW EXECUTE FUNCTION queue_open_class();
REVOKE EXECUTE ON FUNCTION core_item_sched(text), queue_open_class() FROM PUBLIC;

-- F2 + worker-priority: open items in two classes, each in the core's order (seq), never by id; the walk is the index's own order
CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  -- rows written before step 74: classed here, CLASS_BATCH (500) a call, rows another claim holds skipped
  UPDATE public.queue_open o SET seq = n.seq, sched = public.core_item_sched(n.body) FROM public.node n
   WHERE n.id = o.item AND o.queue = core_claim.queue AND o.seq IS NULL
     AND o.item IN (SELECT c.item FROM public.queue_open c WHERE c.queue = core_claim.queue AND c.seq IS NULL LIMIT 500 FOR UPDATE SKIP LOCKED);
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim.queue ORDER BY o.sched, o.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

-- ============================================================ core/sql/74-release.sql
-- core/sql/74-release.sql · core_release (step 75, 15 Dec 2026): the claimer gives back an item it claimed and has not started.
-- Why: the worker claims an item with a lease of an hour (S4: longer than the longest run), and hands an item whose trigger node a
-- runner already holds to that runner to run next (queue-first, HELD_MAX). A process that stops (a roll, a restart) used to leave every
-- item handed and not started to its lease, so a roll stranded them for up to an hour. Now it gives each back: the item is claimable at
-- once, by any worker. An item a runner has begun is not given back; its run ends or its lease runs out, as before.
-- How: the lease is the newest 'lease' fact of source queue (core_queue_state). Giving it back writes one more lease fact with the same
-- lease id and an until of now, so the item's live lease has run out: core_claim takes it on its next call (until > now() is false),
-- core_done refuses the given-back lease (until <= clock_timestamp()). No other function changes; no row is rewritten.
-- Only the claimer gives back its own live lease, as core_done checks it (step 11): the caller may change the item, the item is not
-- done, the lease named is the item's newest, still live, and its fact's writer is the caller. Anything else answers false and writes
-- nothing (stopping is best effort: a lease that ran out or was taken again is no longer the caller's to give).
SET ROLE core_owner;

CREATE FUNCTION core_release(item uuid, lease uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done OR st.lease IS DISTINCT FROM core_release.lease OR st.until <= clock_timestamp() THEN RETURN false; END IF;
  IF (SELECT f.by FROM public.fact f WHERE f.node = core_release.item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN RETURN false; END IF;
  INSERT INTO public.fact (node, body, source)
  VALUES (core_release.item, jsonb_build_object('op', 'lease', 'lease', core_release.lease, 'until', clock_timestamp(), 'released', true), 'queue');
  RETURN true;
END$$;
REVOKE EXECUTE ON FUNCTION core_release(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_release(uuid, uuid) TO core_app;

-- ============================================================ core/sql/75-setup-end.sql
-- core/sql/75-setup-end.sql · schema step 76, NODATA (security): ending a setup landed on "all", and bringing it back, is the
-- operator's act, as landing it is. Ending such a setup takes its declarations away from everyone (what brain-api serves, what a new
-- account starts with, 64-declarations.sql) and undoing the end copies them again from what is filed in the setup at that moment, so
-- both change what the operator landed. core_end and core_unend ask for change on the node, which is not the operator's right: a
-- member of the operator's group holds change without having stepped up (step 72).
-- Two functions are re-bodied, with the same signatures and grants; no table, column, index, trigger or row changes:
--   b2_decl_end        the trigger on node_end every end and every undo passes through, whoever wrote it: for the setup "all"'s
--                      landing names, only core_is_operator(caller) goes on; anyone else is refused (42501) and the whole act with it
--   core_end_cascade   the worker's cascade down owner links has no person behind it, so it leaves such a setup alone, ended or not.
--                      Its entry stays queued, as a held node's does (58-restrict.sql), and is read again once a newer version landed
-- Unchanged: an older version of a setup (the landing names the newer one), a setup landed on a group (it declares nothing, 64), and
-- every other node.
SET ROLE core_owner;

-- n is the setup a landing on "all" names now
CREATE FUNCTION b2_landed_all(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.name FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = n
$$;
REVOKE ALL ON FUNCTION b2_landed_all(uuid) FROM PUBLIC;

-- an end removes the landed setup's declarations and an undo copies them again (64), for the operator only.
CREATE OR REPLACE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  nm := public.b2_landed_all(n);
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on «all»: only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
    RETURN NULL;
  END IF;
  IF nm IS NOT NULL THEN
    PERFORM pg_advisory_xact_lock(7110);
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;

-- as of 58-restrict.sql, with one more condition on which queued nodes are taken
CREATE OR REPLACE FUNCTION core_end_cascade(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken (C9)
                 AND public.b2_landed_all(c.node) IS NULL                  -- nor the setup "all"'s landing names: the operator's act (step 76)
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$$;

-- ============================================================ core/sql/76-write-rules.sql
-- core/sql/76-write-rules.sql · the seat for declared write rules (write-rule-seat, 15 Dec 2026; design: permission model, part 2).
-- A rule says which links a session of one class may add or end. This file only makes the place and a shadow: link_rights compares the
-- rules' answer with its own and says so (RAISE NOTICE) where they differ; its own answer always stands. The table ships EMPTY and an
-- empty table has no opinion, so nothing allowed is refused, nothing refused is allowed, and no notice is raised.
-- Three parts:
--   core_class()            the class of the session that writes, from core.class, which brain-api alone sets, per transaction, from
--                           the authenticated caller (core/api/server.py tx(); deploy/bin/codegate pins the one place). It names the
--                           caller it was set for, "<class>:<caller>", as core.elevated does: where the transaction acts as anyone
--                           else the class is not known (NULL), so it never carries over to another identity.
--   core_write_rule         the rules, by (class, kind, op). holder: who the link's source must be, "any" or "self" (the caller or
--                           its own account group). Only a schema step writes it; core_app may not even read it.
--   core_write_rule_says()  the rules' answer for one link of the current caller: true, false, or NULL (class not known, or no rule).
--                           A rule that fails answers NULL and says so (NOTICE): the shadow never fails a write.
--                           Judged here and, for what brain-api refuses before the database sees it (open_guard), asked by brain-api.
SET ROLE core_owner;

CREATE TABLE core_write_rule (
  class  text NOT NULL CHECK (class IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')),
  kind   smallint NOT NULL,
  op     text NOT NULL CHECK (op IN ('add', 'end')),          -- add: a new link, or a later end or none; end: gone, or an earlier end
  holder text NOT NULL CHECK (holder IN ('any', 'self')),
  PRIMARY KEY (class, kind, op, holder)
);
ALTER TABLE core_write_rule ENABLE ROW LEVEL SECURITY;        -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_rule FROM PUBLIC, core_app;

CREATE FUNCTION core_class() RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT split_part(s.v, ':', 1)
    FROM (SELECT coalesce(current_setting('core.class', true), '') AS v, coalesce(current_setting('core.caller', true), '') AS me) s
   WHERE s.me <> '' AND split_part(s.v, ':', 2) = s.me
     AND split_part(s.v, ':', 1) IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')
$$;

CREATE FUNCTION core_write_rule_says(k integer, src uuid, adding boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; h text; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean;
BEGIN
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR h IN SELECT w.holder FROM public.core_write_rule w WHERE w.class = c AND w.kind = k AND w.op = o LOOP
      CASE h                                                  -- no ELSE: a holder not known here is an error (20000)
        WHEN 'any' THEN says := true;
        WHEN 'self' THEN says := coalesce(says, false) OR coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
      END CASE;
    END LOOP;
    RETURN says;                                              -- no rule: NULL, no opinion
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% error=%', c, k, o, SQLSTATE;
    RETURN NULL;
  END;
END$$;
REVOKE EXECUTE ON FUNCTION core_class(), core_write_rule_says(integer, uuid, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_rule_says(integer, uuid, boolean) TO core_app;

-- link_rights as of 63-operator-group.sql, with one block before its refusal (between the two "write-rule shadow" lines)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write-rule shadow: says where the declared rules would answer otherwise; never sets ok. Only for a link a statement wrote
  -- (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link through below, so
  -- it counts as allowed. No id is said. The walls (08) judge the row after this, so "allow" here is this function's answer alone.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_says(r.kind, r.src, adding);
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- ============================================================ core/sql/77-setup-land.sql
-- core/sql/77-setup-land.sql · schema step 78, NODATA (security): an ended setup does not land, and a setup's end and its landing wait
-- for each other. Until now a holder of change on a package's new version, no operator, could end it between the batch that makes it
-- and the one that lands it, or while the landing was still open: the landing then replaced the older version's declarations
-- (64-declarations.sql) by an ended setup's, which count for nothing, and nobody had the package's declarations until the operator
-- brought it back. Now the landing is refused (23514) and the older version stays as it was.
-- Two functions are re-bodied, with the same signatures and grants; no table, column, index, trigger or row changes:
--   b2_land       as of 21-b2-rules.sql, and it reads the setup under a share lock on its row, then refuses one that is ended, on any
--                 scope. Every end, undo and edit of a node locks that row first (core_end, core_unend, the cascade, an UPDATE), so an
--                 end still open is waited for, and one that comes later waits for the landing and meets it. What the body said in
--                 between plays no part
--   b2_decl_end   as of 75-setup-end.sql, and for a setup "all"'s landing names it takes lock 7110, then reads the landing again: an
--                 undo that waited for a newer version's landing finds the landing names that one, and copies nothing back
-- The end of anything not landed on "all" takes no lock 7110, so nobody but the operator holds installs up by it.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb; lim bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind <> 110 THEN RETURN NEW; END IF;
  IF NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst FOR SHARE;   -- step 78: the body as it is once any end or edit still open is over
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  -- step 78: an ended setup does not land. Its row is held (above): nobody ends it or brings it back until this landing is over
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = NEW.dst) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = NEW.src AND name = nm FOR UPDATE;
  IF FOUND AND v <= prev.version THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT n.id, public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src
           WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries (C14)
  PERFORM public.b2_land_decls(NEW.src, NEW.dst, nm);   -- on "all": the declarations it carries (64-declarations.sql, step 54)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (NEW.src, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || NEW.dst || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND NEW.src = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (NEW.src, nm, NEW.dst, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  IF public.b2_landed_all(n) IS NULL THEN RETURN NULL; END IF;          -- step 78: not landed on "all": it declares and holds nothing there
  PERFORM pg_advisory_xact_lock(7110);
  nm := public.b2_landed_all(n);                                        -- read again: a newer version may have landed meanwhile
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on «all»: only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
  ELSIF nm IS NOT NULL THEN
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;

-- ============================================================ core/sql/78-write-rule-lifts.sql
-- core/sql/78-write-rule-lifts.sql · the rule shape the open fence's two lifts need (lifts-rows, 16 Dec 2026).
-- NO DATA: the table stays as it is (empty on
-- every brain: only a schema step writes it), nothing allowed changes, the shadow still never sets an answer.
-- What it adds to 76-write-rules.sql:
--   holder "connections"   the link's source is the identity connections names: the core setting broker_identity, read at every use,
--                          and only while core_broker_ok holds (no operator rights), as connections.broker_identity() reads it
--   dst, a closed set      what the link's target must be: "any" (every rule so far); "own_record": the caller made it (core_creator,
--                          the node's first writer, never a later one), may change it, nothing is filed in it (no live "in" into it and
--                          nothing under it), and it is of the rule's node kind; "unheld_by_connections": the connections identity holds
--                          no live see or change on it nor on any collection it is in (closure kind 5): server.py held_by_identity's walk
--   node_kind              for own_record: the target's body kind ('': no kind asked). Rows for a package's kind come from that package
--                          through install, never from a schema step (D1)
-- A value the evaluator does not know is an error, caught and said: no opinion, never "any" (fail closed; the CHECKs keep them out).
-- core_write_rule_says(kind, src, dst, adding) is the one evaluator; the three-argument form asks it with no target, so a rule that asks
-- about the target answers false there. link_rights is 76's, passing the link's target (the one line marked "lifts-rows").
SET ROLE core_owner;

-- the rows live in a table of their own: the core-steps gate's nodata class changes no constraint of 76's core_write_rule, which stays,
-- empty and read by nothing, until the sealing cleanup drops it
CREATE TABLE core_write_row (
  class     text NOT NULL CHECK (class IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')),
  kind      smallint NOT NULL,
  op        text NOT NULL CHECK (op IN ('add', 'end')),
  holder    text NOT NULL CHECK (holder IN ('any', 'self', 'connections')),
  dst       text NOT NULL DEFAULT 'any' CHECK (dst IN ('any', 'own_record', 'unheld_by_connections')),
  node_kind text NOT NULL DEFAULT '' CHECK (node_kind = '' OR (dst = 'own_record' AND node_kind ~ '^[A-Za-z][A-Za-z0-9_]{0,63}$')),
  CONSTRAINT core_write_row_own_kind CHECK (dst <> 'own_record' OR node_kind <> ''),
  PRIMARY KEY (class, kind, op, holder, dst, node_kind)          -- node_kind '' is "no kind"
);
ALTER TABLE core_write_row ENABLE ROW LEVEL SECURITY;         -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_row FROM PUBLIC, core_app;

CREATE FUNCTION core_rule_connections() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb; b uuid;
BEGIN
  SELECT s.value INTO v FROM public.core_settings() s WHERE s.key = 'broker_identity';
  IF v IS NULL OR jsonb_typeof(v) <> 'string' OR NOT (v #>> '{}') ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  b := (v #>> '{}')::uuid;
  RETURN CASE WHEN public.core_broker_ok(b) THEN b END;
END$$;

CREATE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM public.core_write_row x WHERE x.class = c AND x.kind = k AND x.op = o LOOP
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL
               AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me)
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          b := public.core_rule_connections();
          t := d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
                 SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                    AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
      END CASE;
      says := coalesce(says, false) OR (h AND t);
    END LOOP;
    RETURN says;                                              -- no rule: NULL, no opinion
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% error=%', c, k, o, SQLSTATE;
    RETURN NULL;
  END;
END$$;

-- the three-argument form, as 76 made it: the same evaluator with no target (a rule that asks about the target answers false)
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_says(k, src, NULL::uuid, adding) $$;
REVOKE EXECUTE ON FUNCTION core_rule_connections(), core_write_rule_says(integer, uuid, uuid, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_rule_says(integer, uuid, uuid, boolean) TO core_app;

-- link_rights as of 76-write-rules.sql, but for the one call that now passes the link's target (lifts-rows)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write-rule shadow: says where the declared rules would answer otherwise; never sets ok. Only for a link a statement wrote
  -- (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link through below, so
  -- it counts as allowed. No id is said. The walls (08) judge the row after this, so "allow" here is this function's answer alone.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_says(r.kind, r.src, r.dst, adding);
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- ============================================================ core/sql/79-write-rule-declared.sql
-- core/sql/79-write-rule-declared.sql · the install door for write-rule rows (seam B, 16 Dec 2026).
-- NO DATA: no row is written, the shadow still never sets an answer.
-- A package declares its own rows as GlobalDeclarations carried by its Setup, landed on "all" by install (64-declarations.sql):
--   key   write.rule:<class>:<op>:<link>:<holder>:<Kind>        value  true
--   class automation | task | connector | open | plain (never elevated); op add | end; link see | change | in (2, 3, 5);
--   holder any | self | connections (77's); dst is always own_record: the record is the caller's own, of <Kind>
-- Closed: any other write.rule key refuses the landing (b2_decl_key: the "write." namespace is the core's). <Kind> must be a Kind the
-- same setup declares (landed_kind, landed just before the declarations): a row on another package's kind refuses the whole landing
-- (23514). The rows are read only through core_write_rule_says, beside core_write_rule's own, and only while the setup is not ended and
-- still holds the kind; uninstall (the setup ended) takes them away. Widening (a new row) is the owner's words at install: pkg/hot.py
-- (WIDENS), which unattended words never cover. Enforcing stays the owner's approval (write_rules_enforce, a later change).
SET ROLE core_owner;

-- 67's key check, with write.rule:<…> added (and "write." kept the core's)
CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^lease[.]guard:[A-Z][A-Za-z0-9]{0,63}$' THEN true
    WHEN k ~ '^write[.]rule:(automation|task|connector|open|plain):(add|end):(see|change|in):(any|self|connections):[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- step 110: a kind whose records a person's erase keeps, unlinked
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease|write|erase)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- 67's value check, with write.rule's added
CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim', 'per'))
         AND (NOT v ? 'per' OR (jsonb_typeof(v->'per') = 'string' AND v->>'per' ~ '^record([.][A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$'
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- step 63: per, a record field path (69-find-facts.sql)
      THEN k || ' is {title, kind, where, show?, lim?, per?}: per is a record field path, record.<field>[.<field>]'
    WHEN k LIKE 'lease.guard:%' AND NOT coalesce(jsonb_typeof(v) = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'allow')
         AND (NOT v ? 'allow' OR (jsonb_typeof(v->'allow') = 'object' AND (SELECT count(*) FROM jsonb_object_keys(v->'allow')) BETWEEN 1 AND 8
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'allow') e WHERE e.key !~ '^[a-z][a-z0-9_]{0,63}$' OR jsonb_typeof(e.value) <> 'string'
                                                                      OR length(e.value #>> '{}') > 200))), false)
      THEN k || ' is {} or {allow: {field: text, ...}}: 1 to 8 fields'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
    WHEN k LIKE 'write.rule:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'erase.keep:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
  END $$;

-- 64's landing of declarations, with the own-kind check for write.rule
CREATE OR REPLACE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; k text; ok boolean; bad text; i text; ks text[] := '{}'; vs jsonb[] := '{}'; carried uuid[]; hj jsonb; h uuid;
        gone text[];
BEGIN
  IF sc <> '00000000-0000-0000-0000-000000000001' THEN RETURN; END IF;   -- declarations count only on "all"
  SELECT public.b2_json(n.body)->'holds' INTO hj FROM public.node n WHERE n.id = st;
  IF hj IS NOT NULL AND (jsonb_typeof(hj) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(hj) x
        WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')) THEN
    RAISE EXCEPTION 'setup %: holds is a list of node ids', nm USING ERRCODE = '23514';
  END IF;
  carried := ARRAY(SELECT DISTINCT (x #>> '{}')::uuid FROM jsonb_array_elements(coalesce(hj, '[]')) x);
  FOREACH h IN ARRAY carried LOOP
    IF h = '00000000-0000-0000-0000-000000000001' OR h = public.core_operator()
       OR EXISTS (SELECT 1 FROM public.core_identity c WHERE c.id = h) THEN
      RAISE EXCEPTION 'setup % may not hold %: «all», the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF h = public.core_operator_group() OR public.core_operator_member(h) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                 AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                 AND (a.src = h OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = h AND c.anc = a.src AND c.kind = 1))) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF NOT public.core_may_change(h) THEN
      RAISE EXCEPTION 'setup % holds %, which the lander may not change', nm, h USING ERRCODE = '42501';
    END IF;
    SELECT x.name INTO k FROM public.landed_hold x WHERE x.id = h AND x.name <> nm;
    IF FOUND THEN RAISE EXCEPTION 'setup % holds %, which setup % holds: one setup an id', nm, h, k USING ERRCODE = '23514'; END IF;
  END LOOP;
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'GlobalDeclaration' OR jsonb_typeof(d.b->'key') IS DISTINCT FROM 'string';
    k := d.b->>'key';
    ok := public.b2_decl_key(k);
    CONTINUE WHEN ok IS NULL;                                            -- not a key the core reads
    IF NOT ok THEN RAISE EXCEPTION 'setup % declares %: not a key the core reads', nm, k USING ERRCODE = '23514'; END IF;
    IF NOT d.b ? 'value' THEN RAISE EXCEPTION 'setup % declares % with no value', nm, k USING ERRCODE = '23514'; END IF;
    bad := public.b2_decl_bad(k, d.b->'value');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'setup %: %', nm, bad USING ERRCODE = '23514'; END IF;
    IF k LIKE 'web.host:%' AND EXISTS (SELECT 1 FROM public.core_settings() s
         CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(coalesce(s.value, s.fallback)) = 'array'
                                                           THEN coalesce(s.value, s.fallback) ELSE '[]' END) o
         WHERE s.key = 'own_hosts' AND (substr(k, 10) = o OR substr(k, 10) LIKE '%.' || o)) THEN
      RAISE EXCEPTION 'setup % declares %: the brain''s own serving host is never a package''s', nm, k USING ERRCODE = '23514';
    END IF;
    FOREACH i IN ARRAY public.b2_decl_ids(k, d.b->'value') LOOP
      ok := i ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
      IF ok THEN ok := i::uuid = ANY (carried); END IF;
      IF NOT ok THEN
        RAISE EXCEPTION 'setup %: % names %, which the setup does not hold', nm, k, i USING ERRCODE = '23514';
      END IF;
    END LOOP;
    -- write.rule (79-write-rule-declared.sql): a package's row names a Kind this same setup declares (landed just before, b2_land_kinds)
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = sc AND lk.setup = st
                                               AND lk.kname = split_part(k, ':', 6) AND lk.fields IS NOT NULL) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule names only a kind the same setup declares', nm, k USING ERRCODE = '23514';
    END IF;
    IF k = ANY (ks) THEN RAISE EXCEPTION 'setup % declares % twice', nm, k USING ERRCODE = '23514'; END IF;
    ks := ks || k; vs := vs || (d.b->'value');
  END LOOP;
  SELECT x.key, x.name INTO d FROM public.landed_decl x WHERE x.key = ANY (ks) AND x.name <> nm ORDER BY x.key LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'declaration % is landed by setup %: one setup a key', d.key, d.name USING ERRCODE = '23514';
  END IF;
  -- (6) what the older version held and this one does not: released, with every declaration that named it
  gone := ARRAY(SELECT x.id::text FROM public.landed_hold x WHERE x.name = nm AND NOT x.id = ANY (carried));
  IF cardinality(gone) > 0 THEN
    DELETE FROM public.landed_decl x WHERE public.b2_decl_ids(x.key, x.value) && gone;
  END IF;
  DELETE FROM public.landed_hold WHERE name = nm;
  INSERT INTO public.landed_hold (id, setup, name) SELECT u, st, nm FROM unnest(carried) u;
  DELETE FROM public.landed_decl WHERE name = nm;                       -- the older version's keys, the dropped ones included
  INSERT INTO public.landed_decl (key, setup, name, value, by)
    SELECT ks[j], st, nm, vs[j], public.core_caller() FROM generate_subscripts(ks, 1) j;
END$$;

-- 77's evaluator, also reading the rows packages declared
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM public.core_write_row x WHERE x.class = c AND x.kind = k AND x.op = o
             UNION ALL                                        -- a package's rows: its landed write.rule declarations, while it holds the kind
             SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
              WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                              AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL) LOOP
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL
               AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me)
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          b := public.core_rule_connections();
          t := d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
                 SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                    AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
      END CASE;
      says := coalesce(says, false) OR (h AND t);
    END LOOP;
    RETURN says;                                              -- no rule: NULL, no opinion
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% error=%', c, k, o, SQLSTATE;
    RETURN NULL;
  END;
END$$;

-- ============================================================ core/sql/80-write-rules-enforce.sql
-- core/sql/80-write-rules-enforce.sql · the switch that lets the declared write rules decide, per session class, and the log the flip
-- reads first (write-rules-enforce, 16 Dec 2026: a decision log with the direction
-- apart, enforce a flag, the old code held one release before it goes). **NO DATA**.
--   write_rules_enforce   one core setting more: a list of session classes, default [] (every class a shadow). Only the operator sets it
--                         (core_setting_set). Turning a class on changes who may write: the owner's approval; taking
--                         it off is the way back, in seconds, with no deploy.
--   core_write_decision   per (class, kind, op, rules' answer, the core's answer): how many links, first and last time. Written only by
--                         link_rights (owner); read by the operator through core_write_decisions().
--   link_rights           76's and 78's, with the shadow block now counting into the log and, for an enforced class, narrowing.
SET ROLE core_owner;

CREATE TABLE core_write_decision (
  class    text NOT NULL,
  kind     smallint NOT NULL,
  op       text NOT NULL CHECK (op IN ('add', 'end')),
  rules    text NOT NULL CHECK (rules IN ('allow', 'refuse', 'none')),
  core     text NOT NULL CHECK (core IN ('allow', 'refuse')),
  n        bigint NOT NULL DEFAULT 1,
  first_at timestamptz NOT NULL DEFAULT now(),
  last_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (class, kind, op, rules, core)
);
ALTER TABLE core_write_decision ENABLE ROW LEVEL SECURITY;    -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_decision FROM PUBLIC, core_app;

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers «all»'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;

-- the classes the operator listed in write_rules_enforce; a class not there, or no setting, is a shadow
CREATE FUNCTION core_write_enforced(c text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT c IS NOT NULL AND coalesce((SELECT coalesce(s.value, s.fallback) FROM public.core_settings() s WHERE s.key = 'write_rules_enforce') ? c, false) $$;
REVOKE ALL ON FUNCTION core_write_enforced(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_enforced(text) TO core_app;

-- the decision log, for the operator only (core_is_operator), the flip's evidence; no id is in it
CREATE FUNCTION core_write_decisions() RETURNS TABLE (class text, kind smallint, op text, rules text, core text, n bigint, first_at timestamptz,
    last_at timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads the write-rule decisions' USING ERRCODE = '42501'; END IF;
  RETURN QUERY SELECT w.class, w.kind, w.op, w.rules, w.core, w.n, w.first_at, w.last_at FROM public.core_write_decision w ORDER BY 1, 2, 3, 4, 5;
END$$;
REVOKE ALL ON FUNCTION core_write_decisions() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_decisions() TO core_app;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean; enf boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write rules: a shadow, or, for a class the operator lists in write_rules_enforce (write-rules-enforce), the answer. Only for a
  -- link a statement wrote (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link
  -- through below, so it counts as allowed. Every time a rule answers, or the class is enforced, core_write_decision counts it by
  -- (class, kind, op, rules' answer, the core's answer): the agreement the flip waits on, both directions apart. When the
  -- class is enforced, the rules narrow the core's answer: a link they do not allow is refused (E2: NULL refuses). No id is kept or said.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_says(r.kind, r.src, r.dst, adding);
    enf := public.core_write_enforced(public.core_class());
    IF says IS NOT NULL OR enf THEN
      INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(public.core_class(), 'none'), r.kind,
        CASE WHEN adding THEN 'add' ELSE 'end' END, CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END,
        CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END)
        ON CONFLICT (class, kind, op, rules, core) DO UPDATE SET n = w.n + 1, last_at = now();
    END IF;
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
    IF enf THEN ok := coalesce(ok, true) AND coalesce(says, false); END IF;   -- the rules only narrow: the core's refusal stands
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- ============================================================ core/sql/81-write-rule-yes.sql
-- core/sql/81-write-rule-yes.sql · step 82 (B1, 16 Dec 2026): the owner's yes to a write-rule row, checked in the database.
-- 79-write-rule-declared.sql lets a package declare write.rule:<class>:<op>:<link>:<holder>:<Kind> for its own Kind; this step adds that
-- such a key lands only once core_write_rule_yes names it. A new row widens who may write: pkg/hot.py stops on it and
-- unattended words never lift that stop; here the core itself refuses the landing (42501) without a yes row, whoever installs.
-- NO DATA: one new table, empty; b2_land_decls re-bodied as 79 left it, with one check added (marked "B1"). Rows of
-- core_write_rule_yes come only from a data step (core_owner), which waits for the owner's approval (it changes access).
SET ROLE core_owner;

-- the owner's yes to a widening, in the database (B1): a write.rule key lands only once a row here names it. Only a schema step writes
-- it (core_owner; core_app may not even read it), and a step that writes a row is a data step, which waits for the owner's approval
-- (it changes who may write, so it is never applied unattended). Each row: the key, and where the approval is recorded.
CREATE TABLE core_write_rule_yes (
  key   text PRIMARY KEY CHECK (key ~ '^write[.]rule:'),
  words text NOT NULL CHECK (length(words) BETWEEN 8 AND 400),
  at    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE core_write_rule_yes ENABLE ROW LEVEL SECURITY;    -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_rule_yes FROM PUBLIC, core_app;

-- 79's landing of declarations, with the yes check (B1)
CREATE OR REPLACE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; k text; ok boolean; bad text; i text; ks text[] := '{}'; vs jsonb[] := '{}'; carried uuid[]; hj jsonb; h uuid;
        gone text[];
BEGIN
  IF sc <> '00000000-0000-0000-0000-000000000001' THEN RETURN; END IF;   -- declarations count only on "all"
  SELECT public.b2_json(n.body)->'holds' INTO hj FROM public.node n WHERE n.id = st;
  IF hj IS NOT NULL AND (jsonb_typeof(hj) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(hj) x
        WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')) THEN
    RAISE EXCEPTION 'setup %: holds is a list of node ids', nm USING ERRCODE = '23514';
  END IF;
  carried := ARRAY(SELECT DISTINCT (x #>> '{}')::uuid FROM jsonb_array_elements(coalesce(hj, '[]')) x);
  FOREACH h IN ARRAY carried LOOP
    IF h = '00000000-0000-0000-0000-000000000001' OR h = public.core_operator()
       OR EXISTS (SELECT 1 FROM public.core_identity c WHERE c.id = h) THEN
      RAISE EXCEPTION 'setup % may not hold %: «all», the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF h = public.core_operator_group() OR public.core_operator_member(h) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                 AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                 AND (a.src = h OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = h AND c.anc = a.src AND c.kind = 1))) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF NOT public.core_may_change(h) THEN
      RAISE EXCEPTION 'setup % holds %, which the lander may not change', nm, h USING ERRCODE = '42501';
    END IF;
    SELECT x.name INTO k FROM public.landed_hold x WHERE x.id = h AND x.name <> nm;
    IF FOUND THEN RAISE EXCEPTION 'setup % holds %, which setup % holds: one setup an id', nm, h, k USING ERRCODE = '23514'; END IF;
  END LOOP;
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'GlobalDeclaration' OR jsonb_typeof(d.b->'key') IS DISTINCT FROM 'string';
    k := d.b->>'key';
    ok := public.b2_decl_key(k);
    CONTINUE WHEN ok IS NULL;                                            -- not a key the core reads
    IF NOT ok THEN RAISE EXCEPTION 'setup % declares %: not a key the core reads', nm, k USING ERRCODE = '23514'; END IF;
    IF NOT d.b ? 'value' THEN RAISE EXCEPTION 'setup % declares % with no value', nm, k USING ERRCODE = '23514'; END IF;
    bad := public.b2_decl_bad(k, d.b->'value');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'setup %: %', nm, bad USING ERRCODE = '23514'; END IF;
    IF k LIKE 'web.host:%' AND EXISTS (SELECT 1 FROM public.core_settings() s
         CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(coalesce(s.value, s.fallback)) = 'array'
                                                           THEN coalesce(s.value, s.fallback) ELSE '[]' END) o
         WHERE s.key = 'own_hosts' AND (substr(k, 10) = o OR substr(k, 10) LIKE '%.' || o)) THEN
      RAISE EXCEPTION 'setup % declares %: the brain''s own serving host is never a package''s', nm, k USING ERRCODE = '23514';
    END IF;
    FOREACH i IN ARRAY public.b2_decl_ids(k, d.b->'value') LOOP
      ok := i ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
      IF ok THEN ok := i::uuid = ANY (carried); END IF;
      IF NOT ok THEN
        RAISE EXCEPTION 'setup %: % names %, which the setup does not hold', nm, k, i USING ERRCODE = '23514';
      END IF;
    END LOOP;
    -- write.rule (79-write-rule-declared.sql): a package's row names a Kind this same setup declares (landed just before, b2_land_kinds)
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = sc AND lk.setup = st
                                               AND lk.kname = split_part(k, ':', 6) AND lk.fields IS NOT NULL) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule names only a kind the same setup declares', nm, k USING ERRCODE = '23514';
    END IF;
    -- B1 (81-write-rule-yes.sql): the owner's yes, in the database
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.core_write_rule_yes y WHERE y.key = k) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule widens who may write, and lands only with the operator''s approval (core_write_rule_yes)', nm, k
        USING ERRCODE = '42501';
    END IF;
    IF k = ANY (ks) THEN RAISE EXCEPTION 'setup % declares % twice', nm, k USING ERRCODE = '23514'; END IF;
    ks := ks || k; vs := vs || (d.b->'value');
  END LOOP;
  SELECT x.key, x.name INTO d FROM public.landed_decl x WHERE x.key = ANY (ks) AND x.name <> nm ORDER BY x.key LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'declaration % is landed by setup %: one setup a key', d.key, d.name USING ERRCODE = '23514';
  END IF;
  -- (6) what the older version held and this one does not: released, with every declaration that named it
  gone := ARRAY(SELECT x.id::text FROM public.landed_hold x WHERE x.name = nm AND NOT x.id = ANY (carried));
  IF cardinality(gone) > 0 THEN
    DELETE FROM public.landed_decl x WHERE public.b2_decl_ids(x.key, x.value) && gone;
  END IF;
  DELETE FROM public.landed_hold WHERE name = nm;
  INSERT INTO public.landed_hold (id, setup, name) SELECT u, st, nm FROM unnest(carried) u;
  DELETE FROM public.landed_decl WHERE name = nm;                       -- the older version's keys, the dropped ones included
  INSERT INTO public.landed_decl (key, setup, name, value, by)
    SELECT ks[j], st, nm, vs[j], public.core_caller() FROM generate_subscripts(ks, 1) j;
END$$;

-- ============================================================ core/sql/82-landing-listed.sql
-- core/sql/82-landing-listed.sql · step 83 (16 Dec 2026): a setup's landing on "all" is listed to whoever may read the setup.
-- A landing is the link "all" -110-> setup (step 21). core_link_list (46) and core_link_win (65) list a link only when its far node
-- is the caller's to read or the link is a grant or membership of the caller's (clauses a-d), and nobody may read "all", so a landing
-- was listed to no one: a caller reading whether a setup is landed always read "no" and sent the landing again, and a whole run
-- re-made after a write always found that link still to write. Clause (e) lists an incoming 110 link from "all" on a node the caller
-- may already read (both functions run only for such a node). It says only that the setup is landed for everyone; the link stays
-- readable = false, and nothing about "all" itself is shown. Same signatures, settings and grants.
-- NO DATA: two functions re-bodied; no table or constraint touched.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_link_list(x uuid, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; chx boolean; d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  SELECT a.chg INTO chx FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_link_win(x uuid, chx boolean, me uuid, g uuid[], lk int, ek text[], la_dir text, la_kind smallint, la_id uuid, lim int, ended boolean)
RETURNS TABLE (id uuid, kind smallint, dir text, until timestamptz, by uuid, at timestamptz, readable boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$$;


-- ============================================================ core/sql/83-write-rule-roles.sql
-- core/sql/83-write-rule-roles.sql · step 84 (rules-lifts, 16 Dec 2026): the write rules give LIFTS' answers when a class is enforced, so
-- the owner can turn write_rules_enforce on one class at a time (16 Dec 2026).
-- A row of core_write_row or a package's write.rule declaration plays one of two roles, read from its shape alone:
--   gate   holder any or self, dst any: it narrows. For an enforced class, link_rights refuses a link the core allows only when some gate
--          row names that (class, kind, op) and none says yes. No gate row for it: the core's answer stands, which is today's answer.
--          (80 refused every add and end of an enforced class that had no row.) A gate that errors refuses (E2).
--   lift   holder connections, or dst own_record or unheld_by_connections (every package declaration is one): an exception to brain-api's
--          open fence, read only by open_guard (core_write_rule_lift), never by link_rights. These are LIFTS' two exceptions as rows:
--          lift_filing = (connector, 5, add, any, unheld_by_connections), lift_own_see = (open|connector, 2, add, connections,
--          own_record, <the record kind>). A lift never narrows: a fenced class's other links keep the core's answer.
--          Because open_guard asks lift rows only, a gate row's yes can never skip the fence (the structural trap).
--          A lift of kind 1, 2 or 3 (membership, see, change) must name its holder (connections or self): holder any there would lift the
--          fence for every holder, so such a row is no lift. Kind 5 keeps any.
-- own_record takes lifted_see's row lock (SELECT ... FOR UPDATE on the record, once the holder matched, and only when the lift asks), before
-- it checks that nothing is filed in it, so a filing being made into the record now waits (the own-key-save race fix). It keeps
-- core_creator (the first writer, never a later one); lifted_see in brain-api now reads core_creator too, so both say the same.
-- core_write_rule_says (the shadow, /readyz) still reads every row, as before. NO DATA: no table or row touched; functions only.
SET ROLE core_owner;

-- the one evaluator. role: 'all' (every row; an error answers NULL, no opinion: the shadow), 'gate' or 'lift' (only the rows of that
-- role; an error answers false: fail closed). lock: take the record's row lock in own_record (only core_write_rule_lift passes true).
-- No rule of the role for (class, kind, op): NULL.
CREATE FUNCTION core_write_rule_eval(k integer, src uuid, d uuid, adding boolean, rl text, lck boolean) RETURNS boolean LANGUAGE plpgsql
VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF rl IS NULL OR rl NOT IN ('all', 'gate', 'lift') THEN RAISE EXCEPTION 'a write rule''s role is all, gate or lift' USING ERRCODE = '22023'; END IF;
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM (
               SELECT r.holder, r.dst, r.node_kind FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = o
               UNION ALL                                      -- a package's rows: its landed write.rule declarations, while it holds the kind
               SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
                WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                  AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                  AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                  AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) x
             WHERE rl = 'all' OR (rl = 'gate' AND x.holder IN ('any', 'self') AND x.dst = 'any')
                OR (rl = 'lift' AND NOT (x.holder IN ('any', 'self') AND x.dst = 'any')
                    AND NOT (k IN (1, 2, 3) AND x.holder = 'any')) LOOP   -- a lift of a grant or membership names its holder
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      says := coalesce(says, false);
      CONTINUE WHEN NOT h;                                    -- the target is judged (and locked) only once the holder matched
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me);
          IF t AND lck THEN
            PERFORM 1 FROM public.node n WHERE n.id = d FOR UPDATE;   -- lifted_see's lock, on the caller's own record only: a filing into it now (KEY SHARE) waits
          END IF;
          t := t
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          b := public.core_rule_connections();
          t := d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
                 SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                    AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
      END CASE;
      says := says OR coalesce(t, false);
    END LOOP;
    RETURN says;                                              -- no rule of the role: NULL
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% role=% error=%', c, k, o, rl, SQLSTATE;
    RETURN CASE WHEN rl = 'all' THEN NULL ELSE false END;     -- the shadow has no opinion; a gate or a lift that fails says no
  END;
END$$;

-- the shadow (/readyz, writerules.ask): every row, as 79's was; never decides
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'all', false) $$;

-- link_rights' narrowing: gate rows only; NULL when none names (class, kind, op)
CREATE FUNCTION core_write_rule_gate(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_write_rule_eval(k, src, d, adding, 'gate', false) $$;

-- open_guard's fence exceptions, for adding a link: lift rows only, with own_record's row lock; true only when one says yes
CREATE FUNCTION core_write_rule_lift(k integer, src uuid, d uuid) RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$ SELECT coalesce(public.core_write_rule_eval(k, src, d, true, 'lift', true), false) $$;

REVOKE ALL ON FUNCTION core_write_rule_eval(integer, uuid, uuid, boolean, text, boolean), core_write_rule_gate(integer, uuid, uuid, boolean),
  core_write_rule_lift(integer, uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_rule_lift(integer, uuid, uuid) TO core_app;

-- link_rights as 80 left it, but for its write-rule block: gate rows only, and no gate leaves the core's answer (rules-lifts)
CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean; enf boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write rules: a shadow, or, for a class the operator lists in write_rules_enforce (write-rules-enforce), the answer. Only for a
  -- link a statement wrote (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link
  -- through below, so it counts as allowed. Every time a gate answers, or the class is enforced, core_write_decision counts it by
  -- (class, kind, op, gate's answer, the core's answer): the agreement the flip waits on, both directions apart. Only gate
  -- rows are read here (rules-lifts, 83-write-rule-roles.sql): a lift row is an exception to brain-api's open fence, never a narrowing.
  -- When the class is enforced, a gate that names (class, kind, op) narrows the core's answer (an error in it refuses: E2);
  -- no gate for it leaves the core's answer, as before enforcing. No id is kept or said.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_gate(r.kind, r.src, r.dst, adding);
    enf := public.core_write_enforced(public.core_class());
    IF says IS NOT NULL OR enf THEN
      INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(public.core_class(), 'none'), r.kind,
        CASE WHEN adding THEN 'add' ELSE 'end' END, CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END,
        CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END)
        ON CONFLICT (class, kind, op, rules, core) DO UPDATE SET n = w.n + 1, last_at = now();
    END IF;
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
    IF enf AND says IS NOT NULL THEN ok := coalesce(ok, true) AND says; END IF;   -- a gate only narrows: the core's refusal stands
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- ============================================================ core/sql/84-apply.sql
-- core/sql/84-apply.sql · step 86 (16 Dec 2026): apply's diff, read in the database. The call apply (core/api/apply.py) diffs one
-- manager's desired record set against the records that manager owns and writes the difference in ONE transaction, through write()'s
-- own ops (op_begin first, then node, unend, edit, link, end, and the landing), so every check, trigger and receipt applies as to a batch.
-- What it reads, it reads here, in one call, before the first op:
--   a manager M is the name its Setup is landed under on "all" (landed.name, b2_land: the Setup body's `name`);
--   "owned by M" = the nodes filed (`in`, link kind 5) in M's landed Setup on "all" (landed, scope "all"; one entry a name, so the
--     newest landed version), OR the node at core_key_id_of(<its lander, landed.by>, key) for a key that landed Setup lists in
--     its body's `owns` (a list of keys). Only a landed Setup's list counts, not one written
--     and not landed; only keys under that operator count, not a space key; nothing is filed again and no grant moves. A node
--     two managers own (filed or listed by each) is a conflict naming both: apply refuses, and picks neither. A desired key
--     another manager owns is "moving between managers": a conflict too. No column, no key space of its own: desired ids stay as
--     batch derives them, a key's alias first, else core_key_id_of(caller, key) or core_space_key_id(space, key) (23-own-ids.sql,
--     37-space-keys.sql, 51-key-records.sql);
--   `owns` CONFERS NOTHING. It is read here, by core_apply_diff, and nowhere else in the core: no wall,
--     core_may_see, core_may_change, closure, grant, filing (`in`) or landing reads it. It only sorts the desired keys into owned or
--     conflict and names what retire may end; every op apply then writes is the caller's own, checked as in any batch (node_edit and
--     core_end check core_may_change for the caller), so a key on a list is in no way visible, changeable, granted, filed or carried by that;
--   a list counts only as the operator landed it: the Setup's body last written by the operator (node.by, core_apply_operator) and not
--     written after its landing (node.at <= landed.at), read as of the landing, like the held ids (64-declarations.sql). Landing on "all"
--     is the operator's already (the walls' operator check, link_rights, op_begin); writing a Setup's body is not (node_edit checks
--     change only), so a body written by anyone else with change, or wrote after the landing, counts for nothing here: M's own is a conflict,
--     another manager's is a fact (lists_unreadable) that the caller judges as unknown access;
--   a list is keys only: a JSON list of at most 20,000 strings of 1 to 512 characters, none of them an id (core_apply_owns). The
--     target Setup's list is refused otherwise (22023); a landed list that is not one counts for nothing, as above;
--   base = M's landed Setup: its id, version and rev (null before M's first landing);
--   per desired record: create (no node at its id), same, edit, unend (owned and ended), or a conflict: its node is filed in another
--     manager's landed Setup, or in none (a person's own record, or one the caller may not see: "hidden"). The desired Setup itself
--     (items[0]) is M's when it is M's landed Setup, or a Setup named M landed nowhere;
--   per desired record, the links and grants it names that are not there live;
--   retire: nodes M owns (through its Setup's filings or its list) not desired, not ended, owned by no other manager;
--   facts, not decisions: misfits of a Kind whose landing alters it (b2_land_kinds' own check: b2_shape and the declared fields),
--     fields a Kind drops that records still fill, kinds a landing freezes, declarations and held ids a landing alters (landed_decl,
--     landed_hold), retired records others edited, linked or wrote facts on, every grant, membership and filing the apply adds (with
--     what a filing inherits), links that reach outside the set, and any holder other than the operator of change on M's Setup. Where
--     the core cannot tell whether sight or change moves to anyone, it says so in access.unknown.
-- Only a caller core_is_operator answers (as op_begin: 42501 to anyone else). The caller's own transaction locks apply's advisory
-- lock on the manager (core/api/apply.py) before this runs.
--   adopted (step 106, 19 Dec 2026): a desired record that sits in no landed Setup is the manager's in this
--     same apply, not a conflict, when core_apply_adoptable says so (its body names the manager as its package, or with no package
--     field the old installer filed it in a Setup named the manager and nowhere else; its kind is the
--     desired kind, and the operator wrote every revision of it); the normal diff then applies over it, and facts.adopted lists it
--     (key, space, id, kind, rev, linked_by_others, facts_by_others, filed_under, and by: package, by: setup with that Setup's id, or by: automation with that Automation's id), so a dry run shows each one and the caller logs it for review after.
--     Step 108 (a fix of 106): filed_under counts every record under it through collections
--     (closure), as {operator, others}; grants lists the live see and change grants on it, whoever wrote them (holder, kind, by;
--     grants_capped when 1000 or more); a count the limit of 1000 cut reads ">=1000"; a record filed in a Setup or Collection landed
--     on any scope, or with an "in" to a landable Collection of another name, is not taken.
-- NO DATA: nine functions added (five at step 86; core_apply_adoptable, core_apply_op_written, core_apply_in_events at step 106;
-- core_apply_capped at step 108); no table, column, index, trigger, policy or stored
-- value is written or altered.
SET ROLE core_owner;

-- the id a key names for the caller, as a create at that key finds it: the alias first (core_node_key, core_node_space_key), else
-- the key's own id. sp NULL: the caller's own key space
CREATE FUNCTION core_apply_id(me uuid, sp uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    (SELECT f.node FROM public.fact f
      WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = k
        AND coalesce(f.body->>'space', f.by::text) = coalesce(sp, me)::text AND (f.body ? 'space') = (sp IS NOT NULL)),
    CASE WHEN sp IS NULL THEN public.core_key_id_of(me, k) ELSE public.core_space_key_id(sp, k) END)
$$;

-- h acts as the operator: the operator, its group, or a member of it (core_operator_member: not ended)
CREATE FUNCTION core_apply_operator(h uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h IS NOT NULL AND (h = public.core_operator() OR h = public.core_operator_group() OR public.core_operator_member(h))
$$;

-- a Setup body's `owns`, as keys: '{}' when it has none; NULL when it is not a list of at most 20,000 strings of 1 to 512 characters,
-- or one of them reads as an id (a uuid, with or without its dashes): a list names keys, not ids
CREATE FUNCTION core_apply_owns(b jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN jsonb_typeof(b) IS DISTINCT FROM 'object' OR NOT (b ? 'owns') THEN '{}'::text[]
    WHEN jsonb_typeof(b->'owns') <> 'array' OR jsonb_array_length(b->'owns') > 20000 THEN NULL
    WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(b->'owns') e
                  WHERE jsonb_typeof(e) <> 'string' OR length(e #>> '{}') NOT BETWEEN 1 AND 512
                     OR (e #>> '{}') ~* '^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$') THEN NULL
    ELSE ARRAY(SELECT DISTINCT e FROM jsonb_array_elements_text(b->'owns') e ORDER BY 1) END
$$;

-- the live see (2) and change (3) grants that reach x (src: the one granted): on x and on every collection it is in (closure kind 5), as core_access reads them
CREATE FUNCTION core_apply_reach(x uuid) RETURNS TABLE (src uuid, kind smallint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT a.src, a.kind FROM public.link a
   WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
     AND a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
$$;

-- step 106: the operator itself wrote n and each of its revisions: the node's own writer, one node.create record and exactly
-- rev - 1 node.edit records (07-record.sql), each by core_operator() (the install root, the lanes' own identity: not any member of
-- its group) and none under an automation's cause (30-cause.sql). A revision by anyone else, or a gap in its record: no
CREATE FUNCTION core_apply_op_written(n uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.node m
           CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE f.body->>'op' = 'node.create') AS made,
                                      count(*) FILTER (WHERE f.body->>'op' = 'node.edit') AS edits,
                                      coalesce(bool_and(f.by = public.core_operator() AND NOT (f.body ? 'cause')), false) AS byop
                                 FROM public.fact f WHERE f.node = m.id AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit')) h
     WHERE m.id = n AND m.by = public.core_operator() AND h.made = 1 AND h.edits = m.rev - 1 AND h.byop)
$$;

-- step 106: every event of an "in" (kind 5) link from x, live or removed, as the change record tells it (07-record.sql link_rec):
-- x's own half, its writer and whether an automation's cause wrote it, and the other end from the half of the same pair number in
-- the same transaction. dst NULL: the record does not name it
CREATE FUNCTION core_apply_in_events(x uuid) RETURNS TABLE (op text, dst uuid, writer uuid, caused boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.body->>'op', (SELECT g.node FROM public.fact g WHERE g.tx = h.tx AND g.source = 'core' AND g.body->>'lid' = h.body->>'lid'
                                                          AND g.body->>'side' = 'dst' LIMIT 1), h.by, h.body ? 'cause'
    FROM public.fact h WHERE h.node = x AND h.source = 'core' AND h.body ? 'lid' AND h.body->>'side' = 'src' AND h.body->>'kind' = '5'
$$;

-- step 108: a count read with LIMIT 1000, as a fact says it: the number, or ">=1000" when the limit cut it (at least 1000)
CREATE FUNCTION core_apply_capped(c bigint) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c >= 1000 THEN to_jsonb('>=1000'::text) ELSE to_jsonb(c) END
$$;

-- step 106: whether apply may take x into manager mgr as k, a record written before apply existed, and on what: NULL for no, else
-- {by: package}, {by: setup, setup: <id>} or {by: automation, automation: <id>}. Every one of these, else no:
--   its body's kind is k, the desired record's kind;
--   the caller may see it;
--   the operator wrote it and each of its revisions (core_apply_op_written);
--   it is no record of the core's own access kinds (core_apply_diff names them among the access facts), and no Setup;
--   it is landed nowhere itself (77: a Collection may land), and (step 108) is filed, directly or through collections, in nothing
--     landed on any scope;
--   its package: when its body has a package field, that field names mgr ({by: package}), and nothing else counts. When it has
--     none, the old installer's filing: a live "in" from x to a node whose body is a Setup named mgr,
--     added by the operator itself (core_operator(), under no automation's cause) and with no removal of it in x's record, that
--     Setup written by the operator alone
--     (core_apply_op_written); and no "in" from x, live or removed, to a Setup of another name, or (step 108) to a landable
--     Collection (a name and a numeric version, 77) of another name, nor one the record cannot name
--     ({by: setup, setup: that Setup's id}). The key and its prefix count for nothing.
--   an Identity (step 117): only an automation identity, by its own place and use: it sits at the operator's key
--     automation-identity:<its automation field>, and an Automation filed by the operator in the manager's landed Setup (on "all",
--     named mgr) runs as it ({by: automation, automation: that Automation's id}); its package field, if any, names mgr. Written
--     before apply, such an identity was never filed in its Setup, so the filing rule above cannot find it.
-- Being in no landed Setup and at one of the manager's desired keys is core_apply_diff's to check, before it calls this.
CREATE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- step 108: filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- step 117: an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of(public.core_operator(), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = public.core_operator()
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- step 108: a landable Collection (77) of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'setup', 'setup', s) END;
END$$;

-- the diff: items is [setup, desired...], each {key, space, body (a JSON object), links: [{kind, dst | dst_key, dst_space}],
-- grants: [{kind, holder | holder_key, holder_space}]} with kinds as numbers (core/api/apply.py resolves link names before)
CREATE FUNCTION core_apply_diff(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
        cur uuid; base jsonb; st uuid; landing boolean; ids uuid[]; filed uuid[] := '{}';
        r record; k record; nrev int; nbody jsonb; nended boolean; here boolean; mgrs text[]; other text; state text; unend boolean;
        ml jsonb; mg jsonb; got jsonb := '[]'; conflicts jsonb := '[]'; retire jsonb;
        adds jsonb := '[]';                           -- every link the apply adds: {src, dst, kind, key}
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]'; carried text[] := '{}';
        kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb;
        decls jsonb := '{}'; hids jsonb := '{}'; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
        sb jsonb; nh uuid[];
        lby uuid; lists jsonb; mine uuid[]; fm text[]; lm text[]; gone_ids uuid[] := '{}'; nown uuid[] := '{}'; unowned jsonb;
        towns text[]; unread jsonb; mwhy text;
        adopted jsonb := '[]';                        -- step 106: records taken into the manager in this apply (core_apply_adoptable)
        adopt jsonb;                                  -- step 106: core_apply_adoptable's answer for one record
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  sb := items->0->'body';
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = everyone AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = everyone AND s.at <= ld.at AND public.core_apply_operator(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = everyone AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_apply_operator(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. each desired record: its state, and the links and grants it names that are not there live
  FOR r IN SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o LOOP
    SELECT n.rev, public.b2_json(n.body), EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      INTO nrev, nbody, nended FROM public.node n WHERE n.id = r.id;
    here := FOUND;
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    state := NULL; unend := false; adopt := NULL;
    IF NOT here THEN
      state := 'create';
    ELSIF r.i = 0 THEN                                               -- the setup: M's landed one, or a Setup named M landed nowhere
      SELECT ld.name INTO other FROM public.landed ld WHERE ld.setup = r.id AND ld.scope = everyone LIMIT 1;
      IF r.id = cur OR (other IS NULL AND nbody->>'kind' = 'Setup' AND nbody->>'name' = mgr AND public.core_may_see(r.id)) THEN
        state := 'owned';
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'id', r.id, 'holder', other,
                       'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(r.id) THEN 'not this manager''s setup'
                                   ELSE 'hidden' END));
      END IF;
    ELSIF mgrs = ARRAY[mgr] THEN
      state := 'owned';
    ELSIF cardinality(mgrs) > 0 THEN                                 -- owned by another manager too, or only: refused, not picked
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                     'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END));
    ELSE                                                             -- in no landed Setup: a person's own, or hidden from the caller,
      adopt := CASE WHEN r.i > 0 THEN public.core_apply_adoptable(r.id, mgr, r.e->'body'->>'kind') END;   -- or (step 106) the
      IF adopt IS NOT NULL THEN                                      -- operator's alone and the manager's: taken into it here
        state := 'owned';
        adopted := adopted || (jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'kind', nbody->>'kind', 'rev', nrev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = r.id OR l.src = r.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = r.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     -- step 108: every record under it (closure), the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- step 108: the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || adopt);
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                       'why', CASE WHEN public.core_may_see(r.id) THEN 'in no setup' ELSE 'hidden' END));
      END IF;
    END IF;
    CONTINUE WHEN state IS NULL;
    IF state = 'owned' THEN
      unend := nended;
      state := CASE WHEN nbody IS NOT DISTINCT FROM r.e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END;   -- step 106: an
                                                     -- adopted record is an edit, even of the same body: its rev is checked as it is written
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'dst', y.dst) ORDER BY y.kind, y.dst), '[]') INTO ml
      FROM (SELECT DISTINCT (le->>'kind')::smallint AS kind,
                   coalesce(nullif(le->>'dst', '')::uuid, public.core_apply_id(me, nullif(le->>'dst_space', '')::uuid, le->>'dst_key')) AS dst
              FROM jsonb_array_elements(coalesce(r.e->'links', '[]')) le) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = y.dst AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'holder', y.holder) ORDER BY y.kind, y.holder), '[]') INTO mg
      FROM (SELECT DISTINCT (ge->>'kind')::smallint AS kind,
                   coalesce(nullif(ge->>'holder', '')::uuid, public.core_apply_id(me, nullif(ge->>'holder_space', '')::uuid, ge->>'holder_key')) AS holder
              FROM jsonb_array_elements(coalesce(r.e->'grants', '[]')) ge) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = y.holder AND l.dst = r.id AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    adds := adds || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.id, 'dst', x->'dst', 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(ml) x), '[]')
                       || coalesce((SELECT jsonb_agg(jsonb_build_object('src', x->'holder', 'dst', r.id, 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(mg) x), '[]');
    IF r.i > 0 AND (EXISTS (SELECT 1 FROM jsonb_array_elements(ml) x WHERE (x->>'kind')::int = 5 AND (x->>'dst')::uuid = st)
                    OR (here AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = st AND l.kind = 5))) THEN
      filed := filed || r.id;                                        -- carried by the target setup once the apply is written
    END IF;
    got := got || jsonb_build_object('i', r.i, 'id', r.id, 'state', state, 'unend', unend, 'rev', nrev,
                                       'kind', r.e->'body'->>'kind', 'links', ml, 'grants', mg);
  END LOOP;
  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  FOR r IN SELECT x.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5
                             UNION SELECT u FROM unnest(mine) u) x
            WHERE x.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id)
              AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x.id) ORDER BY x.id LOOP
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    IF mgrs = ARRAY[mgr] THEN
      gone_ids := gone_ids || r.id;
    ELSE
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('id', r.id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm),
                     'listed_by', to_jsonb(lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = r.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)));
    END IF;
  END LOOP;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    FOR k IN SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v) ORDER BY 1 LOOP
      nown := nown || k.id;
      mgrs := array_remove(ARRAY(SELECT DISTINCT u FROM unnest(
                ARRAY(SELECT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                       WHERE l.src = k.id AND l.kind = 5)
                || ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(k.id::text), '[]')))) u ORDER BY 1), mgr);
      IF cardinality(mgrs) > 0 THEN
        conflicts := conflicts || jsonb_build_object('key', k.key, 'id', k.id, 'holder', to_jsonb(mgrs), 'why', 'moving between managers');
      END IF;
    END LOOP;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
  END IF;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what step 2 found M alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_apply_operator(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_apply_operator(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_apply_operator(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing THEN
    -- The nodes with no head (written before step 103) are read once a call, before the first kind whose records are needed, and their ids
    -- kept by kind (step 115). A kind then reads its own records only. Both loops share the same snapshot.
    FOR k IN SELECT e->'body' AS b, e->'body'->>'name' AS name, e->'body'->>'shape' AS shape
               FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
              WHERE t.o > 1 AND e->'body'->>'kind' = 'Kind' AND e->'body'->>'name' IS NOT NULL AND ids[t.o::int] = ANY (filed)
              ORDER BY 2 LOOP
      carried := carried || k.name;
      IF k.shape = 'Kind/2' THEN
        kspec := k.b - 'kind' - 'name' - 'shape' - 'mode';
        flds := ARRAY(SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(k.b->'fields') = 'object' THEN k.b->'fields' ELSE '{}' END));
      ELSE
        kspec := NULL;
        flds := ARRAY(SELECT jsonb_array_elements_text(CASE WHEN jsonb_typeof(k.b->'fields') = 'array' THEN k.b->'fields' ELSE '[]' END));
      END IF;
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
       WHERE x.b->>'kind' = k.name
         AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.b2_shape(x.b, kspec, x.b)) > 0 ELSE false END
              OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
      IF cnt > 0 THEN
        misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                     'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      END IF;
      gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
      IF cardinality(gone) > 0 THEN
        SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
          SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT public.b2_json(n.body) FROM public.node n WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IN (k.name, '')   -- step 116: node_b2_kind
                 AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
       WHERE x.b->>'kind' = k.name;
      frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
    END LOOP;
    -- declarations the landing alters: the GlobalDeclarations the target setup carries (keys the core reads) against landed_decl
    WITH nw AS (SELECT DISTINCT ON (e->'body'->>'key') e->'body'->>'key' AS key, e->'body'->'value' AS value
                  FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                 WHERE t.o > 1 AND e->'body'->>'kind' = 'GlobalDeclaration' AND jsonb_typeof(e->'body'->'key') = 'string'
                   AND ids[t.o::int] = ANY (filed) AND public.b2_decl_key(e->'body'->>'key') IS NOT NULL ORDER BY e->'body'->>'key'),
         od AS (SELECT d.key, d.value FROM public.landed_decl d WHERE d.name = mgr)
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw WHERE nw.key NOT IN (SELECT od.key FROM od)), '[]'),
             'changed', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw JOIN od ON od.key = nw.key WHERE od.value IS DISTINCT FROM nw.value), '[]'),
             'removed', coalesce((SELECT jsonb_agg(od.key ORDER BY od.key) FROM od WHERE od.key NOT IN (SELECT nw.key FROM nw)), '[]'))
      INTO decls;
    -- held ids the landing alters: the target setup's list against landed_hold
    nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                     WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
             'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  -- 4. access: every grant, membership and filing the apply adds, links reaching outside the set, and what the core cannot judge
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'node', p->'dst', 'kind', CASE WHEN (p->>'kind')::int = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p->'src') ORDER BY p->>'key', p->>'kind', p->>'src')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'group', p->'dst') ORDER BY p->>'key', p->>'dst')
                           FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 1), '[]'),
    -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'into', p->'dst', 'inherits', coalesce((
                             SELECT jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END)
                                              ORDER BY g.src, g.kind)
                               FROM (SELECT a.src, a.kind FROM public.core_apply_reach((p->>'dst')::uuid) a
                                     UNION SELECT (q->>'src')::uuid, (q->>'kind')::smallint FROM jsonb_array_elements(adds) q
                                      WHERE (q->>'kind')::int IN (2, 3) AND q->>'dst' = p->>'dst'
                                     EXCEPT SELECT b.src, b.kind FROM public.core_apply_reach((p->>'src')::uuid) b) g), '[]'))
                           ORDER BY p->>'key', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 5), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'kind', p->'kind', 'dst', p->'dst') ORDER BY p->>'key', p->>'kind', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int NOT IN (2, 3) AND (p->>'dst')::uuid <> ALL (ids)), '[]'))
    INTO acc;
  -- what the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), link kinds whose
  -- meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities, credentials,
  -- invites, sign-in pairs, groups, grants, connections) written or retired
  IF decls <> '{}' AND (jsonb_array_length(decls->'added') + jsonb_array_length(decls->'changed') + jsonb_array_length(decls->'removed')) > 0 THEN
    unk := unk || to_jsonb('declarations altered'::text);
  END IF;
  IF hids <> '{}' AND (jsonb_array_length(hids->'added') + jsonb_array_length(hids->'removed')) > 0 THEN
    unk := unk || to_jsonb('held ids altered'::text);
  END IF;
  IF jsonb_array_length(unread) > 0 THEN                       -- what another manager owns by its list is not known: one may move here
    unk := unk || to_jsonb('lists unreadable'::text);
  END IF;
  unk := unk || coalesce((SELECT jsonb_agg(DISTINCT 'link kind ' || (p->>'kind')) FROM jsonb_array_elements(adds) p
                                   WHERE (p->>'kind')::int IN (4, 6, 7)), '[]')
                     || coalesce((SELECT jsonb_agg(DISTINCT 'a ' || x.kind || ' record written or retired') FROM (
                                    SELECT w->>'kind' AS kind FROM jsonb_array_elements(got) w WHERE w->>'state' IN ('create', 'edit') OR (w->>'unend')::boolean
                                    UNION SELECT w->>'kind' FROM jsonb_array_elements(retire) w) x
                                   WHERE x.kind IN ('Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant',
                                                    'Connection')), '[]');
  -- holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
  -- or granted change on it by this apply: such a holder could file records into it, and so claim them for M
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') INTO setters FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_apply_operator(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_apply_operator((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$$;

REVOKE ALL ON FUNCTION core_apply_id(uuid, uuid, text), core_apply_operator(uuid), core_apply_owns(jsonb), core_apply_reach(uuid), core_apply_diff(text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION core_apply_adoptable(uuid, text, text), core_apply_op_written(uuid), core_apply_in_events(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION core_apply_capped(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_apply_diff(text, jsonb) TO core_app;

-- ============================================================ core/sql/85-write-enforce-brake.sql
-- core/sql/85-write-enforce-brake.sql · step 87 (write-rules brake, 17 Dec 2026): the operator's
-- agents may take session classes OFF write_rules_enforce, never put one on; and the operator reads a core setting. **NO DATA**.
--   core_write_enforce_off(classes, reason)  for a member of the operator's group or a session acting for one (core_is_operator of the
--                         caller: an agent's token acts for its person). Under the setting's row lock, so a concurrent set can neither lose
--                         the off nor bring a class back in the same moment, it writes the current list minus classes ("all": every one):
--                         always a subset, never a class added, no other key touched. Unknown class names refuse (22023). Each call is a
--                         fact on the operator's group (source core:write-rules, the core's own: op off, who, before, after, reason). Returns {before, after}.
--                         Putting a class on stays core_setting_set, the operator's own hand.
--   core_setting_set      80's, with three more checks on write_rules_enforce (enforce-switch): each class named once; open only
--                         once a see lift row is there, connector once a see and a filing lift row are (core_write_has_lift; rules-lifts,
--                         or enforcing them drops their lifts); and a core:write-rules fact (op set, before, after) on the operator's group,
--                         taken under the setting's row lock. The lift check runs at set time only: a lift row that goes later (its package
--                         retired, its Setup ended) while open or connector is enforced drops that lift again; the answer is the brake
--                         A landed declaration already had its core_write_rule_yes row (81 refuses the landing without it).
--   core_setting_get(key)  one core setting {key, value, default} for the operator (and its agents); any other caller 42501.
--   core_write_missing_lifts(v, kinds)  the lifts LIFTS gives today that enforcing the classes in v would drop: for open and
--                         connector a see lift per kind in kinds (own_keys.KINDS, passed in by brain-api: the core names no package kind),
--                         and connector's filing lift; each "class:see:Kind" or "connector:in". brain-api refuses a set that misses any,
--                         naming them (v_setting), and GET /v1/setting?key=write_rules_enforce answers them as "missing" (a lift
--                         that went after the set shows there). The operator (and its agents) only.
-- Effect: link_rights reads the setting per link (the next transaction); brain-api's open_guard within SETTING_TTL_S (5 s).
SET ROLE core_owner;

CREATE FUNCTION core_write_enforce_off(classes text[], reason text) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE known text[] := ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']; me uuid := public.core_caller();
        cur jsonb; nxt jsonb; x text; g uuid;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN       -- a member of the operator's group (its agents act for one)
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, takes a class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF public.core_bounded_until() IS NOT NULL THEN                -- a bounded caller (a task) never brakes (B1, 33-bounded.sql)
    RAISE EXCEPTION 'a bounded session takes no class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF classes IS NULL OR cardinality(classes) NOT BETWEEN 1 AND 7 THEN RAISE EXCEPTION 'name the classes to take off, or all' USING ERRCODE = '22023'; END IF;
  FOREACH x IN ARRAY classes LOOP
    IF x IS NULL OR NOT (x = 'all' OR x = ANY (known)) THEN RAISE EXCEPTION 'not a session class: %', x USING ERRCODE = '22023'; END IF;
  END LOOP;
  IF reason IS NULL OR length(reason) NOT BETWEEN 3 AND 400 THEN RAISE EXCEPTION 'reason: 3 to 400 characters' USING ERRCODE = '22023'; END IF;
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'write_rules_enforce' FOR UPDATE;   -- held to the end of the transaction
  IF cur IS NULL OR jsonb_typeof(cur) <> 'array' THEN cur := '[]'::jsonb; END IF;
  nxt := CASE WHEN 'all' = ANY (classes) THEN '[]'::jsonb
              ELSE coalesce((SELECT jsonb_agg(a.e ORDER BY a.o) FROM jsonb_array_elements(cur) WITH ORDINALITY a(e, o)
                             WHERE NOT ((a.e #>> '{}') = ANY (classes))), '[]'::jsonb) END;
  IF nxt IS DISTINCT FROM cur THEN
    UPDATE public.core_setting SET value = nxt WHERE key = 'write_rules_enforce';      -- only ever a subset of cur
  END IF;
  g := public.core_operator_group();
  IF g IS NOT NULL THEN
    INSERT INTO public.fact (node, body, source) VALUES (g, jsonb_build_object('kind', 'WriteRulesEnforce', 'op', 'off', 'before', cur,
      'after', nxt, 'reason', reason), 'core:write-rules');
  END IF;
  RETURN jsonb_build_object('before', cur, 'after', nxt);
END$$;

CREATE FUNCTION core_setting_get(k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads a core setting' USING ERRCODE = '42501'; END IF;
  SELECT s.key, s.value, s.fallback INTO r FROM public.core_settings() s WHERE s.key = k;
  IF NOT FOUND THEN RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023'; END IF;
  RETURN jsonb_build_object('key', r.key, 'value', coalesce(r.value, r.fallback), 'default', r.fallback);
END$$;

-- a live lift row for (class, kind, add) on records of kind nk (NULL: any): core_write_row's or a landed package declaration's, of the
-- lift role (83-write-rule-roles.sql); an own_record lift lifts only records of its node_kind, so a see lift is asked per kind
CREATE FUNCTION core_write_has_lift(c text, k integer, nk text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = 'add' AND (nk IS NULL OR r.node_kind = nk)
                   AND NOT (r.holder IN ('any', 'self') AND r.dst = 'any') AND NOT (k IN (1, 2, 3) AND r.holder = 'any'))
      OR EXISTS (SELECT 1 FROM public.landed_decl dc
                  WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = 'add'
                    AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                    AND (nk IS NULL OR split_part(dc.key, ':', 6) = nk)
                    AND NOT (k IN (1, 2, 3) AND split_part(dc.key, ':', 5) = 'any')
                    AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                    AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                  AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) $$;
REVOKE ALL ON FUNCTION core_write_has_lift(text, integer, text) FROM PUBLIC;

CREATE FUNCTION core_write_missing_lifts(v jsonb, kinds text[]) RETURNS text[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE miss text[] := '{}'; c text; nk text;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, reads the write rules'' lifts' USING ERRCODE = '42501';
  END IF;
  IF v IS NULL OR jsonb_typeof(v) <> 'array' THEN RETURN miss; END IF;
  FOREACH c IN ARRAY ARRAY['open', 'connector'] LOOP
    CONTINUE WHEN NOT v ? c;
    IF cardinality(coalesce(kinds, '{}')) = 0 THEN miss := miss || (c || ':see:?'); END IF;
    FOREACH nk IN ARRAY coalesce(kinds, '{}') LOOP
      IF NOT public.core_write_has_lift(c, 2, nk) THEN miss := miss || (c || ':see:' || nk); END IF;
    END LOOP;
  END LOOP;
  IF v ? 'connector' AND NOT public.core_write_has_lift('connector', 5, NULL) THEN miss := miss || 'connector:in'::text; END IF;
  RETURN miss;
END$$;

-- 80's core_setting_set, with the write_rules_enforce checks and log above (marked "write-brake")
CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was jsonb;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers «all»'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    SELECT s.value INTO was FROM public.core_setting s WHERE s.key = k FOR UPDATE;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  IF k = 'write_rules_enforce' AND public.core_operator_group() IS NOT NULL THEN   -- write-brake: who set it, before and after
    INSERT INTO public.fact (node, body, source) VALUES (public.core_operator_group(), jsonb_build_object('kind', 'WriteRulesEnforce',
      'op', 'set', 'before', coalesce(was, '[]'::jsonb), 'after', v), 'core:write-rules');
  END IF;
END$$;


REVOKE ALL ON FUNCTION core_write_enforce_off(text[], text), core_setting_get(text), core_write_missing_lifts(jsonb, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_write_enforce_off(text[], text), core_setting_get(text), core_write_missing_lifts(jsonb, text[]) TO core_app;

-- ============================================================ core/sql/86-timing.sql
-- core/sql/86-timing.sql . step 91 (trigger timing, 17 Dec 2026), **NO DATA**: speed only. Catalog only (two functions, probe
-- probes on link); no table, column or stored record is written.
-- On a full-size brain one INSERT INTO link costs ~160 ms (under 5 ms on a small one) and about 14 functions fire on it, plus the
-- foreign keys and policies; nothing names which costs the time. With core.timing 'on' in a transaction (brain-api sets it
-- only for a signed-in request with Prefer: timing=statements), probes around each trigger add each trigger's time by name to
-- core.timing_acc, and brain-api answers the names and times in Server-Timing. Names and times only, no value.
--   core_timing_add(name, ms)  the shared accumulator: any core function may time its own steps with it (no-op unless 'on').
--   core_timing_probe()        the probe function; the functions already on link are untouched.
SET ROLE core_owner;

-- The accumulator, one entry per name: "name:ms:calls;" in the transaction-local setting core.timing_acc. Adds only while
-- core.timing is 'on' in this transaction, else returns at once. A name is 1 to 64 of [A-Za-z0-9_.-]; anything else is dropped.
-- The setting stays below 8000 characters (a guard on one oversized value, not a limit): a new name past that is dropped.
CREATE FUNCTION core_timing_add(name text, ms numeric) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE acc text; p int; q int; e text[];
BEGIN
  IF current_setting('core.timing', true) IS DISTINCT FROM 'on' THEN RETURN; END IF;
  IF name IS NULL OR name !~ '^[A-Za-z0-9_.-]{1,64}$' OR ms IS NULL THEN RETURN; END IF;
  ms := round(greatest(ms, 0), 3);
  acc := coalesce(current_setting('core.timing_acc', true), '');
  p := strpos(';' || acc, ';' || name || ':');
  IF p = 0 THEN
    IF length(acc) > 8000 THEN RETURN; END IF;
    acc := acc || name || ':' || ms || ':1;';
  ELSE
    q := p + strpos(substr(acc, p), ';') - 1;                    -- the entry's closing ';'
    e := string_to_array(substr(acc, p, q - p), ':');
    acc := left(acc, p - 1) || name || ':' || (e[2]::numeric + ms) || ':' || (e[3]::bigint + 1) || ';' || substr(acc, q + 1);
  END IF;
  PERFORM set_config('core.timing_acc', acc, true);
END$$;
GRANT EXECUTE ON FUNCTION core_timing_add(text, numeric) TO core_app, core_rec;

-- A probe: the time since the previous probe at the same trigger depth (core.timing_t<depth>, transaction-local) is added under
-- TG_ARGV[0], the name of what ran between the two ('' = a run starts here, nothing added). Then it stamps the clock again, so its
-- own work is not counted. A BEFORE ROW probe returns NEW unchanged; the others return NULL (ignored).
CREATE FUNCTION core_timing_probe() RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := 'core.timing_t' || pg_trigger_depth(); t numeric := extract(epoch FROM clock_timestamp()); prev text;
BEGIN
  IF TG_ARGV[0] <> '' THEN
    prev := current_setting(k, true);
    IF prev IS NOT NULL AND prev <> '' THEN PERFORM public.core_timing_add(TG_ARGV[0], (t - prev::numeric) * 1000); END IF;
  END IF;
  PERFORM set_config(k, extract(epoch FROM clock_timestamp())::text, true);
  IF TG_LEVEL = 'ROW' AND TG_WHEN = 'BEFORE' THEN RETURN NEW; END IF;
  RETURN NULL;
END$$;

-- Probes on INSERT INTO link. Those of one timing and level fire in name order (byte order), so each probe is named to sort
-- right after the one it closes (<name>__t: '_' sorts before any letter), and each run opens with a probe that sorts before
-- all others of the run. Every probe fires only WHEN core.timing is 'on': off, a probe costs that one check.
--   BEFORE STATEMENT  a_timing_bs | link_guard | link_guard__t
--   BEFORE ROW        a_timing_br | lease_guard_link | link_no_group_in | link_public | link_rights | link_rights_life | rules_land,
--                     each closed by its __t probe. a_timing_br adds to trg_row_write the time since the previous probe: for the
--                     first one the statement's start, for each next one the previous write.
--   (RLS WITH CHECK, constraints, heap and index writes: trg_row_write, closed by "A_timing_ar")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_c_* (the foreign keys by, dst, src) | a_timing_ri (trg_fk_checks) | b2_in |
--                     link_cgrant_i | link_closure_iud | link_end_due_i | link_queue_open_i | link_rec | link_search_i, each closed
--                     by its __t probe. Upper case sorts before "RI_", "a_" after it.
--   AFTER STATEMENT   a_timing_as | zz_durable_link | zz_durable_link__t
-- One that does not fire (its WHEN) shows as about 0 ms. Time of a nested statement counts in the one that ran it (its own probes
-- use the next depth's stamp).
CREATE TRIGGER a_timing_bs BEFORE INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER link_guard__t BEFORE INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_guard');
CREATE TRIGGER a_timing_br BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_row_write');
CREATE TRIGGER lease_guard_link__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_link');
CREATE TRIGGER link_no_group_in__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_no_group_in');
CREATE TRIGGER link_public__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_public');
CREATE TRIGGER link_rights__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rights');
CREATE TRIGGER link_rights_life__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rights_life');
CREATE TRIGGER rules_land__t BEFORE INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_rules_land');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fk_checks');
CREATE TRIGGER b2_in__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_in');
CREATE TRIGGER link_cgrant_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_cgrant_i');
CREATE TRIGGER link_closure_iud__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_closure_iud');
CREATE TRIGGER link_end_due_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_end_due_i');
CREATE TRIGGER link_queue_open_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_queue_open_i');
CREATE TRIGGER link_rec__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_rec');
CREATE TRIGGER link_search_i__t AFTER INSERT ON link FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_link_search_i');
CREATE TRIGGER a_timing_as AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_link__t AFTER INSERT ON link FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_link');

-- ============================================================ core/sql/87-node-timing.sql
-- core/sql/87-node-timing.sql . step 97 (trigger timing on node and fact, 17 Dec 2026), **NO DATA**: speed only. Catalog only
-- (36 probes, step 91's core_timing_probe); no table, column or stored record is written, no trigger function is altered.
-- core_node_key costs ~465 ms a call and step 91 timed only link. core_node_key's own two steps are timed in
-- 23-own-ids.sql (core_node_key.alias, core_node_key.insert).
SET ROLE core_owner;

-- Probes on INSERT and UPDATE of node and on INSERT into fact, the pattern of step 91 (86-timing.sql) on link: those of one
-- timing and level fire in name order (byte order), each probe <name>__t (INSERT) or <name>__u (UPDATE) sorts right after the
-- trigger it closes, each run opens with a probe that sorts before all others of the run, and every probe fires only WHEN
-- core.timing is 'on' (off, a probe costs that one check). Each probe's events are its trigger's own (UPDATE OF body where the
-- trigger has it), so a trigger that does not fire leaves no entry. Entry names are trg_<trigger>; an UPDATE entry has the suffix .u;
-- the row write and the foreign keys, names link's probes also use, are trg_node.* and trg_fact.* (link keeps trg_row_write and
-- trg_fk_checks). Neither table is partitioned: the probes sit on the tables themselves.
-- node, INSERT (core_node_key, core_node_new, core_node_space_key):
--   BEFORE STATEMENT  a_timing_bs (stamps the start; no core trigger of this run)
--   BEFORE ROW        a_timing_br (trg_node.row_write) | lease_guard_node | lease_guard_node__t
--   (RLS WITH CHECK, constraints, heap and index writes: trg_node.row_write, closed by "A_timing_ar")
--   AFTER ROW         "A_timing_ar" | RI_ConstraintTrigger_c_* (node_by_fkey) | a_timing_ri (trg_node.fk_checks) | b2_node |
--                     node_order_idx | node_owner | node_rec, each closed by its __t probe
--   AFTER STATEMENT   a_timing_as | zz_durable_node | zz_durable_node__t
-- node, UPDATE:
--   BEFORE STATEMENT  a_timing_bs
--   BEFORE ROW        a_timing_bu (trg_node.row_write.u) | lease_guard_node | lease_guard_node__u | node_edit | node_edit__u
--   AFTER ROW         "A_timing_au" (trg_node.row_write.u) | RI_ConstraintTrigger_a_* (the keys that point at node) and _c_*
--                     (node_by_fkey), queued only when a key column gets a new value | a_timing_riu (trg_node.fk_checks.u) | b2_node |
--                     node_order_idx | node_rec | node_search | node_vouch_clear, each closed by its __u probe
--   AFTER STATEMENT   a_timing_as | zz_durable_node | zz_durable_node__u
-- fact, INSERT (fact is append only: fact_no_change refuses every UPDATE, so UPDATE has no probes):
--   BEFORE STATEMENT  a_timing_bs
--   BEFORE ROW        a_timing_br (trg_fact.row_write) | fact_a_reserved | fact_b_cause | fact_end_kept | fact_meter_i |
--                     fact_source_guard | lease_guard_end, each closed by its __t probe
--   AFTER ROW         "A_timing_ar" (trg_fact.row_write) | RI_ConstraintTrigger_c_* (fact_by_fkey, fact_node_fkey) | a_timing_ri
--                     (trg_fact.fk_checks) | fact_node_end_i | fact_queue_open_i, each closed by its __t probe
--   AFTER STATEMENT   a_timing_as | zz_durable_fact | zz_durable_fact__t
-- A statement a trigger runs (node_owner's link, node_rec's facts) is timed at the next depth by its own table's probes, and its
-- time also counts in the trigger that ran it.
CREATE TRIGGER a_timing_bs BEFORE INSERT OR UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER a_timing_br BEFORE INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write');
CREATE TRIGGER lease_guard_node__t BEFORE INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_node');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.fk_checks');
CREATE TRIGGER b2_node__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_node');
CREATE TRIGGER node_order_idx__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_order_idx');
CREATE TRIGGER node_owner__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_owner');
CREATE TRIGGER node_rec__t AFTER INSERT ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_rec');
CREATE TRIGGER a_timing_as AFTER INSERT OR UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_node__t AFTER INSERT ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_node');
CREATE TRIGGER a_timing_bu BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write.u');
CREATE TRIGGER lease_guard_node__u BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_node.u');
CREATE TRIGGER node_edit__u BEFORE UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_edit.u');
CREATE TRIGGER "A_timing_au" AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.row_write.u');
CREATE TRIGGER a_timing_riu AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node.fk_checks.u');
CREATE TRIGGER b2_node__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_b2_node.u');
CREATE TRIGGER node_order_idx__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_order_idx.u');
CREATE TRIGGER node_rec__u AFTER UPDATE ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_rec.u');
CREATE TRIGGER node_search__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_search.u');
CREATE TRIGGER node_vouch_clear__u AFTER UPDATE OF body ON node FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_node_vouch_clear.u');
CREATE TRIGGER zz_durable_node__u AFTER UPDATE ON node FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_node.u');
CREATE TRIGGER a_timing_bs BEFORE INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER a_timing_br BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.row_write');
CREATE TRIGGER fact_a_reserved__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_a_reserved');
CREATE TRIGGER fact_b_cause__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_b_cause');
CREATE TRIGGER fact_end_kept__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_end_kept');
CREATE TRIGGER fact_meter_i__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_meter_i');
CREATE TRIGGER fact_source_guard__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_source_guard');
CREATE TRIGGER lease_guard_end__t BEFORE INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_lease_guard_end');
CREATE TRIGGER "A_timing_ar" AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.row_write');
CREATE TRIGGER a_timing_ri AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact.fk_checks');
CREATE TRIGGER fact_node_end_i__t AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_node_end_i');
CREATE TRIGGER fact_queue_open_i__t AFTER INSERT ON fact FOR EACH ROW
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_fact_queue_open_i');
CREATE TRIGGER a_timing_as AFTER INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('');
CREATE TRIGGER zz_durable_fact__t AFTER INSERT ON fact FOR EACH STATEMENT
  WHEN (current_setting('core.timing', true) = 'on') EXECUTE FUNCTION core_timing_probe('trg_zz_durable_fact');

-- ============================================================ core/sql/88-search-queue.sql
-- core/sql/88-search-queue.sql . step 98 (search-index writes queued to the worker, 17 Dec 2026), **NO DATA**: speed only. Catalog
-- only: two tables (empty), three functions added, six re-bodied here and two in 55-end.sql (core_find, core_find_sorted), in place
-- (same signatures, settings, grants); no trigger, column of another table or stored record touched. Measured (step 91/97 timing):
-- link_search_i ~600 ms per grant link of a big body (one search_idx entry per distinct word, three btrees), and core_node_key
-- ~1.1 s (its owner `change` link runs the same trigger).
--
-- 1. What moves. While a drain is live (search_drain_at, below), every writer that ADDS entries only queues the pair (key, node) in
--    search_pending: a grant (link kind 2 or 3, search_grant; a new node is indexed by its creator's `change` link, node_owner), an
--    `in` (closure kind 5, search_in_add), and a body edit that gains terms (search_body, one pair per key of the node). The brain's
--    worker (brain-api's change listener, the leader, core/api/listen.py) drains the queue with core_search_drain: the same entries
--    (key, term, seq, node) these functions wrote. With no live drain (code before step 98 leads: a roll, a roll back) the writers
--    write the entries themselves, as at step 97.
-- 2. Findable at commit: the queue counts as the index. core_find and core_find_sorted (55-end.sql) take as candidates,
--    beside the index's entries, the queued pairs under the caller's keys whose node's body has every term (core_find_queued), the
--    answer an index with those entries written at once gives. The drain only lowers the cost.
-- 3. What stays synchronous: every REMOVAL. A grant that goes and an `in` that goes delete their entries in the writing transaction,
--    as before, AND the pair's queued entry, under the same per-pair lock; a body edit deletes the terms it lost at once; erase deletes
--    links and closure through these same functions, and the drain drops a pair whose node is gone. So nothing is findable after its
--    grant goes, and a word taken out of a body stops matching at once.
-- 4. The index stays a candidate list, not an authority: core_find filters every candidate with core_access (55-end.sql), so a
--    queued or stale entry does not show a record to a caller that may not see it.
-- 5. Locks: a grant and an `in` still take the writers' per-pair advisory lock (20261122) before they queue, so a removal of the same
--    pair waits for them (or they for it) and reads the other's committed link; the drain only tries those locks and the nodes'
--    FOR SHARE (SKIP LOCKED): it does not wait on a writer, and a writer waits on it at most one call (its ms).
SET ROLE core_owner;

-- the queue: one entry per (key, node) pair whose entries a writer added while a drain was live; at, when it was first queued (the
-- drain reads the oldest first). Owner only, like search_idx: the writers, the drain and find are SECURITY DEFINER.
CREATE TABLE search_pending (
  key  uuid NOT NULL,
  node uuid NOT NULL,
  at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (key, node)
);
CREATE INDEX search_pending_at ON search_pending (at);
ALTER TABLE search_pending ENABLE ROW LEVEL SECURITY; ALTER TABLE search_pending FORCE ROW LEVEL SECURITY;
-- when a drain last ran (one entry, written by core_search_drain at most once every 5 s): the writers queue only while it is under
-- 30 s old, so code that does not drain (before step 98) leaves no queue behind it. Owner only.
CREATE TABLE search_drain_at (
  one boolean PRIMARY KEY DEFAULT true CHECK (one),
  at  timestamptz NOT NULL
);
ALTER TABLE search_drain_at ENABLE ROW LEVEL SECURITY; ALTER TABLE search_drain_at FORCE ROW LEVEL SECURITY;
CREATE FUNCTION core_search_queues() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '30 seconds')
$$;
REVOKE ALL ON FUNCTION core_search_queues() FROM PUBLIC;

-- the queued candidates of a find: the nodes of the pairs queued under the keys ks whose body has t1 and every term of more, by the
-- same terms the drain will write (core_index_terms). A word is looked for in the lower-cased body first (strpos: every word core_terms
-- gives is a substring of it), so a body without it is not split. Inlined into find (one SELECT, no SET, not SECURITY DEFINER).
-- Cost: one probe of search_pending's key per key when nothing is queued under them; else one body read per queued pair under them.
CREATE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
  SELECT n.seq, n.id FROM public.node n
   WHERE n.id IN (SELECT p.node FROM public.search_pending p WHERE p.key = ANY (ks))
     AND (left(t1, 1) = '#' OR strpos(lower(n.body), t1) > 0)
     AND (ARRAY[t1] || more) <@ public.core_index_terms(n.body)
$$;
REVOKE ALL ON FUNCTION core_find_queued(uuid[], text, text[]) FROM PUBLIC;

-- body edit: the lost terms go at once under every key; the gained ones are queued, one pair per key (no live drain: written, as 47)
CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  IF NOT EXISTS (SELECT 1 FROM unnest(n) t WHERE NOT (t = ANY (o))) THEN RETURN NULL; END IF;
  IF public.core_search_queues() THEN   -- step 98: queued, drained by core_search_drain
    INSERT INTO public.search_pending (key, node) SELECT k, NEW.id FROM unnest(ks) k ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o))
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;

-- grant added: queued under the pair lock (no live drain: written, as step 93); grant removed: as step 93 had it, and the pair's
-- queued entry goes too
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    -- step 93: '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- step 98: core_search_drain adds the entries
    ELSE
      SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_index_terms(b)) AND node = d;
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

-- `in` added: the new (collection, node) pairs queued under their pair locks (no live drain: written, as step 90)
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_index_terms(b.body) AS ts
                            FROM d, LATERAL (SELECT body, seq FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

-- `in` removed: as before, and the queued entries of the pairs no longer keyed go too
CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.anc, x.node, public.core_index_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x, public.node n
      WHERE n.id = x.node
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;

-- The drain: it first marks itself live (search_drain_at, written only when older than 5 s). Then the oldest `lim` queued pairs whose
-- pair lock is free (tried, not waited on), their nodes FOR SHARE SKIP LOCKED (a body edit in flight: next call), each node's terms
-- worked out once; per pair, under its lock: the queued entry deleted, and when it was still there and the key still keys the node (a
-- grant 2 or 3, or `in`), the entries search_grant writes (key, term, seq, node). A pair whose node is gone is dropped. Stops after
-- the pair that passes `ms` milliseconds; what is left waits for the next call. One drain at a time (tried). Answers the nodes whose
-- pairs it took off the queue (the caller wakes them), how many pairs are queued after it (read up to 10000) and the age in seconds
-- of the oldest (NULL: none). Timed (step 91) when core.timing is 'on': core_search_drain.terms, core_search_drain.insert.
-- Run by: brain-api's change listener, the leader, every tick (core/api/listen.py).
CREATE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_index_terms(r.body); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > greatest(coalesce(ms, 0), 0) * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= greatest(coalesce(ms, 0), 0) * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;
REVOKE ALL ON FUNCTION core_search_drain(int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_search_drain(int, int) TO core_app;

-- The upkeep: a queued pair's entries are not missing, they are on their way (the drain adds them). core_search_check and the
-- `missing` half of core_search_diff leave out the terms of queued pairs that are not in the index yet; every other entry, and
-- every extra one, is counted as before. Writer and drain each commit a pair's queued entry with its link, closure or entries, so
-- one snapshot reads both or neither.
CREATE OR REPLACE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
#variable_conflict use_column
DECLARE r record; last uuid; ts text[];
BEGIN
  FOR r IN SELECT i.key AS k, i.term AS t, i.seq AS q, i.node AS d, n.seq AS nq, n.body AS b
             FROM public.search_idx i LEFT JOIN public.node n ON n.id = i.node LOOP
    IF r.d IS DISTINCT FROM last THEN last := r.d; ts := CASE WHEN r.nq IS NULL THEN NULL ELSE public.core_index_terms(r.b) END; END IF;
    IF r.nq IS NULL OR r.q IS DISTINCT FROM r.nq OR NOT (r.t = ANY (ts))
       OR NOT (EXISTS (SELECT 1 FROM public.link a WHERE a.src = r.k AND a.dst = r.d AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.d AND c.kind = 5 AND c.anc = r.k)) THEN
      key := r.k; term := r.t; seq := r.q; node := r.d; what := 'extra'; RETURN NEXT;
    END IF;
  END LOOP;
  RETURN QUERY
  SELECT k.key, t.term, n.seq, k.node, 'missing'::text FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
      UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
      UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0)
     AND NOT EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k.key AND p.node = k.node);   -- step 98: queued, not missing
END$$;
-- the count of core_search_diff: |index| - |expected| + 2m (47-find.sql), with a queued pair's absent terms in neither
-- `expected` nor m (they are absent from the index too, so |index EXCEPT expected| is unchanged)
CREATE OR REPLACE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
  SELECT (SELECT count(*) FROM public.search_idx) - count(*) FILTER (WHERE x.present OR NOT x.queued)
         + 2 * count(*) FILTER (WHERE NOT x.present AND NOT x.queued)
    FROM (SELECT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq) AS present,
                 k.queued
            FROM (SELECT k0.key, k0.node, EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k0.key AND p.node = k0.node) AS queued
                    FROM (SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
                          UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
                          UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k0) k
            JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)) x
$$;

-- ============================================================ core/sql/89-rule-broker.sql
-- core/sql/89-rule-broker.sql . rule-broker (18 Dec 2026, security): the write rules' "connections" holder is the broker brain-api
-- itself uses. brain-api reads the broker from the core setting broker_identity and, when that is unset (JSON null), from the deploy's
-- BRAIN_BROKER_IDENTITY (server.core_setting, chart broker.identity). core_rule_connections (78-write-rule-lifts.sql) read the setting
-- only, so on a deploy that names the broker by the env alone the lift rows saw no broker while open_guard's LIFTS did: 4 narrowings
-- (own_see) and 18 widenings (connector filing into a collection the broker holds) in the step-99 parity run, once a class is enforced.
-- Now one source: the setting when it is not null, else core.broker, the value brain-api's tx() sets on every transaction it opens
-- (server.BROKER_IDENTITY_ENV, '' when the deploy names none; deploy/bin/codegate pins that one place). Same checks after either:
-- a lower-case uuid, and core_broker_ok (no operator rights), read at every use. A garbage setting stays garbage (no broker), as in
-- brain-api, where a set value is never replaced by the env. Functions only: no table or row touched.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_rule_connections() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb; e text; b uuid;
BEGIN
  SELECT s.value INTO v FROM public.core_settings() s WHERE s.key = 'broker_identity';
  IF v IS NULL OR jsonb_typeof(v) = 'null' THEN                -- unset: the deploy's broker, as brain-api falls back to it
    e := nullif(current_setting('core.broker', true), '');
    IF e IS NULL THEN RETURN NULL; END IF;
    v := to_jsonb(e);
  END IF;
  IF jsonb_typeof(v) <> 'string' OR NOT (v #>> '{}') ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  b := (v #>> '{}')::uuid;
  RETURN CASE WHEN public.core_broker_ok(b) THEN b END;
END$$;

-- ============================================================ core/sql/90-search-drop.sql
-- core/sql/90-search-drop.sql . search-drop (17 Dec 2026, speed): a key's entries of a node go by (key, node), not term by term.
-- When a see or change link or an `in` pair goes and the key no longer reaches the node, search_grant and search_in_drop
-- (88-search-queue.sql) split the node's whole body into its terms (core_index_terms) and deleted one entry per term. That is per
-- removed row (a FOR EACH ROW trigger for links), so a release that unlinks many links from one record split the same body each
-- time: on the stand (search_idx 11 M rows) 52 ms per removed key for a 20 000-word body, 3.9 ms for a 300-word one. Now the entries of
-- that key and node are deleted through search_idx_node (node): 18 ms and 0.6 ms. Same guards, same pair locks, and the node is
-- still locked FOR SHARE first (a body edit waits, as before). It also removes any entry of that key and node whose term the body
-- no longer has: fewer entries under a key that lost the node, never more.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    -- step 93: '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- step 98: core_search_drain adds the entries
    ELSE
      SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    PERFORM 1 FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE node = d AND key = s;   -- step 101: by (key, node), not one term at a time
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT DISTINCT x.anc, x.node FROM dropped x
      WHERE x.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.node = d.node AND s.key = d.anc;   -- step 101: by (key, node), not one term at a time
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;

-- ============================================================ core/sql/93-sight-gone.sql
-- core/sql/93-sight-gone.sql . sight-gone (17 Dec 2026, speed): the sight net's per-link judgement in one call.
-- The worker's sight net (core/api/connections.py NET_SQL) read the newest grant-sight mark of each see link, and each mark's Grant's
-- state, as core_app through fact_see: under that policy no body->>... condition is an index condition (->> is not leakproof),
-- so every probe walked all the record's facts and judged each by the policy (17 Dec, the running brain: the net hit the 30 s
-- statement timeout; stand, 300k marks and 300k other facts on one record, 30 see links: 25.3 s). Now one call per see link decides
-- it here, with the access judged once per node, by the same two functions as the node read: the caller may see the record
-- (core_access), and a change-only fact (core_fact_change_only) is read only when the caller may change its node; the same for the
-- Grant's node and its state facts. So it reads no fact fact_see would hide from the caller. -> the Grant's id when the newest mark
-- of (x, grp) by src is not dropped and its Grant has ended or is revoked or expired; else NULL. stand, same data, as core_app:
-- 25.3 s -> 15 ms, the same answer.
SET ROLE core_owner;

CREATE FUNCTION core_sight_gone(x uuid, grp uuid, src text) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE c boolean; cg boolean; res text[]; b jsonb; g uuid;
BEGIN
  IF x IS NULL OR grp IS NULL OR src IS NULL THEN RETURN NULL; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  SELECT f.body INTO b FROM public.fact f
   WHERE f.node = x AND f.body->>'kind' = src AND f.source = src AND f.body->>'group' = grp::text
     AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
   ORDER BY f.at DESC, f.id DESC LIMIT 1;
  IF b IS NULL OR b ? 'dropped' OR jsonb_typeof(b->'grant') IS DISTINCT FROM 'string'
     OR b->>'grant' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  g := (b->>'grant')::uuid;
  SELECT a.chg INTO cg FROM public.core_access(ARRAY[g]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g)
     OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = g AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')
                AND (cg OR NOT public.core_fact_change_only(r.source, r.body, res))) THEN
    RETURN g;
  END IF;
  RETURN NULL;
END$$;
REVOKE ALL ON FUNCTION core_sight_gone(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_sight_gone(uuid, uuid, text) TO core_app;
RESET ROLE;

-- ============================================================ core/sql/94-node-head.sql
-- core/sql/94-node-head.sql . step 103 (17 Dec 2026), **NODATA**: speed. Facts the core derives from a record's body, kept beside it
-- in their own table so a read that needs no body does not open it: node_head (node, kind, bytes, at, seq), one entry per node: the
-- body's top-level "kind" when the body is a JSON object (else NULL), its length in bytes, and the node's own at and seq (the order a
-- find by last write walks). Nothing is added to node and no trigger of node is changed: one new trigger, node_head_set, AFTER INSERT
-- OR UPDATE OR DELETE of node, writes the node's head from NEW (every update of node, so at and seq stay the node's own) and removes
-- it with the node. No key references node from here (a no-data step adds no reference to an existing table): the trigger keeps it. Nodes written
-- before this step have no head until a later fill step; every reader reads the body for a node with no head, as before.
-- Callers have no privilege on node_head; the core's own readers (SECURITY DEFINER) read it under the caller's sight.
-- The kind expression, the same text in this trigger (on NEW.body) and the fill's SELECT (on n.body), pg_catalog only:
--   CASE WHEN left(ltrim(body), 1) = '{' THEN body::jsonb ->> 'kind' END   (sha256 of this text, first 16: 9b52fcaf5516635c)
SET ROLE core_owner;

CREATE TABLE node_head (
  node  uuid PRIMARY KEY,
  kind  text,
  bytes integer NOT NULL,
  at    timestamptz NOT NULL,
  seq   bigint NOT NULL
);
REVOKE ALL ON node_head FROM PUBLIC;

-- the head of a body, in catalog terms only (the later fill uses the same expression in its SELECT, without the handler): a body
-- that is not a JSON object has no kind (the root's bare word included), and one that starts like an object but does not parse has
-- none either, as b2_json (class 22 is what pg_input_is_valid reports as invalid: syntax, a NUL (u+0000) escape, an overflow)
CREATE FUNCTION node_head_set() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    DELETE FROM public.node_head WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  BEGIN
    k := CASE WHEN left(ltrim(NEW.body), 1) = '{' THEN NEW.body::jsonb ->> 'kind' END;
  EXCEPTION WHEN data_exception THEN
    k := NULL;
  END;
  INSERT INTO public.node_head (node, kind, bytes, at, seq) VALUES (NEW.id, k, octet_length(NEW.body), NEW.at, NEW.seq)
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, bytes = EXCLUDED.bytes, at = EXCLUDED.at, seq = EXCLUDED.seq;
  RETURN NULL;
END$$;
REVOKE ALL ON FUNCTION node_head_set() FROM PUBLIC;
CREATE TRIGGER node_head_set AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION node_head_set();

-- find's detail read (core/api/reads.py FIND_HEADS): the heads of the given nodes the caller may see; a node with no head, or one
-- the caller may not see, is not returned
CREATE FUNCTION core_node_heads(ids uuid[]) RETURNS TABLE (node uuid, kind text, bytes integer) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.node, h.kind, h.bytes FROM public.node_head h WHERE h.node = ANY (ids) AND public.core_may_see(h.node) $$;
REVOKE ALL ON FUNCTION core_node_heads(uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_heads(uuid[]) TO core_app;

-- ============================================================ core/sql/95-head-walk.sql
-- core/sql/95-head-walk.sql . step 104 (17 Dec 2026), **NODATA**: speed only. A find ordered by last write (core_find_sorted with no
-- order field) walks the newest heads of its kind through this index, and checks each against the caller's keys, instead of reading
-- and sorting the whole kind; past 20 x lim walked heads it sorts as before. The walk is taken only once every node has its head:
-- the core setting node_head_filled, which only the fill's own later step inserts (core_owner; callers may not write core_setting,
-- and core_setting_set refuses the key). Until then every find sorts as before: no speed until the fill.
SET ROLE core_owner;

CREATE INDEX node_head_kind_at ON public.node_head (kind, at, seq) WHERE kind IS NOT NULL;

-- ============================================================ core/sql/96-audience.sql
-- Only a boolean leaves the owner boundary. Include every filing path, even
-- when the caller cannot see an ancestor. No holder or collection is returned.
SET ROLE core_owner;

CREATE FUNCTION core_audience_allows(sources uuid[], targets uuid[], personal boolean)
RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller();
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR personal IS NULL
     OR coalesce(cardinality(sources), 0) = 0 OR coalesce(cardinality(targets), 0) = 0
     OR array_position(sources, NULL::uuid) IS NOT NULL OR array_position(targets, NULL::uuid) IS NOT NULL
     OR EXISTS (SELECT 1 FROM unnest(sources || targets) x WHERE NOT public.core_may_see(x))
  THEN RETURN false; END IF;
  -- Compare the grant principals, including memberships at this snapshot.
  -- A recipient's access must expire no later than its coverage on every source.
  -- A group itself must be covered, not just its currently visible members.
  RETURN NOT EXISTS (
    WITH paths AS (
      SELECT x AS id, x AS container FROM unnest(sources || targets) x
      UNION
      SELECT c.node, c.anc FROM public.closure c WHERE c.kind = 5 AND c.node = ANY(sources || targets)
    ), rights AS MATERIALIZED (
      SELECT p.id, l.src AS holder, max(coalesce(l.until, 'infinity'::timestamptz)) AS expires
      FROM paths p JOIN public.link l ON l.dst = p.container
      WHERE l.kind IN (2,3) AND (l.until IS NULL OR l.until > now())
      GROUP BY p.id, l.src
    ), recipients AS (
      SELECT r.holder AS who, r.expires FROM rights r WHERE r.id = ANY(targets)
      UNION
      SELECT c.node, r.expires FROM rights r JOIN public.closure c ON c.anc = r.holder AND c.kind = 1
      WHERE r.id = ANY(targets)
    )
    SELECT 1 FROM recipients d CROSS JOIN unnest(sources) s
    WHERE d.who <> me AND (personal OR NOT EXISTS (
      SELECT 1 FROM rights r WHERE r.id = s AND r.expires >= d.expires AND
        (r.holder IN (everyone, d.who) OR EXISTS (
          SELECT 1 FROM public.closure c WHERE c.kind = 1 AND c.node = d.who AND c.anc = r.holder
        ))
    ))
  );
END$$;
REVOKE ALL ON FUNCTION core_audience_allows(uuid[],uuid[],boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_audience_allows(uuid[],uuid[],boolean) TO core_app;

-- ============================================================ core/sql/97-reserved.sql
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.landed_kind lk
    WHERE lk.kname = k AND lk.scope IN (
      SELECT '00000000-0000-0000-0000-000000000001'::uuid
      UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = nid AND c.kind = 5
      UNION ALL SELECT unnest(extra))
  LOOP
    IF r.frozen THEN
      RAISE EXCEPTION 'kind % is frozen in a scope this node is in: a newer setup dropped it; items stay readable, not writable', k USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN leaving;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF r.spec IS NULL AND bad IS NOT NULL THEN                       -- Kind/1: refused, word for word as before
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    -- Relation names and retired properties are write-protected even in warn mode.
    -- In warn mode only, legacy values may remain unchanged inside their old scope.
    -- Strict landing and strict edits still require all undeclared properties removed.
    -- b2_in visits every descendant before link_closure_iud adds the new paths.
    -- On entry the old body equals b, but its values are new to the destination.
    -- Existing paths and the implicit global scope are already covered.
    IF jsonb_typeof(r.spec #> '{base,reserved_fields}') = 'array' AND EXISTS (
      SELECT 1 FROM jsonb_object_keys(b) AS prop(field_name)
      WHERE (r.spec #> '{base,reserved_fields}') ? field_name
        AND (old IS NULL OR old->>'kind' IS DISTINCT FROM k
             OR b->field_name IS DISTINCT FROM old->field_name
             OR (r.scope = ANY(extra)
                 AND r.scope <> '00000000-0000-0000-0000-000000000001'::uuid
                 AND NOT EXISTS (SELECT 1 FROM public.closure c
                                 WHERE c.node = nid AND c.kind = 5 AND c.anc = r.scope)))
    ) THEN
      RAISE EXCEPTION 'kind %: cannot write a reserved property', k USING ERRCODE = '23514';
    END IF;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

-- ============================================================ core/sql/98-search-delta.sql
-- Compute both term differences once per edit. An unchanged term requires
-- neither an index probe per reader nor a scan of the opposite array.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
        removed text[]; added text[];
BEGIN
  removed := ARRAY(SELECT unnest(o) EXCEPT SELECT unnest(n));
  IF cardinality(removed) > 0 THEN
    DELETE FROM public.search_idx WHERE node = NEW.id AND key = ANY (ks) AND term = ANY (removed);
  END IF;
  added := ARRAY(SELECT unnest(n) EXCEPT SELECT unnest(o));
  IF cardinality(added) = 0 THEN RETURN NULL; END IF;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT k, NEW.id FROM unnest(ks) k ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(added) t
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
