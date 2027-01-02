-- Every index of the Brain, by table. An index changes how fast something is found, never what is found. A UNIQUE one also refuses a second
-- row. Each costs a little on every write.
SET ROLE core_owner;

-- node
CREATE INDEX node_by ON node (by);
CREATE INDEX node_owner ON node (owner);   -- what somebody owns: handed over when they are erased
CREATE INDEX node_stands ON node (stands, kind);   -- the Groups inside a Group (access/rules.sql), and what stands in it
CREATE INDEX node_kind_seq ON node (kind, seq);   -- a Kind, newest first. The few Tools and Setups are found by it too
CREATE INDEX node_kind_at ON node (kind, at, seq);   -- a Kind, the last written first
CREATE INDEX node_kind_name ON node ((core_json(body)->>'name')) WHERE kind = 'Kind';   -- where a Kind is declared: asked at every write (packages/kinds.sql)
CREATE INDEX node_inside_only ON node (id) WHERE inside_only;               -- what never goes out by a Site, and all that lies in it: asked of each Node a guest gets (access/site.sql)
CREATE INDEX node_declaration ON node ((core_json(body)->>'key')) WHERE kind = 'GlobalDeclaration';   -- what a Package asks of the core, by its key (packages/declared.sql)
-- Words and fields under the caller's keys (reading/find.sql). The words are not kept, they are worked out whenever the row is written anew. A new Node has
-- no holder until its write ends, and is found by nobody till then: so it costs once. A short list of what is not sorted in yet: every search reads it whole.
-- This one and node_like both begin with the holders. So that neither is ever taken for the questions of the other, whatever the planner thinks of the numbers, each has a
-- condition that only its own questions say in the same words: a new Brain has no numbers yet, and by the wrong one the words of every Node one sees are worked out.
CREATE INDEX node_find ON node USING gin (holders, core_words_of(body)) WITH (fastupdate = on, gin_pending_list_limit = 512) WHERE holders <> '{}';
-- Names nearly alike (reading/like.sql): `name`, and the list `also` as one text. Each under who holds the Node, like the words. fastupdate = off: a name is short, and each
-- search would first go through what was put aside, after an install most of all.
CREATE INDEX node_like ON node USING gin (holders, lower(core_json(body)->>'name') gin_trgm_ops, lower(core_json(body)->>'also') gin_trgm_ops) WITH (fastupdate = off)
  WHERE coalesce(core_json(body)->>'name', core_json(body)->>'also') IS NOT NULL;

-- fact
CREATE INDEX fact_by ON fact (by);
CREATE INDEX fact_kind_newest ON fact (node, (body->>'kind'), at, id);   -- the newest Fact of a kind on a Node
-- The newest of a Node that may be told: strangers tie theirs to it, and that is told to nobody (reading/open.sql)
CREATE INDEX fact_told ON fact (node, id) WHERE source <> 'core' OR NOT body ? 'quiet';
CREATE INDEX fact_left ON fact (node) WHERE body->>'kind' = 'left';   -- what was decided about Nodes whose Package went (packages/left-behind.sql, packages/terms.sql)
-- names (nodes/names.sql)
CREATE INDEX fact_name_in ON fact ((coalesce(body->>'within', by::text)), (body->>'key')) WHERE source = 'core' AND body ? 'key';   -- the Nodes of a name in one place
CREATE INDEX fact_name_of ON fact (node, id) WHERE source = 'core' AND body ? 'key';   -- a Node's names
CREATE INDEX fact_name ON fact ((body->>'key') text_pattern_ops) WHERE source = 'core' AND body ? 'key';   -- the Nodes of a name, and of every name that begins with a text
-- how a Node came to be as it is
CREATE UNIQUE INDEX fact_version ON fact (node, ((body->>'rev')::int)) WHERE source = 'core' AND body->>'op' IN ('node.create', 'node.edit');   -- who wrote each version, and the text before it
CREATE INDEX fact_setting ON fact (node, (body->>'key'), (coalesce(body->>'for', '')), id) WHERE source = 'setting';   -- the newest of a Setting, for all or for one (nodes/settings.sql)
-- Rights that are gone
CREATE INDEX fact_lapse ON fact (node, (body->>'lid')) WHERE source = 'core' AND body->'lapsed' = 'true';   -- the two halves of a Right that ran out
-- a yes, and that it was used
CREATE INDEX fact_consent ON fact (node, (body->>'group'), id) WHERE source = 'consent';   -- a yes to being in a Group (access/joining.sql)
CREATE UNIQUE INDEX fact_consent_once ON fact (node, (body->>'consent'), (body->>'op')) WHERE source = 'core' AND body->>'op' IN ('consent.used', 'consent.refused');   -- it is used once
CREATE INDEX fact_sent ON fact (by, seq) WHERE source = 'consent' AND body->>'consent' = 'member' AND body ? 'by_address';   -- which addresses somebody asked in (core_sent in access)
-- who asked to be erased, and how far it is (erase/ask.sql)
CREATE INDEX fact_erase ON fact (node, id) WHERE source = 'core' AND body->>'op' >= 'erase' AND body->>'op' < 'erasf';   -- every word of the erase, whichever there are
-- what an outside service said
CREATE UNIQUE INDEX fact_event_once ON fact (node, (body->>'event_id'), by) WHERE body->>'kind' = 'hook' AND left(source, 7) = 'broker:';   -- one event is written once
CREATE INDEX fact_event_at ON fact (by, at)   -- events, the oldest first (work/outside-events.sql)
  WHERE left(source, 7) = 'broker:' AND body->>'kind' = 'hook';

