# core/api · brain-api

The calls over the SQL core, as HTTP JSON on `/v1/` and as tools for agents. Their contract is `../../shared/contracts/api.v1`.

## Run it on a build host

    core/api/stand-up.sh db      # container core-state-1120-api, Postgres 16, 2 CPUs / 2 GB, 127.0.0.1:18690, dies after 6 h; core/sql + core-company
    core/api/stand-up.sh api     # brain-api on 127.0.0.1:18640 (log results/api.log); makes the stand-in signer's keys in results/api-keys/
    core/api/stand-up.sh seed    # shared/stand/fixtures/dev-stand/seed.py through the API as the operator -> results/seed.json
    BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/api/smoke.py       # every built call
    BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/api/flow_test.py   # slice d
    BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python shared/stand/fixtures/dev-stand/seed.py --tools results/seed.json   # declared MCP tools
    BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json .venv/bin/python core/api/mcp_test.py           # the MCP face
    core/api/stand-up.sh down    # stop the API, remove that one container

From a workstation: `ssh -fNL 18640:127.0.0.1:18640 the build host`, then `http://localhost:18640/`.

Dependencies: pinned in `core/api/requirements.txt` (psycopg 3, psycopg_pool, `cryptography==44.0.0` for Ed25519; the pins of shared/deploy/Dockerfile), installed into the python3 that runs `shared/checks/check` and the stand. `shared/checks/check` refuses with `FAIL deps` while one is missing.

## How it is built

- Role `core_app` only; the caller is set per transaction, `set_config('core.caller', <id>, true)`. Reads use `core_may_see`, `core_may_change`, `core_list` and the shapes of `core/tests/shapes.py`; writes are plain SQL the database's rules and walls check. No access rule lives in the API, and no owner connection exists in it.
- The caller is identity's signed statement: `Authorization: Bearer <token>`, Ed25519, checked locally with the public key. Missing, malformed, forged or expired: 401.
- A node the caller may not see answers 404, the same body as a missing one. Where the database refuses a write on such a node (42501 or a missing reference), the API looks with `core_may_see` and answers 404 if the caller may not see it. A grant's holder (`src` of `see`/`change`) does not have to be visible to the granter.
- SQLSTATE: 42501 → 403; 23514 and 25001 → 409; VX001 → 429; VX002 → 409; 23503 on `by` → 403 "the caller is not a node"; 22xxx → 400;
  40P01 → 503 deadlock; 55P03 → 503 lock_wait; 57014 and 25P03 → 503 bound; no pool slot within the bound → 503 busy (C3b). A request's
  transactions stop 30 s after it arrived (BRAIN_TX_MAX_S), the wait for the pool included; a stream's wait and a feed bound each transaction.
- An edit sends the revision it read: `PUT /v1/node/<id> {"body", "rev": <read>}` → `SET rev = <read> + 1`; a stale one is 409.
- Another version in the path (`/v2/…`) is refused 400.

- The cloud agent (`agent/`) runs beside the API when `LIVE_AGENT_PEOPLE` names a person; it is off by default. See `agent/README.md`.

## The calls

