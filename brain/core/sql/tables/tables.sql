-- Every table of the Brain: twelve. No table is made anywhere else.
--
-- An Account, a Group, a Collection and a Package are Nodes too: rows of node. Every column that leads to another table is held there by the database (REFERENCES), and
-- the same words say what happens when that row goes:
--   ON DELETE CASCADE    the row goes with it
--   ON DELETE SET NULL   the row stays, and the column is emptied
--   nothing              it must be handed over first, or the database refuses
--
-- Above each table: what it is, who writes it, and how long a row stays. How many days: nodes/settings.sql.
-- Beside this file: indexes.sql, what makes reading fast. Who may read a table: access/walls.sql.
SET ROLE core_owner;

-- ═══ The truth ═══════════════════════════════════════════════════════════════════════════════════════════════════
-- What the Brain knows. Everything else can be lost without losing what people wrote.

-- node: anything the Brain holds: an Account, a Group, a Collection, a Package, a note
-- written by: whoever may, past the guards
-- stays: until it is erased. Whoever wrote it or owns it cannot be erased before it is handed over
-- "all" is the Group around all others, the whole Brain: 00000000-0000-0000-0000-000000000001. create/first-account.sql makes it.
CREATE SEQUENCE core_seq;   -- one counter for the whole core. "Newest" and "first" go by it, never by id: an id can come from a name. The two Facts one link leaves are joined by a number of it too
CREATE TABLE node (
  id      uuid PRIMARY KEY DEFAULT core_new_id(),                -- an Account's id is what its sign-in names
  body    text NOT NULL,
  kind    text NOT NULL GENERATED ALWAYS AS (coalesce(core_json(body)->>'kind', '')) STORED,
  rev     int NOT NULL DEFAULT 1,                                -- a stale edit is refused (access/guard.sql)
  by      uuid NOT NULL DEFAULT core_caller() REFERENCES node,   -- who wrote this text
  owner   uuid NOT NULL DEFAULT core_caller() REFERENCES node,   -- whose it is
  holders uuid[] NOT NULL DEFAULT '{}',                          -- where it is found: the Groups it is in, a Group also in itself, and the Collections it lies in.
                                                                 -- Made from stands, link and inside (reading/holders.sql)
  stands  uuid REFERENCES node,                                  -- the one Group it stands in; for a Group, the one around it. None: the outermost Group
  closed  boolean NOT NULL DEFAULT false,                        -- a Group into which no Right comes from outside (access/rules.sql)
  inside_only boolean NOT NULL DEFAULT false,                    -- neither it nor what lies in it goes out by a Site.
                                                                 -- Whoever may write puts the mark on, whoever may show takes it off (access/guard.sql)
  ended   bigint,                                                -- the Fact that ended it; none while it is live
  at      timestamptz NOT NULL DEFAULT now(),
  seq     bigint NOT NULL DEFAULT nextval('core_seq'),
  CHECK (kind = 'Group' OR NOT closed)
);

-- link: how two Nodes are tied: a Right or a limit in a Group, lying in a Group or a Collection, a Package installed at a Group, and whatever a Package names
-- written by: whoever may, past the guards
-- stays: until it is taken back, or one of its Nodes goes
-- In two pieces by kind: a policy on link may not read link itself, and every policy reads the Rights (access/walls.sql).
CREATE TABLE link (
  src     uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  dst     uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  kind    smallint NOT NULL,                              -- 2 see · 3 change · 4 keep · 5 in · 6 owned by · 7 lies in · 10 shown in ·
                                                          -- 11 to 13 at most nothing, see, change · 100+ named by Packages (110 installed)
  until   timestamptz,                                    -- when a Right runs out
  told    boolean NOT NULL DEFAULT false,                 -- that it ran out is written down as a Fact
  by      uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at      timestamptz NOT NULL DEFAULT now(),
  seq     bigint NOT NULL DEFAULT nextval('core_seq'),
  PRIMARY KEY (src, kind, dst),
  CHECK (kind IN (2, 3, 4) OR (until IS NULL AND NOT told))
) PARTITION BY RANGE (kind);
CREATE TABLE link_right PARTITION OF link FOR VALUES FROM (2) TO (5);
CREATE TABLE link_other PARTITION OF link FOR VALUES FROM (5) TO (MAXVALUE);

