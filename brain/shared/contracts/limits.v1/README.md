# limits.v1 · the operator's Limits record

Every limit the core applies to the work it runs is read from one node, never from code.

**Where.** The node at the operator's key `operator:limits` (core/api/records/keys.py `sid`). The core trusts it only when the operator wrote its current revision (records/writers.py `op_writer`), and reads it as "all" through records/bytes.py `pub_node`, which the change listener keeps true: an edit is seen on the next read. A fresh install writes one with the default values (core/sql/first-operator.sql); the operator edits it like any record of its own.

**Shape** (limits.schema.json):

    {"kind": "Limits", "values": {<name>: <whole number>, ...}, "ceilings": {<name>: <whole number>, ...}}

- Every entry of `values` and `ceilings` is a whole number, 0 or more.
- `values` has every name the core reads, each at or above its floor (the table below).
- `ceilings` (optional) says how far an automation's own `needs` may go past a value. Only a name the table marks raisable may have one, at or above its value.
- A name the core does not read is kept and not read, in `values` and in `ceilings`. So the operator writes a new name into the record before the code that reads it rolls out, and nothing stops in between.
- Other keys of the node (`name`, `read_by`, `shape`) are not read.

**Missing or not valid.** The worker starts nothing and queued work waits; it says why once in its log and shows `limits` 0 in /healthz. A caller that needs a value refuses (limits.get raises Missing).

**The names.**

| Name | Floor | Raisable | What it bounds |
|---|---|---|---|
| `automation_steps` | 1 | yes | steps in one automation |
| `automation_on_fail` | 1 | yes | on_fail steps in one automation |
| `request_pieces` | 1 | yes | pieces of one answer a request step reads (mapping next.limit: its default and its top) |
| `mapping_items` | 1 | | items one mapping writes from one answer (mapping max_items: its top) |
| `mapping_items_default` | 1 | | the same for a mapping that names no max_items |
| `schedule_min_seconds` | 1 | | the least seconds of a schedule (trigger every) |
| `schedule_max_seconds` | 1 | | the longest schedule |
| `now_plus_days` | 1 | | how far ahead {now, plus_days} may reach |
| `now_plus_minutes` | 1 | | how far ahead {now, plus_minutes} may reach (automation and tool step values). Optional: a record without it reads 60, the seeded value, and passes as before |
| `due_lead_seconds` | 0 | | how far ahead a for_each due may look |
| `for_each_nodes` | 1 | yes | nodes one schedule slot of a for_each queues |
| `fanout_nodes` | 1 | yes | nodes one work item writes over all its each_linked steps |
| `fanout_reads` | 1 | | reads of links in one each_linked step |
| `fanout_items` | 1 | | work items one each_linked step may take (its `items`), fanout_nodes each (2 Dec 2026) |
| `scope_hops` | 1 | | how many `in` hops a node may be from an automation's scope |
| `scope_nodes` | 1 | | collections read upward from a node when its scope is checked |
| `list_nodes` | 1 | | nodes in one list read (the automations, a scope's or a space's nodes) |
| `request_retries` | 0 | | tries again of one request answered failed |
| `busy_retries` | 0 | | tries again of one mapped write the core answered busy (503) |
| `busy_retries_piece` | 0 | | such tries in one piece of an answer |
| `creator_try` | 1 | | group members looked at for a Collection's creator |
| `chain_seen` | 1 | | writes one chain path may carry (cause.chain.seen) |
| `chain_revisits` | 1 | | times one automation step may run again along one chain |
| `chain_work_per_minute` | 1 | | work items queued per minute for one starter of chains (a person, or the node a hook landed on) |
| `made_people` | 0 | | live people one owner made (sign-in's made people) |
| `grant_days` | 1 | | days a grant of read lasts |
| place_save_s | 1 | no | seconds between two saves of the worker's stream place (300 seeded) |
| `grants_read` | 1 | | grants one node read lists when the caller names no grants_limit, and the most it may name (1,000 seeded) |
| `find_scan` | 1 | | index entries one find reads a key before it answers with a cursor (seq order) (1,000 seeded) |
| `find_sort_nodes` | 1 | | candidates a find in another order sorts in one call; above it 400 sort_ceiling (5,000 seeded) |
| `get_bytes` | 1 | | bytes one node read, nodes read, find or search answers when the caller names no max_bytes, and the most it may name (16 MiB seeded) |
| `tool_get_bytes` | 1 | | the same default at the tool door (get_node, get_nodes, find, search, brain_object); at most get_bytes (40,000 seeded) |
| life_batch | 1 | no | nodes or grants the cascade and the collector take in one transaction (500 seeded) |
| life_batches | 1 | no | transactions of life_batch each of them runs in one tick, at most (10 seeded) |

A name is added in one change with the code that reads it: its line in this table, its entry in core/api/records/limits.py `NAMES` (and `RAISABLE`), and its value in the seeded record.

**What the schema cannot say,** and core/api/records/limits.py `check()` does: every name in the table is present and at or above its floor; a ceiling is on a raisable name and at or above its value. `mapping_items_default` is at most `mapping_items`, and `schedule_min_seconds` at most `schedule_max_seconds`.

**Goldens.**
- `golden/accept-*.json`, `golden/refuse-*.json`: shared/checks/gates/contractgoldens checks each against the schema, and the offline check of limits.py in shared/checks/check runs each through `check()`.
- The offline check reads each golden's `values` over every name in the table at its floor, so a golden states the shape whichever names the core reads. The verdicts only `check()` can give (a name in the table missing or below its floor, a ceiling on a name that may not be raised or below its value) are checked against the seeded record, from the first name on.