| Call | HTTP | State |
|---|---|---|
| put node | `POST /v1/node {id?, body}` create (id only for a person: identity's account id) · `PUT /v1/node/<id> {body, rev}` edit | Built |
| put link | `POST /v1/link {src, dst, kind, until?}` add · `DELETE /v1/link {src, dst, kind}` end. Kinds: member, see, change, same-as, in, owned_by, keeps, or a number ≥ 100 | Built (changing an end time in place is not exposed) |
| add fact | `POST /v1/fact {node, body: {...}, source}` | Built |
| batch | `POST /v1/batch {ops: [{op: node|edit|link|unlink|fact, ...}]}`: one transaction, all or none. `"as": "$x"` names a new node for later ops | Built |
| whoami | `GET /v1/whoami`: caller, own node, groups (core_groups), own space (core_list, 100) | Built |
| get node | `GET /v1/node/<id>`: body, rev, 50 newest facts, plain links to visible nodes, grants the walls show, can_change; `include`, `fields`, `body_from` and `max_bytes` choose the pieces and bound the answer (`left_out` names each cut) | Built |
| get revision | `GET /v1/node/<id>/rev/<rev>`: the body as it was at that revision and its sha256, rebuilt from the edit records (`core_body_at`); only for a caller who may change the node, anyone else 404 as missing; 410 `not_kept` when the records keep no text for it | Built (C5a): `core/api/server.py`, `core/sql/53-history.sql` |
| count | `GET /v1/count?node=&kind=&dir=in|out`: links of a kind whose other end the caller may see | Built (by link kind only, not by a field) |
| get bytes | `GET /v1/bytes/<id>`: the node's body as bytes; with no token it runs as the caller "all" (exactly what is shared with "all") | Built, from the body; no file store |
| walk | `GET /v1/walk?node=&kind=&dir=out|in&depth=1..5&lim=&cap=&cursor=` | Built (20 Nov): `core/api/reads.py`, `core/sql/15-walk.sql` |
| search | `GET /v1/search?q=&lim=` | Built (20 Nov): over `core_search` (core/sql/12-search.sql) |
| stream | `GET /v1/stream?cursor=&nodes=a,b&wait=0..25&lim=` | Built (20 Nov): `core/api/flow.py`, `core/sql/17-stream.sql` |
| claim, done | `POST /v1/claim {queue, seconds}` (204 when empty) · `POST /v1/done {item, lease, result}` | Built (20 Nov) as the claiming caller's own identity: `core/sql/16-queue.sql`. The run pass is not built: it waits for identity's design |
| put bytes | `POST /v1/bytes {content: base64, content_type}` new node · `PUT /v1/bytes/<id> {content, content_type, rev}` replace | Built (20 Nov): an edit of the body, cap 1 MiB; `core/api/doors.py` |
| sign | `POST /v1/sign {content, signer, sig}` | Built (20 Nov): one-person acts, and the two-press join (`core/sql/14-join.sql`) |
| erase | `POST /v1/erase {content, signer, sig}` with content `{"act": "erase", "who": <signer>}` | Built (20 Nov): the person erases themselves; `core/sql/13-erase.sql` |

## put bytes, sign, erase (20 Nov 2026; `core/api/doors.py`, `core/sql/13-erase.sql`, tests `core/api/doors_test.py` 68/68)

- **put bytes** is an edit of the node's body at the revision read, through the same `write()`: the body becomes `{"content": <base64>, "encoding": "base64", "content_type", "size", "sha256"}`, which get bytes serves. So the node's access check governs both: a stranger gets 404 like missing, a reader who cannot change gets 403. Cap 1 MiB raw (413 above). No new primitive. A real file store needs a content-addressed blob store keyed by sha256, the body holding `{sha256, size, content_type}`, and get bytes streaming the blob after the same check; plus garbage collection of blobs no node names.
- **sign** takes the exact text signed and an Ed25519 signature by the PERSON's key (a key separate from the session token's signer; the STAND-IN registry is `results/api-keys/persons/<uuid>.pub`, env `BRAIN_PERSON_KEYS`; the real one is identity's passkeys). Content `{"v": 1, "act": "batch", "ops": [...], "nonce", "exp"}`. The core runs the ops as the signer, in one transaction with a fact on the signer's node, source `sign`: `{op: signed-act, hash: sha256 of the text, act, ops, result: done, relayed_by}`. A repeat of the same text is 409 (advisory lock on the hash, then a look for the record). A token alone, a changed byte, another person's key, expired content: 403. A signature adds no right: the core still checks the signer. Known gap: whoever may change the signer's node could add a fake `sign` record and so block one press (not run it).
- **The two-press join** (`core/sql/14-join.sql`, `core_join`): content `{"v": 1, "act": "join", "person", "group", "nonce", "exp"}`, sent to `POST /v1/sign` with `presses: [{signer, sig}]`, one or two over the same exact text. The API verifies each press; the door checks that the presses hold change on the person's end and on the group's end, then, inside one transaction and under the ordinary rules and walls: the person's side grants the admin change on the person, the admin adds the member link, the admin gives the grant up. No rule is lifted, and the change record keeps all three acts. One press suffices when one person holds both rights. The database trusts the API for presses as it does for `core.caller`, and the caller must be one of the signers. OPEN: holding a first press until the second arrives (today the client brings both in one call).
- **erase** is a signed act `{"act": "erase", "who": <signer>}`; `core_erase_self(hash)` runs as the signer. It removes the signer's own content (nodes only they hold: nobody else may change, see or is a member of them, and they are in no collection that stays; the operator's own see and automation identities do not count as somebody else, and a kind declared `erase.keep:<Kind>` stays), every fact on those nodes and on the signer's node (the change record too: an edit record carries the old body), every non-record fact the signer wrote elsewhere, every link touching them, and the derived rows. It keeps the signer's node as a tombstone `{"kind":"Erased"}`, so the change record of the signer's acts on OTHER people's nodes keeps its `by`; and a receipt fact (source `erase`) with the hash, the counts and every act by others on what was erased (by, op, kind, at), no content. The append-only trigger is lifted only inside that function's transaction (fact and link are locked while it runs: other writers wait, readers do not); every other delete is still refused. OPEN: who else may erase whom (a declared right); redacting the signer's text inside others' nodes and their `prev` records; shared content the signer created.