-- link
CREATE INDEX link_back ON link (dst, kind, src) INCLUDE (until);   -- who may see a Node, its end time with it: the table itself is not read
-- what one Account tied or gave; the Rights in the order they were given in (core_rights_written in access)
CREATE INDEX link_right_by ON link_right (by, seq);
CREATE INDEX link_other_by ON link_other (by);
CREATE INDEX link_nobody_sees ON link_other (src) WHERE kind = 11;   -- who is kept to nothing in some Group: hardly anybody, asked at each reading of an Automation (core_all_of in access)
CREATE INDEX link_right_until ON link_right (until) WHERE until IS NOT NULL AND NOT told;   -- ends still to be told (core_time_is_up in access)

-- inside
CREATE INDEX inside_back ON inside (within, node);

-- done
CREATE INDEX done_at ON done (at);

-- mark
CREATE INDEX mark_node ON mark (node);

-- change
CREATE INDEX change_by_number ON change (number, fact);   -- the news in order; and those with no number yet, the oldest fact first
-- The news of one node. Only what has its number: else a fact that goes may look for its row here, through all of the node's
CREATE INDEX change_by_node ON change (node, number) WHERE number IS NOT NULL;
CREATE INDEX change_of ON change (node, fact);   -- its key: the row that goes with a fact

-- run
CREATE INDEX run_open ON run (sched, seq) WHERE ended IS NULL;
CREATE INDEX run_open_order ON run ("order", sched, seq) WHERE ended IS NULL AND "order" IS NOT NULL;
CREATE INDEX run_ended ON run (ended) WHERE ended IS NOT NULL;
CREATE INDEX run_of ON run (automation, seq);
CREATE INDEX run_event ON run ((body->'input'->'event')) WHERE body->'input' ? 'event';   -- the runs an outside event started

-- cursor
CREATE INDEX cursor_source ON cursor (source) WHERE source IS NOT NULL;   -- what goes with a Node that is erased
CREATE INDEX cursor_node ON cursor (node) WHERE node IS NOT NULL;
CREATE INDEX cursor_job ON cursor (at) WHERE what = 'job';   -- jobs nobody took for long, the oldest first (work/sessions.sql)
-- the jobs that follow this one: asked for each old job before it goes (core_job_needed in work). Written at once and not put on a list first: every look reads such a list whole
CREATE INDEX cursor_follows ON cursor USING gin ((value->'follows')) WITH (fastupdate = off) WHERE what = 'job';
CREATE INDEX cursor_asked ON cursor ((value->'asked'->>'what')) WHERE what = 'job';   -- the jobs for which this was asked: looked at when it comes back (work/job-marks.sql)

-- session
CREATE INDEX session_account ON session (account, used);
CREATE INDEX session_used ON session (used);
CREATE INDEX session_open ON session (open) WHERE open IS NOT NULL;   -- the sessions that have a Node open
CREATE INDEX session_job ON session (job, job_until) WHERE job IS NOT NULL;   -- who has a job
CREATE INDEX session_asks ON session (asks_until) WHERE asks_until IS NOT NULL;   -- for how many a model is being asked now

-- usage
CREATE INDEX usage_day ON usage (day);   -- a day's counts past their days, the oldest first

-- pass
CREATE INDEX pass_until ON pass (until);   -- what ran out, the oldest first
CREATE INDEX pass_account ON pass (account) WHERE account IS NOT NULL;   -- the ways in of an Account, its address, and all that goes with it
