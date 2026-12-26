# api.v1 · the brain core's API, sealed

What a caller may ask the core to do, frozen. Sealed at the production API of schema step 18.

## What is in it

| File | What it holds |
|---|---|
| `routes.schema.json` | the HTTP doors, OpenAPI 3.1: 28 rows under `/v1` (30 requests), plus `/healthz`, `/readyz`, `/mcp`, the four Google sign-in paths (`/api/auth/providers`, `/api/auth/signin/google`, `/api/auth/callback/google`, `/api/auth/signout`; core/api/signin/), the same two paths of each provider the operator adds (`/api/auth/signin/<id>`, `/api/auth/callback/<id>`; none by default: the declared-route door answers there) and the declared-route door `/api/*`. `x-rows` is the exact served table row for each |
| `mcp.schema.json` | the MCP tools and their inputs: one entry per tool under `tools` (31 at this step) |
| `writes.schema.json` | the 8 write ops (node, edit, link, unlink, fact, alias, end, unend) with their fields, the 3 signed acts (batch, erase, join), the 4 ways a caller comes in (bearer token, no token = "all", the core's own Google sign-in session cookie, a person's press), and the pins: the sha256 of the code every request passes before a row runs (the dispatchers, the token check, the listeners in `main`, the MCP switch) |
| `NOT-IN-CONTRACT.json` | what main serves that is NOT the core's contract: the panel shell paths, the path landing, `/dev/*`, the second origin, `/ops/counters`, `tool_counts`, `report_friction`. Each says why and where it must go. It cannot grow: a new entry changes its sealed hash. Also: behaviours of the declared-route door to remove (the fixed `/api/` prefix, CORS `*`, the preflight, the Next 204) and known gaps |
| `golden/` | real requests and answers from a stand (`docs_examples.py`, `mcp_examples.py`); the gate checks each answer's fields against the contract |

Events in: the declared-route door (`* /api/*`: a fixed answer or a setting; since the worker rebuild nothing in the map runs: an entry naming a script is 404). Events out: `GET /v1/stream` (facts since a sealed cursor, no loss, no repeat) and the queue (`POST /v1/claim`, `POST /v1/done`). There is no push door, and none is to be added.

Errors every door can answer, in `{"error": "..."}`: 400 malformed, 401 no or bad token, 403 the core refused, 404 missing or not visible (the same), 409 stale revision or conflict, or the worker's checker refuses an automation filed in worker:automations, or a mapping, 410 an earlier revision whose text the records no longer keep (get-revision, `reason: not_kept` with its `sha256`), 413 over the bytes cap, 429 a meter's limit, 501 not built, 503 not ready, or retry with its `reason`: busy (no database slot came free within the bound), deadlock (a conflicting write ran at the same time), lock_wait (waited for another write's lock until the bound), another_runs (another release is being taken, `/v1/apply` only) or bound (the request ran past the core's 30 s bound, 55 s for `/v1/apply`, counted from its arrival). Not sealed per door yet (a known gap).