## search and walk (20 Nov 2026; `core/api/reads.py`, `core/sql/15-walk.sql`, tests `core/api/walk_test.py` 26/26)

- **search** answers `core_search(q, lim)` (the promoted audience-keyed index), newest first, with the first 200 characters of each body. Exact against an independent answer (every matching node, filtered by `core_may_see` as the caller) for five callers and queries.
- **walk** follows links of one kind up to `depth` steps, depth-first in path order (children in id order), entering only nodes the caller may see; each result carries its path; a node reached by two paths appears once per path. Each step is `core_walk_step` (owner rights, checks every node it returns): link-driven, reading at most a batch of the node's links (`more` when cut), or, when the node has more links than the batch but the caller's side reaches at most that many candidates (its grants, its groups' and "all"'s, plus the contents of collections they hold grants on: the keys core_search uses), grant-driven: one probe of the link key per candidate. At most `cap` links examined per call (default 2,000); the call ends at `lim` results or at the cap and answers a `cursor`. The cursor is sealed (Fernet, a key per process or `BRAIN_CURSOR_KEY`) because it may name a node the caller cannot see; it is bound to the walk and the caller; a restart voids it (400).
- Sparse case (A12's failure), measured on the stand over HTTP, median of 20: a page of 50 from a node with 100,000 links when the reader sees 100 of them **17.0 ms**, against **11.3 ms** for the owner who sees all (1.5 times; A12's line is 3 times). Conditions: dev stand on the build host, Postgres in 2 CPUs and 2 GB, one caller, data in memory, times include HTTP and Python. Not measured: many callers at once; a caller whose side reaches more than the batch of candidates AND sees few of a big node's links (that case falls back to link-driven, bounded by `cap` per call, as A12's bounded design).

## stream, claim, done (20 Nov 2026; `core/api/flow.py`, `core/sql/16-queue.sql`, `core/sql/17-stream.sql`, tests `core/api/stream_test.py` 20/20)

**The change listener (24 Nov 2026, schema step 19; `core/api/listen.py`, `core/sql/29-changes.sql`, test `core/api/listen_test.py`).** A waiting stream no longer asks the database every 0.25 s. One listener per process (its own connection, outside the pool) asks `core_stream_changes(lo, lim)` 4 times a second: the node ids that changed in the stream's newly closed window (no body, no source, no writer; "whole" past 1,000 nodes). It wakes the requests waiting on those nodes; a woken request reads `core_stream(...)` as its own caller, so the access check per event is unchanged. Nothing on the write path (a notification at commit serialised every durable commit:). A request still reads when it arrives and when its wait ends, so a missed tick costs latency, never an event. `/readyz` answers 503 while the listener is not connected.