-- fact: what happened to a Node: who, when, what, and the text before a change. A Setting is a Fact too
-- written by: the database at every write (nodes/facts.sql), and whoever adds one
-- stays: as long as its Node
CREATE TABLE fact (
  node   uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  id     bigserial,
  body   jsonb NOT NULL,
  before text,                                                   -- the text before this change; only a change of the text has one
  source text NOT NULL,
  by     uuid NOT NULL DEFAULT core_caller() REFERENCES node,
  at     timestamptz NOT NULL DEFAULT now(),
  tx     xid8 NOT NULL DEFAULT pg_current_xact_id(),             -- which Facts one write left. Never an order: these numbers begin anew on another server
  seq    bigint NOT NULL DEFAULT nextval('core_seq'),
  PRIMARY KEY (node, id)
);
-- The Fact that ended a Node cannot be taken away while the Node is ended: it would come back to life with nobody having done it.
ALTER TABLE node ADD CONSTRAINT node_ended FOREIGN KEY (id, ended) REFERENCES fact (node, id);

-- ═══ Nesting ═════════════════════════════════════════════════════════════════════════════════════════════════════
-- Made from link, so that what lies in a Collection is found in one step at any depth.

-- inside: what lies in which Collection, at any depth, laid out flat
-- written by: the database alone, at every link (nodes/inside.sql)
-- stays: as long as the links it was made from
CREATE TABLE inside (
  node   uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  within uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  paths  bigint NOT NULL CHECK (paths > 0),          -- in how many ways: the last one gone, the row goes
  PRIMARY KEY (node, within)
);

-- ═══ Writing ═════════════════════════════════════════════════════════════════════════════════════════════════════
-- What a write needs so that it is done once, and safely.

-- done: a write that was done, by the number its sender gave it, and the answer
-- written by: the API, last of all in the write itself (nodes/answers.sql)
-- stays: so many days as the Setting answers_keep_days says, or until its Account goes
CREATE TABLE done (
  account uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  request text NOT NULL,        -- the sender's own number for this write
  ops     text NOT NULL,        -- what was asked, hashed: the same number with other words is refused
  answer  jsonb NOT NULL,
  at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT done_once PRIMARY KEY (account, request)
);

-- mark: what one write notes for itself
-- written by: the database's own functions (nodes/marks.sql)
-- stays: one write
-- The API has no right on it, so nobody can pass for an erase. Unlogged: after a crash no write is under way.
CREATE UNLOGGED TABLE mark (
  tx   xid8 NOT NULL DEFAULT pg_current_xact_id(),
  what text NOT NULL CHECK (what IN ('erase', 'sweep', 'holders', 'tried')),   -- an erase · the Brain writes by itself · holders to be written again · nothing is kept
  node uuid REFERENCES node ON DELETE CASCADE,
  UNIQUE NULLS NOT DISTINCT (tx, what, node)
);

-- ═══ Work ════════════════════════════════════════════════════════════════════════════════════════════════════════
-- What the machine does by itself, and what it needs to go on after a restart.

-- change: the news that a Fact was added, with its number, for whoever waits
-- written by: the database at every Fact
-- stays: change_keep_days, or until its Fact goes
-- A write leaves the row without a number; numbers are given one by one once the write is over (reading/changes.sql), so nobody who reads by number
-- misses one that ended late.
CREATE SEQUENCE change_number;
CREATE TABLE change (
  number bigint,
  node   uuid NOT NULL,
  fact   bigint NOT NULL,
  day    date NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')::date,   -- a day's piece goes whole
  FOREIGN KEY (node, fact) REFERENCES fact (node, id) ON DELETE CASCADE
) PARTITION BY RANGE (day);
CREATE TABLE change_default PARTITION OF change DEFAULT;   -- stays empty while the pieces are made ahead; the report says when it has a row (health/report.sql)

-- cursor: how far a reader got: in the changes, in a schedule, in an outside service, in the Nodes of a Kind, in its job; and when a guest was last at a Site
-- written by: the Worker (reading/reader-places.sql), an agent at its job (work/sessions.sql), and the API for a guest (reading/site.sql)
-- stays: as long as its reader. A job's row also goes once no session took it for sessions_keep_days
CREATE TABLE cursor (
  reader uuid NOT NULL REFERENCES node ON DELETE CASCADE,   -- the Worker, an Automation; for upkeep also the Kind or the Package it is about;
                                                            -- for job: the Node that is the job; for opened: the guest, or the Node of a link
  what   text NOT NULL CHECK (what IN ('changes', 'schedule', 'outside', 'upkeep', 'job', 'opened')),   -- opened: this guest was at the Site `node`, last of all at `at`
  source uuid REFERENCES node ON DELETE CASCADE,            -- outside: the Mapping an Automation reads by, or the Connection the Worker saw at work; none: what the Worker still has to end outside;
                                                            -- schedule: the Automation itself; changes: the Worker itself, for what ends with its owner
  node   uuid REFERENCES node ON DELETE CASCADE,            -- outside: the Node it reads for, or the person whose Connection it is; opened: the Site
  value  jsonb NOT NULL DEFAULT '{}',                       -- its ids have no foreign key: they say what was agreed, and whether each still lives is asked at every use
  since  timestamptz NOT NULL DEFAULT now(),                -- since when the value is the same
  at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (reader, what, source, node)
) WITH (fillfactor = 50, autovacuum_vacuum_scale_factor = 0.05);

