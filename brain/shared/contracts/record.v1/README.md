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
| node_create | `core` | `{op:"node.create", rev, key?, space?}` | node_rec (07) |
| node_edit | `core` | `{op:"node.edit", rev, prev}` | node_rec (07) |
| link_add, link_until | `core` | `{op, lid, kind, until?, side}`, one on each end; a link.add whose end is already past carries `lapsed: true` | link_rec (07) |
| link_lapse | `core` | `{op:"link.until", lid, kind, until, lapsed:true, side}`: a grant past its end; no src half on "all"'s node | core_lapse_rec (55); link_rec (07) for an end already past when written |
| lapse_mark | `clock` | `{op:"lapse.mark", until, tx}` on `core:lapse`: how far the clock has written | core_lapse_due (55) |
| node_end | `core` | `{op:"node.end", reason?, because?}` | core_end_rec (55) |
| link_remove | `core` | `{op:"link.remove", lid, kind, side}` | link_rec (07) |
| node_key, key_alias | `core` | `{op:"node.key"}` or `{op:"key.alias"}`, with `key` and `space?` | core_key_rec (07) |
| consent_used | `consent-used` | `{consent_used, group}` | link_rights (33) |
| erase | `erase` | `{op:"erase", hash, nodes, links, facts, acts_by_others}` | core_erase_self (58) |
| lease | `queue` | `{op:"lease", lease, until}` | core_claim (26) |
| done | `queue` | `{op:"done", lease, result}` | core_done (16) |
| landed | `landed:<setup> v<n>` | `{meter, limit}` | b2_land (21) |
| signed_act | `sign` | `{op:"signed-act", hash, act, ops, result:"done", relayed_by}` | core_sign_record (25) |
| worker | `worker` | the worker's own object | core_worker_record (54) |
| cap_limit, cap_use | `brain-api:loop-cap` | `{meter, limit}`, `{meter, use:1}` | the loop cap's writer (25) |
| confirm | `confirm` | `{op:"confirm", choice, request_rev, three keys of what it confirms, type_node, type_rev, via}` | core_confirm_record (34) |
| receipt | `core` | `{kind:"receipt", request, ops, answer}`, on the caller's own node | core_receipt (49) |
| owner_lost | `core` | `{op:"owner.lost", owner}`, on the dependent whose owner link went with its ended owner | core_lost_rec (57) |

`cause` `{automation, rev, item, depth ≥ 1, chain?}` is added to any of them written inside an automation (fact_cause, 30); `chain`
is `{id, by, seen}`. Outside an automation, one written in a tool session with a lease carries the lease form `{job, rev ≥ 1, session}`
instead (fact_cause, 66). Source `core` is written by the role `core_rec` only (fact_source_guard, 07).

## How it is checked

`shared/checks/gates/contractcode`: every function of core/sql that inserts a fact is the writer of a shape, and every writer is such a
function; a writer's body names the shape's source, op and required keys; every key a writer builds is in one of its shapes.