- **stream** reads facts (the change record and appended facts) at read time, through `core_stream` with `core_may_see` as the caller: no events table. A viewer gets only events on nodes it may see when it reads, so nothing after a grant ends. The cursor is not a fact id (ids are taken before commit, so a slow transaction commits a lower id later): it is a window of transactions, from the previous snapshot xmin to the current one (all finished, so nothing is lost or repeated), read through `fact.tx` (the top-level xid that wrote the fact, index `fact_tx`; core/sql/19-fact-tx.sql). Pages of `lim` inside a window resume by id. Sealed like walk's cursor. Long poll up to 25 s. Costs: a long-running transaction holds the stream back until it ends. Tested: only visible nodes, nothing after a revoke, a slow lower-id commit not lost, 200 facts from 8 writers read in pages of 7 while being written: each exactly once.
- **Defect, fixed 20 Nov 2026 by `fact.tx` (schema step 6; history below)** (reproduced by `stream_test.py`: the burst check reads 197-199 of 200 in 3 of 3 runs; the hammer, 24 writers x 50 rounds, missed 557 of 11,200). The xid window is right; the scan start t is not. t is meant to be at or before the start of every transaction whose xid lies in the window [xmin at the mark, ...). It is taken from the transactions still RUNNING at the mark. Two kinds escape it: (1) a transaction that had started but held no xid and no snapshot (read committed, between statements; brain-api's writes do `set_config` before the insert); (2) a transaction X that started before the oldest running one H, took its xid after H's, and COMMITTED before the mark: X's xid is above the window's floor, X is gone from pg_stat_activity, and its facts' `at` (= X's start) is before t, so `at >= t` skips them for good. (1) is fixed by counting every open transaction; (2) cannot be fixed from pg_stat_activity: a finished transaction's start is known only from its rows. Both tests are in `stream_test.py`. The fix: a column `fact.tx xid8 NOT NULL DEFAULT pg_current_xact_id()` (the top-level xid, so savepoints don't split it) with an index, and the window filters `tx` in [lo, hi) by index; `at`, t and `fact_at` left the stream, and core_owner no longer needs `pg_read_all_stats`. Results (the build host stand, 20 Nov 22:15-22:40Z): hammer (24 writers, 2 readers in pages of 5, 50 rounds) 6 runs x 11,200 facts = 67,200 facts, 0 missed, 0 repeated; the case-1 and case-2 tests and the old burst check pass, stream 23/23 in 6 of 6 runs. Write cost A/B in one run, same API: within noise both durable and not (A14). A long-running transaction holds newer events back exactly as long as it stays open (open 2/5/10 s: held 2.01/5.01/10.01 s). Deploy note: a brain-api process running across the step's ALTER TABLE should be restarted after it (prepared statements).
- **claim, done**: a queue is a node; an item is a node `in` it; a lease and a result are facts (source `queue`) on the item. `core_claim` takes the first item the caller may change that has no result and no live lease, under a row lock with SKIP LOCKED, and writes the lease (expiry). `core_done` accepts only the item's newest live lease and no earlier result. Tested: two workers on one item, exactly one wins; a dead worker's lease runs out, the item is claimed again, the old lease is refused, done exactly once; four workers drain 20 items, each done exactly once.
- **Not built**: the run pass (claim answering a pass that writes as the work's owner, limited to what the owner declared). Claim and done run as the claiming caller's own identity; the pass waits for identity's design. Depth and rate caps on a cascade (work creating work) are open.

Not built either: the idempotency key on writes.

## The MCP face (B11)

Not a module and no `mcp/` folder: `core/api/mcp.py` runs in the same process, behind the same caller check, on the same functions as the REST routes.

- Endpoint `POST /mcp`, JSON-RPC 2.0, Streamable HTTP with one plain JSON answer per POST (no SSE; GET answers 405). Protocol `2025-06-18`. Methods: `initialize`, `ping`, `tools/list`, `tools/call`; notifications (`notifications/initialized`) answer 202. Same `Authorization: Bearer <token>`; none, forged or expired → 401. No new dependency.
- Generic tools, one per built call, each calling the REST route's own function: `whoami`, `get_node`, `get_nodes`, `put_node` (create, or edit with `rev`), `put_link` (`end: true` ends it), `add_fact`, `batch`, `count`, `get_bytes` (text or base64), `put_bytes`, `sign`, `erase`. The 501 calls are not offered.
- Declared tools: a node `{"kind": "Tool", "name", "description", "input_schema", "calls": [batch ops with {"$in": "<input>"}]}` linked `in` a node `{"kind": "Setup"}`.
- A tool step may name the caller's own node this tool keyed: `{"$own": "<key>"}` is the caller's node at key `tool:<this Tool's id>:<key>` in the caller's own key space (the node the tool's keyed create writes for the caller), only as the id of an `end`, `unend` or `edit`; none there is 404, no create. A keyed create with `existing: "unend"` re-presses: the caller's own node at that key is unended (body as it is) and answered. See shared/contracts/toolstep.v1.
- Visibility rule: a caller is offered a Tool node when the caller may see it and the Setup it is `in` (`core_may_see` both, as the caller). A Tool `in` a setup shared with "all" reaches every signed person; one in a setup only a group sees reaches only that group. Generic names are never shadowed; on a duplicate name the newest node wins.
- A call validates the inputs (required, types, no undeclared input), refuses a placeholder the schema does not declare, fills the placeholders and runs the ops as one batch through the same `write()` with the caller's own identity. It cannot do more than the caller could do with the calls directly, and every write is stamped `by` the signed caller.
- A refusal comes back as `isError: true` with `structuredContent` = the REST answer's body plus its `status`, unchanged.
- Editing a Tool node shows on the next `tools/list`: no restart, no release.
- Seeded (`seed.py --tools`): `new_note` and `file_into_global` in Starter; `ops_report` in a setup only the operator's group sees.
- Not built: "landing" a setup (F5) is not a mechanism yet, so "landed" means "a Setup node the caller may see"; taking a copy of Starter does not by itself change what is offered. A declared tool cannot name the caller or its home group (only `$in` placeholders), so `new_note` does not grant the home group. No `listChanged` notifications.

