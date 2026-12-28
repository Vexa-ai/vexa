# record.v1 · the facts the core writes itself

Some facts are written by functions of core/sql, never by a caller: the record of every node and link edit, receipts, leases.
This contract gives each its source and body, and the function that writes it.

| File | What is in it |
|---|---|
| `record.schema.json` | one shape per fact (`$defs`, each with `x-writer` and `x-sql`), and `cause` |
| `golden/accept-*.json`, `golden/refuse-*.json` | examples that must validate and must not, checked by `shared/checks/gates/contractgoldens` |

## The shapes

| Shape | Source | Body | Writer (core/sql) |
|---|---|---|---|
| node_create | `core` | `{op:"node.create", rev, key?, space?}` | node_rec (records/history.sql) |
| node_edit | `core` | `{op:"node.edit", rev}` (the earlier text: node_rev) | node_rec (records/history.sql) |
| link_add, link_until | `core` | `{op, lid, kind, until?, side}`, one on each end; a link.add whose end is already past carries `lapsed: true` | link_rec (records/history.sql) |
| link_lapse | `core` | `{op:"link.until", lid, kind, until, lapsed:true, side}`: a grant past its end; no src half on "all"'s node | core_lapse_rec (records/ends.sql); link_rec (records/history.sql) for an end already past when written |
| lapse_mark | `clock` | `{op:"lapse.mark", until, tx}` on `core:lapse`: how far the clock has written | core_lapse_due (records/ends.sql) |
| node_end | `core` | `{op:"node.end", reason?, because?}` | core_end_rec (records/ends.sql) |
| link_remove | `core` | `{op:"link.remove", lid, kind, side}` | link_rec (records/history.sql) |
| node_key, key_alias | `core` | `{op:"node.key"}` or `{op:"key.alias"}`, with `key` and `space?` | core_key_rec (records/keys.sql) |
| consent_used | `consent-used` | `{consent_used, group}` | link_rights (access/guard.sql) |
| write_rules_off, write_rules_set | `core:write-rules` | `{kind:"WriteRulesEnforce", op:"off"\|"set", before, after, reason?}`, on the operator's group | none now: written by core_write_enforce_off and core_setting_set before 1.0, kept in the history (`x-history`) |
| erase | `erase` | `{op:"erase", hash, nodes, links, facts, acts_by_others}` | core_erase_self (erase/erase.sql) |
| erase_tombstone | `erase` | `{op:"erase", hash}`, on a node that went with the caller and stays as a tombstone, because a record that stays names it | core_erase_self (erase/erase.sql) |
| erased | `core:erase` | `{op:"removed", facts}`, on each record that stays: how many facts the erase took out of it | core_erased_rec (erase/erase.sql), called by core_erase_self |
| erase_use | `meter` | `{meter, use}`, on a record that stays: the sum of what the erased person used there; none when that is 0 | core_erase_self (erase/erase.sql) |
| erase_stop | `erase` | `{op:"begin"\|"resume"}`, on the person: `begin` stops them before an erase is carried out, `resume` ends that stop | core_erase_stop (erase/erase.sql) |
| lease | `queue` | `{op:"lease", lease, until}` | core_claim_next (work/queue.sql) |
| done | `queue` | `{op:"done", lease, result}` | core_done (work/queue.sql) |
| landed | `landed:<setup> v<n>` | `{meter, limit}` | core_land_at (packages/kinds-landing.sql) |
| release_changed | `install: <package>@<version>` | `{kind:"changed", what, why, where, version?}`, on a record people edit whose package field a release moved | core_release_say (packages/release/release.sql), called by core_release_do |
| release_retired | `install:<package>@<version>` | `{kind:"retired", release, says}`, on an Automation or a Contribution that a release ends | core_release_say (packages/release/release.sql), called by core_release_do |
| release_marked | `install: ...` | `{kind:"substrate", stage, why}`, on a record of somebody else that a release moves one stage on | core_release_say (packages/release/release.sql), called by core_release_do |
| release_installed | `git:<commit>`, 12 characters of it, or `git:nogit` | `{kind:"package_installed", package, version, digest?}` and what the request says of its files (`commit`, `patch_sha256`, `files_sha256`) | core_release_say (packages/release/release.sql), called by core_release_do |
| signed_act | `sign` | `{op:"signed-act", hash, act, ops, result:"done", relayed_by}` | core_sign_record (records/history.sql) |
| worker | `worker` | the worker's own object | core_worker_record (work/worker.sql) |
| cap_limit, cap_use | `brain-api:loop-cap` | `{meter, limit}`, `{meter, use:1}` | none now: written by core_cap_charge until step 158, which keeps the day's counters in the table `meter` alone; kept in the history (`x-history`) |
| confirm | `confirm` | `{op:"confirm", choice, request_rev, three keys of what it confirms, type_node, type_rev, via}` | core_confirm_record (records/history.sql) |
| receipt | `core` | `{kind:"receipt", request, ops, answer}`, on the caller's own node | none now: written by core_receipt until step 158, which keeps receipts in the table `receipt`; kept in the history (`x-history`) |
| owner_lost | `core` | `{op:"owner.lost", owner}`, on the dependent whose owner link went with its ended owner | core_lost_rec (records/owners.sql) |

`cause` `{automation, rev, item, depth ≥ 1, chain?}` is added to any of them written inside an automation (fact_cause, records/history.sql); `chain`
is `{id, by, seen}`. Outside an automation, one written in a tool session with a lease carries the lease form `{job, rev ≥ 1, session}`
instead (fact_cause). Source `core` is written by the role `core_rec` only (fact_source_guard, records/history.sql).

## How it is checked

`shared/checks/gates/contractcode`: every function of core/sql that inserts a fact is the writer of a shape, and every writer is such a
function; a writer's body names the shape's source, op and required keys; every key a writer builds is in one of its shapes. A shape
that no function writes any more stays, marked `x-history`, since its facts stay in the history a reader may meet: record.v1 only
grows.