`/readyz` answers from the change listener and the schema step. Its body also shows `pool` (`size`, `free`, `max`) and `busy_s`, the seconds since this process last answered busy. A full pool alone never turns it to 503. It also shows `leader` (this process holds the worker lock), `pooled` (why the listener's session was found pooled, so this process never leads; else null) and `worker_phase_errors` (failures each phase of the worker's tick caught, by phase: triggers, schedules, work, connections). And `worker`, from this process's memory (no query; shown, never judged): `on`, `standby`, `leader`, `ticks`, `errors`, `claims`, `runs`, `done`, `failed`, `refused`, `queued` (counted since start), `behind` (the last stream read stopped short of now), `last_tick_ms` (ms per phase of the last finished tick: clock, lifetime, triggers, schedules, connections; the queue is no tick phase: its runners claim and run it on their own threads), `last_tick_total_ms`, `last_tick_at`, `last_claim_at`, `last_run_at`, `tick_now` (the tick under way: `s`, `phase`, `phase_s`, `ms`; null between ticks) and `oldest_unprocessed_event_age_s` (the age of the worker's current stream window's lower edge: every event below it is fired; null before the first window) and `sight` (the last pass of the grant-sight net: `at`, `found`, `dropped`, `failed`, `skipped`, `left`, `ms`; null before one), `loads` (the worker read its automations again, counted since start), `last_load_ms`, `last_load_reason` (automation, setup, identity or other: what moved; the worker's own run facts are never one) `loads_skipped` (windows where only the worker's own writes named an automation, so nothing was read again), `runners` (`n`, `busy`, `idle`: the runner threads claiming or running an item now) and `queue` (from the tick's last look, never read on the probe: `event_items_open`, `oldest_open_event_age_s`, `checked_s_ago`; null before one). It also shows `write_rules` (write rules; info, never judged, from this process's memory): where the declared write rules (core/sql/access/rules.sql) would answer otherwise than the core did, a list of `{class, kind, op, rules, actual, by, n}` with no id in it (`by` is `link_rights`, `open_guard`, `open_lift` or `rules`). `write_rules_coverage` (lifts-rows; the same kind of info): beside the open fence, how often the rules were asked and what each side said, agreeing too, a list of `{class, kind, rules, actual, n}`; the lifts' rows (core/sql/access/rules.sql) are enforced only once each is covered on both sides. `rules` and `actual` are `allow` or `refuse`, or `rules` is `error:<SQLSTATE>` for a rule that failed; `by` is who gave the actual answer, `link_rights` or `open_guard`, or `rules` for a rule that failed in the database. The list is empty while there is no rule; a rule never changes an answer. And `tool_lookup` (shown, never judged, from this process's memory): how the last look-up of the tools packages declare went, made about once a minute, `{ms, failed, at}`: `failed` is the class of the error, `QueryCanceled` when it passed its second, or null; null before the first.

## How it is held

- **One table per origin** (`core/api/server/routes.py`: `ROUTES`, `V1`, `ROOT`; `WROUTES`, `WROOT` for the stand-only second origin). The server dispatches from these rows and from nothing else.
- **The core is closed.** `core.seal.json` holds the sha256 of every file of the core: every non-test file of `core/api`, all of
  `core/sql` with its steps, `core/install.sh`, this contract directory (goldens and READMEs too),
  `shared/deploy/sql`, `shared/deploy/run` (the gate scripts), `core/Dockerfile`, `shared/deploy/proofs/imagecheck.sh`,
  `shared/checks/seals`, `shared/checks/check` and `schema.seal.json`. `contracts.seal.json` pins `core.seal.json`. ANY changed, added or removed byte in
  that set is red, naming the file, before every other gate.
- **`shared/checks/gates/seal check`** runs FIRST in `shared/checks/check`, in `shared/deploy/proofs/imagecheck.sh` and in the image build (`core/Dockerfile`: the image
  does not build otherwise). It runs these gates; the later ones say in plain words WHAT changed:
  - **core-bytes**: every file of the core equals `core.seal.json`.
  - **contract-version**: `contracts.seal.json` pins this directory by the contract rule (sha256 over the sorted `*.schema.json` and
    `*.py`, each as name, NUL, bytes) and pins `core.seal.json`.
  - **contract-conformance**, both ways: every served row, tool, op, act, caller form and pin equals the contract or a ledger entry,
    and every contract entry is served. Pins: the source of each /v1 door's handler, each ledger row's handlers, and the 17 dispatch
    functions (listeners in `main`, the token check, the MCP switch). The contract files must be exactly what their rows make. Goldens
    must fit the declared answer fields.
  - **words**: the product words listed in `shared/checks/seals/words.json` in `core/sql` with its steps and `core/api`, counted per file,
    must equal `shared/checks/seals/words.json`; and the clean gate: the words in its `clean` list appear nowhere in the core's code or
    contracts (zero, never a baseline), and the core reads only the environment names listed there. **What it does not catch:** a
    synonym of a listed word, and words in other directories (packages, fixtures, the chart). The core-bytes seal is what catches any change at all.
- **The schema seal**: `shared/deploy/proofs/imagecheck.sh` installs a fresh database the real way (`migrate` with a first admin) and digests it
  (`shared/checks/gates/schema.py`, pg_catalog only): tables, columns and their grants, owners, row-level security on and forced, every
  function's signature, settings, SECURITY DEFINER, volatility, owner, grants and the sha256 of its BODY, every trigger, policy
  (USING, WITH CHECK, roles), constraint, index, sequence, type, schema, role and default privilege. The digest must equal
  `schema.seal.json`. It digests the fresh-install path, not the upgrade path; `schema_steps.sh` and the upgrade proof hold the steps to each other.

**What is not sealed yet:** the error bodies per door (a new field inside a 429 passes contract-conformance but not core-bytes), the
goldens are checked against the declared fields, not replayed against the server, and the declared query and body fields are written
by hand in the table.

## Changing it

A back-compatible change: `shared/checks/gates/seal write`, then `shared/checks/gates/seal seal`, in a pull request. The reviewer reads `shared/checks/gates/seal diff origin/main` (plain words: "ADDS door …", "CHANGES door … query: adds …") and the one-line hash change in `contracts.seal.json`. A breaking change adds `api.v2` beside this one.

## Tripwire or lock

Today this is a **loud tripwire**: any change to any byte of the core fails `shared/checks/check` and the image build, naming the file, until someone re-seals. A re-seal is a visible change to `core.seal.json` and `contracts.seal.json`. It is **not a lock** by itself: anyone able to push can re-seal. It becomes a lock when the repository requires a code owner's review of the two seal files, with no bypass, so that only a code owner's approval merges a seal change.

## Releases of packages in one call

`POST /v1/apply` puts one or several releases of packages in force, in one transaction. A release is a package as it should be, all of its
records: `{package, scope?, version, records: [{key, space?, body, links, grants, ...}], uses?, source?}`. What the last release had and this
one does not name goes. With no records, and the version in force, the package ends.

A request says exactly one of three things:

| Field | What happens |
|---|---|
| `dry_run: true` | the answer, and nothing is written |
| `digest` | written, if the answer is still the one that was looked at; else 409 `changed_since` |
| `only: ["new", "changed"]` | written in one call, if no other kind of change would happen; else 409 `not_only_these` |

`only` takes `new`, `changed`, `gone`, `gains`, `loses` and `misfits`. `request_id` makes a write safe to send again.

The answer is `changes` (`new`, `changed`, `gone`), `access` (who gains or loses what), `fit` (the records people have, against the new kinds),
`marked`, `in_the_way` (with anything here a write is 409 `in_the_way`) and `digest`, of all of these. A 409 of the three reasons carries it
under `answer`; one refused before the brain was looked at has only the reason. One request runs at a time at each place, a dry run too: a second beside it is
503 `another_runs` at once, with nothing written. In a body `@seed:<key>` and `@space{<group key>|<key>}` stand for the id of the record at that key.

`at` names the group where the releases then hold, and every group inside it; without it, everyone. The same release goes in at any place, unchanged.
Automations that it brings to a group run there, on that group's records and as the identity of that release. One that a service sets off, that calls a
service for nobody, that reads the open web, that copies sealed records, that goes through the records of everybody who agreed, or whose scope is no
collection does not: the answer names it in `do_not_run`, `{key, why}`, beside the digest and no part of it. One that names an identity no package made
there is in the way.
A package that is ended does not wait for the groups below that use it: `used_below`, beside the digest too, says how many of their packages do.
A collection that a release marks `each` is kept by every group for itself, one inside another included. Who works in several of them names one: `at`, a
group's id, on a link op of kind `in` and beside `in` in a search; without it 409 `which_place`, with `places`.
On a link into any other collection `at` is 409 `refused`, on a link of any other kind 400. A tool that no operator vouched for names it always, from what the caller sent.
Whether a collection is `each` is settled by the first record in it: a release that would change it after that is in the way.

At everyone the caller is a member of the operator's group, at a group the person who made it: the right to change a group is not enough. Both act for
themselves: a step of an automation, a task, an open account and a session held to its own account are 403. What is written passes the checks of a batch before it is kept, in a look too: a tool that could never run is 400,
a shared tool that gives access 403, a mapping or an automation the worker's checker refuses 409. The whole request is at most 8 MiB.

## A note on the members doors

For a few hours on 22 Nov, main served `GET /v1/members/{group}` and `POST /v1/members/{group}/end` (step 19). They were thrown away with step 19 and are not in this contract. A rule would have been enough: "a group's member links are visible, with who added each and when, to whoever may change the group". Then a member list is `GET /v1/walk?kind=member&dir=in` (with `by` and `at` on each result), ending one member is `DELETE /v1/link`, and ending everyone one person added is a `batch` of unlinks. The core's rules already let anyone who may change the group end those links.

## The ordered walk (29 Nov 2026)

`GET /v1/walk?node=&kind=&dir=&type=&order=&lim=&cursor=`: walk gains type and order. One step, in an order a Type declares.

- **Only declared orders.** `order` must be a field that the vouched Type at the operator's seed key `type:<type>` names in `list_orders`: data, so an index can exist. Any other field, or a Type that declares none, is 400. Only nodes whose `body.kind` is `type` are listed. The Type is read as the operator's declaration; only its field names decide.
- **How values compare.** Values compare as text, byte order (`COLLATE "C"`), newest first, with ties broken by id (newest first). That orders by time only while every value of the field has one shape: the same precision and the same zone suffix (for example `2026-11-29T10:00:00Z`). A value in another shape sorts by its text: `2026-11-29 10:00:00+00` sorts below every `2026-11-29T…`. A node without the field comes after every node that has it. Goldens 21b–21d show each case.
- **No leaks.** Each node is checked with `core_may_see` before it is returned. A hidden node only moves the cursor. The cursor is sealed and bound to node, kind, dir, type, order and caller. The answer carries no total, no position and no `examined`. A node the caller cannot see is 404, before the Type is read.
- **Bounds.** lim 1–100. One step only: `depth` other than 1, or `cap`, is 400.
  - **Scan bound**: one call passes over at most 1,000 nodes, visible or not. Past that it answers with the rows found so far and the cursor.
  - **Ceiling**: when more than 5,000 links of the kind meet at the node, the call is refused at once with 400 and `reason: order_ceiling` (and `ceiling`), never a slow answer. The ceiling stays until the index exists. Measured on the stand, 29 Nov (100 nodes a call, as the owner, over HTTP), median and first call: 1,076 nodes 51 / 49 ms; 5,000 nodes 109 / 88 ms; 10,000 nodes 179 / 403 ms; 25,000 nodes 439 / 1,495 ms. The ceiling sits where a call stays near 100 ms, first call included. 50,000 and 100,000 are in the roll's record.
- **Follow-up, not in this contract.** The index will be a trigger-kept derived table keyed by type and field (like search_idx and cgrant). With it, the ceiling goes.

## Links and grants: what you are shown

`GET /v1/node/<id>` and `GET /v1/nodes` list a node's links and the grants on it by the walls' own sight of a link (core/sql/access/walls.sql, `link_see`), through core_link_list and core_grant_list (core/sql/reading/links.sql, schema step 35). The tool door's get_node reads the same inputs.

- **Which links you see.** A link is shown to you when (a) it is a live see or change grant held by you, a group you are in, or "all"; (b) it is a member, see, change or in link whose holder is you; (c) you may see both of its sides; or (d) it is a member, see, change or in link into a node you may change. Read from a node you may see, (c) means its other side is seen.
- **Kinds.** `link_kind` names any kind: member, see, change, same-as, in, owned_by (6, also as `6` or `"6"`), 7 by number, or a number ≥ 100. With none, kinds ≥ 100 come, in the same order as before. Kind 6 is added and ended as a plain link is: change on its source, and sight of its target to add it. Kind 7 is listed and counted; writing it answers 400 for now.
- **Each link** carries `id`, `kind`, `dir`, `by` and `at` (who wrote it, and when), `until` when it has one, and `readable`: false when you may not read its other side, which then comes by id alone, never its body. A grant past its `until` is left out unless `links_ended=1`.
- **Grants** (`grants`): each see or change grant on the node as `{dst, holder, kind, until, by, at, readable, holder_ended}`. Whoever may change the node gets every grant on it, holders it may not read by id with `readable: false`. Anyone else gets the grants the walls show it: the live ones held by its own side, and those whose holder it may see. Live grants only, unless `grants_ended=1`. At most `grants_read` a read (1,000, in the operator's Limits record), fewer with `grants_limit`; `grants_after` reads on from `grants_next`. `holder_ended`: true when the holder has ended (said only of a holder you may read); the grant is listed and gives nothing.
- **`grants_hidden`**: the grants on the node you are not shown, counted as `{kind, holder_kind, count}`, `holder_kind` person, group or other. It is counted on every read.
- **Who can see or change this.** `grants_via=1` adds the grants on every collection the node is in that you may see, each naming its collection in `dst`. A collection you may not see adds no grant and no count.
- **The people behind a group.** A grant's holder is listed as itself, so a group comes as the group. Its members come from `GET /v1/node/<group>?link_kind=member`: its `dir: "in"` links are the group's members, under the same four cases. Whoever may change the group gets every member, unreadable ones with `readable: false`; anyone else gets the members it may see and its own membership. A group you may not see answers 404.
- **What differs from before.** The grants piece shows live grants only (ended ones with `grants_ended=1`), at most 1,000 at a time, and each grant gains `dst`, `by`, `at` and `readable`. `link_kind` below 100 used to answer 400 and now lists. Each link gains `by`, `at`, `until` and `readable`.

## find (5 Dec 2026)

`GET /v1/find?kind=&q=&where=&in=|held_by=&held=&order=&desc=&lim=&cursor=`: one set of nodes the caller may see, newest first.

- **The set.** `kind` is exact (a Type name). `q`: every word, split as search splits them; a q with no word in it (`!!!`, `...`)
  answers an empty list. `where`: a predicate.v1 condition on `record.<name>` paths, as JSON text. What is given applies together.
- **Where to look.** With neither of the two below: the caller's own side (itself, its groups, "all") and the collections that side
  has a live grant on. `in=<collection>`: all in it, at any depth; the caller must see the collection, else 404. `held_by=<group>`:
  the nodes the group has a live grant on, of kind `held` (see or change; either when absent); the caller must be the group or in it,
  else the list is empty. `in` and `held_by` together are 400.
- **Sight.** Each node is checked with `core_may_see` before it is listed. A hidden node only moves the cursor. The answer carries
  no total and no position.
- **Orders.** `seq` (the default: creation), `at` (the last write), or `record.<field>` when the kind's vouched Type lists the field
  in `list_orders`. Times order as times, whatever their zone suffix; other values as text, byte order; values present come before
  values absent. `desc=0` reads oldest first.
- **Numbers.** `lim` 1 to `list_nodes` (500; 50 when absent). By seq, one call passes over at most `find_scan` (1000) index entries
  a key. By the other orders it sorts at most `find_sort_nodes` (5000) candidates; past that it answers 400 with
  `reason: sort_ceiling` and `ceiling`, never a cut list. All three are names on the operator's Limits record.
- **The cursor.** Sealed, bound to the caller and the query. A call that stops early answers it, even with fewer than `lim` results.
- **Each result:** `id`, `kind`, `rev`, `by`, `at`, the first `body_bytes` bytes of the body, cut on a character edge (no `body_bytes`: its first 200 characters; at most `get_bytes`; `fields`: only those top-level fields of a JSON object body) and, when it has a kind, `owned_by`. A body cut there, or one `fields` cannot pick from, carries `left_out: [{name: "body", bytes}]` on its result.
- **owned_by (8 Dec 2026).** Whether the result's kind has an owner, so a caller tells live records from stale ones (a record
  no Type owns is substrate). The owner is the Type at the operator's seed key `type:<kind>`, the one `list_orders` reads: its
  current revision vouched, its body `{kind: Type, name: <kind>}`. `owned_by` is that Type's id; what the Type says of itself is one
  get away. `"core"` for the kinds the core gives its own meaning to (Person, Group, Identity, Setup, Tool, Collection, Automation,
  Type, Kind). `null` for any other kind. A result with no kind (not JSON, or no `kind` field) carries no `owned_by`. The Type is
  read as the caller: one the caller may not see owns nothing for it (`null`), so the mark shows no more than the caller may read.
  One read per call for the distinct kinds of the answer, never one per result. No schema step. Goldens 20b, 20f, 20g.
- **Hidden.** search, find, walk, a node's links, count and whoami's space leave out a node that is ended (`ended` in its head), unless the request carries `ended=1`; then each ended result carries `ended: true`. count counts them. A cut that skipped one still answers its cursor.
- **Refused with 400, `reason: invalid`:** a where that is not predicate.v1, or one with a number a double does not keep unchanged
  (predicate.v1's README).

search is find with `q` alone, answered as `{q, results: [{id, body, owned_by?}], cursor?}`: newest by seq, and a cursor continues. A `lim`
above `list_nodes` is 400.

## tally (12 Dec 2026; v2 13 Dec 2026)

`GET /v1/tally?kind=&where=&time=record.<field>&bucket=&within=&before=&split=&of=record.<field>&agg=&by=record.<field>`: how
many nodes find answers for `kind` and `where`, counted in the database in one call (core_tally, schema steps 68 and 70).

- **The nodes.** find's own: the same parser for `where`, the same keys, candidates, sight and ended. A node find would hide is not
  counted, and its fields are not read for `v` or `by` either. They are read `find_scan` index entries a call, at most
  `find_sort_nodes` in all; past that `partial: true`. `scanned`: the nodes find answered.
- **Buckets.** `time=record.<field>` (1 to 6 names) with `bucket` (hour, day, week from Monday, month from its 1st; UTC), `within`
  hours ending `before` hours ago (within + before at most 8784). Every bucket of the window is answered, empty ones with `n: 0`;
  more than 400 buckets: 400 `reason: bucket_ceiling`. No time: one bucket, `at: null`.
- **split.** 1 to 8 predicate.v1 conditions; each bucket's `split` counts, for each, the nodes that pass it, each on its own.
- **of and agg (v2).** `of=record.<field>` (1 to 6 names) and `agg` = count, sum, least, most or latest (count when
  absent; any other without `of`: 400). Each bucket gets `v` beside `n` and `split_v` (a `v` for each split condition) beside
  `split`, and the answer gets `skipped`: the counted nodes whose value is missing, JSON null, or, for sum, least and most, not a
  JSON number; they still count in `n`. count: the nodes whose value is there. sum, least, most: exact; a whole one is a JSON integer,
  any other a string of its digits (as `/v1/sum`); sum of none is 0, the others of none null. latest: the value on the counted node
  of the newest `time` value, ties by the greater node id; with no `time`, the node newest in find's own order (seq, newest first).
- **by (v2).** `by=record.<field>` (1 to 6 names): in each bucket, `groups: [{value, n, v?, split?, split_v?}]` by that field's value
  as text (missing or JSON null: `value: null`), the 50 of the greatest `n` (ties by value, byte order, null last); the rest folded
  into `other: {groups, n, v?, split?, split_v?}` (`groups`: how many were folded), present only when some were. `split` and
  `split_v` in a group only with `split`. Cells: each bucket counts as its groups plus `other`, at least 1; more than 2000 cells:
  400 `reason: cell_ceiling` and `ceiling`.
- **Answer.** `{buckets: [{at, n, split, v?, split_v?, groups?, other?}], scanned, partial, skipped?}`. With none of `of`, `agg` and
  `by` it is the step-68 answer, byte for byte.
- **group_by and count_where (14 Dec 2026, step 73).** `group_by=record.<a>[,record.<b>]` with `kind`: 1 or 2 fields the kind
  declares (a Kind landed on "all" or on a scope the caller may see; else 400 `reason: unknown_field`). `count_where`: one
  predicate.v1 condition, the grammar and evaluator of `where` and `split`. `where` filters before grouping. One bucket:
  `{at: null, n, hits?, groups: [{values: [a, b?], n, hits?}]}`, each value as text (missing or JSON null: null), greatest `n`
  first (ties by value, byte order, null last); `hits` (only with `count_where`) counts the nodes of the group that pass it; the
  caller divides. More than 200 groups: 400 `reason: group_ceiling` and `ceiling`, nothing folded. Not with `time`, `split`, `of`,
  `agg` or `by`. The nodes are find's own, so a hidden node is neither counted nor grouped.

## Get: pieces and bytes

`GET /v1/node/<id>?include=&fields=&body_from=&max_bytes=` and `GET /v1/nodes?ids=|key=&of=|space=&include=&fields=&max_bytes=`. A read names the pieces it wants and the most bytes its answer may carry; every cut says so.

- **Pieces.** The head always comes: `id`, `rev`, `by`, `at`, `can_change`, `vouched`, and `ended` on an ended node. `include=body,meter,filed_in,facts,links,grants` names the rest; with no `include`, all of them, which is the answer as before, field for field and in the same order. Links and the grant list not named are not read; `grants_hidden` is still counted, then left out. Facts not named are not answered; the read still fetches one fact, until the fact read accepts a limit of 0.
- **Fields.** `fields=a,b`: only those top-level fields of a JSON object body, each whole. `body_from=<n>`, with one text field named: that field from character n on, as far as fits, and `body_next` where it stops.
- **Bytes.** `max_bytes` is 1 to `get_bytes` (16 MiB), default `get_bytes`; the tool door's default is `tool_get_bytes` (40,000). It counts the answer as written: JSON with every character outside ASCII escaped, so characters are bytes. The pieces fill the room in this order: body, meter, filed_in, facts, links, grants. A list stops before the first item that would pass it, and its cursor (`facts_next`, `links_next`, `grants_next`) reads on from the last item answered. A JSON object body that does not fit comes as `fields_bytes`, the bytes of each field alone: read it with `fields`. Any other piece that does not fit is left out.
- **left_out.** Each cut is one entry `{name, bytes?, next?}`: `bytes` is what the piece would carry, `next` the cursor to read on. An item that alone passes the room is named with its bytes and a `next` past it, so a reader can always read past one large fact. `left_out` is the one thing an answer carries beyond `max_bytes`; the head is the floor of a single node read.
- **Many nodes.** `GET /v1/nodes` reads each node with the room still left. Once one comes back cut, or the room is used, or 20 s pass, the rest come back in `unread`, in the order given. `key=<key>`, repeated, instead of `ids`: the nodes those keys name by the core's own derivation, `of=me` (the default), `operator` or an identity's id, or `space=<group id>` for a group's key space. `missing` and `unread` then list keys, and each node carries its `key`. A key names an id by arithmetic only: a node the caller may not see is in `missing`, as one that does not exist.
- **find and search** take `max_bytes` too: results stop before the first that would pass it, `cursor` reads on, and `left_out` names the cut.
- **What differs from before.** `GET /v1/nodes` used to answer whole nodes until it passed 16 MiB, so its last node could pass that; now each node is read within the room left, and a cut node stops the read. At the tool door, get_node, get_nodes, find, search and brain_object answers stay within 40,000 bytes plus `left_out`, where a larger answer used to fail at the client.

## Request ids, dry runs and patch

A write sent again applies once; a write can be judged and not kept; an edit can name only the paths it alters.

- **Request id.** Every door that writes accepts `request_id?`, 8 to 128 of `A-Z a-z 0-9 . _ : -`: put-node, edit-node, put-link, end-link, add-fact, batch, put-bytes, claim, done, vouch, sign and erase, and the two doors, which accept it alone (no `dry_run`). The write and its receipt commit in one transaction. The receipt is a core record on the caller's own node, `{kind: "receipt", request, ops, answer}` (record.v1 `receipt`), where `ops` is the sha256 of what was sent: a door's ops as canonical JSON, a tool call's name and arguments. The same id sent again with the same request is answered from the receipt, each answer marked `replayed: true`, and nothing applies twice. The same id with something else sent is 409 `request_reused`. Only a committed write keeps a receipt: a refused write keeps none, so a resend runs again.
- **Dry run.** `dry_run: true` on the same doors runs every op under every check in the transaction, then rolls all of it back. Its answers are marked `dry_run: true`, and nothing is kept: no receipt, no record. A door answers 200 for a dry run where it would answer 201. A dry run with a request id is 400.
- **The person a page was loaded for.** Every door that writes, and `POST /v1/tool`, accepts `expect?`: a person's id. A browser holds one session, so a sign-in in another tab changes who a page already open writes as. A page that sends the person it was loaded for as `expect` is refused with 409 `session_changed` when somebody else is signed in now: nothing is written, no kept answer is given, and the page is to be loaded again. An `expect` that is not a person's id is 400. Without it a write is as before. It gives no right: the caller is still the credential's. It is no part of what a request id covers. The doors under `/api/connections` that take a JSON body accept it too, and never send it on. Goldens 44 and 45.
- **Tools.** The input schema a tool lists at tools/list carries request_id and dry_run on every tool that writes (the two tools: request_id alone). The sealed tool schemas, one entry per tool under `tools`, carry the same inputs. A tool's own writes are kept under `<id>:1`, `<id>:2`, … in the order it writes them.
- **Patch.** edit-node, and the batch op `edit`, accept `patch?`: a list of entries applied in order, each `{path, set}`, `{path, unset: true}`, `{path, old, new}` (old occurs exactly once in the text at path), `{path, is}` (writes nothing: 409 `value_mismatch` unless the value at path equals `is` exactly, any JSON type, `1`, `1.0` and `true` apart; a tool's `expect` compiles to it, then a `set`) or `{path, lines: [a, b], text}` (lines a to b of the text at path, counted from 1). `path` is a non-empty list of keys and indexes, a key first, never `kind`. `set {field: value}` and `unset [field]` are entries at a top-level path. An edit sends `body`, or `patch`, `set` and `unset`, not both. The result is written back in the stored body's own byte style, at the revision read, and the database judges the whole new body as before.
- **Reasons.** Every 403, 404, 409 and 429 a write answers carries `reason`, a door's own checks inside the write included; a 400 carries none.

| Status | `reason` |
|---|---|
| 403 | `not_allowed` (the op, its sender's limits, an open session, a tool's keeper); `grant_ended` with `ended` (the caller's change there ended, or a removed membership in a group that still has change there; for a node it no longer sees, only its own grants there that ended); `caller_ended` (an ended caller, at the request's caller; it answers from C16 on) |
| 404 | `not_found` (end-link too) |
| 409 | `stale_revision`, `exists`, `refused` (a check of the database's, the sign record's guard, the confirm door's two checks before its act), `request_reused`, `session_changed` (the write's `expect` is not the person signed in now), `text_mismatch` (with `count` for old and new), `value_mismatch` (an `is` entry), `path_missing`, `merge_refused`, `key_ambiguous` (a key names different nodes in two of the caller's groups) |
| 429 | `limit` (a meter's limit, or writes_minute) |

## Keys across spaces

A key names one node for every member of its space, and the node keeps its id.

- **Kept.** A create at a key keeps the key on its create record, and its space for a group's key space (record.v1 `node_create`). A key made before keys were kept is kept the first time a keyed `node` op presents it again and answers `existing` (record.v1 `node_key`). A dry run keeps nothing.
- **alias.** The batch op `alias` {key, node, space?}: the key, in `space` (a group's key space, for a member) or else in the caller's own space, now names `node`, on which the caller needs change. It answers `{alias, node}` (record.v1 `key_alias`). Refused: 403 `not_allowed` when the caller is not in the space or may not change the node (404 `not_found` when it does not see it); 409 `exists` while another node sits at the key's own id, or when the key already names a node by alias. An alias is never taken back.
- **A keyed create finds the alias first.** A keyed `node` op at an aliased key answers the aliased node as `existing` and writes nothing.
- **id_or_key** (the brain tools) reads a key in the caller's own space, then in each group the caller is in, then the operator's: in each, the alias first, then the key's own id. Only a node the caller may see answers; a hidden node answers like none (404). Two groups that name different nodes: 409 `key_ambiguous`, and the caller names the node by id.
- **`GET /v1/nodes?key=`** reads each key in its one named space (`of` or `space`): the alias first in a space the caller reads (its own, the operator's, a group it is in), else only the key's own id. Two keys that name one node (an alias and the node's own key) each get their own entry, carrying its `key`.

## A declared tool from the signed-in site (`POST /v1/tool`)

The one door through which this site's own script runs a declared tool as the signed-in person.

- **Body.** `{name, args?, attest?, expect?}` and nothing else (another field is 400), capped like every door's body (413 over it). `args` is the tool's
  inputs, `request_id` and `dry_run` among them as on tools/call.
- **What runs.** `call_tool`, the function tools/call runs, with the same caller, rights and placeholders (`$own` among them)
  and `existing: "unend"`; with no collection and no tool session, so a tool that needs an open node, opens one or
  sets or clears a lease is refused as it is on tools/call with no session. The answer (200) is the result object tools/call answers:
  `{content, structuredContent, isError: false}`. A refusal is the door's error, `{error, ...}` with the core's own status and reason.
- **Which tools.** Only a declared tool offered to this caller (the declared tools its tools/list lists): another name is 404, a gone
  one 410. A core call (whoami, get_node, get_nodes, find, walk, batch) is 403 `not_declared`: each has its own door.
- **Which caller.** Auth `session`: only the sign-in cookie, from this site itself. A request with an Authorization header is 403
  (not read as a bearer here), so is one whose `Sec-Fetch-Site` is not exactly `same-origin` (absent, `none`, `same-site`,
  `cross-site`) or whose `Origin` is not this site's (`H.own_site`, checked before any credential is read). Then no live cookie is 401.
  The call carries the session's own agent claim ("browser"), exactly as a batch from the same site does.