## The gate: known limit, accepted (21 Nov 2026)

The gate (`core/sql/09-gate.sql`) is exact under any number of callers, but every caller on ONE node goes one at a time. On the real disk (I3 cluster, durable commits, Linode Block Storage; `spikes/i3-durable-writes/RESULT.md`): 64 callers on one account, p50 **128 ms**, about **343 checks a second** for that account. Spread over 1,000 accounts: 17.5 ms. Accepted for rollout, no design work. An account that needs more than about 343 gated acts a second will queue. The batched gate (`core/api/gatebatch.py`) is measured on the build host only and is not wired.

The comment in 09-gate.sql still says "with durable writes the ceiling is not measured". It is left as is: any change to core/sql needs a schema step. It gets corrected with the next step that touches that file.

## Logs and counters (21 Nov 2026; `core/api/obs.py`, test `core/api/obs_test.py`, run by `rendercheck.sh`, beside brain/)

- **Counters**, per call name (`whoami`, `get node`, `get revision`, `put node`, `edit node`, `put link`, `end link`, `add fact`, `batch`, `count`, `get bytes`, `put bytes`, `search`, `walk`, `stream`, `claim`, `done`, `sign`, `erase`, `mcp`, `web`, `ops counters`, `health` for /healthz and /readyz): requests, errors by class (4xx, 5xx), dropped (no answer went out: the client left, or an error past the handler), time in a fixed histogram (5 ms … 30 s, one bucket above), p50 and p95 read as the bucket bound ("≤ 25 ms"), and the mean.
- **Gate checks per second per account**: every usage fact (`{"meter", "use"}`) brain-api is asked to write counts as one check on the node it meters, accepted or refused, over the last 60 s; the top 5 are shown. So A13's ceiling (about 343 a second on one account, § The gate) can be watched. Counted in the process, not read from `fact` (no index on time there).
- **State database**: the cache hit ratio `blks_hit / (blks_hit + blks_read)` from `pg_stat_database`, since the stats reset and over the window since the page was last read; `pg_database_size` against `BRAIN_PG_MEMORY` (bytes, or with K/M/G; the Postgres pod's memory). Unset: shown as missing. Both are readable by `core_app` as it is (pg_stat_database is public; pg_database_size needs CONNECT, which it has): no role or schema change.
- **The page**: `GET /ops/counters`, JSON, or HTML with `Accept: text/html`. Only the operator (`holds`: change on, or member of, the operator's group the settings node names, the same test operator pages use); a stranger, a member or no token gets 404, the body of a missing path. It is not one of the fourteen calls and not the counting call (G5).
- **Logs**: one JSON line per request on stdout, `{"t", "call", "status", "ms", "rid"}`; the same request id goes back as `X-Request-Id`. No body, path, query, token or caller. The stdlib's request line (it carried paths and queries) is no longer written.
- **Limits**: in memory, so they **reset on restart**, and **per pod**: with several replicas each shows its own; nothing sums them. **stream**'s time is the whole connection (long poll up to 25 s), so its p50/p95 are connection length, not latency. The HTML page shows only pod and since above the tables; the limits sentence is in the JSON (`limits`) and here.

## Stand-ins (dev stand only, each marked in code)

| Stand-in | For | Where |
|---|---|---|
| `testsigner.py` (Ed25519 key on the build host) | identity's signer and its public key | `core/api/testsigner.py`, `results/api-keys/` |
| `/dev/people`, `/dev/token` (only with `DEV_MOCK_SIGNIN=1`) | identity's sign-in page | `core/api/server.py` `dev()` |
| The people list in the panel's share box | a directory of people (none in the core) | `/dev/people` |
| The operator = fixture `root`, "all" made by the fixture | the bootstrap: the first admin and "all" | an open question, `core/sql/03-tables.sql` |
| Anonymous byte reads run as caller "all" | a public read path | `get_bytes()` |