-- run: one time an Automation is done: it waits, a Worker has it, or it is over, and how
-- written by: the Worker (work/runs.sql)
-- stays: runs_keep_days after it ended. One that failed and was started by an outside event: failed_runs_keep_days, while nobody ran it again or put
-- it aside. The newest of each Automation: as long as the Automation
CREATE TABLE run (
  id         uuid PRIMARY KEY,
  automation uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  body       jsonb,                                          -- what was queued; none: the move from an older Brain found only how it ended
  at         timestamptz NOT NULL DEFAULT now(),
  seq        bigint NOT NULL GENERATED ALWAYS AS IDENTITY,   -- the order they were queued in
  sched      boolean NOT NULL DEFAULT false,                 -- a schedule's: taken after every event's
  "order"    text,                                           -- the runs of one "order" go one after the other
  lease      uuid,                                           -- the Worker's own number for having it
  until      timestamptz,                                    -- how long it has it
  tries      int NOT NULL DEFAULT 0,                         -- past the Setting run_tries it ends as failed
  began      timestamptz,                                    -- when a Worker first had it
  ended      timestamptz,
  result     jsonb,                                          -- how it ended: its state, why, at which Step, how much it wrote; and who put it aside
  reached    jsonb                                           -- the last Step that was done, so that another Worker goes on from there
) WITH (fillfactor = 70);

-- session: what an agent has open while it works, and its job
-- written by: the API (work/sessions.sql)
-- stays: sessions_keep_days after it was last used, or until its Account goes
CREATE TABLE session (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),       -- random, so that it cannot be guessed
  account    uuid NOT NULL REFERENCES node ON DELETE CASCADE,  -- who started it; nobody else may use it
  open       uuid REFERENCES node ON DELETE SET NULL,          -- the Node it has open: its Tools come with it
  job        uuid REFERENCES node ON DELETE SET NULL,          -- the Node it took to work on
  job_rev    int,                                              -- the text it took
  job_until  timestamptz,                                      -- how long it still has the job, and its key lives where it has one; each sign of life moves it on. None: it has no job
  -- What the key was given for: by which Grant, to which program, what the job follows. Its ids have no foreign key: this is what was agreed, and whether each
  -- still lives is asked at every use (nodes/caller.sql).
  job_terms  jsonb CHECK (jsonb_typeof(job_terms) = 'object'),
  asks_until timestamptz,                                      -- till then a model counts as being asked for this job. None: it sleeps, or the model is the agent's own
  first_job  timestamptz,                                      -- when it first took a job; never cleared
  used       timestamptz NOT NULL DEFAULT now()
);

-- usage: how much was used of what has a limit
-- written by: whoever spends it, in the same write (work/limits.sql)
-- stays: a day's count usage_keep_days; one without a day as long as its Node
CREATE TABLE usage (
  node uuid NOT NULL REFERENCES node ON DELETE CASCADE,
  what text NOT NULL,                                              -- the key of the Setting that is the limit
  day  date DEFAULT (now() AT TIME ZONE 'UTC')::date,              -- none: it is never set back to nought
  used bigint NOT NULL DEFAULT 0,
  CONSTRAINT usage_once UNIQUE NULLS NOT DISTINCT (node, what, day)
) WITH (fillfactor = 50);

-- ═══ Sign-in ═════════════════════════════════════════════════════════════════════════════════════════════════════
-- What is needed before anybody is known.

-- pass: what the Brain remembers of how somebody gets in: a way in, an address and whose it is, what a program was let do, a code of another device, and what was ended or used once
-- written by: the API alone (access/passes.sql, access/addresses.sql, access/programs.sql)
-- stays: until `until`. A way in, an address that was proved, and a program have 'infinity' there: they go when they are taken away, or with their Account
CREATE TABLE pass (
  key   text PRIMARY KEY CHECK (key ~ '^[0-9a-f]{64}$'),   -- a hash: never the login, the code or the address itself
  account uuid REFERENCES node ON DELETE CASCADE,          -- whose it is. None: a code nobody approved yet, and what has no `said`
  until timestamptz NOT NULL,                              -- from then on it counts no more, and may go
  said  jsonb CHECK (jsonb_typeof(said) = 'object')        -- which of them it is: {code}, {way, since}, {address, waits?} or {program}. None: a login that was ended, a text used once
);
